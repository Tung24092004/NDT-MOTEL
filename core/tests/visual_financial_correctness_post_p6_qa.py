"""Focused browser QA for POST-P6 financial correctness."""
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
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


class FinancialCorrectnessBrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Financial browser QA requires test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("financial-admin", is_staff=True)
        self.user = User.objects.create_user("financial-tenant")
        tenant = NguoiThue.objects.create(
            tai_khoan=self.user,
            ho_ten="Nguyễn Minh Anh",
            cccd="000000008801",
            so_dien_thoai="0900008801",
        )
        facility = CoSo.objects.create(ten_co_so="NDT Motel Hòa Xuân", dia_chi="Đà Nẵng", quan="Cẩm Lệ")
        self.room = Phong.objects.create(
            co_so=facility,
            so_phong="A3500",
            gia_thue=Decimal("3500000"),
            dien_tich=Decimal("30"),
            so_nguoi_toi_da=3,
            tien_dien_moi_so=Decimal("3500"),
            tien_nuoc_moi_khoi=Decimal("15000"),
            tien_coc_mac_dinh=Decimal("700000"),
            trang_thai="dang_thue",
        )
        booking = DatPhong.objects.create(
            nguoi_thue=tenant,
            phong=self.room,
            ngay_nhan_phong=today - timedelta(days=60),
            ngay_tra_du_kien=today + timedelta(days=300),
            so_thang_thue=12,
            so_nguoi_o=2,
            trang_thai="da_duyet",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="HD-FIN-3500",
            ngay_bat_dau=today - timedelta(days=60),
            ngay_ket_thuc=today + timedelta(days=300),
            tien_coc=Decimal("700000"),
            tien_thue_thang=Decimal("3500000"),
            trang_thai="dang_hieu_luc",
        )
        self.payment_invoice = HoaDon.objects.create(
            hop_dong=self.contract,
            thang=9,
            nam=2026,
            tien_phong=Decimal("3500000"),
            tien_dien=Decimal("350000"),
            chi_so_dien_cu=Decimal("100"),
            chi_so_dien_moi=Decimal("200"),
            don_gia_dien=Decimal("3500"),
            tien_nuoc=Decimal("30000"),
            han_thanh_toan=today + timedelta(days=10),
            trang_thai="chua_thanh_toan",
        )

    def cookie(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_financial_screens(self):
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / "post_p6_financial_correctness_20261010"
        output.mkdir(parents=True, exist_ok=True)
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        console_errors = []
        failed_requests = []
        admin_cookie = self.cookie(self.admin)
        tenant_cookie = self.cookie(self.user)

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)

            admin_context = browser.new_context(viewport={"width": 1440, "height": 900})
            admin_context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
            page = admin_context.new_page()
            page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
            page.on("pageerror", lambda error: console_errors.append(str(error)))
            page.on("requestfailed", lambda request: failed_requests.append(request.url))
            self.assertEqual(page.goto(self.live_server_url + reverse("tao_hoa_don"), wait_until="networkidle").status, 200)
            page.select_option("#hop_dong", str(self.contract.pk))
            self.assertEqual(page.input_value("#don_gia_dien"), "3500")
            page.fill("#chi_so_dien_cu", "100")
            page.fill("#chi_so_dien_moi", "200")
            self.assertEqual(page.input_value("#tien_dien_hien_thi"), "350.000đ")
            page.screenshot(path=str(output / "after_electricity_3500_1440.png"), full_page=True)
            page.click('button[type="submit"]')
            page.wait_for_load_state("networkidle")
            self.assertIn("/quan-ly-hoa-don/", page.url)
            self.assertIn("350.000 VNĐ", page.locator("body").inner_text())
            self.assertFalse(page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"))
            admin_context.close()

            tenant_context = browser.new_context(viewport={"width": 390, "height": 844})
            tenant_context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": tenant_cookie, "url": self.live_server_url}])
            page = tenant_context.new_page()
            page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
            page.on("pageerror", lambda error: console_errors.append(str(error)))
            page.on("requestfailed", lambda request: failed_requests.append(request.url))
            self.assertEqual(page.goto(self.live_server_url + reverse("chi_tiet_phong", args=[self.room.pk]), wait_until="networkidle").status, 200)
            self.assertIn("15.000 VNĐ/người/tháng", page.locator("body").inner_text())
            page.screenshot(path=str(output / "after_water_unit_390.png"), full_page=True)
            self.assertFalse(page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"))
            tenant_context.close()

            payment_context = browser.new_context(viewport={"width": 1440, "height": 900})
            payment_context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": tenant_cookie, "url": self.live_server_url}])
            page = payment_context.new_page()
            page.route("https://img.vietqr.io/**", lambda route: route.fulfill(status=200, content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="360"><rect width="100%" height="100%" fill="white"/></svg>'))
            page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
            page.on("pageerror", lambda error: console_errors.append(str(error)))
            page.on("requestfailed", lambda request: failed_requests.append(request.url))
            self.assertEqual(page.goto(self.live_server_url + reverse("thanh_toan_hoa_don_cua_toi", args=[self.payment_invoice.pk]), wait_until="networkidle").status, 200)
            page.check('input[name="phuong_thuc"][value="chuyen_khoan"]', force=True)
            page.click('button[type="submit"]')
            page.wait_for_load_state("networkidle")
            expected_reference = f"NDTMOTEL HD{self.payment_invoice.pk}"
            self.assertIn(expected_reference, page.locator("body").inner_text())
            query = parse_qs(urlparse(page.locator(".qr-image").get_attribute("src")).query)
            self.assertEqual(query["addInfo"], [expected_reference])
            page.screenshot(path=str(output / "after_invoice_qr_reference_1440.png"), full_page=True)
            self.assertFalse(page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"))
            payment_context.close()
            browser.close()

        created = HoaDon.objects.get(hop_dong=self.contract, thang=10, nam=2026)
        self.assertEqual(created.don_gia_dien, Decimal("3500"))
        self.assertEqual(created.tien_dien, Decimal("350000"))
        self.payment_invoice.refresh_from_db()
        self.assertEqual(self.payment_invoice.trang_thai, "chua_thanh_toan")
        self.assertEqual(console_errors, [])
        self.assertEqual(failed_requests, [])
