"""Browser check thu cong cho huong dan va checklist Phase 2."""
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, HopDong, NguoiThue, Phong


class Phase2OnboardingBrowserCheck(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Browser check requires isolated test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        facility = CoSo.objects.create(
            ten_co_so="NDT Phase 2",
            dia_chi="88 Lê Lợi, Đà Nẵng",
            quan="Hải Châu",
        )
        self.active_user = User.objects.create_user("phase2-active")
        self.active_tenant = NguoiThue.objects.create(
            tai_khoan=self.active_user,
            ho_ten="Nguyễn Minh An",
            cccd="012345678901",
            so_dien_thoai="0900002001",
            email="minhan.phase2@example.com",
        )
        self.checked_out_user = User.objects.create_user("phase2-checked-out")
        self.checked_out_tenant = NguoiThue.objects.create(
            tai_khoan=self.checked_out_user,
            ho_ten="Trần Thu Hà",
            cccd="012345678902",
            so_dien_thoai="0900002002",
            email="thuha.phase2@example.com",
            trang_thai_luu_tru="da_tra_phong",
        )

        for index, tenant in enumerate((self.active_tenant, self.checked_out_tenant), 1):
            room = Phong.objects.create(
                co_so=facility,
                so_phong=f"P2-{index:02d}",
                gia_thue=Decimal("2500000"),
                dien_tich=Decimal("24"),
                so_nguoi_toi_da=2,
            )
            booking = DatPhong.objects.create(
                nguoi_thue=tenant,
                phong=room,
                ngay_nhan_phong=today,
                ngay_tra_du_kien=today + timedelta(days=90),
                so_thang_thue=3,
                trang_thai="da_duyet",
            )
            HopDong.objects.create(
                dat_phong=booking,
                so_hop_dong=f"P2-BROWSER-{index}",
                ngay_bat_dau=today,
                ngay_ket_thuc=today + timedelta(days=90),
                tien_thue_thang=Decimal("2500000"),
                trang_thai="dang_hieu_luc",
            )
            room.dong_bo_trang_thai()

    @staticmethod
    def _session_cookie_for(user):
        client = Client()
        client.force_login(user)
        return client.cookies["sessionid"].value

    def _capture(self, browser, url, viewport, output_path, session_value=None):
        context = browser.new_context(viewport=viewport, base_url=self.live_server_url)
        if session_value:
            context.add_cookies([{
                "name": "sessionid",
                "value": session_value,
                "domain": "127.0.0.1",
                "path": "/",
                "httpOnly": True,
                "sameSite": "Lax",
            }])
        try:
            page = context.new_page()
            page.goto(self.live_server_url + url, wait_until="networkidle")
            self.assertEqual(page.locator("img").evaluate_all(
                "images => images.filter(image => !image.complete || image.naturalWidth === 0).length"
            ), 0)
            self.assertLessEqual(page.evaluate(
                "document.documentElement.scrollWidth - document.documentElement.clientWidth"
            ), 1)
            page.screenshot(path=str(output_path), full_page=True)
            return page.locator("body").inner_text()
        finally:
            context.close()

    def test_capture_phase2_screens(self):
        out_dir = Path("docs") / "phase2-browser"
        out_dir.mkdir(parents=True, exist_ok=True)
        desktop = {"width": 1440, "height": 900}
        mobile = {"width": 390, "height": 844}
        active_session = self._session_cookie_for(self.active_user)
        checked_out_session = self._session_cookie_for(self.checked_out_user)

        with sync_playwright() as playwright:
            chrome_path = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
            launch_kwargs = {"executable_path": str(chrome_path)} if chrome_path.exists() else {}
            browser = playwright.chromium.launch(**launch_kwargs)
            try:
                cases = (
                    ("guide", reverse("huong_dan_thue_phong"), None, "Hướng dẫn thuê phòng"),
                    ("tenant-checklist", reverse("tai_khoan"), active_session, "Đăng ký Face ID"),
                    ("checked-out", reverse("tai_khoan"), checked_out_session, "Bạn không có việc cần xử lý ngay"),
                )
                for name, url, session_value, expected in cases:
                    for size_name, viewport in (("desktop", desktop), ("mobile", mobile)):
                        content = self._capture(
                            browser,
                            url,
                            viewport,
                            out_dir / f"{name}-{size_name}.png",
                            session_value,
                        )
                        self.assertIn(expected, content)
                        if name == "checked-out":
                            self.assertNotIn("Đăng ký Face ID", content)
            finally:
                browser.close()
