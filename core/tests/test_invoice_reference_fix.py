from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace as N
from unittest import TestCase
from unittest.mock import Mock, patch
from contextlib import nullcontext
from core.dich_vu import xac_minh_chung_tu_ocr as svc


class InvoiceReferenceFixTests(TestCase):
    def invoice(self):
        return N(pk=23, thang=11, nam=2026, con_no=Decimal(2165),
                 hop_dong=N(dat_phong=N(phong=N(so_phong="P405"))), save=Mock())

    def test_compact_and_long_compatible(self):
        h = self.invoice()
        self.assertEqual(svc.payment_reference(h), "NDTMOTEL-HD23-1126")
        self.assertEqual(svc.payment_reference(h, thousand_mode=True), "NDTMOTEL-T-HD23-1126")
        for ref in (svc.payment_reference(h), svc.long_payment_reference(h)):
            self.assertTrue(any(svc.matches_expected_payment_reference(ref, x)
                                for x in svc.accepted_payment_references(h)))

    def exercise(self, *, amount=2165, completed=True, txn="TEST123456789", matches=False, thousand=False, demo=False):
        h = self.invoice()
        e = N(pk=1, trang_thai="cho_doi_soat", save=Mock())
        facts = N(amount=amount, completed=completed, transaction_reference=txn,
                  payment_reference="sample")
        with patch.object(svc, "read_receipt", return_value=facts), \
             patch.object(svc, "matches_expected_payment_reference", return_value=matches), \
             patch.object(svc, "thousand_mode_enabled", return_value=True), \
             patch.object(svc.transaction, "atomic", return_value=nullcontext()), \
             patch.object(svc, "reverse", return_value="/admin/invoice/23/"), \
             patch.object(svc.settings, "DEBUG", demo), \
             patch("core.dich_vu.thong_bao_quan_tri.notify_admin_event") as notify:
            result = svc.assess_and_settle.__wrapped__(invoice=h, evidence=e, uploaded=BytesIO(b"test"), thousand_mode=thousand)
        return result, h, e, notify

    def test_wrong_reference_pending_not_paid(self):
        result, h, e, notify = self.exercise()
        self.assertEqual(result, "reference_review_pending")
        self.assertEqual(h.trang_thai, "cho_xac_nhan")
        self.assertEqual(e.trang_thai, "cho_doi_soat")
        self.assertEqual(e.ly_do_ocr, "wrong_reference")
        self.assertEqual(e.ket_qua_ocr, "tu_choi")
        notify.assert_called_once()

    def test_wrong_amount_still_rejected(self):
        result, h, e, notify = self.exercise(amount=2164)
        self.assertEqual(result, "wrong_amount")
        h.save.assert_not_called()
        notify.assert_not_called()

    def test_missing_transaction_rejected(self):
        result, h, e, notify = self.exercise(txn="")
        self.assertEqual(result, "missing_transaction")
        h.save.assert_not_called()

    def test_incomplete_rejected(self):
        result, h, e, notify = self.exercise(completed=False)
        self.assertEqual(result, "not_completed")
        h.save.assert_not_called()

    def test_thousand_mode_mismatch_not_queued(self):
        result, h, e, notify = self.exercise(amount=3, thousand=True)
        self.assertEqual(result, "wrong_reference")
        h.save.assert_not_called()

    def test_matching_receipt_in_demo_still_requires_reconciliation(self):
        result, h, evidence, notify = self.exercise(matches=True, demo=True)
        self.assertEqual(result, "reference_review_pending")
        self.assertEqual(h.trang_thai, "cho_xac_nhan")
        self.assertEqual(evidence.trang_thai, "cho_doi_soat")
        notify.assert_called_once()

    def test_matching_receipt_production_remains_pending(self):
        result, h, evidence, notify = self.exercise(matches=True, demo=False)
        self.assertEqual(result, "reference_review_pending")
        notify.assert_called_once()
