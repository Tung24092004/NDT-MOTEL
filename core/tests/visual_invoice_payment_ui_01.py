"""Focused Chrome QA for the tenant invoice payment page only."""
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import gettempdir
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, HoaDon, HopDong, NguoiThue, Phong


class InvoicePaymentUI01BrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Invoice payment UI QA requires test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        self.user = User.objects.create_user("payment-ui-tenant")
        tenant = NguoiThue.objects.create(
            tai_khoan=self.user, ho_ten="Nguyen Minh Anh",
            cccd="000000009901", so_dien_thoai="0900009901",
        )
        facility = CoSo.objects.create(
            ten_co_so="NDT Motel Hoa Xuan", dia_chi="Da Nang", quan="Cam Le",
        )
        room = Phong.objects.create(
            co_so=facility, so_phong="P205", gia_thue=Decimal("5000"),
            dien_tich=Decimal("25"), so_nguoi_toi_da=2,
            tien_coc_mac_dinh=Decimal("1000"), trang_thai="dang_thue",
        )
        booking = DatPhong.objects.create(
            nguoi_thue=tenant, phong=room,
            ngay_nhan_phong=today - timedelta(days=60),
            ngay_tra_du_kien=today + timedelta(days=300),
            so_thang_thue=12, so_nguoi_o=1, trang_thai="da_duyet",
        )
        contract = HopDong.objects.create(
            dat_phong=booking, so_hop_dong="HD-P205-2026",
            ngay_bat_dau=today - timedelta(days=60),
            ngay_ket_thuc=today + timedelta(days=300),
            tien_coc=Decimal("1000"), tien_thue_thang=Decimal("5000"),
            trang_thai="dang_hieu_luc",
        )
        self.invoice = HoaDon.objects.create(
            id=21, hop_dong=contract, thang=12, nam=2026,
            tien_phong=Decimal("5000"), tien_dien=Decimal("641"),
            han_thanh_toan=today + timedelta(days=10),
            trang_thai="chua_thanh_toan",
        )

    def session_cookie(self):
        client = Client()
        client.force_login(self.user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_desktop_and_mobile_payment_workspace(self):
        expected = "THANH TOAN HOA DON NDT MOTEL PHONG P205 12 2026 HD21"
        chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        desktop_shot = Path(gettempdir()) / "invoice_payment_ui_01_desktop.png"
        mobile_shot = Path(gettempdir()) / "invoice_payment_ui_01_mobile.png"
        console_errors = []
        session_cookie = self.session_cookie()

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(chrome), headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 1000})
            context.grant_permissions(["clipboard-read", "clipboard-write"], origin=self.live_server_url)
            context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": session_cookie,
                "url": self.live_server_url,
            }])
            page = context.new_page()
            page.route(
                "https://img.vietqr.io/**",
                lambda route: route.fulfill(
                    status=200, content_type="image/svg+xml",
                    body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="360"><rect width="100%" height="100%" fill="white"/></svg>',
                ),
            )
            page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
            page.on("pageerror", lambda error: console_errors.append(str(error)))

            response = page.goto(
                self.live_server_url + reverse("thanh_toan_hoa_don_cua_toi", args=[self.invoice.pk]),
                wait_until="networkidle",
            )
            self.assertEqual(response.status, 200)
            boxes = page.locator(".payment-column").evaluate_all(
                "nodes => nodes.map(node => { const r = node.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; })"
            )
            self.assertEqual(len(boxes), 2)
            self.assertAlmostEqual(boxes[0]["width"] / (boxes[0]["width"] + boxes[1]["width"]), .62, delta=.02)
            self.assertLessEqual(abs(boxes[0]["height"] - boxes[1]["height"]), 1)
            self.assertFalse(page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"))
            self.assertIn(expected, page.locator(".transfer-content").inner_text())

            qr_query = parse_qs(urlparse(page.locator(".qr-image").get_attribute("src")).query)
            self.assertEqual(qr_query["amount"], ["5641"])
            self.assertEqual(qr_query["addInfo"], [expected])
            page.locator(".transfer-content .copy-button").click()
            self.assertEqual(page.evaluate("navigator.clipboard.readText()"), expected)
            page.locator("#invoice-evidence").set_input_files({
                "name": "receipt.png", "mimeType": "image/png", "buffer": b"receipt",
            })
            self.assertEqual(page.locator("#invoice-evidence-name").inner_text(), "receipt.png")
            self.assertTrue(page.locator("#payment-submit").is_disabled())
            page.locator("#payment-confirm").check()
            self.assertTrue(page.locator("#payment-submit").is_enabled())
            page.screenshot(path=str(desktop_shot), full_page=True)

            page.set_viewport_size({"width": 390, "height": 844})
            page.reload(wait_until="networkidle")
            mobile_boxes = page.locator(".payment-column").evaluate_all(
                "nodes => nodes.map(node => { const r = node.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; })"
            )
            self.assertGreater(mobile_boxes[1]["y"], mobile_boxes[0]["y"] + mobile_boxes[0]["height"] - 1)
            self.assertAlmostEqual(mobile_boxes[0]["x"], mobile_boxes[1]["x"], delta=1)
            self.assertFalse(page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"))
            page.screenshot(path=str(mobile_shot), full_page=True)
            context.close()
            browser.close()

        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.tong_tien, Decimal("5641"))
        self.assertEqual(self.invoice.trang_thai, "chua_thanh_toan")
        self.assertEqual(console_errors, [])

