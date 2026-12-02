"""Generic checkout lifecycle safety regression. No DB writes, no special room IDs."""
import inspect
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from django.core.exceptions import ValidationError
from core.dich_vu import tra_phong
from core.dich_vu.kiem_toan_tra_phong_toan_he_thong import kiem_tra_quyet_toan


def audit(*, deposit=100, debt=80, extra=0, allocation=None, remaining_invoice=None,
          refund_status=None, confirmed=False, completed=True, refund=None, shortfall=None):
    d=Decimal(str(deposit)); n=Decimal(str(debt)); e=Decimal(str(extra))
    offset=min(d,n)
    if allocation is None: allocation=offset
    if refund is None: refund=max(d-n-e,Decimal('0'))
    if shortfall is None: shortfall=max(n+e-d,Decimal('0'))
    if remaining_invoice is None: remaining_invoice=max(n-offset,Decimal('0'))
    if refund_status is None: refund_status='cho_hoan_tien' if refund>0 else 'khong_phat_sinh'
    return kiem_tra_quyet_toan(
        trang_thai_yeu_cau='da_hoan_tat' if completed else 'cho_xac_nhan',
        coc=d,no_chot=n,khau_tru=e,bu_tru=offset,hoan=refund,con_thieu=shortfall,
        trang_thai_hoan=refund_status,tong_phan_bo=allocation,
        no_hoa_don_hien_tai=remaining_invoice,
        co_ma_hoan=confirmed,co_thoi_diem_hoan=confirmed)


class CheckoutSettlementMatrix(unittest.TestCase):
    def test_deposit_larger_than_debt_waits_for_refund(self):
        result=audit(deposit=200,debt=50)
        self.assertEqual(result.nhom,'AWAITING_REFUND')
        self.assertEqual(result.can_theo_doi,0)

    def test_bank_refund_confirmed_settles(self):
        self.assertEqual(audit(deposit=200,debt=50,refund_status='da_hoan_tien',confirmed=True).nhom,'SETTLED')

    def test_bank_refund_without_evidence_needs_review(self):
        self.assertIn('MISSING_CONFIRMED_REFUND_EVIDENCE',
                      audit(deposit=200,debt=50,refund_status='da_hoan_tien').loi)

    def test_deposit_exactly_equal_debt(self):
        self.assertEqual(audit(deposit=200,debt=200).nhom,'SETTLED')

    def test_deposit_less_than_debt_preserves_outstanding(self):
        result=audit(deposit=100,debt=300)
        self.assertEqual(result.nhom,'OUTSTANDING')
        self.assertEqual(result.can_theo_doi,200)

    def test_zero_deposit_still_tracks_debt(self):
        self.assertEqual(audit(deposit=0,debt=120).can_theo_doi,120)

    def test_zero_deposit_zero_debt_settled(self):
        self.assertEqual(audit(deposit=0,debt=0).nhom,'SETTLED')

    def test_damage_deduction_with_debt(self):
        result=audit(deposit=200,debt=150,extra=100,remaining_invoice=0)
        self.assertEqual(result.can_theo_doi,50)
        self.assertEqual(result.nhom,'OUTSTANDING')

    def test_damage_fully_covered_by_unused_deposit(self):
        self.assertEqual(audit(deposit=200,debt=50,extra=70,remaining_invoice=0).can_theo_doi,0)

    def test_partial_debt_payment_after_checkout_flags_unexplained_difference(self):
        result=audit(deposit=100,debt=300,remaining_invoice=50)
        self.assertEqual(result.nhom,'REVIEW')
        self.assertIn('HISTORICAL_SNAPSHOT_DELTA_UNEXPLAINED',result.loi)
        self.assertEqual(result.can_theo_doi,50)

    def test_increased_debt_after_checkout_needs_review(self):
        result=audit(deposit=100,debt=300,remaining_invoice=350)
        self.assertIn('HISTORICAL_SNAPSHOT_DELTA_UNEXPLAINED',result.loi)

    def test_allocation_missing_is_flagged(self):
        self.assertIn('OFFSET_ALLOCATION_MISMATCH', audit(allocation=0).loi)

    def test_early_settlement_is_flagged(self):
        self.assertIn('SETTLEMENT_WITHOUT_COMPLETED_CHECKOUT',audit(completed=False).loi)

    def test_wrong_shortfall_is_flagged(self):
        self.assertIn('SETTLEMENT_FORMULA_MISMATCH',audit(deposit=0,debt=100,shortfall=99).loi)

    def test_refund_marked_early_requires_review(self):
        result=audit(deposit=200,debt=50,refund_status='cho_hoan_tien',confirmed=True)
        self.assertIn('PREMATURE_REFUND_EVIDENCE', result.loi)

    def test_negative_amount_rejected(self):
        with self.assertRaises(ValueError): audit(deposit=-1)

    def test_nonfinite_amount_rejected(self):
        # Call the actual audit service, not the test fixture's arithmetic:
        # min(Decimal('NaN'), ...) fails before reaching the service.
        with self.assertRaises(ValueError):
            kiem_tra_quyet_toan(
                trang_thai_yeu_cau='da_hoan_tat',
                coc=Decimal('100'), no_chot='NaN', khau_tru=0,
                bu_tru=Decimal('80'), hoan=Decimal('20'), con_thieu=0,
                trang_thai_hoan='cho_hoan_tien', tong_phan_bo=Decimal('80'),
                no_hoa_don_hien_tai=0,
            )


class CheckoutOperationsSafety(unittest.TestCase):
    def test_nonadmin_cannot_confirm_checkout(self):
        with self.assertRaises(ValidationError):
            tra_phong._require_admin(SimpleNamespace(is_authenticated=True,is_staff=False,is_superuser=False))

    def test_completed_checkout_repeated_request_does_not_reissue_invoice(self):
        request=SimpleNamespace(trang_thai=tra_phong.CHECKOUT_COMPLETED)
        with patch.object(tra_phong,'_locked_request',return_value=request), \
             patch.object(tra_phong,'phat_hanh_hoa_don_cuoi') as invoice, \
             patch.object(tra_phong,'_locked_contract_context') as contract:
            result,changed=tra_phong.xac_nhan_ban_giao_va_tra_phong.__wrapped__(
                request_id=123,actor=SimpleNamespace(is_authenticated=True,is_staff=True,is_superuser=False),
                tinh_trang_ban_giao=tra_phong.READY_TO_LET)
        self.assertIs(result,request)
        self.assertFalse(changed)
        invoice.assert_not_called()
        contract.assert_not_called()

    def test_invalid_room_condition_cannot_confirm(self):
        with self.assertRaises(ValidationError):
            tra_phong.xac_nhan_ban_giao_va_tra_phong.__wrapped__(
                request_id=123,actor=SimpleNamespace(is_authenticated=True,is_staff=True,is_superuser=False),
                tinh_trang_ban_giao='invalid')

    def test_refund_without_reference_is_rejected(self):
        with patch.object(tra_phong,'_locked_request',return_value=SimpleNamespace()):
            manager=MagicMock()
            manager.select_for_update.return_value.filter.return_value.first.return_value=SimpleNamespace(
                trang_thai_hoan='cho_hoan_tien',tien_hoan=Decimal('100'))
            with patch.object(tra_phong.QuyetToanCocTraPhong,'objects',manager):
                with self.assertRaises(ValidationError):
                    tra_phong.xac_nhan_da_hoan_tien_coc_tra_phong.__wrapped__(
                        request_id=33,actor=SimpleNamespace(is_authenticated=True,is_staff=True,is_superuser=False),
                        refund_reference='')

    def test_refund_repeated_with_same_reference_is_idempotent(self):
        ref='REF20261122TEST'
        existing=SimpleNamespace(trang_thai_hoan='da_hoan_tien',tien_hoan=Decimal('100'),ma_giao_dich_hoan_tien=ref)
        manager=MagicMock()
        manager.select_for_update.return_value.filter.return_value.first.return_value=existing
        with patch.object(tra_phong,'_locked_request',return_value=SimpleNamespace()), \
             patch.object(tra_phong.QuyetToanCocTraPhong,'objects',manager), \
             patch.object(tra_phong,'create_for_checkout_refund') as evidence:
            record,changed=tra_phong.xac_nhan_da_hoan_tien_coc_tra_phong.__wrapped__(
                request_id=33,actor=SimpleNamespace(is_authenticated=True,is_staff=True,is_superuser=False),
                refund_reference=ref)
        self.assertIs(record,existing)
        self.assertFalse(changed)
        evidence.assert_not_called()

    def test_refund_repeated_with_different_reference_is_rejected(self):
        existing=SimpleNamespace(trang_thai_hoan='da_hoan_tien',tien_hoan=Decimal('100'),ma_giao_dich_hoan_tien='REF20261122FIRST')
        manager=MagicMock()
        manager.select_for_update.return_value.filter.return_value.first.return_value=existing
        with patch.object(tra_phong,'_locked_request',return_value=SimpleNamespace()), \
             patch.object(tra_phong.QuyetToanCocTraPhong,'objects',manager):
            with self.assertRaises(ValidationError):
                tra_phong.xac_nhan_da_hoan_tien_coc_tra_phong.__wrapped__(
                    request_id=33,actor=SimpleNamespace(is_authenticated=True,is_staff=True,is_superuser=False),
                    refund_reference='REF20261122SECOND')

    def test_bank_refund_requires_receipt_attachment(self):
        existing=SimpleNamespace(pk=987, trang_thai_hoan='cho_hoan_tien', tien_hoan=Decimal('100'))
        manager=MagicMock()
        manager.select_for_update.return_value.filter.return_value.first.return_value=existing
        other=manager.select_for_update.return_value.filter.return_value.exclude.return_value
        other.exists.return_value=False
        with patch.object(tra_phong,'_locked_request',return_value=SimpleNamespace()), \
             patch.object(tra_phong.QuyetToanCocTraPhong,'objects',manager), \
             patch.object(tra_phong.QuyetToanCocDatPhong.objects,'select_for_update') as deposit_lock, \
             patch.object(tra_phong.DuThuaThanhToanHoaDon.objects,'select_for_update') as over_lock:
            deposit_lock.return_value.filter.return_value.exists.return_value=False
            over_lock.return_value.filter.return_value.exists.return_value=False
            with self.assertRaises(ValidationError):
                tra_phong.xac_nhan_da_hoan_tien_coc_tra_phong.__wrapped__(
                    request_id=33,actor=SimpleNamespace(is_authenticated=True,is_staff=True,is_superuser=False),
                    refund_reference='REF20261122NEW',uploaded_evidence=None)

    def test_checkout_service_is_atomic(self):
        self.assertTrue(hasattr(tra_phong.xac_nhan_ban_giao_va_tra_phong,'__wrapped__'))
        self.assertTrue(hasattr(tra_phong.xac_nhan_da_hoan_tien_coc_tra_phong,'__wrapped__'))
        self.assertIn('select_for_update',inspect.getsource(tra_phong._locked_request))

    def test_no_automatic_bank_transfer_is_present_in_refund_confirmation(self):
        src=inspect.getsource(tra_phong.xac_nhan_da_hoan_tien_coc_tra_phong)
        self.assertIn('uploaded_evidence',src)
        self.assertIn('mark_reviewed',src)


if __name__ == '__main__': unittest.main()
