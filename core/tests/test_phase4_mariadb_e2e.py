"""MariaDB database-backed tests. Run only via run_mariadb_isolated.py with isolated credentials."""
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from core.models import (
    CoSo, Phong, NguoiThue, DatPhong, HopDong, YeuCauTraPhong,
    HoaDon, QuyetToanCocTraPhong,
)
from core.dich_vu.tra_phong import xac_nhan_ban_giao_va_tra_phong


class RealDatabaseCheckoutAcceptance(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.vendor != 'mysql':
            raise RuntimeError('REFUSE: E2E suite requires isolated MariaDB database')

    def setUp(self):
        token = uuid4().hex[:9]
        User = get_user_model()
        self.admin = User.objects.create_user(
            username='phase4admin_' + token, password='test-only', is_staff=True,
        )
        self.tenant = NguoiThue.objects.create(
            ho_ten='TEST ONLY', so_dien_thoai='0900000000',
            cccd='077099000001',  # Valid 12-digit, test-only ID; never used outside disposable SQLite.
        )
        self.site = CoSo.objects.create(
            ten_co_so='Phase4 ISOLATED TEST', dia_chi='TEST', quan='TEST',
        )
        self.room = Phong.objects.create(
            co_so=self.site, so_phong='TEST_' + token[:6],
            gia_thue=Decimal('4500'), dien_tich=Decimal('20'),
            che_do_dien='phi_co_dinh', phi_dien_co_dinh=Decimal('0'),
            tien_dien_moi_so=Decimal('0'), tien_nuoc_moi_khoi=Decimal('0'),
            phi_dich_vu=Decimal('0'), tien_coc_mac_dinh=Decimal('0'),
        )
        today = timezone.localdate()
        # First-day contracts avoid prior-month billing; positive rent ensures a valid final invoice.
        start = today.replace(day=1)
        self.booking = DatPhong.objects.create(
            nguoi_thue=self.tenant, phong=self.room,
            ngay_nhan_phong=start, ngay_tra_du_kien=today + timedelta(days=60),
            tien_coc_du_kien=Decimal('0'), so_nguoi_o=1,
            gia_thue_thang_tai_thoi_diem_dat=Decimal('4500'),
            trang_thai='da_duyet',
        )
        self.contract = HopDong.objects.create(
            dat_phong=self.booking, so_hop_dong='TEST-E2E-' + token,
            ngay_bat_dau=start, ngay_ket_thuc=today + timedelta(days=60),
            tien_coc=Decimal('0'), tien_coc_thuc_nhan=Decimal('0'),
            tien_thue_thang=Decimal('4500'), so_nguoi_o=1,
            trang_thai='dang_hieu_luc',
        )
        self.assertGreater(self.contract.tien_thue_thang, Decimal('0'))
        self.checkout = YeuCauTraPhong.objects.create(
            hop_dong=self.contract, nguoi_thue=self.tenant,
            phong=self.room, ngay_tra_du_kien=today,
            ma_idempotency='TEST-' + token,
            trang_thai='cho_xac_nhan',
        )

    def test_database_rows_are_real_and_isolated(self):
        self.assertEqual(HopDong.objects.get(pk=self.contract.pk).dat_phong_id, self.booking.pk)
        self.assertEqual(YeuCauTraPhong.objects.get(pk=self.checkout.pk).trang_thai, 'cho_xac_nhan')
        self.assertEqual(QuyetToanCocTraPhong.objects.filter(yeu_cau_tra_phong=self.checkout).count(), 0)

    def test_invalid_handover_is_atomic(self):
        with self.assertRaises(ValidationError):
            xac_nhan_ban_giao_va_tra_phong(
                request_id=self.checkout.pk, actor=self.admin,
                tinh_trang_ban_giao='NOT_A_VALID_STATUS',
            )
        self.checkout.refresh_from_db()
        self.contract.refresh_from_db()
        self.assertEqual(self.checkout.trang_thai, 'cho_xac_nhan')
        self.assertEqual(self.contract.trang_thai, 'dang_hieu_luc')
        self.assertFalse(QuyetToanCocTraPhong.objects.filter(yeu_cau_tra_phong=self.checkout).exists())

    def test_checkout_full_service_database_writes_and_idempotency(self):
        # Calls the REAL service. No business-service mocks.
        result, changed = xac_nhan_ban_giao_va_tra_phong(
            request_id=self.checkout.pk, actor=self.admin,
            tinh_trang_ban_giao='san_sang_cho_thue',
        )
        self.assertTrue(changed)
        self.checkout.refresh_from_db()
        self.contract.refresh_from_db()
        self.room.refresh_from_db()
        self.assertEqual(self.checkout.trang_thai, 'da_hoan_tat')
        self.assertEqual(self.contract.trang_thai, 'da_huy')
        self.assertEqual(self.room.trang_thai, 'trong')
        self.assertEqual(QuyetToanCocTraPhong.objects.filter(yeu_cau_tra_phong=self.checkout).count(), 1)
        invoice_count=HoaDon.objects.filter(hop_dong=self.contract).count()
        self.assertGreaterEqual(invoice_count, 1)
        self.assertEqual(self.checkout.kiem_tra_he_thong.get('quyet_toan_coc_id'),
                         QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=self.checkout).pk)
        again, changed_again = xac_nhan_ban_giao_va_tra_phong(
            request_id=self.checkout.pk, actor=self.admin,
            tinh_trang_ban_giao='san_sang_cho_thue',
        )
        self.assertFalse(changed_again)
        self.assertEqual(again.pk, self.checkout.pk)
        self.assertEqual(HoaDon.objects.filter(hop_dong=self.contract).count(), invoice_count)
        self.assertEqual(QuyetToanCocTraPhong.objects.filter(yeu_cau_tra_phong=self.checkout).count(), 1)
