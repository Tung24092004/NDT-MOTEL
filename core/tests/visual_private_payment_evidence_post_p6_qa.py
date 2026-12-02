"""Minimal browser QA for private payment evidence; uses only test_ndt_motel."""
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
import os
from pathlib import Path
import shutil
from unittest.mock import patch
from uuid import uuid4

from PIL import Image
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.dich_vu.dat_phong import create_booking
from core.dich_vu.tien_coc import get_or_create_deposit
from core.dich_vu.ocr_chung_tu_thanh_toan import ReceiptFacts
from core.models import ChungTuThanhToan, CoSo, HoaDon, HopDong, NguoiThue, Phong
from core.private_storage import private_payment_evidence_storage


class PrivatePaymentEvidenceBrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Private evidence browser QA requires test_ndt_motel.")

    def setUp(self):
        self.private_directory = settings.BASE_DIR / ".test-media" / f"private-evidence-{uuid4().hex}"
        self.private_directory.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.private_directory, ignore_errors=True)
        self.storage_state = dict(private_payment_evidence_storage.__dict__)
        private_payment_evidence_storage._location = str(self.private_directory)
        private_payment_evidence_storage.__dict__.pop("base_location", None)
        private_payment_evidence_storage.__dict__.pop("location", None)

        today = timezone.localdate()
        self.admin = User.objects.create_user("evidence-admin", is_staff=True)
        self.user = User.objects.create_user("evidence-tenant")
        self.other_user = User.objects.create_user("evidence-other")
        tenant = NguoiThue.objects.create(
            tai_khoan=self.user, ho_ten="Nguyễn Minh Anh", cccd="000000009901",
            so_dien_thoai="0900009901",
        )
        NguoiThue.objects.create(
            tai_khoan=self.other_user, ho_ten="Trần Khách Khác", cccd="000000009902",
            so_dien_thoai="0900009902",
        )
        facility = CoSo.objects.create(ten_co_so="NDT Motel QA", dia_chi="Đà Nẵng", quan="Cẩm Lệ")
        deposit_room = Phong.objects.create(
            co_so=facility, so_phong="E401", gia_thue=Decimal("3000000"), dien_tich=25,
            so_nguoi_toi_da=2, tien_coc_mac_dinh=Decimal("600000"),
        )
        self.booking = create_booking(
            actor=self.user, room_id=deposit_room.pk, checkin=today + timedelta(days=2),
            months=6, people=1, companions=[], accept_terms=True,
        )
        self.deposit = get_or_create_deposit(actor=self.user, booking_id=self.booking.pk)

        invoice_room = Phong.objects.create(
            co_so=facility, so_phong="E402", gia_thue=Decimal("3200000"), dien_tich=27,
            so_nguoi_toi_da=2, tien_coc_mac_dinh=Decimal("600000"), trang_thai="dang_thue",
        )
        invoice_booking = self.booking.__class__.objects.create(
            nguoi_thue=tenant, phong=invoice_room, ngay_nhan_phong=today - timedelta(days=30),
            ngay_tra_du_kien=today + timedelta(days=300), so_thang_thue=12,
            gia_thue_thang_tai_thoi_diem_dat=Decimal("3200000"), tien_coc_du_kien=Decimal("600000"),
            da_dong_y_dieu_khoan=True, thoi_diem_dong_y_dieu_khoan=timezone.now(),
            noi_dung_dieu_khoan_snapshot="QA", ty_le_hoan_coc_snapshot=Decimal("50"),
            trang_thai="da_duyet",
        )
        contract = HopDong.objects.create(
            dat_phong=invoice_booking, so_hop_dong="HD-EVIDENCE-QA",
            ngay_bat_dau=today - timedelta(days=30), ngay_ket_thuc=today + timedelta(days=300),
            tien_thue_thang=Decimal("3200000"), trang_thai="dang_hieu_luc",
        )
        self.invoice = HoaDon.objects.create(
            hop_dong=contract, thang=10, nam=2026, tien_phong=Decimal("3200000"),
            tien_dien=Decimal("210000"), tien_nuoc=Decimal("30000"),
            han_thanh_toan=today + timedelta(days=10),
        )
        self.receipt_directory = settings.BASE_DIR / ".test-media" / f"private-receipt-{uuid4().hex}"
        self.receipt_directory.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.receipt_directory, ignore_errors=True)
        self.receipt = self.receipt_directory / "chung-tu-qa.png"
        Image.new("RGB", (640, 480), "white").save(self.receipt, format="PNG")
        self.invoice_receipt = self.receipt_directory / "hoa-don-qa.png"
        Image.new("RGB", (640, 480), "lightgray").save(self.invoice_receipt, format="PNG")

    def tearDown(self):
        private_payment_evidence_storage.__dict__.clear()
        private_payment_evidence_storage.__dict__.update(self.storage_state)
        shutil.rmtree(self.receipt_directory, ignore_errors=True)
        shutil.rmtree(self.private_directory, ignore_errors=True)
        super().tearDown()

    def cookie(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_private_evidence_flows(self, read_receipt):
        read_receipt.side_effect = [
            ReceiptFacts(
                int(self.deposit.so_tien), self.deposit.noi_dung_chuyen_khoan,
                "OCR-BROWSER-DEPOSIT-01", True,
            ),
            ReceiptFacts(
                int(self.invoice.tong_tien), f"NDTMOTEL-HD{self.invoice.pk}-1026",
                "OCR-BROWSER-INVOICE-01", True,
            ),
        ]
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / "post_p6_private_payment_evidence_20261010" / "after"
        output.mkdir(parents=True, exist_ok=True)
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        console_errors, failed_requests = [], []
        tenant_cookie = self.cookie(self.user)
        admin_cookie = self.cookie(self.admin)
        other_cookie = self.cookie(self.other_user)
        qr_placeholder = self.receipt.read_bytes()

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)

            tenant_context = browser.new_context(viewport={"width": 1440, "height": 900})
            tenant_context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": tenant_cookie, "url": self.live_server_url}])
            page = tenant_context.new_page()
            page.route("https://img.vietqr.io/**", lambda route: route.fulfill(status=200, content_type="image/png", body=qr_placeholder))
            page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
            page.on("pageerror", lambda error: console_errors.append(str(error)))
            page.on("requestfailed", lambda request: failed_requests.append(request.url))
            self.assertEqual(page.goto(self.live_server_url + reverse("thanh_toan_coc_cua_toi", args=[self.booking.pk]), wait_until="networkidle").status, 200)
            page.set_input_files("#deposit-evidence", str(self.receipt))
            self.assertIn("chung-tu-qa.png", page.locator("#deposit-evidence-name").inner_text())
            page.screenshot(path=str(output / "after_deposit_selected_1440.png"), full_page=True)
            deposit_form = page.locator("form.deposit-report-form")
            self.assertEqual(deposit_form.count(), 1)
            with page.expect_navigation(wait_until="networkidle"):
                deposit_form.locator('button[type="submit"]').click()
            expected_url = self.live_server_url + reverse("thanh_toan_coc_cua_toi", args=[self.booking.pk])
            feedback = page.locator('[role="alert"], .booking-feedback--danger').all_inner_texts()
            self.assertEqual(
                page.url,
                expected_url,
                f"Deposit report redirect mismatch: actual={page.url!r}; feedback={feedback!r}",
            )
            self.assertIn("Đã xác nhận tiền cọc", page.locator(".deposit-steps").inner_text())
            self.assertNotIn("Chờ xác nhận", page.locator(".deposit-steps").inner_text())
            self.assertFalse(page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"))

            page.set_viewport_size({"width": 390, "height": 844})
            self.assertEqual(page.goto(self.live_server_url + reverse("thanh_toan_hoa_don_cua_toi", args=[self.invoice.pk]), wait_until="networkidle").status, 200)
            page.set_input_files("#invoice-evidence", str(self.invoice_receipt))
            self.assertIn("hoa-don-qa.png", page.locator("#invoice-evidence-name").inner_text())
            page.screenshot(path=str(output / "after_invoice_selected_390.png"), full_page=True)
            page.check("#payment-confirm")
            invoice_evidence_form = page.locator('form:has(input[name="buoc"][value="xac_thuc"])')
            self.assertEqual(invoice_evidence_form.count(), 1)
            with page.expect_navigation(wait_until="networkidle"):
                invoice_evidence_form.locator("#payment-submit").click()
            self.assertTrue(page.url.endswith(reverse("chi_tiet_hoa_don_cua_toi", args=[self.invoice.pk])))
            self.assertFalse(page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"))
            tenant_context.close()

            admin_context = browser.new_context(viewport={"width": 1440, "height": 900})
            admin_context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
            admin_page = admin_context.new_page()
            admin_page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
            admin_page.on("pageerror", lambda error: console_errors.append(str(error)))
            admin_page.on("requestfailed", lambda request: failed_requests.append(request.url))
            self.assertEqual(admin_page.goto(self.live_server_url + reverse("chi_tiet_dat_phong", args=[self.booking.pk]), wait_until="networkidle").status, 200)
            # Playwright owns an event loop while this synchronous test runs.
            # This lookup only obtains the protected endpoint created by the UI flow.
            with patch.dict(os.environ, {"DJANGO_ALLOW_ASYNC_UNSAFE": "true"}):
                deposit_evidence = ChungTuThanhToan.objects.get(giao_dich_coc=self.deposit)
            deposit_image_url = reverse("anh_chung_tu_thanh_toan", args=[deposit_evidence.pk])
            image_response = admin_page.request.get(self.live_server_url + deposit_image_url)
            self.assertEqual(image_response.status, 200)
            self.assertEqual(image_response.headers["cache-control"], "private, no-store")
            admin_page.screenshot(path=str(output / "after_admin_deposit_1440.png"), full_page=True)
            admin_page.set_viewport_size({"width": 390, "height": 844})
            self.assertEqual(admin_page.goto(self.live_server_url + reverse("chi_tiet_hoa_don", args=[self.invoice.pk]), wait_until="networkidle").status, 200)
            with patch.dict(os.environ, {"DJANGO_ALLOW_ASYNC_UNSAFE": "true"}):
                invoice_evidence = ChungTuThanhToan.objects.get(hoa_don=self.invoice)
            invoice_image_url = reverse("anh_chung_tu_thanh_toan", args=[invoice_evidence.pk])
            image_response = admin_page.request.get(self.live_server_url + invoice_image_url)
            self.assertEqual(image_response.status, 200)
            admin_page.screenshot(path=str(output / "after_admin_invoice_390.png"), full_page=True)
            self.assertFalse(admin_page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"))

            other_context = browser.new_context()
            other_context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": other_cookie, "url": self.live_server_url}])
            other_page = other_context.new_page()
            self.assertEqual(other_page.goto(self.live_server_url + invoice_image_url).status, 404)
            self.assertNotIn("/media/", admin_page.content())
            other_context.close()
            admin_context.close()
            browser.close()

        self.deposit.refresh_from_db()
        self.invoice.refresh_from_db()
        deposit_evidence = ChungTuThanhToan.objects.get(giao_dich_coc=self.deposit)
        invoice_evidence = ChungTuThanhToan.objects.get(hoa_don=self.invoice)
        deposit_evidence.refresh_from_db()
        invoice_evidence.refresh_from_db()
        self.assertEqual(self.deposit.trang_thai, "da_xac_nhan")
        self.assertEqual(self.invoice.trang_thai, "da_thanh_toan")
        self.assertEqual(deposit_evidence.trang_thai, "da_chap_nhan")
        self.assertEqual(invoice_evidence.trang_thai, "da_chap_nhan")
        self.assertEqual(console_errors, [])
        self.assertEqual(failed_requests, [])
