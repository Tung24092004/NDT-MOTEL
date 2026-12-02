"""All scenarios are generic; no room IDs or special-case tenant IDs."""
import unittest
from decimal import Decimal
from core.dich_vu.kiem_toan_tra_phong_toan_he_thong import kiem_tra_quyet_toan,tien


def check(**kw):
    args=dict(trang_thai_yeu_cau='da_hoan_tat', coc=100, no_chot=150,
              khau_tru=0, bu_tru=100, hoan=0, con_thieu=50,
              trang_thai_hoan='khong_phat_sinh', tong_phan_bo=100,
              no_hoa_don_hien_tai=50)
    args.update(kw)
    return kiem_tra_quyet_toan(**args)


class SystemwideCheckoutAuditTests(unittest.TestCase):
    def test_outstanding(self): self.assertEqual(check().nhom,'OUTSTANDING')
    def test_paid_after_checkout_needs_evidence_investigation(self):
        x=check(no_hoa_don_hien_tai=0)
        self.assertIn('HISTORICAL_SNAPSHOT_DELTA_UNEXPLAINED',x.loi)
    def test_allocation_integrity(self):
        self.assertIn('OFFSET_ALLOCATION_MISMATCH',check(tong_phan_bo=90).loi)
    def test_wrong_snapshot_offset(self):
        self.assertIn('INVALID_OFFSET_SNAPSHOT',check(bu_tru=90).loi)
    def test_wrong_shortfall(self):
        self.assertIn('SETTLEMENT_FORMULA_MISMATCH',check(con_thieu=45).loi)
    def test_completed_missing_settlement(self):
        self.assertIn('SETTLEMENT_WITHOUT_COMPLETED_CHECKOUT',check(trang_thai_yeu_cau='cho_xac_nhan').loi)
    def test_deposit_full_refund_pending(self):
        x=check(coc=200,no_chot=0,bu_tru=0,tong_phan_bo=0,
                hoan=200,con_thieu=0,no_hoa_don_hien_tai=0,trang_thai_hoan='cho_hoan_tien')
        self.assertEqual(x.nhom,'AWAITING_REFUND')
    def test_refund_done_valid(self):
        x=check(coc=200,no_chot=0,bu_tru=0,tong_phan_bo=0,
                hoan=200,con_thieu=0,no_hoa_don_hien_tai=0,trang_thai_hoan='da_hoan_tien',
                co_ma_hoan=True,co_thoi_diem_hoan=True)
        self.assertEqual(x.nhom,'SETTLED')
    def test_refund_without_proof(self):
        x=check(coc=200,no_chot=0,bu_tru=0,tong_phan_bo=0,
                hoan=200,con_thieu=0,no_hoa_don_hien_tai=0,trang_thai_hoan='da_hoan_tien')
        self.assertIn('MISSING_CONFIRMED_REFUND_EVIDENCE',x.loi)
    def test_no_negative_money(self):
        with self.assertRaises(ValueError): check(coc=-1)
    def test_no_nan(self):
        with self.assertRaises(ValueError): tien('NaN')
    def test_other_deduction_not_invoice(self):
        x=check(coc=100,no_chot=150,khau_tru=30,con_thieu=80,no_hoa_don_hien_tai=50)
        self.assertEqual(x.can_theo_doi,80)
    def test_other_deduction_covered_by_deposit(self):
        x=check(coc=100,no_chot=50,khau_tru=30,bu_tru=50,tong_phan_bo=50,
                hoan=20,con_thieu=0,no_hoa_don_hien_tai=0,trang_thai_hoan='cho_hoan_tien')
        self.assertEqual(x.can_theo_doi,0)
