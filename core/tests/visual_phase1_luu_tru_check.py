"""Manual browser check for Phase 1 residency and Face ID screens."""

from datetime import timedelta
import base64
from decimal import Decimal
from pathlib import Path

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import (
    CoSo,
    DatPhong,
    FaceProfile,
    HopDong,
    NguoiThue,
    Phong,
    QuyenRaVao,
)


PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "/x8AAusB9Wl2nSQAAAAASUVORK5CYII="
)


class Phase1ResidencyBrowserCheck(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Browser check requires isolated test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("phase1-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("phase1-tenant")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Nguyễn Minh Lưu Trú",
            cccd="012345678901",
            so_dien_thoai="0900001001",
            email="tenant.phase1@example.com",
            dia_chi_thuong_tru="12 Nguyễn Trãi, Quận 1",
        )
        facility = CoSo.objects.create(
            ten_co_so="NDT Phase 1",
            dia_chi="88 Lê Lợi",
            quan="Quận QA",
        )
        self.room = Phong.objects.create(
            co_so=facility,
            so_phong="P1-101",
            gia_thue=Decimal("2500000"),
            dien_tich=Decimal("24"),
            so_nguoi_toi_da=2,
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=self.room,
            ngay_nhan_phong=today,
            ngay_tra_du_kien=today + timedelta(days=90),
            so_thang_thue=3,
            trang_thai="da_duyet",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="P1-BROWSER",
            ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=90),
            tien_thue_thang=Decimal("2500000"),
            trang_thai="dang_hieu_luc",
        )
        self.room.dong_bo_trang_thai()
        self.face_profile = FaceProfile.objects.create(
            nguoi_thue=self.tenant,
            loai_chu_the="nguoi_thue",
            trang_thai="da_xac_thuc",
            anh_dai_dien=SimpleUploadedFile(
                "phase1-browser.png",
                PNG_BYTES,
                content_type="image/png",
            ),
        )
        QuyenRaVao.objects.create(
            hop_dong=self.contract,
            nguon_cap="face_id",
            phong=self.room,
            nguoi_thue=self.tenant,
            loai_quyen="chu_phong",
            trang_thai="hoat_dong",
            ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=90),
        )

    def _session_cookie_for(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies["sessionid"].value

    def _login_context(self, browser, session_value, viewport):
        context = browser.new_context(
            viewport=viewport,
            base_url=self.live_server_url,
        )
        context.add_cookies([
            {
                "name": "sessionid",
                "value": session_value,
                "domain": "127.0.0.1",
                "path": "/",
                "httpOnly": True,
                "sameSite": "Lax",
            }
        ])
        return context

    def _capture(self, browser, session_value, url, viewport, output_path):
        context = self._login_context(browser, session_value, viewport)
        try:
            page = context.new_page()
            page.goto(self.live_server_url + url, wait_until="networkidle")
            broken_images = page.locator("img").evaluate_all(
                "images => images.filter(image => !image.complete || image.naturalWidth === 0).length"
            )
            self.assertEqual(broken_images, 0)
            page.screenshot(path=str(output_path), full_page=True)
            return page.content()
        finally:
            context.close()

    def test_capture_admin_room_and_tenant_profile(self):
        out_dir = Path("docs") / "phase1-browser"
        out_dir.mkdir(parents=True, exist_ok=True)
        admin_session = self._session_cookie_for(self.admin)
        tenant_session = self._session_cookie_for(self.tenant_user)

        with sync_playwright() as playwright:
            chrome_path = Path(
                r"C:\Program Files\Google\Chrome\Application\chrome.exe"
            )
            launch_kwargs = {}
            if chrome_path.exists():
                launch_kwargs["executable_path"] = str(chrome_path)

            browser = playwright.chromium.launch(**launch_kwargs)
            try:
                admin_url = reverse("sua_phong", args=[self.room.pk])
                tenant_url = reverse("cap_nhat_thong_tin")
                desktop = {"width": 1440, "height": 900}
                mobile = {"width": 390, "height": 844}

                admin_desktop = self._capture(
                    browser, admin_session, admin_url, desktop,
                    out_dir / "admin-room-desktop.png",
                )
                admin_mobile = self._capture(
                    browser, admin_session, admin_url, mobile,
                    out_dir / "admin-room-mobile.png",
                )
                tenant_desktop = self._capture(
                    browser, tenant_session, tenant_url, desktop,
                    out_dir / "tenant-profile-desktop.png",
                )
                tenant_mobile = self._capture(
                    browser, tenant_session, tenant_url, mobile,
                    out_dir / "tenant-profile-mobile.png",
                )

                for content in (admin_desktop, admin_mobile):
                    self.assertIn("Lưu trú &amp; Face ID", content)
                    self.assertIn("Nguyễn Minh Lưu Trú", content)
                    self.assertIn("P1-101", content)
                for content in (tenant_desktop, tenant_mobile):
                    self.assertIn("tenant.phase1@example.com", content)
                    self.assertIn("Nguyễn Minh Lưu Trú", content)
            finally:
                browser.close()
