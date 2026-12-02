"""Business regression tests. ORM mutations run only in Django's test database."""
import os
import re
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.contrib.messages import get_messages
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.management import call_command
from django.db import connection, connections, IntegrityError, transaction
from django.db.utils import ConnectionHandler
from django.test import TestCase, RequestFactory, override_settings
from django.urls import reverse, resolve, NoReverseMatch
from django.utils import timezone

from core.du_lieu_test import tap_hop_views as views
from core.models import (
    CoSo, Phong, NguoiThue, DatPhong, HopDong, NguoiOCungPhong,
    YeuCauGhepNguoi, HoaDon, LichSuThanhToan, QuyenRaVao, FaceProfile,
    LichSuRaVao, ThongBao, NhatKyThaoTac, LichSuHopDong, ChinhSachHoTro,
)
from core.booking_identifiers import booking_business_reference


@contextmanager
def historical_migration_connection(schema):
    schemas = {"test_ndt_motel_history_0020", "test_ndt_motel_history_0027"}
    scopes = {name.replace("_", r"\_") for name in schemas}
    user = "ndt_history_test"
    privileges = {"SELECT", "INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "INDEX", "DROP"}
    password = os.environ.get("NDT_HISTORY_DB_PASSWORD")
    if schema not in schemas or not password:
        raise RuntimeError("Historical migrations require an approved schema and NDT_HISTORY_DB_PASSWORD.")

    alias = schema
    if alias in connections or settings.DATABASE_ROUTERS:
        raise RuntimeError("Historical migrations require an unused alias and no configured routers.")

    class HistoricalRouter:
        # 0027's data migration uses unqualified ORM queries.
        def db_for_read(self, model, **hints):
            return alias

        db_for_write = db_for_read

        def allow_migrate(self, db, app_label, **hints):
            return db == alias
    config = {
        "ENGINE": "django.db.backends.mysql", "NAME": schema, "USER": user,
        "PASSWORD": password, "HOST": "localhost", "PORT": "3307",
        "OPTIONS": {"init_command": "SET sql_mode='STRICT_TRANS_TABLES'"},
    }
    connections.databases[alias] = ConnectionHandler({"default": config}).settings["default"]
    historical = None
    try:
        historical = connections[alias]
        with historical.cursor() as cursor:
            cursor.execute("SELECT DATABASE(), CURRENT_USER(), @@port")
            if cursor.fetchone() != (schema, user + "@localhost", 3307):
                raise RuntimeError("Unexpected historical database, account or server port.")
            cursor.execute("SHOW GRANTS")
            seen = set()
            for (grant,) in cursor.fetchall():
                prefix, separator, account = grant.partition(" TO ")
                if not separator or "WITH GRANT OPTION" in account.upper():
                    raise RuntimeError("Unexpected historical database grant.")
                if prefix == "GRANT USAGE ON *.*":
                    continue
                match = re.fullmatch(r"GRANT ([A-Z, ]+) ON `([a-z0-9_\\]+)`\.\*", prefix)
                if not match:
                    raise RuntimeError("Unexpected historical database grant.")
                granted, scope = match.groups()
                if scope not in scopes or set(granted.split(", ")) != privileges or scope in seen:
                    raise RuntimeError("Historical account privileges differ from the approved grants.")
                seen.add(scope)
            if seen != scopes:
                raise RuntimeError("Missing historical schema grants.")
            cursor.execute("SELECT GET_LOCK(%s, 0)", [schema])
            if cursor.fetchone() != (1,):
                raise RuntimeError(f"Historical schema {schema} is already in use.")
            cursor.execute("SHOW FULL TABLES")
            if cursor.fetchone() is not None:
                raise RuntimeError(f"Historical schema {schema} is not empty.")
            for catalog, column in (("ROUTINES", "ROUTINE_SCHEMA"), ("EVENTS", "EVENT_SCHEMA")):
                cursor.execute(
                    f"SELECT 1 FROM information_schema.{catalog} WHERE {column} = %s LIMIT 1",
                    [schema],
                )
                if cursor.fetchone() is not None:
                    raise RuntimeError(f"Historical schema {schema} is not empty.")
        with override_settings(DATABASE_ROUTERS=[HistoricalRouter()]):
            yield historical
    finally:
        try:
            if historical is not None:
                historical.close()
                del connections[alias]
        finally:
            connections.databases.pop(alias, None)


def prepare_historical_migration(test, connection, target):
    from django.db.migrations.exceptions import IrreversibleError
    from django.db.migrations.executor import MigrationExecutor

    test.assertEqual(connection.settings_dict["NAME"], "test_ndt_motel")
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    if executor.migration_plan(leaves):
        raise RuntimeError("BLOCKED: restore the test schema to its migration leaves first.")
    for migration, backwards in executor.migration_plan(target):
        if backwards and any(not operation.reversible for operation in migration.operations):
            raise IrreversibleError(f"BLOCKED before schema changes: {migration} is irreversible.")

    def restore():
        MigrationExecutor(connection).migrate(leaves)

    test.addCleanup(restore)
    return executor


class BusinessFixture(TestCase):
    @classmethod
    def setUpTestData(cls):
        # Fail closed before creating any fixtures if the runner is misconfigured.
        if connection.settings_dict['NAME'] not in {
            'test_ndt_motel', 'ndt_phase4_acceptance',
        }:
            raise RuntimeError(
                'These tests require an approved isolated test database.'
            )
        cls.today = timezone.localdate()
        cls.admin = User.objects.create_user('audit-admin', is_staff=True)
        cls.user = User.objects.create_user('audit-tenant')
        cls.other_user = User.objects.create_user('audit-applicant')
        cls.tenant = NguoiThue.objects.create(tai_khoan=cls.user, ho_ten='Audit Tenant',
            so_dien_thoai='0900000001', cccd='000000000001')
        cls.other = NguoiThue.objects.create(tai_khoan=cls.other_user, ho_ten='Audit Applicant',
            so_dien_thoai='0900000002', cccd='000000000002')
        cls.facility = CoSo.objects.create(ten_co_so='Audit Facility', dia_chi='Test', quan='Test')
        cls.room = Phong.objects.create(co_so=cls.facility, so_phong='AUDIT-1',
            gia_thue=Decimal('2500000'), dien_tich=25, so_nguoi_toi_da=3,
            tien_coc_mac_dinh=Decimal('500000'))

    def request(self, user=None, data=None, method='post'):
        req = getattr(RequestFactory(), method)('/audit/', data or {})
        req.user = user or self.user
        req.session = {}
        req._messages = FallbackStorage(req)
        return req

    def post(self, view, obj, data, user=None):
        req = self.request(user, data)
        response = view(req, obj.pk)
        self.assertIn(response.status_code, [200, 302, 400, 403])
        return response, req

    def booking(self, status='da_duyet', tenant=None):
        return DatPhong.objects.create(nguoi_thue=tenant or self.tenant, phong=self.room,
            ngay_nhan_phong=self.today, ngay_tra_du_kien=self.today+timedelta(days=90),
            so_thang_thue=3, trang_thai=status,
            ma_hien_thi=booking_business_reference())

    def contract(self, status='dang_hieu_luc', start=None, end=None, tenant=None):
        booking = self.booking(tenant=tenant)
        hd = HopDong.objects.create(dat_phong=booking, so_hop_dong='AUDIT-'+str(booking.pk),
            ngay_bat_dau=start or self.today, ngay_ket_thuc=end or self.today+timedelta(days=90),
            tien_thue_thang=Decimal('2500000'), trang_thai=status, cho_phep_ghep=True)
        self.room.dong_bo_trang_thai()
        self.fixture_contract = hd  # Explicit synthetic stay used by permission fixtures.
        return hd

    def resident(self, hd, status='dang_o'):
        return NguoiOCungPhong.objects.create(hop_dong=hd, ho_ten='Audit Resident',
            ngay_vao=self.today, trang_thai=status,
            da_xac_minh_boi_admin=status in ('dang_o', 'da_xac_minh'))

    def sharing_request(self, hd):
        return YeuCauGhepNguoi.objects.create(hop_dong=hd, nguoi_dang_ky=self.other,
            ho_ten='Audit Applicant', cccd=self.other.cccd, ngay_du_kien_vao=self.today)

    def permission(self, **kwargs):
        defaults = dict(phong=self.room, nguoi_thue=self.tenant, loai_quyen='chu_phong',
            trang_thai='hoat_dong', ngay_bat_dau=self.today,
            ngay_ket_thuc=self.today+timedelta(days=90),
            hop_dong=getattr(self, 'fixture_contract', None), nguon_cap='face_id')
        defaults.update(kwargs)
        return QuyenRaVao.objects.create(**defaults)

    def effects(self):
        return (ThongBao.objects.count(), NhatKyThaoTac.objects.count(),
                LichSuHopDong.objects.count(), LichSuThanhToan.objects.count())
