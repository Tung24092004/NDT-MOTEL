"""Browser smoke coverage for TENANT-ACCOUNT-01."""

from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client

from core.models import NguoiThue


class TenantAccount01BrowserTests(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not cls.live_server_url:
            raise RuntimeError("Tenant account browser test needs Django live server.")

    def setUp(self):
        self.user = User.objects.create_user("account-browser-user", password="Safe-pass-123")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.user,
            ho_ten="Người dùng tài khoản",
            cccd="012345678901",
            so_dien_thoai="0900123456",
            email="account-browser@example.test",
        )

    def _session_cookie(self):
        client = Client()
        client.force_login(self.user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _assert_no_horizontal_overflow(page):
        dimensions = page.evaluate(
            "() => ({ client: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth })"
        )
        assert dimensions["scroll"] <= dimensions["client"], dimensions

    def _assert_dialog_centered(self, panel, viewport):
        bounds = panel.bounding_box()
        self.assertIsNotNone(bounds)
        self.assertAlmostEqual(bounds["x"] + bounds["width"] / 2, viewport["width"] / 2, delta=2)
        self.assertAlmostEqual(bounds["y"] + bounds["height"] / 2, viewport["height"] / 2, delta=2)

    def test_tenant_account_navigation_and_responsive_layout(self):
        from playwright.sync_api import sync_playwright
        from playwright.sync_api import expect

        chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        if not chrome.exists():
            self.skipTest("Chrome is not installed for browser smoke coverage.")

        errors = []
        session_cookie = self._session_cookie()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(chrome), headless=True)
            for viewport in ({"width": 1440, "height": 900}, {"width": 390, "height": 844}):
                context = browser.new_context(viewport=viewport)
                context.add_cookies([{
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": session_cookie,
                    "url": self.live_server_url,
                }])
                page = context.new_page()
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(self.live_server_url + "/", wait_until="domcontentloaded")
                page.locator('.ndt-topbar-actions a[aria-label="Tài khoản"]').click()
                page.wait_for_url("**/tai-khoan/")

                self.assertTrue(page.get_by_role("heading", name="Tài khoản", exact=True).is_visible())
                self.assertEqual(page.locator(".tenant-navigation-shell").count(), 0)
                self.assertEqual(page.locator("nav.tenant-breadcrumb").count(), 1)
                self.assertEqual(page.locator(".tenant-breadcrumb ol").evaluate("node => getComputedStyle(node).display"), "flex")
                self.assertEqual(page.locator(".tenant-breadcrumb ol").evaluate("node => getComputedStyle(node).listStyleType"), "none")
                self.assertEqual(page.locator(".account-local-nav").count(), 0)
                self.assertEqual(page.get_by_text(self.tenant.cccd).count(), 0)
                self.assertEqual(page.locator(".account-service").count(), 10)
                if viewport["width"] > 1000:
                    last_service = page.locator(".account-group__items--services .account-service").last
                    bounds = last_service.bounding_box()
                    self.assertIsNotNone(bounds)
                    self.assertLessEqual(bounds["y"] + bounds["height"], viewport["height"])
                page.get_by_role("link", name="Giấy tờ tùy thân").click()
                self.assertTrue(page.locator("#giay-to").evaluate("node => node.open"))
                self._assert_no_horizontal_overflow(page)

                profile_link = page.locator('[data-account-panel="profile"]')
                profile_link.click()
                panel = page.get_by_role("dialog", name="Hồ sơ cá nhân")
                panel.locator("#ho_ten").wait_for()
                self._assert_dialog_centered(panel, viewport)
                self.assertEqual(urlsplit(page.url).path, "/tai-khoan/")
                self._assert_no_horizontal_overflow(page)

                new_name = f"Người dùng {viewport['width']}"
                panel.locator("#ho_ten").fill(new_name)
                panel.get_by_role("button", name="Lưu thay đổi").click()
                expect(page.locator("#account-name")).to_have_text(new_name)
                self.assertFalse(panel.is_visible())

                security_link = page.locator('[data-account-panel="security"]')
                security_link.click()
                panel = page.get_by_role("dialog", name="Bảo mật")
                panel.locator("#mat_khau_hien_tai").fill("mat-khau-sai")
                self._assert_dialog_centered(panel, viewport)
                panel.get_by_role("button", name="Hiện mật khẩu").first.click()
                self.assertEqual(panel.locator("#mat_khau_hien_tai").get_attribute("type"), "text")
                panel.locator("#mat_khau_moi").fill("New-safe-pass-456")
                panel.locator("#xac_nhan_mat_khau").fill("New-safe-pass-456")
                panel.get_by_role("button", name="Đổi mật khẩu").click()
                panel.get_by_text("Mật khẩu hiện tại không chính xác.").wait_for()
                self._assert_dialog_centered(panel, viewport)
                self.assertEqual(urlsplit(page.url).path, "/tai-khoan/")
                self._assert_no_horizontal_overflow(page)
                page.keyboard.press("Escape")
                self.assertFalse(panel.is_visible())
                self.assertTrue(security_link.evaluate("node => node === document.activeElement"))

                for path, expected_current in (
                    ("/dat-phong-cua-toi/", "Đặt phòng"),
                    ("/hoa-don-cua-toi/", "Hóa đơn & thanh toán"),
                    ("/yeu-cau-sua-chua-cua-toi/", "Phản ánh & hỗ trợ"),
                    ("/tai-khoan/quyen-va-lich-su-ra-vao/", "Ra vào & Face ID"),
                ):
                    page.goto(self.live_server_url + path, wait_until="networkidle")
                    self.assertEqual(page.locator(".tenant-navigation-shell").count(), 0)
                    breadcrumb = page.locator("nav.tenant-breadcrumb")
                    self.assertEqual(breadcrumb.count(), 1)
                    self.assertIn(expected_current, breadcrumb.inner_text())
                    self.assertEqual(breadcrumb.locator("[aria-current='page']").count(), 1)
                    self._assert_no_horizontal_overflow(page)
                context.close()
            browser.close()

        self.assertEqual(errors, [])
