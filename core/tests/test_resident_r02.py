from datetime import timedelta
from decimal import Decimal
from importlib import import_module

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.migrations.operations import AddConstraint, CreateModel
from django.db.migrations.executor import MigrationExecutor
from core.du_lieu_test.du_lieu_test_nghiep_vu import prepare_historical_migration
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase
from django.db import connection
from django.utils import timezone

from core.models import (CoSo, Phong, NguoiThue, DatPhong, HopDong, NguoiOCungPhong,
                         FaceProfile, QuyenRaVao, DanhTinhNguoiOCung, LienKetDanhTinhDaXacMinh)


class VerifiedIdentityLinkTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="r02_user")
        self.other = User.objects.create_user(username="r02_other")
        self.verifier = User.objects.create_user(username="r02_verifier")
        self.revoker = User.objects.create_user(username="r02_revoker")
        self.identity = DanhTinhNguoiOCung.objects.create(cccd="000000000001")
        self.other_identity = DanhTinhNguoiOCung.objects.create(cccd="000000000002")
        self.now = timezone.now()

    def values(self, **overrides):
        data = dict(user=self.user, danh_tinh=self.identity, verified_by=self.verifier,
                    verified_at=self.now, active_user_key=self.user.pk,
                    active_identity_key=self.identity.pk)
        data.update(overrides)
        return data

    def rejected(self, **overrides):
        with self.assertRaises(IntegrityError), transaction.atomic():
            LienKetDanhTinhDaXacMinh.objects.create(**self.values(**overrides))

    def test_active_uniqueness(self):
        LienKetDanhTinhDaXacMinh.objects.create(**self.values())
        self.rejected(danh_tinh=self.other_identity, active_identity_key=self.other_identity.pk)
        self.rejected(user=self.other, active_user_key=self.other.pk)

    def test_invalid_active_states(self):
        for overrides in (
            {"active_user_key": None}, {"active_identity_key": None},
            {"active_user_key": self.other.pk}, {"active_identity_key": self.other_identity.pk},
            {"revoked_by": self.revoker}, {"revocation_reason": "unexpected"},
        ):
            with self.subTest(overrides=overrides):
                self.rejected(**overrides)

    def test_revoked_states_and_reverification(self):
        revoked = dict(revoked_at=self.now, revoked_by=self.revoker, revocation_reason="review",
                       active_user_key=None, active_identity_key=None)
        for overrides in (
            {"revoked_by": None}, {"revocation_reason": ""},
            {"active_user_key": self.user.pk}, {"active_identity_key": self.identity.pk},
            {"revoked_at": self.now - timedelta(seconds=1)},
        ):
            with self.subTest(overrides=overrides):
                self.rejected(**(revoked | overrides))
        old = LienKetDanhTinhDaXacMinh.objects.create(**self.values(**revoked))
        new = LienKetDanhTinhDaXacMinh.objects.create(**self.values())
        self.assertNotEqual(old.pk, new.pk)
        self.assertTrue(LienKetDanhTinhDaXacMinh.objects.filter(pk=old.pk).exists())

    def test_protects_all_subjects_and_actors(self):
        LienKetDanhTinhDaXacMinh.objects.create(**self.values(
            revoked_at=self.now, revoked_by=self.revoker, revocation_reason="review",
            active_user_key=None, active_identity_key=None,
        ))
        for obj in (self.user, self.identity, self.verifier, self.revoker):
            with self.subTest(obj=obj), self.assertRaises(ProtectedError), transaction.atomic():
                obj.delete()

    def test_schema_and_migration_are_additive(self):
        fields = {field.name for field in LienKetDanhTinhDaXacMinh._meta.fields}
        self.assertEqual(fields, {"id", "user", "danh_tinh", "verified_at", "verified_by",
                                  "revoked_at", "revoked_by", "revocation_reason",
                                  "active_user_key", "active_identity_key"})
        migration = import_module("core.migrations.0049_verified_identity_link").Migration
        self.assertEqual([type(op) for op in migration.operations], [CreateModel, AddConstraint])


class VerifiedIdentityLinkMigrationTests(TransactionTestCase):
    def test_existing_resident_data_is_unchanged_by_migration(self):
        target = [("core", "0048_invoice_issue_timestamp")]
        executor = prepare_historical_migration(self, connection, target)
        executor.migrate(target)
        apps = executor.loader.project_state(target).apps
        NguoiThue, CoSo, Phong, DatPhong, HopDong, DanhTinhNguoiOCung, NguoiOCungPhong, FaceProfile, QuyenRaVao = (
            apps.get_model("core", name) for name in (
                "NguoiThue", "CoSo", "Phong", "DatPhong", "HopDong",
                "DanhTinhNguoiOCung", "NguoiOCungPhong", "FaceProfile", "QuyenRaVao",
            )
        )
        today = timezone.localdate()
        user = apps.get_model("auth", "User").objects.create(username="r02_migration")
        tenant = NguoiThue.objects.create(tai_khoan=user, ho_ten="Tenant", so_dien_thoai="1", cccd="123456789012")
        facility = CoSo.objects.create(ten_co_so="R02", dia_chi="Test", quan="Test")
        room = Phong.objects.create(co_so=facility, so_phong="R02", gia_thue=Decimal("100"), dien_tich=20, so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"))
        booking = DatPhong.objects.create(nguoi_thue=tenant, phong=room, ngay_nhan_phong=today, ngay_tra_du_kien=today + timedelta(days=30), so_thang_thue=1, trang_thai="da_duyet", ma_hien_thi="DP-RABCMIGF")
        contract = HopDong.objects.create(dat_phong=booking, so_hop_dong="R02-MIG", ngay_bat_dau=today, ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")
        identity = DanhTinhNguoiOCung.objects.create(cccd="123456789013")
        resident = NguoiOCungPhong.objects.create(hop_dong=contract, identity=identity, ho_ten="Resident", ngay_vao=today, trang_thai="dang_o", active_identity_key=identity.pk)
        FaceProfile.objects.create(danh_tinh_nguoi_o_cung=identity, loai_chu_the="nguoi_o_cung")
        QuyenRaVao.objects.create(hop_dong=contract, phong=room, nguoi_o_cung=resident, loai_quyen="nguoi_o_cung", ngay_bat_dau=today)
        models = (NguoiThue, DanhTinhNguoiOCung, NguoiOCungPhong, FaceProfile, QuyenRaVao)
        before = [list(model.objects.order_by("pk").values()) for model in models]
        after = [("core", "0049_verified_identity_link")]
        executor = MigrationExecutor(connection)
        executor.migrate(after)
        new_apps = executor.loader.project_state(after).apps
        self.assertEqual(before, [
            list(new_apps.get_model("core", model._meta.object_name).objects.order_by("pk").values())
            for model in models
        ])
        self.assertEqual(new_apps.get_model("core", "LienKetDanhTinhDaXacMinh").objects.count(), 0)
