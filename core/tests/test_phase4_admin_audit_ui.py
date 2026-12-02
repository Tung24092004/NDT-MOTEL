"""Read-only presentation contracts; independent of individual room numbers."""
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from core.dich_vu.trang_thai_quan_tri_tra_phong import hien_thi_ket_qua, kiem_tra_mot_yeu_cau

class Phase4AdminAuditUiTests(unittest.TestCase):
    def test_all_expected_states(self):
        for state in ('READY','BLOCKED','REVIEW','AWAITING_REFUND','OUTSTANDING','SETTLED','CLOSED'):
            self.assertEqual(hien_thi_ket_qua(state)['nhom'],state)
    def test_unknown_state_is_review_not_ready(self):
        self.assertEqual(hien_thi_ket_qua('UNKNOWN')['nhom'],'REVIEW')
    def test_blocked_reasons_preserved(self):
        self.assertEqual(hien_thi_ket_qua('BLOCKED',['Missing evidence'])['ly_do'],('Missing evidence',))
    @patch('core.dich_vu.trang_thai_quan_tri_tra_phong.danh_gia_kha_nang_xac_nhan_quyet_toan')
    def test_generic_pending_request_ready(self, fn):
        fn.return_value=SimpleNamespace(du_dieu_kien=True,ly_do_chan=())
        request=SimpleNamespace(trang_thai='cho_xac_nhan')
        self.assertEqual(kiem_tra_mot_yeu_cau(request)['nhom'],'READY')
    @patch('core.dich_vu.trang_thai_quan_tri_tra_phong.danh_gia_kha_nang_xac_nhan_quyet_toan')
    def test_generic_pending_blocked(self, fn):
        fn.return_value=SimpleNamespace(du_dieu_kien=False,ly_do_chan=('Deposit not verified',))
        request=SimpleNamespace(trang_thai='cho_xac_nhan')
        self.assertEqual(kiem_tra_mot_yeu_cau(request)['nhom'],'BLOCKED')
    @patch('core.dich_vu.trang_thai_quan_tri_tra_phong.danh_gia_kha_nang_xac_nhan_quyet_toan')
    def test_preflight_exception_never_says_ready(self, fn):
        fn.side_effect=RuntimeError('mock')
        self.assertEqual(kiem_tra_mot_yeu_cau(SimpleNamespace(trang_thai='cho_xac_nhan'))['nhom'],'REVIEW')
    def test_completed_without_settlement_is_review(self):
        self.assertEqual(kiem_tra_mot_yeu_cau(SimpleNamespace(trang_thai='da_hoan_tat'))['nhom'],'REVIEW')
    def test_cancelled_without_settlement_is_closed(self):
        self.assertEqual(kiem_tra_mot_yeu_cau(SimpleNamespace(trang_thai='da_huy'))['nhom'],'CLOSED')
    def test_amount_does_not_become_payment_evidence(self):
        x=hien_thi_ket_qua('REVIEW',('Unexplained delta',),Decimal('540650'),Decimal('-2961290'))
        self.assertEqual(x['nhom'],'REVIEW')
        self.assertEqual(x['so_tien'],Decimal('540650'))
