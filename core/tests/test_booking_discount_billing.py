"""Pure billing discount tests; no database writes."""
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import ValidationError
from core.dich_vu import hoa_don as billing
from core.dich_vu import dong_bo_hoa_don_thang as automatic


class BookingDiscountBillingTests(unittest.TestCase):
    def contract(self, code="khach_thue_moi", amount=450, count=1, rent=4500, start=date(2026, 11, 22)):
        booking = SimpleNamespace(uu_dai_da_chon=code,
            so_tien_giam_moi_thang_snapshot=Decimal(amount),
            so_thang_duoc_giam_snapshot=count)
        return SimpleNamespace(dat_phong=booking, tien_thue_thang=Decimal(rent), ngay_bat_dau=start)

    def test_new_tenant_partial_first_calendar_month(self):
        c=self.contract()
        coverage={"days":9,"period_days":30}
        self.assertEqual(billing.uu_dai_tien_phong_ky(c,2026,11,coverage),Decimal(135))
        self.assertEqual(billing.tien_phong_sau_uu_dai(c,2026,11,coverage),Decimal(1215))

    def test_new_tenant_later_month_no_second_discount(self):
        c=self.contract()
        self.assertEqual(billing.tien_phong_sau_uu_dai(c,2026,12,{"days":31,"period_days":31}),Decimal(4500))

    def test_student_first_month_only(self):
        c=self.contract("sinh_vien",225,1)
        self.assertEqual(billing.tien_phong_sau_uu_dai(c,2026,11,{"days":9,"period_days":30}),Decimal(1282))
        self.assertEqual(billing.uu_dai_tien_phong_ky(c,2027,1,{"days":31,"period_days":31}),0)

    def test_long_term_crosses_year_and_expires(self):
        c=self.contract("khach_thue_lau_dai",135,12)
        self.assertEqual(billing.uu_dai_tien_phong_ky(c,2027,10,{"days":31,"period_days":31}),135)
        self.assertEqual(billing.uu_dai_tien_phong_ky(c,2027,11,{"days":30,"period_days":30}),0)

    def test_no_promotion(self):
        c=self.contract("",0,0)
        self.assertEqual(billing.tien_phong_sau_uu_dai(c,2026,11,{"days":9,"period_days":30}),1350)

    def test_discount_never_exceeds_rent(self):
        c=self.contract("khach_thue_moi",4500,1)
        self.assertEqual(billing.tien_phong_sau_uu_dai(c,2026,11,{"days":9,"period_days":30}),0)

    def test_corrupt_snapshot_fails_closed(self):
        with self.assertRaises(ValidationError):
            billing.uu_dai_tien_phong_ky(self.contract(amount=9000),2026,11,{"days":9,"period_days":30})
        with self.assertRaises(ValidationError):
            billing.uu_dai_tien_phong_ky(self.contract(code="unknown"),2026,11,{"days":9,"period_days":30})

    def test_monthly_description_accepts_discount_but_not_arbitrary(self):
        self.assertTrue(automatic.MONTHLY_DESCRIPTION.fullmatch("Lập hóa đơn tiền phòng 22/11/2026-30/11/2026 (9/30 ngày); Ưu đãi tiền phòng: -135đ"))
        self.assertTrue(automatic.MONTHLY_DESCRIPTION.fullmatch("Lập hóa đơn tiền phòng 22/11/2026-30/11/2026 (9/30 ngày)"))
        self.assertFalse(automatic.MONTHLY_DESCRIPTION.fullmatch("Lập hóa đơn tiền phòng 22/11/2026-30/11/2026 (9/30 ngày); EXTRA"))


if __name__ == '__main__':
    unittest.main()
