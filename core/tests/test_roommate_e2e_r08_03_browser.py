"""Desktop browser smoke for the R08 canonical handoff."""
from pathlib import Path
from urllib.request import urlopen
from datetime import timedelta
from decimal import Decimal
import re

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, HopDong, NguoiThue, Phong


class RoommateBrowserR0803Tests(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def setUp(self):
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("R08 browser QA requires isolated test_ndt_motel.")
        today = timezone.localdate()
        self.admin = User.objects.create_user("r0803_admin", is_staff=True)
        self.user = User.objects.create_user("r0803_principal")
        self.other_user = User.objects.create_user("r0803_applicant")
        self.tenant = NguoiThue.objects.create(tai_khoan=self.user, ho_ten="R08 Principal", cccd="000000008001", so_dien_thoai="0900000001")
        NguoiThue.objects.create(tai_khoan=self.other_user, ho_ten="R08 Applicant", cccd="000000008002", so_dien_thoai="0900000002")
        facility = CoSo.objects.create(ten_co_so="R08 Browser", dia_chi="Test", quan="Test")
        room = Phong.objects.create(co_so=facility, so_phong="R08-01", gia_thue=Decimal("100"), dien_tich=20, so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"))
        booking = DatPhong.objects.create(nguoi_thue=self.tenant, phong=room, ma_hien_thi="R08-BROWSER", ngay_nhan_phong=today, ngay_tra_du_kien=today + timedelta(days=30), so_thang_thue=1, trang_thai="da_duyet")
        self.contract_obj = HopDong.objects.create(dat_phong=booking, so_hop_dong="HD-R08-BROWSER", ngay_bat_dau=today, ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")
        room.dong_bo_trang_thai()

    def _cookie(self, user):
        client = Client(); client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_desktop_applicant_principal_admin_and_decline(self):
        print("R08_BROWSER:1:test-start", flush=True)
        with urlopen(self.live_server_url, timeout=10) as response:
            self.assertEqual(response.status, 200)
        print("R08_BROWSER:2:server-ready", flush=True)
        chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        if not chrome.exists():
            self.skipTest("Chrome is not installed for R08 browser QA.")
        cookies = {user.pk: self._cookie(user) for user in (self.other_user, self.user, self.admin)}
        print("R08_BROWSER:3:cookies-ready", flush=True)
        with sync_playwright() as p:
            print("R08_BROWSER:4:playwright-ready", flush=True)
            browser = p.chromium.launch(executable_path=str(chrome), headless=True)
            print("R08_BROWSER:5:chrome-launched", flush=True)
            def page_for(user):
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[user.pk], "url": self.live_server_url}])
                page = context.new_page(); page.set_default_timeout(10000)
                return context, page
            applicant_context, applicant = page_for(self.other_user)
            print("R08_BROWSER:6:applicant-nav", flush=True)
            applicant.goto(self.live_server_url + reverse("yeu_cau_o_chung_cua_toi"), wait_until="domcontentloaded", timeout=10000)
            print("R08_BROWSER:7:applicant-submit", flush=True)
            print("R08_BROWSER:submit-controls=" + str(applicant.locator("form[action*='/gui/'] button").count()), flush=True)
            applicant.locator("form[action*='/gui/'] button").click()
            owner_context, owner = page_for(self.user)
            print("R08_BROWSER:8:principal-decline", flush=True)
            owner.goto(self.live_server_url + reverse("yeu_cau_o_chung_nhan"), wait_until="domcontentloaded", timeout=10000)
            owner.locator("input[name='reason']").fill("Không phù hợp")
            owner.locator("button[data-roommate-action='decline']").click()
            self.assertIn("từ chối", owner.locator("body").inner_text().lower())
            applicant.goto(self.live_server_url + reverse("yeu_cau_o_chung_cua_toi"), wait_until="domcontentloaded")
            applicant.locator("form[action*='/gui/'] button").click()
            print("R08_BROWSER:9:principal-accept", flush=True)
            owner.goto(self.live_server_url + reverse("yeu_cau_o_chung_nhan"), wait_until="domcontentloaded")
            owner.locator("button[data-roommate-action='accept']").click()
            owner_body = owner.locator("body").inner_text()
            print("R08_BROWSER:accept-url=" + owner.url, flush=True)
            print("R08_BROWSER:accept-main=" + owner.locator("main.community").inner_text().encode("ascii", "backslashreplace").decode("ascii"), flush=True)
            print("R08_BROWSER:accept-page=" + owner_body.encode("ascii", "backslashreplace").decode("ascii")[:1800], flush=True)
            match = re.search(r"#(\d+)", owner_body)
            self.assertIsNotNone(match, "Principal handoff must expose canonical request id.")
            canonical_id = match.group(1)
            admin_context, admin = page_for(self.admin)
            print("R08_BROWSER:10:admin-approve", flush=True)
            admin.goto(self.live_server_url + reverse("chi_tiet_yeu_cau_nguoi_o_cung", args=[canonical_id]), wait_until="domcontentloaded")
            admin.locator("form[action$='/duyet/'] button").click()
            print("R08_BROWSER:dialog=" + admin.locator("[role='dialog']:not([aria-hidden='true'])").last.inner_text().encode("ascii", "backslashreplace").decode("ascii"), flush=True)
            admin.locator("[data-ndt-f5-dialog-confirm]").click()
            applicant.goto(self.live_server_url + reverse("luu_tru_cua_toi"), wait_until="domcontentloaded")
            print("R08_BROWSER:11:resident-landing", flush=True)
            self.assertEqual(applicant.locator("h1").first.inner_text().strip(), "Lưu trú của tôi")
            self.assertLessEqual(applicant.evaluate("document.documentElement.scrollWidth"), applicant.evaluate("document.documentElement.clientWidth"))
            applicant_context.close(); owner_context.close(); admin_context.close(); browser.close()
            print("R08_BROWSER:12:teardown", flush=True)
