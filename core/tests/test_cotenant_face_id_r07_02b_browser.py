from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DanhTinhNguoiOCung, DatPhong, HopDong, LienKetDanhTinhDaXacMinh, NguoiOCungPhong, NguoiThue, Phong


class CotenantFaceIdBrowserR0702BTests(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("R07-02B browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("r0702b_browser_admin", is_staff=True)
        owner_user = User.objects.create_user("r0702b_browser_owner")
        self.resident_user = User.objects.create_user("r0702b_browser_resident")
        owner = NguoiThue.objects.create(tai_khoan=owner_user, ho_ten="Principal", cccd="000000007761", so_dien_thoai="1")
        facility = CoSo.objects.create(ten_co_so="R07 Face Browser", dia_chi="Da Nang", quan="Test")
        room = Phong.objects.create(co_so=facility, so_phong="R7F-01", gia_thue=Decimal("100"), dien_tich=20, so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"))
        booking = DatPhong.objects.create(nguoi_thue=owner, phong=room, ma_hien_thi="DP-R7F", ngay_nhan_phong=today, ngay_tra_du_kien=today + timedelta(days=30), so_thang_thue=1, trang_thai="da_duyet")
        contract = HopDong.objects.create(dat_phong=booking, so_hop_dong="HD-R7F", ngay_bat_dau=today, ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")
        self.identity = DanhTinhNguoiOCung.objects.create(cccd="000000007762")
        NguoiOCungPhong.objects.create(hop_dong=contract, identity=self.identity, ho_ten="Browser Face Resident", ngay_vao=today, trang_thai="dang_o", da_xac_minh_boi_admin=True)
        LienKetDanhTinhDaXacMinh.objects.create(user=self.resident_user, danh_tinh=self.identity, verified_at=timezone.now(), verified_by=self.admin, active_user_key=self.resident_user.pk, active_identity_key=self.identity.pk)

    def _cookie(self):
        client = Client(); client.force_login(self.resident_user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def _page(self, playwright, cookie):
        browser = playwright.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
        page = context.new_page()
        errors = []
        page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
        response = page.goto(self.live_server_url + reverse("resident_smart_room_face_id"), wait_until="networkidle")
        self.assertEqual(response.status, 200)
        return browser, context, page, errors

    def test_resident_face_entry_starts_registration_without_admin_consent(self):
        if not Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe").exists():
            self.skipTest("Chrome is not installed for R07-02B browser QA.")
        cookie = self._cookie()
        with sync_playwright() as playwright:
            browser, context, page, errors = self._page(playwright, cookie)
            self.assertEqual(page.locator("h1").first.inner_text().strip(), "Face ID")
            self.assertIn("Browser Face Resident", page.locator("body").inner_text())
            self.assertIn("R7F-01", page.locator(".tenant-face-summary__facts dd").first.inner_text())
            self.assertTrue(page.locator(".tenant-face-enrollment").is_hidden())
            self.assertTrue(page.locator("[data-camera-start]").is_hidden())
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), page.evaluate("document.documentElement.clientWidth"))
            self.assertEqual(errors, [])
            page.screenshot(path=r"D:\NDT_MOTEL\resident-face-id-02-before.png")
            context.close(); browser.close()

    def test_resident_face_entry_shows_camera_after_starting_registration(self):
        if not Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe").exists():
            self.skipTest("Chrome is not installed for R07-02B browser QA.")
        cookie = self._cookie()
        with sync_playwright() as playwright:
            browser, context, page, errors = self._page(playwright, cookie)
            page.locator("details").evaluate("node => { node.open = true; }")
            self.assertTrue(page.locator(".tenant-face-enrollment").is_visible())
            self.assertTrue(page.locator("[data-camera-start]").is_disabled())
            page.locator("[data-face-consent]").evaluate(
                "node => { node.checked = true; node.dispatchEvent(new Event('change', {bubbles: true})); }"
            )
            self.assertTrue(page.locator("[data-camera-start]").is_enabled())
            self.assertEqual(errors, [])
            page.screenshot(path=r"D:\NDT_MOTEL\resident-face-id-02-ready.png")
            context.close(); browser.close()
