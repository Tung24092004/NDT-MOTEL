from io import BytesIO
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from PIL import Image

from core.dich_vu.chung_tu_thanh_toan import validate_image
from core.models import ChungTuThanhToan, ClaimGiaoDichNganHang
from core.dich_vu.ocr_chung_tu_thanh_toan import (
    MAX_OCR_BYTES,
    ReceiptFacts,
    _facts_from_text,
    _merge_facts,
    read_receipt,
)


def image_upload(*, size=(10, 10), image_format="PNG"):
    stream = BytesIO()
    Image.new("RGB", size, "white").save(stream, format=image_format)
    return SimpleUploadedFile(
        "receipt.png", stream.getvalue(), content_type="image/png",
    )


class Phase04ParserRegressionTests(SimpleTestCase):
    def test_statuses_are_distinct_and_negative_phrase_is_not_success(self):
        cases = {
            "GIAO DICH THANH CONG": "success",
            "GIAO DICH KHONG THANH CONG": "failure",
            "GIAO DICH DANG XU LY": "processing",
            "THONG TIN GIAO DICH": "unknown",
            "THANH CONG\nTRANG THAI: DANG XU LY": "conflict",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                facts = _facts_from_text(text)
                self.assertEqual(facts.status, expected)
                self.assertEqual(facts.completed, expected == "success")

    def test_labelled_amount_excludes_fee_balance_and_supports_small_or_negative(self):
        small = _facts_from_text(
            "THANH CONG\nPHI: 2.000 VND\nSO DU: 99.000 VND\n"
            "SO TIEN GIAO DICH: 999 VND"
        )
        negative = _facts_from_text(
            "THANH CONG\nSO TIEN CHUYEN KHOAN\n-15.000 VND"
        )
        self.assertEqual(small.amount, 999)
        self.assertEqual(negative.amount, -15000)

    def test_conflicting_labelled_amounts_fail_closed(self):
        facts = _facts_from_text(
            "THANH CONG\nSO TIEN: 10.000 VND\nAMOUNT: 20,000 VND"
        )
        self.assertIsNone(facts.amount)

    def test_multiline_message_and_transaction_code_are_joined(self):
        facts = _facts_from_text(
            "GIAO DICH THANH CONG\n"
            "SO TIEN: 15.000 VND\n"
            "NOI DUNG:\nNDTMOTEL-HD42-\n1126\n"
            "MA GIAO DICH:\nTXN-ABC-\n000123\n"
            "THOI GIAN: 10:30"
        )
        self.assertEqual(facts.payment_reference, "NDTMOTEL-HD42- 1126")
        self.assertEqual(facts.transaction_reference, "TXN-ABC-000123")

    def test_repeated_identical_transaction_code_is_not_ambiguous(self):
        facts = _facts_from_text(
            "THANH CONG\nMA GIAO DICH: TXN-123456\n"
            "MA GIAO DICH: TXN-123456"
        )
        self.assertEqual(facts.transaction_reference, "TXN-123456")

    def test_merge_marks_status_disagreement_as_conflict(self):
        success = ReceiptFacts(1000, "NDT-1", "TX-1", True, "success")
        failure = ReceiptFacts(1000, "NDT-1", "TX-1", False, "failure")
        merged = _merge_facts(success, failure)
        self.assertEqual(merged.status, "conflict")
        self.assertFalse(merged.completed)


@override_settings(
    PAYMENT_OCR_TESSERACT_CMD="tesseract-test",
    PAYMENT_OCR_TIMEOUT_SECONDS=7,
)
class Phase04RunnerSafetyTests(SimpleTestCase):
    @patch("pytesseract.image_to_string")
    def test_runner_passes_timeout_and_reuses_common_parser(self, image_to_string):
        image_to_string.return_value = (
            "THANH CONG\nSO TIEN: 999 VND\n"
            "NOI DUNG: NDTMOTEL-HD1-1126\n"
            "MA GIAO DICH: TXN-123456"
        )
        facts = read_receipt(image_upload())
        self.assertEqual(facts.amount, 999)
        self.assertEqual(facts.status, "success")
        self.assertEqual(image_to_string.call_count, 1)
        self.assertEqual(image_to_string.call_args.kwargs["timeout"], 7)

    @patch("pytesseract.image_to_string")
    def test_runner_rejects_bytes_over_limit_before_tesseract(self, image_to_string):
        self.assertIsNone(read_receipt(BytesIO(b"x" * (MAX_OCR_BYTES + 1))))
        image_to_string.assert_not_called()

    def test_upload_validator_checks_actual_bytes_not_only_declared_size(self):
        uploaded = SimpleUploadedFile(
            "fake.png", b"x" * (MAX_OCR_BYTES + 1), content_type="image/png",
        )
        uploaded.size = 1
        with self.assertRaises(ValidationError):
            validate_image(uploaded)

    @patch("core.dich_vu.ocr_chung_tu_thanh_toan.MAX_OCR_PIXELS", 50)
    @patch("pytesseract.image_to_string")
    def test_runner_rejects_excess_pixels_before_tesseract(self, image_to_string):
        self.assertIsNone(read_receipt(image_upload(size=(10, 10))))
        image_to_string.assert_not_called()

    @patch("pytesseract.image_to_string")
    def test_runner_rejects_unsupported_image_format(self, image_to_string):
        self.assertIsNone(read_receipt(image_upload(image_format="BMP")))
        image_to_string.assert_not_called()


class Phase04DuplicateGuardContractTests(SimpleTestCase):
    def test_evidence_hash_and_ocr_transaction_are_database_unique(self):
        self.assertTrue(ChungTuThanhToan._meta.get_field("hash_anh").unique)
        self.assertTrue(
            ChungTuThanhToan._meta.get_field("ma_giao_dich_ocr").unique
        )

    def test_verified_bank_transaction_claim_is_database_unique(self):
        self.assertTrue(
            ClaimGiaoDichNganHang._meta.get_field("ma_giao_dich_chuan").unique
        )
