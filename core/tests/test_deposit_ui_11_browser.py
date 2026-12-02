"""Isolated browser QA for the tenant deposit page only."""
from datetime import timedelta
from decimal import Decimal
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
from core.models import ChungTuThanhToan, CoSo, NguoiThue, Phong, ThanhToanCocDatPhong, ThongBao
from core.private_storage import private_payment_evidence_storage


class DepositUi11BrowserTests(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Deposit UI QA requires test_ndt_motel.")

    def setUp(self):
        self.private_directory = settings.BASE_DIR / ".test-media" / f"deposit-ui-{uuid4().hex}"
        self.private_directory.mkdir(parents=True)
        self.storage_state = dict(private_payment_evidence_storage.__dict__)
        private_payment_evidence_storage._location = str(self.private_directory)
        private_payment_evidence_storage.__dict__.pop("base_location", None)
        private_payment_evidence_storage.__dict__.pop("location", None)
        self.addCleanup(shutil.rmtree, self.private_directory, ignore_errors=True)
        self.user = User.objects.create_user("deposit-ui-tenant")
        self.admin = User.objects.create_user("deposit-ui-admin", is_staff=True)
        NguoiThue.objects.create(tai_khoan=self.user, ho_ten="Deposit UI Tenant", cccd="000000001011", so_dien_thoai="0900001011")
        facility = CoSo.objects.create(ten_co_so="Deposit UI QA", dia_chi="QA", quan="QA")
        room = Phong.objects.create(co_so=facility, so_phong="P205", gia_thue=Decimal("3000000"), dien_tich=25, so_nguoi_toi_da=2, tien_coc_mac_dinh=Decimal("600000"))
        self.booking = create_booking(actor=self.user, room_id=room.pk, checkin=timezone.localdate() + timedelta(days=2), months=6, people=1, companions=[], accept_terms=True)
        self.deposit = get_or_create_deposit(actor=self.user, booking_id=self.booking.pk)
        self.receipt = settings.BASE_DIR / ".test-media" / f"deposit-ui-{uuid4().hex}.png"
        self.receipt.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (640, 480), "white").save(self.receipt, format="PNG")
        self.addCleanup(self.receipt.unlink, missing_ok=True)

    def tearDown(self):
        private_payment_evidence_storage.__dict__.clear()
        private_payment_evidence_storage.__dict__.update(self.storage_state)
        super().tearDown()

    def test_deposit_page_at_all_viewports(self):
        output = Path(settings.BASE_DIR) / "logs" / "deposit_ui_11"
        output.mkdir(parents=True, exist_ok=True)
        client = Client()
        client.force_login(self.user)
        cookie = client.cookies[settings.SESSION_COOKIE_NAME].value
        errors, failures = [], []
        url = self.live_server_url + reverse("thanh_toan_coc_cua_toi", args=[self.booking.pk])
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True)
            try:
                for width, height in ((1440, 900), (1920, 1080), (390, 844)):
                    context = browser.new_context(viewport={"width": width, "height": height})
                    context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
                    context.grant_permissions(["clipboard-read", "clipboard-write"], origin=self.live_server_url)
                    page = context.new_page()
                    page.route("https://img.vietqr.io/**", lambda route: route.fulfill(status=200, content_type="image/png", body=self.receipt.read_bytes()))
                    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
                    page.on("requestfailed", lambda request: failures.append(request.url))
                    self.assertEqual(page.goto(url, wait_until="networkidle").status, 200)
                    self.assertTrue(page.get_by_role("heading", name="Phòng P205").is_visible())
                    self.assertTrue(page.locator("#deposit-qr-image").is_visible())
                    self.assertFalse(page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"))
                    page.screenshot(path=str(output / f"deposit_{width}x{height}.png"), full_page=True)
                    if width == 1440:
                        page.locator('[data-copy-target="deposit-account-number"]').click()
                        self.assertEqual(page.locator('[data-copy-target="deposit-account-number"]').locator("xpath=following-sibling::span").inner_text(), "Đã sao chép")
                        page.set_input_files("#deposit-evidence", str(self.receipt))
                        self.assertIn(self.receipt.name, page.locator("#deposit-evidence-name").inner_text())
                        self.assertTrue(page.locator("#deposit-evidence-preview").is_visible())
                        self.assertTrue(page.locator("#deposit-evidence-preview-image").get_attribute("src").startswith("blob:"))
                        self.assertTrue(page.get_by_role("button", name="Đổi ảnh").is_visible())
                        self.assertEqual(page.locator("#bank-reference").count(), 0)
                        page.screenshot(path=str(output / "deposit_1440_selected.png"), full_page=True)
                    if width == 390:
                        page.set_input_files("#deposit-evidence", str(self.receipt))
                        with page.expect_navigation(wait_until="networkidle"):
                            page.locator(".deposit-submit").click()
                    context.close()
            finally:
                browser.close()
        self.assertEqual(errors, [])
        self.assertEqual(failures, [])

    def test_deposit_status_states_hide_or_show_payment_actions(self):
        # Playwright owns an asyncio loop while this test switches fixtures;
        # Django's ORM remains synchronous in this isolated test process.
        os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"
        client = Client()
        client.force_login(self.user)
        cookie = client.cookies[settings.SESSION_COOKIE_NAME].value
        url = self.live_server_url + reverse("thanh_toan_coc_cua_toi", args=[self.booking.pk])

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True)
            try:
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
                page = context.new_page()
                page.route("https://img.vietqr.io/**", lambda route: route.fulfill(status=200, content_type="image/png", body=self.receipt.read_bytes()))

                page.goto(url, wait_until="networkidle")
                self.assertTrue(page.locator("#deposit-qr-image").is_visible())
                self.assertTrue(page.locator("#deposit-evidence").is_visible())

                ThanhToanCocDatPhong.objects.filter(pk=self.deposit.pk).update(
                    trang_thai="cho_xac_nhan", thoi_diem_user_bao_da_thanh_toan=timezone.now(),
                )
                page.reload(wait_until="networkidle")
                self.assertTrue(page.get_by_role("heading", name="Đã gửi chứng từ — Chờ quản lý đối soát").is_visible())
                self.assertNotIn("Giao dịch không khả dụng", page.locator("body").inner_text())
                self.assertEqual(page.locator("#deposit-qr-image, #deposit-evidence").count(), 0)

                ThanhToanCocDatPhong.objects.filter(pk=self.deposit.pk).update(
                    trang_thai="da_xac_nhan", nguon_xac_nhan="ocr_policy",
                    thoi_diem_xac_nhan=timezone.now(), so_tien_thuc_nhan=self.deposit.so_tien,
                )
                page.reload(wait_until="networkidle")
                self.assertTrue(page.get_by_role("heading", name="Đã xác nhận tiền cọc").is_visible())
                self.assertIn("Bạn không cần thực hiện thêm thao tác thanh toán", page.locator("body").inner_text())
                self.assertEqual(page.locator("#deposit-qr-image, #deposit-evidence").count(), 0)

                ThanhToanCocDatPhong.objects.filter(pk=self.deposit.pk).update(
                    nguon_xac_nhan="admin_manual", thoi_diem_xac_nhan=timezone.now(),
                    thoi_diem_admin_xac_nhan=timezone.now(),
                )
                page.reload(wait_until="networkidle")
                self.assertTrue(page.get_by_role("heading", name="Đã xác nhận tiền cọc").is_visible())
                self.assertEqual(page.locator("#deposit-qr-image, #deposit-evidence").count(), 0)

                ThanhToanCocDatPhong.objects.filter(pk=self.deposit.pk).update(
                    trang_thai="tu_choi", nguon_xac_nhan="", thoi_diem_xac_nhan=None,
                    so_tien_thuc_nhan=None, active_slot=None,
                    ly_do_tu_choi="Ảnh chưa đọc được đầy đủ thông tin.",
                )
                page.reload(wait_until="networkidle")
                self.assertTrue(page.get_by_role("heading", name="Chứng từ chưa được chấp nhận").is_visible())
                self.assertTrue(page.get_by_role("button", name="Thử thanh toán lại").is_visible())
                self.assertEqual(page.locator("#deposit-qr-image, #deposit-evidence").count(), 0)
                context.close()
            finally:
                browser.close()

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    def test_ocr_confirmed_tenant_to_admin_notification_handoff(self, read_receipt):
        os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"
        read_receipt.return_value = ReceiptFacts(
            int(self.deposit.so_tien), self.deposit.noi_dung_chuyen_khoan,
            "DEPOSIT-UI-OCR-001", True,
        )
        tenant_client, admin_client = Client(), Client()
        tenant_client.force_login(self.user)
        admin_client.force_login(self.admin)
        tenant_cookie = tenant_client.cookies[settings.SESSION_COOKIE_NAME].value
        admin_cookie = admin_client.cookies[settings.SESSION_COOKIE_NAME].value
        deposit_url = self.live_server_url + reverse("thanh_toan_coc_cua_toi", args=[self.booking.pk])

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True)
            try:
                tenant_context = browser.new_context(viewport={"width": 1440, "height": 900})
                tenant_context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": tenant_cookie, "url": self.live_server_url}])
                tenant_page = tenant_context.new_page()
                tenant_page.route("https://img.vietqr.io/**", lambda route: route.fulfill(status=200, content_type="image/png", body=self.receipt.read_bytes()))
                tenant_page.goto(deposit_url, wait_until="networkidle")
                tenant_page.locator("#deposit-evidence").set_input_files(str(self.receipt))
                with tenant_page.expect_navigation(wait_until="networkidle"):
                    tenant_page.locator(".deposit-submit").click()
                self.assertTrue(tenant_page.get_by_role("heading", name="Đã xác nhận tiền cọc").is_visible())
                self.assertIn("Chờ xử lý hợp đồng", tenant_page.locator(".deposit-steps").inner_text())
                self.assertEqual(tenant_page.locator("#deposit-qr-image, #deposit-evidence").count(), 0)

                notice = ThongBao.objects.get(
                    nguoi_nhan_user=self.admin,
                    ma_tham_chieu=f"BOOKING:{self.booking.pk}:DEPOSIT_OCR_ACCEPTED:{self.deposit.pk}:{self.admin.pk}",
                )
                admin_context = browser.new_context(viewport={"width": 1440, "height": 900})
                admin_context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
                admin_page = admin_context.new_page()
                admin_page.goto(self.live_server_url + reverse("thong_bao_admin"), wait_until="networkidle")
                with admin_page.expect_navigation(wait_until="networkidle"):
                    admin_page.locator(f'a.notification-inbox-link[href="{reverse("chi_tiet_thong_bao_admin", args=[notice.pk])}"]').click()
                with admin_page.expect_navigation(wait_until="networkidle"):
                    admin_page.get_by_role("link", name="Mở nội dung liên quan").click()
                self.assertEqual(admin_page.url, self.live_server_url + reverse("chi_tiet_dat_phong", args=[self.booking.pk]))
                self.assertTrue(admin_page.get_by_role("heading", name="Tiền cọc đã được xác nhận").is_visible())
                self.assertIn("Xác nhận tự động", admin_page.locator("body").inner_text())
                self.assertTrue(admin_page.get_by_role("button", name="Tạo hợp đồng").is_visible())
                self.assertEqual(admin_page.locator("#deposit-actual-amount").count(), 0)
                self.assertNotIn("Tiền cọc thực nhận", admin_page.locator("body").inner_text())
                tenant_context.close()
                admin_context.close()
            finally:
                browser.close()

    def test_admin_manual_pending_and_confirmed_deposit_ui(self):
        os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"
        ChungTuThanhToan.objects.create(
            giao_dich_coc=self.deposit, nguoi_tai_len=self.user,
            anh="payment_evidence/admin-ui-manual.png", mime_type="image/png",
            ma_doi_chieu=self.deposit.ma_tham_chieu,
        )
        ThanhToanCocDatPhong.objects.filter(pk=self.deposit.pk).update(
            trang_thai="cho_xac_nhan", thoi_diem_user_bao_da_thanh_toan=timezone.now(),
        )
        client = Client()
        client.force_login(self.admin)
        cookie = client.cookies[settings.SESSION_COOKIE_NAME].value
        detail_url = self.live_server_url + reverse("chi_tiet_dat_phong", args=[self.booking.pk])

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True)
            try:
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
                page = context.new_page()
                page.goto(detail_url, wait_until="networkidle")
                self.assertTrue(page.get_by_role("heading", name="Chờ đối soát tiền cọc").is_visible())
                self.assertTrue(page.get_by_role("button", name="Xác nhận đã nhận cọc").is_visible())
                self.assertTrue(page.get_by_role("link", name="Mở chứng từ đã gửi").is_visible())
                self.assertTrue(page.locator("#deposit-actual-amount").is_visible())

                accepted_at = timezone.now()
                ThanhToanCocDatPhong.objects.filter(pk=self.deposit.pk).update(
                    trang_thai="da_xac_nhan", nguon_xac_nhan="admin_manual",
                    thoi_diem_xac_nhan=accepted_at, thoi_diem_admin_xac_nhan=accepted_at,
                    so_tien_thuc_nhan=self.deposit.so_tien,
                )
                page.reload(wait_until="networkidle")
                self.assertTrue(page.get_by_role("heading", name="Tiền cọc đã được xác nhận").is_visible())
                self.assertIn("Quản lý xác nhận", page.locator("body").inner_text())
                self.assertTrue(page.get_by_role("button", name="Tạo hợp đồng").is_visible())
                self.assertEqual(page.locator("#deposit-actual-amount").count(), 0)
                context.close()
            finally:
                browser.close()
