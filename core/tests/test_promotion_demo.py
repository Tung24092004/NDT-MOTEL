"""Promotion demo regression tests without writing to any database."""
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from django.core.exceptions import ValidationError
from core.dich_vu.dat_phong import tinh_uu_dai_dat_phong

class PromotionDemoTests(unittest.TestCase):
    def setUp(self):
        self.policies = {
            "sinh_vien": SimpleNamespace(pk=1, doi_tuong="sinh_vien", ten_chinh_sach="Ưu đãi sinh viên", loai_ho_tro="phan_tram", gia_tri_ho_tro=Decimal("5")),
            "khach_thue_moi": SimpleNamespace(pk=2, doi_tuong="khach_thue_moi", ten_chinh_sach="Khách thuê mới", loai_ho_tro="phan_tram", gia_tri_ho_tro=Decimal("10")),
            "khach_thue_lau_dai": SimpleNamespace(pk=3, doi_tuong="khach_thue_lau_dai", ten_chinh_sach="Ưu đãi lâu dài", loai_ho_tro="phan_tram", gia_tri_ho_tro=Decimal("3")),
        }
        mock = patch("core.dich_vu.dat_phong.ChinhSachHoTro.objects.filter")
        self.query = mock.start()
        self.addCleanup(mock.stop)
        self.query.return_value.order_by.side_effect = lambda *args: list(self.policies.values())
        self.date = date(2026, 11, 25)
        self.room = SimpleNamespace(gia_thue=Decimal("4500"), tien_coc_mac_dinh=Decimal("4500"))

    def call(self, promotion, months=3, proof=None, tenant=None):
        return tinh_uu_dai_dat_phong(room=self.room, checkin=self.date, months=months,
             tenant=tenant, uu_dai=promotion, minh_chung_sinh_vien=proof)

    def test_no_promotion_without_selecting_policy(self):
        self.assertEqual(self.call("")["tong_tien_giam"], 0)

    def test_student_five_percent_first_month(self):
        result = self.call("sinh_vien", proof=object())
        self.assertEqual(result["tong_tien_giam"], Decimal("225"))
        self.assertEqual(result["so_thang_duoc_giam"], 1)

    def test_student_proof_required(self):
        with self.assertRaises(ValidationError): self.call("sinh_vien")

    def test_new_tenant_ten_percent_first_month(self):
        with patch("core.dich_vu.dat_phong.HopDong.objects.filter") as objects:
            objects.return_value.exists.return_value=False
            result = self.call("khach_thue_moi", tenant=object())
        self.assertEqual(result["tong_tien_giam"], Decimal("450"))
        self.assertEqual(result["so_thang_duoc_giam"], 1)
        objects.assert_called_once()

    def test_existing_tenant_rejected(self):
        with patch("core.dich_vu.dat_phong.HopDong.objects.filter") as objects:
            objects.return_value.exists.return_value=True
            with self.assertRaises(ValidationError): self.call("khach_thue_moi", tenant=object())

    def test_missing_tenant_rejected(self):
        with self.assertRaises(ValidationError): self.call("khach_thue_moi")

    def test_long_term_twelve_months(self):
        result=self.call("khach_thue_lau_dai",months=12)
        self.assertEqual(result["so_tien_giam_moi_thang"],Decimal("135"))
        self.assertEqual(result["tong_tien_giam"],Decimal("1620"))

    def test_long_term_eleven_months_rejected(self):
        with self.assertRaises(ValidationError):self.call("khach_thue_lau_dai", months=11)

    def test_only_one_promotion_and_proof_mismatch(self):
        with self.assertRaises(ValidationError):self.call("khach_thue_lau_dai",months=12,proof=object())
        with self.assertRaises(ValidationError):self.call("unknown")
        with self.assertRaises(ValidationError):self.call("",proof=object())

    def test_demo_rent_and_large_rent_both_percentage_based(self):
        for amount in ("4500","4200000"):
            self.room.gia_thue=Decimal(amount)
            with self.subTest(amount=amount):
                expected=(Decimal(amount)*Decimal("0.05")).quantize(Decimal("1"))
                self.assertEqual(self.call("sinh_vien",proof=object())["tong_tien_giam"],expected)

    def test_zero_rent_not_negative(self):
        self.room.gia_thue=Decimal("0")
        self.assertEqual(self.call("sinh_vien",proof=object())["tong_tien_giam"],0)

    def test_deposit_never_mutated(self):
        before=self.room.tien_coc_mac_dinh
        self.call("khach_thue_lau_dai",months=12)
        self.assertEqual(self.room.tien_coc_mac_dinh,before)


    def test_admin_percentage_change_effective_immediately(self):
        self.policies['khach_thue_moi'].gia_tri_ho_tro = Decimal("7")
        with patch("core.dich_vu.dat_phong.HopDong.objects.filter") as qs:
            qs.return_value.exists.return_value = False
            self.assertEqual(self.call("khach_thue_moi", tenant=object())["tong_tien_giam"], Decimal("315"))

    def test_fixed_amount_policy_never_exceeds_monthly_rent(self):
        policy = self.policies['sinh_vien']
        policy.loai_ho_tro = "so_tien"
        policy.gia_tri_ho_tro = Decimal("100000")
        self.assertEqual(self.call("sinh_vien", proof=object())["tong_tien_giam"], Decimal("4500"))

    def test_missing_policy_is_not_silently_applied(self):
        self.policies.pop('sinh_vien')
        with self.assertRaises(ValidationError): self.call("sinh_vien", proof=object())

    def test_duplicate_policy_fails_closed(self):
        from core.dich_vu.dat_phong import chinh_sach_dat_phong_hieu_luc
        p = self.policies['sinh_vien']
        self.query.return_value.order_by.side_effect = lambda *a: [p, p]
        self.assertNotIn('sinh_vien', chinh_sach_dat_phong_hieu_luc(checkin=self.date))
        with self.assertRaises(ValidationError): self.call("sinh_vien", proof=object())

    def test_admin_inactive_and_expired_policy_filter_requested(self):
        self.call("sinh_vien", proof=object())
        _, kwargs = self.query.call_args
        self.assertEqual(kwargs['trang_thai'], True)
        self.assertEqual(kwargs['ngay_bat_dau__lte'], self.date)
        self.assertEqual(kwargs['ngay_ket_thuc__gte'], self.date)

    def test_invalid_rate_rejected(self):
        self.policies['sinh_vien'].gia_tri_ho_tro = Decimal('101')
        with self.assertRaises(ValidationError): self.call('sinh_vien', proof=object())

    def test_display_matches_admin_policy(self):
        from core.dich_vu.dat_phong import mo_ta_uu_dai_dat_phong
        self.policies['sinh_vien'].gia_tri_ho_tro = Decimal('8')
        labels = mo_ta_uu_dai_dat_phong(checkin=self.date)
        self.assertIn('8%', labels['sinh_vien'])

    def test_unselected_promotion_does_not_query_database(self):
        self.assertEqual(self.call("")["tong_tien_giam"], 0)
        self.query.assert_not_called()
