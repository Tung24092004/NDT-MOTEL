"""Explicit browser QA for Phase 6 FaceProfile security and consent."""

import base64
import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, FaceProfile, HopDong, NguoiThue, Phong


PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "/x8AAusB9Wl2nSQAAAAASUVORK5CYII="
)


class FaceProfileSecurityPhase6VisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Phase 6 visual QA requires isolated test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("phase6-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("phase6-tenant")
        self.departed_user = User.objects.create_user("phase6-departed")
        self.other_user = User.objects.create_user("phase6-other")

        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Nguyen Minh Phase 6",
            cccd="000000006001",
            so_dien_thoai="0900006001",
        )
        self.departed = NguoiThue.objects.create(
            tai_khoan=self.departed_user,
            ho_ten="Le Da Tra Phong",
            cccd="000000006002",
            so_dien_thoai="0900006002",
            trang_thai_luu_tru="da_tra_phong",
        )
        self.other = NguoiThue.objects.create(
            tai_khoan=self.other_user,
            ho_ten="Tran Chua Du Dieu Kien",
            cccd="000000006003",
            so_dien_thoai="0900006003",
        )
        facility = CoSo.objects.create(
            ten_co_so="NDT Phase 6 QA",
            dia_chi="Du lieu kiem thu co lap",
            quan="Quan QA",
        )
        self.room = Phong.objects.create(
            co_so=facility,
            so_phong="P6-01",
            gia_thue=Decimal("2500000"),
            dien_tich=Decimal("25"),
            so_nguoi_toi_da=3,
            trang_thai="dang_thue",
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=self.room,
            ngay_nhan_phong=today - timedelta(days=30),
            ngay_tra_du_kien=today + timedelta(days=60),
            so_thang_thue=3,
            trang_thai="da_duyet",
        )
        HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="P6-ACTIVE",
            ngay_bat_dau=today - timedelta(days=30),
            ngay_ket_thuc=today + timedelta(days=60),
            tien_thue_thang=Decimal("2500000"),
            trang_thai="dang_hieu_luc",
        )
        self.face_ready = FaceProfile.objects.create(
            nguoi_thue=self.tenant,
            loai_chu_the="nguoi_thue",
            trang_thai="da_xac_thuc",
            anh_dai_dien=SimpleUploadedFile(
                "phase6-ready.png",
                PNG_BYTES,
                content_type="image/png",
            ),
            dong_y_du_lieu_khuon_mat=True,
            thoi_diem_dong_y_du_lieu_khuon_mat=timezone.now(),
        )
        self.face_no_consent = FaceProfile.objects.create(
            nguoi_thue=self.other,
            loai_chu_the="nguoi_thue",
            trang_thai="co_anh",
            anh_dai_dien=SimpleUploadedFile(
                "phase6-no-consent.png",
                PNG_BYTES,
                content_type="image/png",
            ),
        )
        self.face_departed = FaceProfile.objects.create(
            nguoi_thue=self.departed,
            loai_chu_the="nguoi_thue",
            trang_thai="da_xac_thuc",
            anh_dai_dien=SimpleUploadedFile(
                "phase6-departed.png",
                PNG_BYTES,
                content_type="image/png",
            ),
            dong_y_du_lieu_khuon_mat=True,
            thoi_diem_dong_y_du_lieu_khuon_mat=timezone.now(),
        )

    @staticmethod
    def _cookie(user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def _capture(self, browser, name, session_value, path, viewport_name, viewport):
        context = browser.new_context(viewport=viewport)
        if session_value:
            context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": session_value,
                "url": self.live_server_url,
            }])
        page = context.new_page()
        response = page.goto(self.live_server_url + path, wait_until="networkidle")
        data = page.evaluate(
            """() => ({
                clientWidth: document.documentElement.clientWidth,
                scrollWidth: document.documentElement.scrollWidth,
                brokenImages: [...document.images].filter(
                    image => image.complete && image.naturalWidth === 0
                ).length,
                text: document.body.innerText,
                consoleErrors: window.__phase6ConsoleErrors || [],
            })"""
        )
        screenshot = self.output / f"{name}_{viewport_name}.png"
        page.screenshot(path=str(screenshot), full_page=True)
        context.close()
        return {
            "screen": name,
            "path": path,
            "viewport": viewport_name,
            "status": response.status if response else None,
            "overflow": data["scrollWidth"] > data["clientWidth"],
            "broken_images": data["brokenImages"],
            "has_consent_copy": "dữ liệu khuôn mặt" in data["text"].lower(),
            "mentions_liveness": "liveness" in data["text"].lower(),
            "screenshot": screenshot.name,
        }

    def test_phase6_face_profile_browser_qa(self):
        self.output = (
            Path("luu_tru")
            / "kiem_thu"
            / "face_profile_security_phase6_20261003"
        )
        self.output.mkdir(parents=True, exist_ok=True)

        screens = (
            ("admin_face_list", self.admin, reverse("quan_ly_face_profile")),
            ("admin_face_create", self.admin, reverse("tao_face_profile")),
            ("admin_face_ready", self.admin, reverse("chi_tiet_face_profile", args=[self.face_ready.pk])),
            ("admin_face_no_consent", self.admin, reverse("chi_tiet_face_profile", args=[self.face_no_consent.pk])),
            ("admin_face_departed", self.admin, reverse("chi_tiet_face_profile", args=[self.face_departed.pk])),
            ("tenant_own_face", self.tenant_user, reverse("chi_tiet_face_profile", args=[self.face_ready.pk])),
            ("tenant_unavailable", self.other_user, reverse("nhan_dien_su_dung_phong")),
            ("guest_blocked_face", None, reverse("chi_tiet_face_profile", args=[self.face_ready.pk])),
        )
        viewports = (
            ("1440x900", {"width": 1440, "height": 900}),
            ("1024x768", {"width": 1024, "height": 768}),
            ("768x900", {"width": 768, "height": 900}),
            ("390x844", {"width": 390, "height": 844}),
        )
        chrome = r"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
        results = []
        cookies = {
            user.pk: self._cookie(user)
            for _, user, _ in screens
            if user is not None
        }

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for name, user, path in screens:
                for viewport_name, viewport in viewports:
                    results.append(
                        self._capture(
                            browser,
                            name,
                            cookies.get(user.pk) if user else None,
                            path,
                            viewport_name,
                            viewport,
                        )
                    )
            browser.close()

        admin_client = Client()
        admin_client.force_login(self.admin)
        image_checks = {
            "admin_face_image": admin_client.get(reverse("face_profile_image", args=[self.face_ready.pk])).status_code,
            "guest_face_image": Client().get(reverse("face_profile_image", args=[self.face_ready.pk])).status_code,
            "legacy_media": Client().get("/media/face_profiles/phase6-ready.png").status_code,
        }
        (self.output / "browser_results.json").write_text(
            json.dumps(
                {
                    "results": results,
                    "image_checks": image_checks,
                    "note": "Synthetic 1x1 PNG only; no real face data.",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        expected_status = {
            "guest_blocked_face": 404,
        }
        for result in results:
            self.assertEqual(
                result["status"],
                expected_status.get(result["screen"], 200),
                result,
            )
            self.assertFalse(result["overflow"], result)
            self.assertEqual(result["broken_images"], 0, result)
            self.assertFalse(result["mentions_liveness"], result)
        self.assertEqual(image_checks["admin_face_image"], 200)
        self.assertEqual(image_checks["guest_face_image"], 404)
        self.assertEqual(image_checks["legacy_media"], 404)
