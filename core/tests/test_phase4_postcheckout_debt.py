"""Pure reconciliation unit tests, do not require a database."""
import unittest
from decimal import Decimal
from types import SimpleNamespace
from core.dich_vu.doi_chieu_cong_no_tra_phong import doi_chieu_cong_no


def make(*, deposit=3400000, debt=6901940, extra=0):
    deposit, debt, extra = map(Decimal, map(str, (deposit, debt, extra)))
    return SimpleNamespace(
        tien_coc_thuc_nhan=deposit,
        cong_no_chot=debt,
        khau_tru_bo_sung=extra,
        tien_bu_tru_cong_no=min(deposit, debt),
        so_con_thieu=max(debt + extra - deposit, Decimal(0)),
    )


class PostCheckoutDebtTest(unittest.TestCase):
    def test_p203_snapshot_still_outstanding(self):
        r = doi_chieu_cong_no(make(), [3501940])
        self.assertEqual(r.so_can_theo_doi_hien_tai, 3501940)
        self.assertEqual(r.chenh_lech_snapshot, 0)

    def test_paid_after_checkout_is_not_collected_twice(self):
        r = doi_chieu_cong_no(make(), [2000000])
        self.assertEqual(r.so_can_theo_doi_hien_tai, 2000000)
        self.assertEqual(r.chenh_lech_snapshot, -1501940)

    def test_zero_balance(self):
        self.assertEqual(doi_chieu_cong_no(make(), [0]).trang_thai, 'DA_TAT_TOAN')

    def test_multiple_invoices(self):
        self.assertEqual(doi_chieu_cong_no(make(), [1501940,2000000]).so_con_no_hoa_don_hien_tai, 3501940)

    def test_additional_damage_after_deposit_consumed_by_invoices(self):
        r=doi_chieu_cong_no(make(deposit=100, debt=300, extra=50), [200])
        self.assertEqual(r.khau_tru_bo_sung, 50)
        self.assertEqual(r.so_can_theo_doi_hien_tai, 250)

    def test_additional_damage_covered_by_leftover_deposit(self):
        r=doi_chieu_cong_no(make(deposit=400, debt=100, extra=350), [0])
        self.assertEqual(r.khau_tru_bo_sung, 50)
        self.assertEqual(r.so_can_theo_doi_hien_tai, 50)

    def test_negative_current_debt_is_rejected(self):
        with self.assertRaises(ValueError):
            doi_chieu_cong_no(make(), [-1])

    def test_inconsistent_snapshot_is_rejected(self):
        broken = make(); broken.tien_bu_tru_cong_no = Decimal('0')
        with self.assertRaises(ValueError):
            doi_chieu_cong_no(broken, [3501940])

    def test_increased_current_debt_is_visible(self):
        r = doi_chieu_cong_no(make(), [3600000])
        self.assertGreater(r.chenh_lech_snapshot, 0)
