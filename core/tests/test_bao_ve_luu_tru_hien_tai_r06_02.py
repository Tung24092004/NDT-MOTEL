from datetime import timedelta
from decimal import Decimal
from importlib import import_module

from django.contrib.auth.models import User
from django.apps import apps
from django.db import IntegrityError
from django.db import transaction
from django.test import TestCase
from django.utils import timezone

from core.models import (
    BaoVeLuuTruHienTai, CoSo, DanhTinhNguoiOCung, DatPhong, FaceProfile,
    HopDong, LienKetDanhTinhDaXacMinh, NguoiOCungPhong, NguoiThue, Phong,
    QuyenRaVao,
)


initialise_active_residence_guards = import_module(
    "core.migrations.0052_bao_ve_luu_tru_hien_tai"
).initialise_active_residence_guards


class ActiveResidenceGuardFoundationTests(TestCase):
    def setUp(self):
        today = timezone.localdate()
        user = User.objects.create_user("r0602", password="pass")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=user, ho_ten="Tenant", so_dien_thoai="1", cccd="000000000601",
        )
        facility = CoSo.objects.create(ten_co_so="R06-02", dia_chi="Test", quan="Test")
        room = Phong.objects.create(
            co_so=facility, so_phong="R602", gia_thue=Decimal("100"), dien_tich=20,
            so_nguoi_toi_da=4, tien_coc_mac_dinh=Decimal("100"),
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant, phong=room, ma_hien_thi="DP-R06-02",
            ngay_nhan_phong=today, ngay_tra_du_kien=today + timedelta(days=30),
            so_thang_thue=1, trang_thai="da_duyet",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking, so_hop_dong="R06-02", ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"),
            trang_thai="dang_hieu_luc",
        )

    def cotenant(self, cccd="000000000602"):
        identity = DanhTinhNguoiOCung.objects.create(cccd=cccd)
        return NguoiOCungPhong.objects.create(
            hop_dong=self.contract, identity=identity, ho_ten="Cotenant",
            ngay_vao=timezone.localdate(), trang_thai="dang_o",
            da_xac_minh_boi_admin=True,
        )

    def test_normalized_key_is_unique_and_empty_guard_is_valid(self):
        guard = BaoVeLuuTruHienTai.objects.create(cccd_key="000.000-000 603")
        self.assertEqual(guard.cccd_key, "000000000603")
        self.assertIsNone(guard.hop_dong_chinh_hien_tai_id)
        self.assertIsNone(guard.residency_o_cung_hien_tai_id)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                BaoVeLuuTruHienTai.objects.bulk_create([
                    BaoVeLuuTruHienTai(cccd_key="000000000603"),
                ])

    def test_each_owner_role_is_valid_and_database_rejects_both(self):
        resident = self.cotenant()
        principal_guard = BaoVeLuuTruHienTai.objects.create(
            cccd_key=self.tenant.cccd, hop_dong_chinh_hien_tai=self.contract,
        )
        cotenant_guard = BaoVeLuuTruHienTai.objects.create(
            cccd_key="000000000602", residency_o_cung_hien_tai=resident,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                BaoVeLuuTruHienTai.objects.filter(pk=principal_guard.pk).update(
                    residency_o_cung_hien_tai_id=resident.pk,
                )
        self.assertEqual(cotenant_guard.residency_o_cung_hien_tai_id, resident.pk)

    def test_database_rejects_duplicate_principal_and_cotenant_owners(self):
        resident = self.cotenant()
        BaoVeLuuTruHienTai.objects.create(
            cccd_key=self.tenant.cccd, hop_dong_chinh_hien_tai=self.contract,
        )
        BaoVeLuuTruHienTai.objects.create(
            cccd_key="000000000602", residency_o_cung_hien_tai=resident,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                BaoVeLuuTruHienTai.objects.bulk_create([
                    BaoVeLuuTruHienTai(cccd_key="000000000604", hop_dong_chinh_hien_tai=self.contract),
                ])
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                BaoVeLuuTruHienTai.objects.bulk_create([
                    BaoVeLuuTruHienTai(cccd_key="000000000605", residency_o_cung_hien_tai=resident),
                ])

    def test_migration_initializes_clean_current_data_without_other_side_effects(self):
        resident = self.cotenant()
        before = (LienKetDanhTinhDaXacMinh.objects.count(), FaceProfile.objects.count(), QuyenRaVao.objects.count())
        initialise_active_residence_guards(apps, None)
        self.assertEqual(BaoVeLuuTruHienTai.objects.count(), 2)
        self.assertEqual(
            BaoVeLuuTruHienTai.objects.get(cccd_key=self.tenant.cccd).hop_dong_chinh_hien_tai_id,
            self.contract.pk,
        )
        self.assertEqual(
            BaoVeLuuTruHienTai.objects.get(cccd_key=resident.identity.cccd).residency_o_cung_hien_tai_id,
            resident.pk,
        )
        self.assertEqual(before, (LienKetDanhTinhDaXacMinh.objects.count(), FaceProfile.objects.count(), QuyenRaVao.objects.count()))

    def test_migration_aborts_before_writes_on_cross_role_collision(self):
        self.cotenant(self.tenant.cccd)
        with self.assertRaisesRegex(RuntimeError, "ambiguous active owners"):
            initialise_active_residence_guards(apps, None)
        self.assertFalse(BaoVeLuuTruHienTai.objects.exists())

    def test_migration_aborts_before_writes_on_duplicate_principal_collision(self):
        room = Phong.objects.create(
            co_so=self.contract.dat_phong.phong.co_so, so_phong="R603",
            gia_thue=Decimal("100"), dien_tich=20, so_nguoi_toi_da=4,
            tien_coc_mac_dinh=Decimal("100"),
        )
        today = timezone.localdate()
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant, phong=room, ma_hien_thi="DP-R06-03",
            ngay_nhan_phong=today, ngay_tra_du_kien=today + timedelta(days=30),
            so_thang_thue=1, trang_thai="da_duyet",
        )
        HopDong.objects.create(
            dat_phong=booking, so_hop_dong="R06-03", ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"),
            trang_thai="dang_hieu_luc",
        )
        with self.assertRaisesRegex(RuntimeError, "ambiguous active owners"):
            initialise_active_residence_guards(apps, None)
        self.assertFalse(BaoVeLuuTruHienTai.objects.exists())

    def test_migration_aborts_before_writes_on_invalid_required_cccd(self):
        NguoiThue.objects.filter(pk=self.tenant.pk).update(cccd="invalid")
        with self.assertRaisesRegex(RuntimeError, "missing/invalid canonical CCCD"):
            initialise_active_residence_guards(apps, None)
        self.assertFalse(BaoVeLuuTruHienTai.objects.exists())
