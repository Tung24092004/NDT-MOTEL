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


class VerifiedCotenantMyResidencyBrowserR0701Tests(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("R07-01 browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("r0701_browser_admin", is_staff=True)
        self.owner_user = User.objects.create_user("r0701_browser_owner")
        self.resident_user = User.objects.create_user("r0701_browser_resident")
        owner = NguoiThue.objects.create(tai_khoan=self.owner_user, ho_ten="Principal", cccd="000000007751", so_dien_thoai="1")
        facility = CoSo.objects.create(ten_co_so="R07 Browser Residence", dia_chi="Da Nang", quan="Test")
        room = Phong.objects.create(co_so=facility, so_phong="R7B-01", gia_thue=Decimal("100"), dien_tich=20, so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"))
        booking = DatPhong.objects.create(nguoi_thue=owner, phong=room, ma_hien_thi="DP-R7B", ngay_nhan_phong=today, ngay_tra_du_kien=today + timedelta(days=30), so_thang_thue=1, trang_thai="da_duyet")
        contract = HopDong.objects.create(dat_phong=booking, so_hop_dong="HD-R7B", ngay_bat_dau=today, ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")
        identity = DanhTinhNguoiOCung.objects.create(cccd="000000007752")
        NguoiOCungPhong.objects.create(hop_dong=contract, identity=identity, ho_ten="Browser Verified Resident", ngay_vao=today, trang_thai="dang_o", da_xac_minh_boi_admin=True)
        LienKetDanhTinhDaXacMinh.objects.create(user=self.resident_user, danh_tinh=identity, verified_at=timezone.now(), verified_by=self.admin, active_user_key=self.resident_user.pk, active_identity_key=identity.pk)

    def _cookie_for(self, user):
        client = Client(); client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_desktop_resident_entry_and_principal_account_render(self):
        chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        if not chrome.exists():
            self.skipTest("Chrome is not installed for R07-01 browser QA.")
        resident_cookie = self._cookie_for(self.resident_user)
        owner_cookie = self._cookie_for(self.owner_user)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(chrome), headless=True)
            resident_context = browser.new_context(viewport={"width": 1440, "height": 900})
            resident_context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": resident_cookie, "url": self.live_server_url}])
            page = resident_context.new_page()
            response = page.goto(self.live_server_url + reverse("tai_khoan"), wait_until="networkidle")
            resident_result = page.evaluate("""() => ({
                title: document.querySelector('h1')?.textContent.trim(),
                room: document.body.textContent.includes('Phòng R7B-01'),
                status: document.body.textContent.includes('Lưu trú đang hoạt động'),
                residencyLink: [...document.querySelectorAll('a')].some(a => a.textContent.includes('Lưu trú của tôi')),
                principalLink: [...document.querySelectorAll('a')].some(a => a.getAttribute('href') === '/hop-dong-cua-toi/'),
                overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth
            })""")
            self.assertEqual(response.status, 200)
            self.assertEqual(resident_result["title"], "Lưu trú của tôi")
            self.assertTrue(resident_result["room"] and resident_result["status"] and resident_result["residencyLink"])
            self.assertFalse(resident_result["principalLink"] or resident_result["overflow"])
            resident_context.close()
            principal_context = browser.new_context(viewport={"width": 1440, "height": 900})
            principal_context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": owner_cookie, "url": self.live_server_url}])
            principal_page = principal_context.new_page()
            principal_response = principal_page.goto(self.live_server_url + reverse("tai_khoan"), wait_until="networkidle")
            self.assertEqual(principal_response.status, 200)
            self.assertEqual(principal_page.locator("h1").first.inner_text().strip(), "Tài khoản")
            self.assertLessEqual(principal_page.evaluate("document.documentElement.scrollWidth"), principal_page.evaluate("document.documentElement.clientWidth"))
            principal_context.close(); browser.close()
