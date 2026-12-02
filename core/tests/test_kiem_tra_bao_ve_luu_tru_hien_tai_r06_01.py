from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from core.dich_vu.kiem_tra_bao_ve_luu_tru_hien_tai import inspect_active_residence_guard_preflight
from core.models import CoSo, DanhTinhNguoiOCung, DatPhong, HopDong, NguoiOCungPhong, NguoiThue, Phong


class ActiveResidenceGuardPreflightTests(TestCase):
    def setUp(self):
        today = timezone.localdate(); self.user = User.objects.create_user("r0601", password="pass")
        self.tenant = NguoiThue.objects.create(tai_khoan=self.user, ho_ten="Tenant", so_dien_thoai="1", cccd="000000000401")
        facility = CoSo.objects.create(ten_co_so="R06", dia_chi="Test", quan="Test")
        self.room = Phong.objects.create(co_so=facility, so_phong="R61", gia_thue=Decimal("100"), dien_tich=20, so_nguoi_toi_da=4, tien_coc_mac_dinh=Decimal("100"))
        booking = DatPhong.objects.create(nguoi_thue=self.tenant, phong=self.room, ma_hien_thi="DP-R06-01", ngay_nhan_phong=today, ngay_tra_du_kien=today + timedelta(days=30), so_thang_thue=1, trang_thai="da_duyet")
        self.contract = HopDong.objects.create(dat_phong=booking, so_hop_dong="R06-01", ngay_bat_dau=today, ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")

    def cotenant(self, cccd="000000000402", **changes):
        identity = DanhTinhNguoiOCung.objects.create(cccd=cccd)
        values = dict(hop_dong=self.contract, identity=identity, ho_ten="Cotenant", ngay_vao=timezone.localdate(), trang_thai="dang_o", da_xac_minh_boi_admin=True)
        values.update(changes); return NguoiOCungPhong.objects.create(**values)

    def test_clean_deterministic_principal_and_cotenant_simulation(self):
        self.cotenant(); report = inspect_active_residence_guard_preflight()
        self.assertEqual(report["status"], "CLEAN")
        self.assertEqual(len(report["simulated_guard_owners"]), 2)
        self.assertEqual(report["eligible_cotenant_count"], 1)

    def test_cross_role_collision_blocks_without_creating_link(self):
        self.cotenant(self.tenant.cccd); report = inspect_active_residence_guard_preflight()
        self.assertEqual(report["status"], "BLOCKED")
        self.assertEqual(report["collisions"][0]["cccd_key"], self.tenant.cccd)
        self.assertFalse(report["r02_mappings"][0]["verified_same_person"])

    def test_principal_principal_collision_blocks(self):
        room = Phong.objects.create(co_so=self.room.co_so, so_phong="R62", gia_thue=Decimal("100"), dien_tich=20, so_nguoi_toi_da=4, tien_coc_mac_dinh=Decimal("100"))
        booking = DatPhong.objects.create(nguoi_thue=self.tenant, phong=room, ma_hien_thi="DP-R06-02", ngay_nhan_phong=timezone.localdate(), ngay_tra_du_kien=timezone.localdate() + timedelta(days=2), so_thang_thue=1, trang_thai="da_duyet")
        HopDong.objects.create(dat_phong=booking, so_hop_dong="R06-02", ngay_bat_dau=timezone.localdate(), ngay_ket_thuc=timezone.localdate() + timedelta(days=2), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")
        report = inspect_active_residence_guard_preflight()
        self.assertEqual(report["status"], "BLOCKED")
        self.assertEqual(report["collisions"][0]["cccd_key"], self.tenant.cccd)

    def test_multiple_cotenant_and_stale_rows_remain_visible(self):
        first = self.cotenant(); second = NguoiOCungPhong.objects.create(hop_dong=self.contract, identity=first.identity, ho_ten="Second", ngay_vao=timezone.localdate(), trang_thai="da_roi", da_xac_minh_boi_admin=True)
        NguoiOCungPhong.objects.filter(pk=second.pk).update(trang_thai="dang_o", active_identity_key=None)
        NguoiOCungPhong.objects.filter(pk=first.pk).update(da_xac_minh_boi_admin=False)
        report = inspect_active_residence_guard_preflight()
        self.assertEqual(len(report["cotenant_dang_o"]), 2)
        self.assertEqual(report["eligible_cotenant_count"], 1)
        self.assertTrue(any(b["reason"] == "stale_or_ineligible_dang_o" for b in report["blockers"]))

    def test_invalid_identifier_blocks(self):
        NguoiThue.objects.filter(pk=self.tenant.pk).update(cccd="bad")
        report = inspect_active_residence_guard_preflight()
        self.assertEqual(report["status"], "BLOCKED")
        self.assertEqual(report["invalid_candidates"][0]["reason"], "missing_or_invalid_cccd")

    def test_inspector_has_no_writes(self):
        before = (DatPhong.objects.count(), HopDong.objects.count(), NguoiOCungPhong.objects.count())
        inspect_active_residence_guard_preflight()
        self.assertEqual(before, (DatPhong.objects.count(), HopDong.objects.count(), NguoiOCungPhong.objects.count()))
