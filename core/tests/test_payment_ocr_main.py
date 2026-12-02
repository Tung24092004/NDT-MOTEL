from datetime import timedelta
from decimal import Decimal
from io import BytesIO
import threading
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.ocr_chung_tu_thanh_toan import ReceiptFacts, _facts_from_text
from core.dich_vu.xac_minh_chung_tu_ocr import (
    assess_and_confirm_deposit, assess_and_settle, expected_transfer_amount,
    long_payment_reference, payment_reference,
    reassess_rejected_deposit_evidence, reassess_rejected_invoice_evidence,
    thousand_mode_enabled,
)
from core.dich_vu.tien_coc import confirm_deposit, report_paid
from core.dich_vu.thanh_toan_hoa_don import settle_verified_invoice_payment
from core.dich_vu.claim_giao_dich_ngan_hang import claim_transaction
from core.dich_vu import chung_tu_thanh_toan
from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture
from core.models import ClaimGiaoDichNganHang, HoaDon, LichSuThanhToan, ThongBao


def upload(color="white", name="receipt.png"):
    stream = BytesIO()
    Image.new("RGB", (10, 10), color).save(stream, format="PNG")
    return SimpleUploadedFile(name, stream.getvalue(), content_type="image/png")


@override_settings(PAYMENT_DEMO_MODE=True)
class MainPaymentOcrTests(Phase5BookingFixture):
    def setUp(self):
        super().setUp()
        self.invoice = HoaDon.objects.create(
            hop_dong=self.contract(), thang=10, nam=2030, tien_phong=Decimal("10000"),
            han_thanh_toan=timezone.localdate() + timedelta(days=4), trang_thai="chua_thanh_toan",
        )

    def evidence(self):
        return chung_tu_thanh_toan.create_for_invoice(actor=self.user, invoice=self.invoice, uploaded=upload())

    def facts(self, **changes):
        data = dict(amount=10000, payment_reference=payment_reference(self.invoice), transaction_reference="TXN-2030-0001", completed=True)
        data.update(changes)
        return ReceiptFacts(**data)

    def test_tenant_route_uses_main_qr_screen_even_when_demo_flag_is_on(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("thanh_toan_hoa_don_cua_toi", args=[self.invoice.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/tenant/payos_payment.html")
        self.assertEqual(response.context["due"], Decimal("10000"))
        self.assertNotContains(response, "img.vietqr.io")

    def test_invoice_qr_reference_contains_period_and_invoice_identity(self):
        self.room.so_phong = "P205"
        self.room.save(update_fields=["so_phong"])
        invoice = HoaDon.objects.create(
            id=21, hop_dong=self.contract(), thang=12, nam=2026,
            tien_phong=Decimal("5641"),
            han_thanh_toan=timezone.localdate() + timedelta(days=4),
            trang_thai="chua_thanh_toan",
        )
        expected = "NDTMOTEL-HD21-1226"

        self.client.force_login(self.user)
        response = self.client.get(reverse("thanh_toan_hoa_don_cua_toi", args=[invoice.pk]))
        self.assertEqual(payment_reference(invoice), expected)
        self.assertEqual(response.context["due"], Decimal("5641"))
        self.assertNotContains(response, "img.vietqr.io")

    def test_invoice_reference_is_dynamic_for_another_invoice(self):
        self.room.so_phong = "A301"
        self.room.save(update_fields=["so_phong"])
        expected = f"NDTMOTEL-HD{self.invoice.pk}-1030"
        self.assertEqual(payment_reference(self.invoice), expected)

    def test_ocr_parser_reads_new_invoice_reference(self):
        reference = payment_reference(self.invoice)
        facts = _facts_from_text(
            "GIAO DICH THANH CONG\n"
            "SO TIEN: 10.000 VND\n"
            f"NOI DUNG: {reference}\n"
            "MA GIAO DICH: TXN-2030-0099\n"
        )
        self.assertEqual(facts.amount, 10000)
        self.assertEqual(facts.payment_reference, reference)
        self.assertEqual(facts.transaction_reference, "TXN-2030-0099")
        self.assertTrue(facts.completed)

    @override_settings(PAYMENT_THOUSAND_MODE=True, DEBUG=True)
    def test_thousand_mode_is_server_side_and_does_not_change_checkout_amount(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("thanh_toan_hoa_don_cua_toi", args=[self.invoice.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["due"], Decimal("10000"))
        self.assertNotContains(response, "img.vietqr.io")
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.con_no, Decimal("10000"))

    @override_settings(DEBUG=True, PAYMENT_THOUSAND_MODE=False)
    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_exact_receipt_requires_reconciliation(self, read_receipt):
        evidence = self.evidence()
        read_receipt.return_value = self.facts()
        result = assess_and_settle(invoice=self.invoice, evidence=evidence, uploaded=upload())
        self.invoice.refresh_from_db()
        evidence.refresh_from_db()
        self.assertEqual(result, "reference_review_pending")
        self.assertEqual(self.invoice.trang_thai, "cho_xac_nhan")
        self.assertEqual(evidence.ket_qua_ocr, "dat")
        self.assertEqual(evidence.trang_thai, "cho_doi_soat")
        self.assertFalse(evidence.nguon_chap_nhan)
        self.assertEqual(
            payment_reference(self.invoice),
            f"NDTMOTEL-HD{self.invoice.pk}-1030",
        )
        self.assertEqual(LichSuThanhToan.objects.filter(hoa_don=self.invoice).count(), 0)
        self.assertEqual(ThongBao.objects.filter(ma_tham_chieu__contains=f"INVOICE:{self.invoice.pk}:PAYMENT_CONFIRMED").count(), 0)

    @override_settings(DEBUG=True, PAYMENT_THOUSAND_MODE=False)
    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_official_scaled_amount_stays_due_until_bank_verification(self, read_receipt):
        invoice = HoaDon.objects.create(
            hop_dong=self.contract(), thang=11, nam=2030, tien_phong=Decimal("3165"),
            han_thanh_toan=timezone.localdate() + timedelta(days=4), trang_thai="chua_thanh_toan",
        )
        self.client.force_login(self.user)
        response = self.client.get(reverse("thanh_toan_hoa_don_cua_toi", args=[invoice.pk]))
        self.assertEqual(response.context["due"], Decimal("3165"))
        self.assertNotContains(response, "img.vietqr.io")
        evidence = chung_tu_thanh_toan.create_for_invoice(actor=self.user, invoice=invoice, uploaded=upload())
        read_receipt.return_value = ReceiptFacts(
            amount=3165, payment_reference=payment_reference(invoice),
            transaction_reference="TXN-2030-3165", completed=True,
        )
        result = assess_and_settle(invoice=invoice, evidence=evidence, uploaded=upload())
        invoice.refresh_from_db()
        self.assertEqual(result, "reference_review_pending")
        self.assertEqual(invoice.trang_thai, "cho_xac_nhan")
        self.assertEqual(invoice.con_no, Decimal("3165"))
        self.assertEqual(LichSuThanhToan.objects.filter(hoa_don=invoice, so_tien=Decimal("3165")).count(), 0)
        self.assertEqual(ThongBao.objects.filter(ma_tham_chieu__contains=f"INVOICE:{invoice.pk}:PAYMENT_CONFIRMED").count(), 0)

    @override_settings(PAYMENT_THOUSAND_MODE=True, DEBUG=True)
    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_thousand_mode_accepts_scaled_receipt_without_settlement(self, read_receipt):
        evidence = self.evidence()
        read_receipt.return_value = self.facts(
            amount=int(expected_transfer_amount(self.invoice, thousand_mode=True)),
            payment_reference=payment_reference(self.invoice, thousand_mode=True),
        )
        self.assertEqual(
            assess_and_settle(invoice=self.invoice, evidence=evidence, uploaded=upload(), thousand_mode=True),
            "thousand_test_complete",
        )
        self.invoice.refresh_from_db()
        evidence.refresh_from_db()
        self.assertEqual(self.invoice.trang_thai, "chua_thanh_toan")
        self.assertEqual(evidence.trang_thai, "da_chap_nhan")
        self.assertEqual(evidence.nguon_chap_nhan, "ocr_thousand_test")
        self.assertFalse(LichSuThanhToan.objects.filter(hoa_don=self.invoice).exists())
        self.assertFalse(ThongBao.objects.filter(ma_tham_chieu__contains=f"INVOICE:{self.invoice.pk}:PAYMENT_CONFIRMED").exists())
        self.assertEqual(
            self.invoice.chung_tu_thanh_toan.filter(
                trang_thai="da_chap_nhan", nguon_chap_nhan="ocr_thousand_test",
            ).count(), 1,
        )
        self.client.force_login(self.user)
        tenant_response = self.client.get(reverse("chi_tiet_hoa_don_cua_toi", args=[self.invoice.pk]))
        self.assertContains(tenant_response, "Kiểm thử chuyển khoản theo đơn vị nghìn đã hoàn tất")
        self.assertNotContains(tenant_response, "Đã thanh toán</em>")
        retry_response = self.client.get(reverse("thanh_toan_hoa_don_cua_toi", args=[self.invoice.pk]))
        self.assertRedirects(retry_response, reverse("chi_tiet_hoa_don_cua_toi", args=[self.invoice.pk]))
        self.assertEqual(
            self.invoice.chung_tu_thanh_toan.filter(
                trang_thai="da_chap_nhan", nguon_chap_nhan="ocr_thousand_test",
            ).count(), 1,
        )
        self.client.force_login(self.admin)
        admin_response = self.client.get(reverse("chi_tiet_hoa_don", args=[self.invoice.pk]))
        self.assertContains(admin_response, "Kết quả kiểm thử chuyển khoản")
        self.assertContains(admin_response, "Không tạo khoản thu, không tất toán hóa đơn")

    def test_thousand_conversion_rounds_up_and_normal_mode_keeps_full_vnd(self):
        invoice = SimpleNamespace(con_no=Decimal("10001"))
        self.assertEqual(expected_transfer_amount(invoice), Decimal("10001"))
        self.assertEqual(expected_transfer_amount(invoice, thousand_mode=True), Decimal("11"))

    @override_settings(PAYMENT_THOUSAND_MODE=True, DEBUG=False)
    def test_thousand_mode_cannot_be_enabled_outside_debug(self):
        self.assertFalse(thousand_mode_enabled())

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_wrong_amount_does_not_settle(self, read_receipt):
        evidence = self.evidence()
        read_receipt.return_value = self.facts(amount=9999)
        self.assertEqual(assess_and_settle(invoice=self.invoice, evidence=evidence, uploaded=upload()), "wrong_amount")
        self.invoice.refresh_from_db()
        evidence.refresh_from_db()
        self.assertEqual(self.invoice.trang_thai, "chua_thanh_toan")
        self.assertEqual(evidence.ket_qua_ocr, "tu_choi")
        self.assertFalse(LichSuThanhToan.objects.filter(hoa_don=self.invoice).exists())

    @override_settings(DEBUG=False)
    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_wrong_reference_or_incomplete_receipt_does_not_settle(self, read_receipt):
        incomplete = self.evidence()
        read_receipt.return_value = self.facts(transaction_reference="TXN-2030-0002", completed=False)
        self.assertEqual(assess_and_settle(invoice=self.invoice, evidence=incomplete, uploaded=upload()), "not_completed")
        evidence = self.evidence()
        read_receipt.return_value = self.facts(payment_reference=f"NDTMOTEL-HD{self.invoice.pk + 1}-1030")
        self.assertEqual(assess_and_settle(invoice=self.invoice, evidence=evidence, uploaded=upload()), "reference_review_pending")
        evidence.refresh_from_db()
        self.invoice.refresh_from_db()
        self.assertEqual((evidence.trang_thai, evidence.ly_do_ocr), ("cho_doi_soat", "wrong_reference"))
        self.assertEqual(self.invoice.trang_thai, "cho_xac_nhan")
        self.assertFalse(LichSuThanhToan.objects.exists())
        self.assertFalse(ClaimGiaoDichNganHang.objects.exists())

    @override_settings(DEBUG=True, PAYMENT_THOUSAND_MODE=False)
    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_invoice_reference_single_digit_glyph_error_is_recovered(self, read_receipt):
        evidence = self.evidence()
        expected = payment_reference(self.invoice)
        zero_position = expected.rfind("0")
        self.assertGreaterEqual(zero_position, 0)
        ocr_reference = expected[:zero_position] + "O" + expected[zero_position + 1:]
        read_receipt.return_value = self.facts(payment_reference=ocr_reference)
        result = assess_and_settle(
            invoice=self.invoice, evidence=evidence, uploaded=upload(),
        )
        self.assertEqual(result, "reference_review_pending")
        evidence.refresh_from_db()
        self.assertEqual((evidence.ket_qua_ocr, evidence.ly_do_ocr), ("dat", ""))
        self.assertFalse(LichSuThanhToan.objects.filter(hoa_don=self.invoice).exists())

    @override_settings(DEBUG=True, PAYMENT_THOUSAND_MODE=False)
    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_rejected_invoice_reuses_its_immutable_upload(self, read_receipt):
        evidence = self.evidence()
        read_receipt.return_value = self.facts(amount=9999)
        self.assertEqual(
            assess_and_settle(
                invoice=self.invoice, evidence=evidence, uploaded=upload(),
            ),
            "wrong_amount",
        )
        read_receipt.return_value = self.facts()
        result = reassess_rejected_invoice_evidence(
            actor=self.user,
            invoice_id=self.invoice.pk,
            evidence_id=evidence.pk,
        )
        self.assertEqual(result, "reference_review_pending")
        self.invoice.refresh_from_db()
        evidence.refresh_from_db()
        self.assertEqual(self.invoice.trang_thai, "cho_xac_nhan")
        self.assertEqual(evidence.trang_thai, "cho_doi_soat")
        self.assertFalse(LichSuThanhToan.objects.filter(hoa_don=self.invoice).exists())

    @override_settings(DEBUG=True, PAYMENT_THOUSAND_MODE=False)
    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_legacy_invoice_reference_remains_valid_for_pending_receipt(self, read_receipt):
        evidence = self.evidence()
        read_receipt.return_value = self.facts(
            payment_reference=long_payment_reference(self.invoice),
        )
        result = assess_and_settle(invoice=self.invoice, evidence=evidence, uploaded=upload())
        self.invoice.refresh_from_db()
        self.assertEqual(result, "reference_review_pending")
        self.assertEqual(self.invoice.trang_thai, "cho_xac_nhan")
        evidence.refresh_from_db()
        self.assertEqual((evidence.ket_qua_ocr, evidence.ly_do_ocr), ("dat", ""))
        self.assertFalse(LichSuThanhToan.objects.filter(hoa_don=self.invoice).exists())

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_duplicate_transaction_reference_is_rejected(self, read_receipt):
        first = self.evidence()
        read_receipt.return_value = self.facts()
        assess_and_settle(invoice=self.invoice, evidence=first, uploaded=upload())
        second = HoaDon.objects.create(
            hop_dong=self.contract(), thang=11, nam=2030, tien_phong=Decimal("10000"),
            han_thanh_toan=timezone.localdate() + timedelta(days=4), trang_thai="chua_thanh_toan",
        )
        second_evidence = chung_tu_thanh_toan.create_for_invoice(actor=self.user, invoice=second, uploaded=upload("blue"))
        read_receipt.return_value = ReceiptFacts(10000, payment_reference(second), "TXN-2030-0001", True)
        self.assertEqual(assess_and_settle(invoice=second, evidence=second_evidence, uploaded=upload("blue")), "duplicate")
        second.refresh_from_db()
        self.assertEqual(second.trang_thai, "chua_thanh_toan")
        self.assertEqual(LichSuThanhToan.objects.filter(hoa_don=second).count(), 0)

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_duplicate_image_is_rejected(self, read_receipt):
        first = self.evidence()
        read_receipt.return_value = self.facts()
        assess_and_settle(invoice=self.invoice, evidence=first, uploaded=upload())
        second = HoaDon.objects.create(
            hop_dong=self.contract(), thang=12, nam=2030, tien_phong=Decimal("10000"),
            han_thanh_toan=timezone.localdate() + timedelta(days=4), trang_thai="chua_thanh_toan",
        )
        second_evidence = chung_tu_thanh_toan.create_for_invoice(actor=self.user, invoice=second, uploaded=upload())
        read_receipt.return_value = ReceiptFacts(10000, payment_reference(second), "TXN-2030-0003", True)
        self.assertEqual(assess_and_settle(invoice=second, evidence=second_evidence, uploaded=upload()), "duplicate")
        second.refresh_from_db()
        self.assertEqual(second.trang_thai, "chua_thanh_toan")
        self.assertFalse(LichSuThanhToan.objects.filter(hoa_don=second).exists())


class DepositOcrPolicyTests(Phase5BookingFixture):
    def prepared_attempt(self):
        booking, payment = self.new_booking()
        evidence = chung_tu_thanh_toan.create_for_deposit(actor=self.user, payment=payment, uploaded=upload())
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction="TENANT-REFERENCE")
        return booking, payment, evidence

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_exact_receipt_leaves_deposit_for_manual_reconciliation(self, read_receipt):
        booking, payment, evidence = self.prepared_attempt()
        read_receipt.return_value = ReceiptFacts(
            int(payment.so_tien), payment.noi_dung_chuyen_khoan, "OCR-DEPOSIT-001", True,
        )
        result = assess_and_confirm_deposit(
            actor=self.user, payment_id=payment.pk, evidence_id=evidence.pk, uploaded=upload(),
        )
        payment.refresh_from_db()
        evidence.refresh_from_db()
        self.assertEqual(result.pk, payment.pk)
        self.assertEqual(payment.trang_thai, "cho_xac_nhan")
        self.assertFalse(payment.nguon_xac_nhan)
        self.assertIsNone(payment.so_tien_thuc_nhan)
        self.assertIsNone(payment.thoi_diem_xac_nhan)
        self.assertIsNone(payment.nguoi_xac_nhan)
        self.assertIsNone(payment.thoi_diem_admin_xac_nhan)
        self.assertEqual(evidence.trang_thai, "cho_doi_soat")
        self.assertFalse(evidence.nguon_chap_nhan)
        notice = ThongBao.objects.get(
            nguoi_nhan_user=self.admin,
            ma_tham_chieu=f"BOOKING:{booking.pk}:DEPOSIT_OCR_REVIEW:{evidence.pk}:{self.admin.pk}",
        )
        self.assertEqual(notice.url_lien_ket, reverse("chi_tiet_dat_phong", args=[booking.pk]))

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_wrong_amount_rejects_attempt_without_confirming_deposit(self, read_receipt):
        booking, payment, evidence = self.prepared_attempt()
        read_receipt.return_value = ReceiptFacts(
            int(payment.so_tien) - 1, payment.noi_dung_chuyen_khoan, "OCR-DEPOSIT-002", True,
        )
        self.assertEqual(
            assess_and_confirm_deposit(
                actor=self.user, payment_id=payment.pk, evidence_id=evidence.pk, uploaded=upload(),
            ),
            "wrong_amount",
        )
        payment.refresh_from_db()
        evidence.refresh_from_db()
        self.assertEqual(payment.trang_thai, "tu_choi")
        self.assertEqual(evidence.trang_thai, "tu_choi")
        self.assertFalse(payment.nguon_xac_nhan)
        self.assertFalse(ThongBao.objects.filter(nguoi_nhan_user=self.admin).exists())
        response = self.client.get(reverse("thanh_toan_coc_cua_toi", args=[booking.pk]))
        self.assertContains(response, payment.ly_do_tu_choi)

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_single_zero_to_letter_ocr_error_confirms_expected_deposit(self, read_receipt):
        booking, payment, evidence = self.prepared_attempt()
        expected = payment.noi_dung_chuyen_khoan
        zero_position = expected.rfind("0")
        self.assertGreaterEqual(zero_position, 0)
        ocr_reference = expected[:zero_position] + "O" + expected[zero_position + 1:]
        read_receipt.return_value = ReceiptFacts(
            int(payment.so_tien), ocr_reference, "OCR-DEPOSIT-ZERO-001", True,
        )
        result = assess_and_confirm_deposit(
            actor=self.user, payment_id=payment.pk, evidence_id=evidence.pk, uploaded=upload(),
        )
        self.assertEqual(result.pk, payment.pk)

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_incomplete_deposit_receipt_is_rejected(self, read_receipt):
        _booking, payment, evidence = self.prepared_attempt()
        read_receipt.return_value = ReceiptFacts(
            int(payment.so_tien), payment.noi_dung_chuyen_khoan,
            "OCR-DEPOSIT-INCOMPLETE-001", False,
        )
        self.assertEqual(
            assess_and_confirm_deposit(
                actor=self.user, payment_id=payment.pk, evidence_id=evidence.pk, uploaded=upload(),
            ),
            "not_completed",
        )

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_deposit_receipt_without_transaction_reference_is_rejected(self, read_receipt):
        _booking, payment, evidence = self.prepared_attempt()
        read_receipt.return_value = ReceiptFacts(
            int(payment.so_tien), payment.noi_dung_chuyen_khoan, None, True,
        )
        self.assertEqual(
            assess_and_confirm_deposit(
                actor=self.user, payment_id=payment.pk, evidence_id=evidence.pk, uploaded=upload(),
            ),
            "missing_transaction",
        )

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_confirmed_deposit_hides_stale_duplicate_reconciliation_error(self, read_receipt):
        booking, payment, evidence = self.prepared_attempt()
        read_receipt.return_value = ReceiptFacts(
            int(payment.so_tien), payment.noi_dung_chuyen_khoan, "OCR-DEPOSIT-CLEAN-001", True,
        )
        assess_and_confirm_deposit(
            actor=self.user, payment_id=payment.pk, evidence_id=evidence.pk, uploaded=upload(),
        )
        confirm_deposit(
            actor=self.admin, payment_id=payment.pk, actual_amount=payment.so_tien,
            actual_received_at=timezone.now(), confirmed_bank_reference="OCR-DEPOSIT-CLEAN-001",
        )
        response = self.client.post(
            reverse("thanh_toan_coc_cua_toi", args=[booking.pk]), {"action": "report"},
        )
        self.assertContains(response, "Đã ghi nhận thanh toán")
        self.assertNotContains(response, "Yêu cầu đối soát cọc đã được gửi trước đó.")
        self.assertNotContains(response, 'name="anh_chung_tu"')

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_reference_format_variant_confirms_the_evidence_owning_attempt(self, read_receipt):
        _booking, payment, evidence = self.prepared_attempt()
        read_receipt.return_value = ReceiptFacts(
            int(payment.so_tien), payment.noi_dung_chuyen_khoan.lower().replace(" ", "-"), "OCR-DEPOSIT-FORMAT-001", True,
        )
        result = assess_and_confirm_deposit(
            actor=self.user, payment_id=payment.pk, evidence_id=evidence.pk, uploaded=upload(),
        )
        self.assertEqual(result.pk, payment.pk)

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_false_reference_rejection_can_reprocess_the_same_evidence(self, read_receipt):
        _booking, payment, evidence = self.prepared_attempt()
        read_receipt.return_value = ReceiptFacts(
            int(payment.so_tien), "NDT WRONG-REFERENCE", "OCR-DEPOSIT-REPROCESS-001", True,
        )
        self.assertEqual(
            assess_and_confirm_deposit(
                actor=self.user, payment_id=payment.pk, evidence_id=evidence.pk, uploaded=upload(),
            ),
            "wrong_reference",
        )
        read_receipt.return_value = ReceiptFacts(
            int(payment.so_tien), payment.noi_dung_chuyen_khoan.lower(), "OCR-DEPOSIT-REPROCESS-001", True,
        )
        result = reassess_rejected_deposit_evidence(
            actor=self.user, payment_id=payment.pk, evidence_id=evidence.pk,
        )
        payment.refresh_from_db(); evidence.refresh_from_db()
        self.assertEqual(result.pk, payment.pk)
        self.assertEqual(payment.trang_thai, "cho_xac_nhan")
        self.assertEqual(evidence.trang_thai, "cho_doi_soat")

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_false_amount_rejection_can_reprocess_the_same_evidence(self, read_receipt):
        booking, payment, evidence = self.prepared_attempt()
        read_receipt.return_value = ReceiptFacts(
            int(payment.so_tien) + 1, payment.noi_dung_chuyen_khoan,
            "OCR-DEPOSIT-REPROCESS-AMOUNT-001", True,
        )
        self.assertEqual(
            assess_and_confirm_deposit(
                actor=self.user, payment_id=payment.pk,
                evidence_id=evidence.pk, uploaded=upload(),
            ),
            "wrong_amount",
        )
        read_receipt.return_value = ReceiptFacts(
            int(payment.so_tien), payment.noi_dung_chuyen_khoan,
            "OCR-DEPOSIT-REPROCESS-AMOUNT-001", True,
        )
        url = reverse("thanh_toan_coc_cua_toi", args=[booking.pk])
        page = self.client.get(url)
        self.assertContains(page, "Kiểm tra lại chứng từ đã gửi")
        self.assertNotContains(page, 'name="anh_chung_tu"')
        response = self.client.post(url, {"action": "reassess"})
        self.assertRedirects(response, url, fetch_redirect_response=False)
        payment.refresh_from_db()
        evidence.refresh_from_db()
        self.assertEqual(payment.trang_thai, "cho_xac_nhan")
        self.assertEqual(evidence.trang_thai, "cho_doi_soat")

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_tenant_page_persists_pending_review_after_reload(self, read_receipt):
        booking, payment = self.new_booking()
        read_receipt.return_value = ReceiptFacts(
            int(payment.so_tien), payment.noi_dung_chuyen_khoan, "OCR-DEPOSIT-UI-001", True,
        )
        url = reverse("thanh_toan_coc_cua_toi", args=[booking.pk])
        response = self.client.post(url, {"action": "report", "anh_chung_tu": upload()})
        self.assertRedirects(response, url, fetch_redirect_response=False)
        payment.refresh_from_db()
        self.assertEqual(payment.trang_thai, "cho_xac_nhan")
        response = self.client.get(url)
        self.assertContains(response, "Đang chờ đối soát")
        self.assertNotContains(response, "Đã ghi nhận thanh toán")
        self.assertNotContains(response, 'name="anh_chung_tu"')

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_admin_handoff_for_ocr_deposit_requires_reconciliation_before_contract(self, read_receipt):
        booking, payment, evidence = self.prepared_attempt()
        read_receipt.return_value = ReceiptFacts(
            int(payment.so_tien), payment.noi_dung_chuyen_khoan, "OCR-DEPOSIT-ADMIN-001", True,
        )
        assess_and_confirm_deposit(
            actor=self.user, payment_id=payment.pk, evidence_id=evidence.pk, uploaded=upload(),
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse("chi_tiet_dat_phong", args=[booking.pk]))
        self.assertContains(response, "Chờ đối soát tiền cọc")
        self.assertNotContains(response, "Xác nhận tự động")
        self.assertContains(response, "deposit-actual-amount")


class CrossFlowTransactionClaimTests(Phase5BookingFixture):
    def _invoice(self, month, color):
        invoice = HoaDon.objects.create(
            hop_dong=self.contract(), thang=month, nam=2031,
            tien_phong=Decimal("10000"),
            han_thanh_toan=timezone.localdate() + timedelta(days=4),
            trang_thai="chua_thanh_toan",
        )
        evidence = chung_tu_thanh_toan.create_for_invoice(
            actor=self.user, invoice=invoice,
            uploaded=upload(color, f"invoice-{month}.png"),
        )
        return invoice, evidence

    def _manual_invoice(self, month, color, reference):
        invoice, evidence = self._invoice(month, color)
        invoice.trang_thai = "cho_xac_nhan"
        invoice.phuong_thuc = "chuyen_khoan"
        invoice.save(update_fields=["trang_thai", "phuong_thuc", "ngay_cap_nhat"])
        return settle_verified_invoice_payment(
            invoice_id=invoice.pk,
            amount=invoice.con_no,
            transaction_reference=reference,
            actor=self.admin,
            expected_attempt_id=evidence.pk,
        )

    def _manual_deposit(self, color, reference):
        _booking, payment = self.new_booking()
        chung_tu_thanh_toan.create_for_deposit(
            actor=self.user, payment=payment,
            uploaded=upload(color, "deposit-manual.png"),
        )
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction="TENANT-CLAIM")
        payment.refresh_from_db()
        return confirm_deposit(
            actor=self.admin,
            payment_id=payment.pk,
            actual_amount=payment.so_tien,
            actual_received_at=payment.thoi_diem_user_bao_da_thanh_toan,
            confirmed_bank_reference=reference,
        )

    def _ocr_deposit(self, color, reference):
        _booking, payment = self.new_booking()
        evidence = chung_tu_thanh_toan.create_for_deposit(
            actor=self.user, payment=payment,
            uploaded=upload(color, "deposit-ocr.png"),
        )
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction="TENANT-OCR")
        with patch(
            "core.dich_vu.xac_minh_chung_tu_ocr.read_receipt",
            return_value=ReceiptFacts(
                int(payment.so_tien), payment.noi_dung_chuyen_khoan,
                reference, True,
            ),
        ):
            return assess_and_confirm_deposit(
                actor=self.user, payment_id=payment.pk,
                evidence_id=evidence.pk,
                uploaded=upload(color, "deposit-ocr.png"),
            )

    @override_settings(DEBUG=True, PAYMENT_THOUSAND_MODE=False)
    def test_existing_deposit_claim_cannot_be_reused_to_settle_an_invoice(self):
        self._manual_deposit("red", "CROSS-MANUAL-DEPOSIT-1")
        invoice, evidence = self._invoice(1, "blue")
        facts = ReceiptFacts(
            10000, payment_reference(invoice), "CROSS-MANUAL-DEPOSIT-1", True,
        )
        with patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt", return_value=facts):
            result = assess_and_settle(invoice=invoice, evidence=evidence, uploaded=upload("blue"))
        invoice.refresh_from_db()
        evidence.refresh_from_db()
        self.assertEqual(result, "reference_review_pending")
        self.assertEqual(invoice.trang_thai, "cho_xac_nhan")
        self.assertEqual(evidence.trang_thai, "cho_doi_soat")
        with self.assertRaises(ValidationError):
            settle_verified_invoice_payment(
                invoice_id=invoice.pk, amount=invoice.con_no, transaction_reference=facts.transaction_reference,
                actor=self.admin, expected_attempt_id=evidence.pk,
            )
        self.assertEqual(ClaimGiaoDichNganHang.objects.filter(ma_giao_dich_chuan=facts.transaction_reference).count(), 1)
        self.assertFalse(LichSuThanhToan.objects.filter(hoa_don=invoice).exists())

    def test_unverified_deposit_does_not_block_verified_invoice_with_same_transaction(self):
        payment = self._ocr_deposit("green", "CROSS-OCR-DEPOSIT-1")
        self.assertEqual(payment.trang_thai, "cho_xac_nhan")
        self.assertFalse(ClaimGiaoDichNganHang.objects.exists())
        self._manual_invoice(2, "yellow", "cross-ocr-deposit-1")
        self.assertEqual(LichSuThanhToan.objects.count(), 1)
        self.assertEqual(ClaimGiaoDichNganHang.objects.count(), 1)

    def test_different_images_with_same_manual_transaction_are_blocked(self):
        self._manual_invoice(3, "red", "MANUAL-INVOICE-SAME-1")
        with self.assertRaises(ValidationError):
            self._manual_invoice(4, "blue", "manual-invoice-same-1")
        self.assertEqual(LichSuThanhToan.objects.count(), 1)

    def test_same_image_with_different_transaction_is_blocked(self):
        self._manual_invoice(5, "purple", "HASH-CLAIM-1")
        with self.assertRaises(ValidationError):
            self._manual_invoice(6, "purple", "HASH-CLAIM-2")
        self.assertEqual(LichSuThanhToan.objects.count(), 1)

    def test_different_image_and_transaction_are_allowed(self):
        self._manual_invoice(7, "orange", "VALID-CLAIM-1")
        self._manual_invoice(8, "cyan", "VALID-CLAIM-2")
        self.assertEqual(LichSuThanhToan.objects.count(), 2)
        self.assertEqual(ClaimGiaoDichNganHang.objects.count(), 2)


class CrossFlowTransactionClaimRaceTests(TransactionTestCase):
    reset_sequences = True

    def test_concurrent_claims_have_exactly_one_winner(self):
        barrier = threading.Barrier(2, timeout=10)
        outcomes = []
        outcome_lock = threading.Lock()

        def worker(source):
            close_old_connections()
            try:
                barrier.wait()
                claim_transaction(reference="RACE-CROSS-FLOW-1", source=source)
                outcome = "accepted"
            except ValidationError:
                outcome = "duplicate"
            finally:
                close_old_connections()
            with outcome_lock:
                outcomes.append(outcome)

        threads = [
            threading.Thread(target=worker, args=(source,))
            for source in ("coc_manual", "hoa_don_manual")
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=15)

        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(sorted(outcomes), ["accepted", "duplicate"])
        self.assertEqual(ClaimGiaoDichNganHang.objects.count(), 1)
