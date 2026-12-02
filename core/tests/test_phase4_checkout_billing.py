"""Isolated final-invoice read-only policy tests: no test database required."""
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import ValidationError
from core.dich_vu import hoa_don as billing


class Phase4CheckoutBillingTests(unittest.TestCase):
    def contract(self):
        room = SimpleNamespace(tien_nuoc_moi_khoi=Decimal("15"), phi_dich_vu=Decimal("250"))
        booking = SimpleNamespace(phong=room, uu_dai_da_chon="", so_tien_giam_moi_thang_snapshot=Decimal("0"), so_thang_duoc_giam_snapshot=0)
        return SimpleNamespace(ngay_bat_dau=date(2026,11,1), ngay_ket_thuc=date(2026,12,31),
            tien_thue_thang=Decimal("4500"), dat_phong=booking, so_nguoi_o=1, ngay_thanh_toan_hang_thang=5)

    def plan(self, invoices, *, current_count=3, prior_valid=True, on=date(2026,12,15)):
        class FakeQuery:
            def filter(self, **kw): return self
            def order_by(self,*args): return self
            def __iter__(self): return iter(invoices)
        electric=SimpleNamespace(tien_dien=Decimal("200"),chi_so_dien_cu=None,chi_so_dien_moi=None,
            don_gia_dien=Decimal("4"),nguon_dien="mo_phong_demo", kwh_tinh_tien=Decimal("50"))
        with patch.object(billing.HoaDon, 'objects', FakeQuery()), \
             patch('core.dich_vu.dong_bo_hoa_don_thang._period_invoice_recorded',return_value=prior_valid) as recorded, \
             patch.object(billing,'so_nguoi_tinh_nuoc_ky',return_value=current_count) as water, \
             patch.object(billing,'lap_ke_hoach_tien_dien',return_value=electric):
            result=billing.lap_ke_hoach_hoa_don_cuoi(contract=self.contract(),handover_date=on)
        return result,water,recorded

    def prior(self):
        return SimpleNamespace(pk=5,nam=2026,thang=11,chi_so_dien_moi=None,trang_thai='da_thanh_toan')

    def test_final_water_uses_resident_history_not_current_headcount(self):
        plan,water,_=self.plan([self.prior()], current_count=3)
        self.assertEqual(plan.so_nguoi_tinh_nuoc,3)
        self.assertEqual(plan.tien_nuoc,Decimal('45'))
        water.assert_called_once_with(unittest.mock.ANY,12,2026)

    def test_one_person_water_matches_unit_price(self):
        plan,_,_=self.plan([self.prior()],current_count=1)
        self.assertEqual(plan.tien_nuoc,Decimal('15'))

    def test_previous_paid_legacy_is_checked_by_shared_monthly_rule(self):
        plan,_,recorded=self.plan([self.prior()],prior_valid=True)
        self.assertEqual(plan.thang,12)
        recorded.assert_called_once_with(unittest.mock.ANY)

    def test_unrecognized_previous_invoice_is_blocked(self):
        with self.assertRaises(ValidationError):
            self.plan([self.prior()],prior_valid=False)

    def test_missing_previous_month_is_blocked(self):
        with self.assertRaises(ValidationError):
            self.plan([],prior_valid=False)

    def test_no_previous_period_for_first_month(self):
        plan,water,recorded=self.plan([],on=date(2026,11,22),current_count=2)
        self.assertEqual(plan.tien_nuoc,Decimal('30'))
        recorded.assert_not_called()
        water.assert_called_once()

if __name__ == '__main__': unittest.main()
