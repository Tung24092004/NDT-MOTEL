from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as N
from unittest import TestCase
from unittest.mock import Mock, patch

from django.core.exceptions import ValidationError

from core.dich_vu import doi_soat_hoa_don_ocr as service


class AdminOCRReviewTests(TestCase):
    def sample(self):
        now = datetime.now(timezone.utc)
        invoice = N(
            pk=42,
            trang_thai="cho_xac_nhan",
            phuong_thuc="chuyen_khoan",
            con_no=Decimal("2165"),
            ngay_cap_nhat=now,
        )
        evidence = N(
            pk=8,
            hoa_don_id=42,
            trang_thai="cho_doi_soat",
            hash_anh="a" * 64,
            ma_giao_dich_ocr="TX123",
            thoi_diem_ocr=now,
            ket_qua_ocr="dat",
            ly_do_ocr="",
            ngay_cap_nhat=now,
            anh=Mock(),
        )
        return invoice, evidence

    def test_review_returns_proposal_without_amount_or_settlement_token(self):
        invoice, evidence = self.sample()
        result = service.review_facts(invoice, evidence)
        self.assertEqual(result["proposed_transaction_reference"], "TX123")
        self.assertNotIn("amount", result)
        self.assertNotIn("token", result)

    @patch.object(service, "active_invoice_attempt")
    def test_render_does_not_open_image_or_run_ocr(self, active_attempt):
        invoice, evidence = self.sample()
        actor = N(is_authenticated=True, is_staff=True, is_superuser=False)
        active_attempt.return_value = evidence
        result = service.prepare_review(invoice, actor)
        self.assertEqual(result["attempt"], evidence.pk)
        evidence.anh.open.assert_not_called()

    def test_legacy_ocr_confirmation_is_rejected(self):
        actor = N(is_authenticated=True, is_staff=True, is_superuser=False)
        with self.assertRaises(ValidationError):
            service.confirm_review(invoice_id=42, actor=actor, token="legacy")

    def test_cross_invoice_evidence_fails_closed(self):
        invoice, evidence = self.sample()
        evidence.hoa_don_id = 99
        self.assertIsNone(service.review_facts(invoice, evidence))
