"""Focused regression tests for the isolated invoice-payment demonstration."""
from decimal import Decimal
from io import BytesIO
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import HoaDon, LichSuThanhToan, ThanhToanHoaDonDemo
from core.private_storage import private_payment_demo_evidence_storage


def demo_image(color="white"):
    payload = BytesIO()
    Image.new("RGB", (30, 30), color).save(payload, format="PNG")
    return SimpleUploadedFile("demo.png", payload.getvalue(), content_type="image/png")


def ocr_fixture(amount="5.000.000", reference="7K5H2M8Q", blur=0):
    image = Image.new("RGB", (1400, 600), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 58)
    draw.text((100, 110), f"SO TIEN: {amount} VND", fill="black", font=font)
    draw.text((100, 290), f"MA DEMO: {reference}", fill="black", font=font)
    draw.text((100, 430), "GIAO DICH THANH CONG", fill="black", font=font)
    payload = BytesIO()
    (image.filter(ImageFilter.GaussianBlur(14)) if blur else image).save(payload, format="PNG")
    return SimpleUploadedFile("ocr-demo.png", payload.getvalue(), content_type="image/png")


@override_settings(
    PAYMENT_DEMO_MODE=True,
    DEBUG=True,
    PAYMENT_DEMO_TESSERACT_CMD=r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    BOOKING_DEPOSIT_BANK_CODE="TEST",
    BOOKING_DEPOSIT_BANK_ACCOUNT="123456789",
    BOOKING_DEPOSIT_ACCOUNT_NAME="NDT TEST",
)
@unittest.skip("Luồng demo đã được thay thế bởi thanh toán hóa đơn chính.")
class InvoicePaymentDemoTests(BusinessFixture):
    def invoice(self, month=9):
        return HoaDon.objects.create(
            hop_dong=self.contract(), thang=month, nam=2026,
            tien_phong=Decimal("5000000"), han_thanh_toan=self.today,
        )

    def url(self, invoice):
        return reverse("thanh_toan_hoa_don_cua_toi", args=[invoice.pk])

    def pending(self, invoice):
        self.client.force_login(self.user)
        response = self.client.get(self.url(invoice))
        self.assertEqual(response.status_code, 200)
        return ThanhToanHoaDonDemo.objects.get(hoa_don=invoice, trang_thai="cho_thuc_hien")

    def post_with_ocr(self, invoice, result, color="white"):
        with patch.object(private_payment_demo_evidence_storage, "save", side_effect=lambda name, content, max_length=None: name), \
             patch("core.dich_vu.thanh_toan_demo._ocr", return_value=result):
            return self.client.post(self.url(invoice), {"anh_chung_tu": demo_image(color)}, follow=True)

    def test_success_is_persistent_and_not_a_real_receipt(self):
        invoice = self.invoice()
        pending = self.pending(invoice)
        response = self.post_with_ocr(invoice, (int(pending.so_tien_ky_vong), pending.ma_tham_chieu))
        self.assertContains(response, "Thanh toán demo thành công")
        invoice.refresh_from_db()
        success = ThanhToanHoaDonDemo.objects.get(hoa_don=invoice, trang_thai="thanh_cong")
        self.assertEqual((invoice.trang_thai, invoice.da_thu, invoice.con_no), ("chua_thanh_toan", 0, Decimal("5000000")))
        self.assertFalse(LichSuThanhToan.objects.filter(hoa_don=invoice).exists())
        self.assertEqual(success.so_tien_ky_vong, Decimal("5000"))
        reload_response = self.client.get(self.url(invoice))
        self.assertContains(reload_response, "Thanh toán demo thành công")
        self.post_with_ocr(invoice, (5000000, pending.ma_tham_chieu))
        self.assertEqual(ThanhToanHoaDonDemo.objects.filter(hoa_don=invoice, trang_thai="thanh_cong").count(), 1)

    def test_wrong_amount_and_reference_are_rejected_as_history(self):
        invoice = self.invoice()
        pending = self.pending(invoice)
        response = self.post_with_ocr(invoice, (5001, pending.ma_tham_chieu))
        self.assertContains(response, "Số tiền trên ảnh không khớp")
        self.assertEqual(ThanhToanHoaDonDemo.objects.filter(hoa_don=invoice, ket_qua_kiem_tra="sai_so_tien").count(), 1)
        retry = ThanhToanHoaDonDemo.objects.get(hoa_don=invoice, trang_thai="cho_thuc_hien")
        response = self.post_with_ocr(invoice, (int(retry.so_tien_ky_vong), "7K5H2M8Q"), color="gray")
        self.assertContains(response, "Nội dung chuyển khoản không khớp")
        self.assertEqual(ThanhToanHoaDonDemo.objects.filter(hoa_don=invoice, ket_qua_kiem_tra="sai_ma_tham_chieu").count(), 1)
        self.assertNotEqual(retry.ma_tham_chieu, pending.ma_tham_chieu)

    def test_unreadable_and_missing_image_are_rejected(self):
        invoice = self.invoice()
        self.pending(invoice)
        response = self.post_with_ocr(invoice, (None, None))
        self.assertContains(response, "Không thể đọc thông tin trên ảnh")
        self.assertEqual(ThanhToanHoaDonDemo.objects.filter(hoa_don=invoice, ket_qua_kiem_tra="khong_doc_duoc").count(), 1)
        response = self.client.post(self.url(invoice), {}, follow=True)
        self.assertContains(response, "Ảnh không hợp lệ")
        self.assertEqual(ThanhToanHoaDonDemo.objects.filter(hoa_don=invoice, ket_qua_kiem_tra="anh_khong_hop_le").count(), 1)

    def test_same_image_cannot_be_reused_for_another_demo_attempt(self):
        first = self.invoice()
        first_pending = self.pending(first)
        self.post_with_ocr(first, (int(first_pending.so_tien_ky_vong), first_pending.ma_tham_chieu))
        second = HoaDon.objects.create(
            hop_dong=first.hop_dong, thang=10, nam=2026,
            tien_phong=Decimal("5000000"), han_thanh_toan=self.today,
        )
        self.pending(second)
        with patch.object(private_payment_demo_evidence_storage, "save", side_effect=lambda name, content, max_length=None: name), \
             patch("core.dich_vu.thanh_toan_demo._ocr", return_value=(5000, "UNUSED123")):
            response = self.client.post(self.url(second), {"anh_chung_tu": demo_image()}, follow=True)
        self.assertContains(response, "Ảnh này đã được dùng")
        self.assertEqual(ThanhToanHoaDonDemo.objects.filter(hoa_don=second, ket_qua_kiem_tra="anh_da_su_dung").count(), 1)

    def test_tenant_cannot_access_another_invoice(self):
        invoice = self.invoice()
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(self.url(invoice)).status_code, 404)
        self.assertEqual(self.client.post(self.url(invoice), {"anh_chung_tu": demo_image()}).status_code, 404)

    def test_invoice_list_detail_and_admin_show_demo_without_financial_status_change(self):
        invoice = self.invoice()
        pending = self.pending(invoice)
        self.post_with_ocr(invoice, (int(pending.so_tien_ky_vong), pending.ma_tham_chieu))
        self.assertContains(self.client.get(reverse("hoa_don_cua_toi")), "Mô phỏng thành công")
        self.assertContains(self.client.get(reverse("chi_tiet_hoa_don_cua_toi", args=[invoice.pk])), "Lịch sử kiểm tra demo")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("quan_ly_hoa_don")), "Mô phỏng thành công")
        self.assertContains(self.client.get(reverse("chi_tiet_hoa_don", args=[invoice.pk])), "Lịch sử thanh toán mô phỏng")

    def test_local_tesseract_reads_clear_fixture_and_rejects_blur(self):
        from core.dich_vu.thanh_toan_demo import _ocr
        self.assertEqual(_ocr(ocr_fixture()), (5000000, "7K5H2M8Q"))
        self.assertEqual(_ocr(ocr_fixture(blur=14)), (None, None))

    def test_demo_amount_reference_and_vietqr_are_stable(self):
        invoice = HoaDon.objects.create(
            hop_dong=self.contract(), thang=11, nam=2026,
            tien_phong=Decimal("6995000"), han_thanh_toan=self.today,
        )
        pending = self.pending(invoice)
        response = self.client.get(self.url(invoice))
        self.assertEqual(pending.so_tien_ky_vong, Decimal("6995"))
        self.assertRegex(pending.ma_tham_chieu, rf"^HD{invoice.pk}[A-Z0-9]+$")
        self.assertLessEqual(len(pending.ma_tham_chieu), 8)
        query = parse_qs(urlparse(response.context["qr_url"]).query)
        self.assertEqual(query["amount"], ["6995"])
        self.assertEqual(query["addInfo"], [pending.ma_tham_chieu])
        self.assertNotIn(str(invoice.tong_tien), response.context["qr_url"])
        invoice.refresh_from_db()
        self.assertEqual(invoice.tong_tien, Decimal("6995000"))
        invoice.tien_phong = Decimal("6995501")
        from core.dich_vu.thanh_toan_demo import demo_amount
        self.assertEqual(demo_amount(invoice), Decimal("6996"))

    def test_ocr_rejects_a_screen_that_only_prepares_a_transfer(self):
        from core.dich_vu.thanh_toan_demo import _ocr
        image = Image.new("RGB", (1400, 600), "white")
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 58)
        draw.text((100, 110), "SO TIEN: 5.000 VND", fill="black", font=font)
        draw.text((100, 290), "MA DEMO: HD18A7K2", fill="black", font=font)
        draw.text((100, 430), "NHAP NOI DUNG CHUYEN KHOAN", fill="black", font=font)
        payload = BytesIO(); image.save(payload, format="PNG")
        uploaded = SimpleUploadedFile("preparing.png", payload.getvalue(), content_type="image/png")
        self.assertEqual(_ocr(uploaded), (None, None))

    def test_legacy_eight_character_reference_remains_accepted(self):
        invoice = self.invoice()
        legacy = ThanhToanHoaDonDemo.objects.create(
            hoa_don=invoice, nguoi_thue=self.tenant, so_lan=1,
            so_tien_ky_vong=Decimal("5000"), ma_tham_chieu="7K5H2M8Q",
        )
        self.client.force_login(self.user)
        response = self.post_with_ocr(invoice, (5000, legacy.ma_tham_chieu))
        self.assertContains(response, "Thanh toán demo thành công")
        legacy.refresh_from_db()
        self.assertEqual(legacy.trang_thai, "thanh_cong")

    @override_settings(PAYMENT_DEMO_MODE=False)
    def test_demo_disabled_keeps_real_payment_flow(self):
        invoice = self.invoice()
        self.client.force_login(self.user)
        response = self.client.get(self.url(invoice))
        self.assertContains(response, "Chọn phương thức thanh toán")
        self.assertFalse(ThanhToanHoaDonDemo.objects.filter(hoa_don=invoice).exists())

    @override_settings(
        BOOKING_DEPOSIT_BANK_CODE="",
        BOOKING_DEPOSIT_BANK_ACCOUNT="",
        BOOKING_DEPOSIT_ACCOUNT_NAME="",
    )
    def test_demo_fails_closed_without_receiving_configuration(self):
        invoice = self.invoice()
        self.client.force_login(self.user)
        response = self.client.get(self.url(invoice))
        self.assertContains(response, "Không thể mở thanh toán mô phỏng")
        self.assertFalse(ThanhToanHoaDonDemo.objects.filter(hoa_don=invoice).exists())
