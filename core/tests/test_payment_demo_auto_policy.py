"""DB-free checks that OCR never independently settles an invoice."""
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace as N
from unittest import TestCase
from unittest.mock import Mock, patch
from contextlib import nullcontext

from core.dich_vu import xac_minh_chung_tu_ocr as service
from core.dich_vu.ocr_chung_tu_thanh_toan import matches_expected_payment_reference


class PaymentDemoAutoPolicyTests(TestCase):
    def scenario(self, *, pk=41, amount=2165, amount_on_bill=None,
                 ref_on_bill=None, txn="TXN-TEST-41001", done=True, debug=True):
        room = N(so_phong="P405")
        invoice = N(pk=pk, thang=11, nam=2026, con_no=Decimal(amount),
                    hop_dong=N(dat_phong=N(phong=room)), save=Mock())
        evidence = N(pk=pk+100, trang_thai="cho_doi_soat", save=Mock())
        expected_ref = service.payment_reference(invoice)
        bill = N(amount=amount if amount_on_bill is None else amount_on_bill,
                 payment_reference=expected_ref if ref_on_bill is None else ref_on_bill,
                 transaction_reference=txn, completed=done)
        with patch.object(service, "read_receipt", return_value=bill), \
             patch.object(service.settings, "DEBUG", debug), \
             patch.object(service.transaction, "atomic", return_value=nullcontext()), \
             patch.object(service, "reverse", return_value="/admin/invoice/"), \
             patch("core.dich_vu.thong_bao_quan_tri.notify_admin_event"):
            outcome = service.assess_and_settle.__wrapped__(
                invoice=invoice, evidence=evidence, uploaded=BytesIO(b"dummy")
            )
        return outcome, invoice, evidence

    def test_matching_different_invoice_ids_wait_for_reconciliation(self):
        for invoice_id in (41, 42, 43):
            with self.subTest(invoice_id=invoice_id):
                outcome, invoice, evidence = self.scenario(pk=invoice_id)
                self.assertEqual(outcome, "reference_review_pending")
                self.assertEqual(invoice.trang_thai, "cho_xac_nhan")
                self.assertEqual(evidence.trang_thai, "cho_doi_soat")

    def test_different_amounts_still_wait_for_reconciliation(self):
        for amount in (1, 2165, 4200491):
            outcome, invoice, _ = self.scenario(amount=amount)
            self.assertEqual(outcome, "reference_review_pending")
            self.assertEqual(invoice.con_no, Decimal(amount))

    def test_wrong_amount_cannot_settle(self):
        out, _, _ = self.scenario(amount_on_bill=2164)
        self.assertEqual(out, "wrong_amount")

    def test_different_invoice_reference_cannot_settle(self):
        out, _, _ = self.scenario(ref_on_bill="NDTMOTEL-HD42-1126")
        self.assertEqual(out, "reference_review_pending")

    def test_incomplete_receipt_cannot_settle(self):
        out, _, _ = self.scenario(done=False)
        self.assertEqual(out, "not_completed")

    def test_missing_transaction_id_cannot_settle(self):
        out, _, _ = self.scenario(txn="")
        self.assertEqual(out, "missing_transaction")

    def test_non_debug_does_not_auto_settle(self):
        out, _, _ = self.scenario(debug=False)
        self.assertEqual(out, "reference_review_pending")

    def test_receipt_reference_matching_is_not_fuzzy_for_other_invoice(self):
        self.assertTrue(matches_expected_payment_reference("NDTMOTEL-HD41-1126", "NDTMOTEL-HD41-1126"))
        self.assertFalse(matches_expected_payment_reference("NDTMOTEL-HD42-1126", "NDTMOTEL-HD41-1126"))
