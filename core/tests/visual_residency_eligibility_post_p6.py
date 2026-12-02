"""Minimal browser QA for POST-P6 residency eligibility (no screenshot artifacts)."""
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

from core.models import (
    CoSo,
    DatPhong,
    FaceProfile,
    HopDong,
    NguoiOCungPhong,
    NguoiThue,
    Phong,
    QuyenRaVao,
)


class ResidencyEligibilityBrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("eligibility-admin", is_staff=True)
        self.active_user, self.active_tenant = self._tenant("eligibility-active", "000000009101")
        self.blocked_user, _ = self._tenant("eligibility-blocked", "000000009102")
        self.expiring_user, self.expiring_tenant = self._tenant("eligibility-expiring", "000000009103")
        self.facility = CoSo.objects.create(ten_co_so="Residency QA", dia_chi="QA", quan="QA")

        active_contract = self._contract(self.active_tenant, "R-ACTIVE", 60, "dang_hieu_luc")
        self.active_face = FaceProfile.objects.create(
            nguoi_thue=self.active_tenant,
            loai_chu_the="nguoi_thue",
            trang_thai="chua_co_anh",
            dong_y_du_lieu_khuon_mat=True,
            thoi_diem_dong_y_du_lieu_khuon_mat=timezone.now(),
        )
        self.expiring_contract = self._contract(
            self.expiring_tenant, "R-EXPIRING", 2, "sap_het_han"
        )
        self.pending_companion = NguoiOCungPhong.objects.create(
            hop_dong=active_contract,
            ho_ten="Người ở cùng chờ xác minh",
            cccd="000000009199",
            ngay_vao=self.today,
            trang_thai="cho_xac_minh",
        )
        FaceProfile.objects.create(
            nguoi_o_cung=self.pending_companion,
            loai_chu_the="nguoi_o_cung",
            trang_thai="chua_co_anh",
        )
        self.expired_right = QuyenRaVao.objects.create(
            hop_dong=active_contract,
            nguon_cap="face_id",
            phong=active_contract.dat_phong.phong,
            nguoi_thue=self.active_tenant,
            loai_quyen="chu_phong",
            trang_thai="het_han",
            ngay_bat_dau=self.today - timedelta(days=10),
            ngay_ket_thuc=self.today - timedelta(days=1),
            nguoi_tao=self.admin,
        )

    @staticmethod
    def _tenant(username, cccd):
        user = User.objects.create_user(username)
        tenant = NguoiThue.objects.create(
            tai_khoan=user,
            ho_ten=username,
            cccd=cccd,
            so_dien_thoai="09" + cccd[-8:],
        )
        return user, tenant

    def _contract(self, tenant, number, remaining_days, status):
        room = Phong.objects.create(
            co_so=self.facility,
            so_phong=number,
            gia_thue=Decimal("2500000"),
            dien_tich=Decimal("24"),
            so_nguoi_toi_da=3,
        )
        booking = DatPhong.objects.create(
            nguoi_thue=tenant,
            phong=room,
            ngay_nhan_phong=self.today - timedelta(days=30),
            ngay_tra_du_kien=self.today + timedelta(days=remaining_days),
            so_thang_thue=3,
            trang_thai="da_duyet",
        )
        return HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong=number,
            ngay_bat_dau=booking.ngay_nhan_phong,
            ngay_ket_thuc=booking.ngay_tra_du_kien,
            tien_thue_thang=Decimal("2500000"),
            trang_thai=status,
        )

    @staticmethod
    def _cookie(user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_1440_and_390_residency_matrix(self):
        output_dir = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / "post_p6_residency_eligibility_20261010" / "after"
        output_dir.mkdir(parents=True, exist_ok=True)
        captures = {
            (1440, "active-face"),
            (390, "blocked-face"),
            (1440, "expiring"),
            (390, "pending-companion"),
            (1440, "expired-access"),
        }
        cookies = {
            "admin": self._cookie(self.admin),
            "active": self._cookie(self.active_user),
            "blocked": self._cookie(self.blocked_user),
            "expiring": self._cookie(self.expiring_user),
        }
        screens = (
            ("active-face", "active", reverse("chi_tiet_face_profile", args=[self.active_face.pk]), "Đăng ký Face ID"),
            ("blocked-face", "blocked", reverse("nhan_dien_su_dung_phong"), "Chưa thể đăng ký Face ID"),
            ("expiring", "expiring", reverse("chi_tiet_hop_dong_cua_toi", args=[self.expiring_contract.pk]), "cần xử lý sớm"),
            ("pending-companion", "admin", reverse("chi_tiet_nguoi_o_cung", args=[self.pending_companion.pk]), "Chờ Admin xác minh"),
            ("expired-access", "admin", reverse("chi_tiet_quyen_ra_vao", args=[self.expired_right.pk]), "Hết hạn"),
        )
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for width, height in ((1440, 900), (390, 844)):
                for name, role, path, expected in screens:
                    context = browser.new_context(viewport={"width": width, "height": height})
                    context.add_cookies([{
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": cookies[role],
                        "url": self.live_server_url,
                    }])
                    page = context.new_page()
                    errors, failed = [], []
                    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("requestfailed", lambda request: failed.append(request.url))
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    metrics = page.evaluate("""() => ({
                        cw: document.documentElement.clientWidth,
                        sw: document.documentElement.scrollWidth,
                        text: document.body.innerText,
                        faceImages: [...document.images].filter(i => i.src.includes('/face-profile/') && i.src.includes('/anh/')).length
                    })""")
                    self.assertEqual(response.status, 200, name)
                    self.assertLessEqual(metrics["sw"], metrics["cw"], name)
                    self.assertIn(expected, metrics["text"], name)
                    self.assertEqual(errors, [], name)
                    self.assertEqual(failed, [], name)
                    if name == "pending-companion":
                        self.assertEqual(metrics["faceImages"], 0)
                    if (width, name) in captures:
                        page.screenshot(
                            path=str(output_dir / f"{name}_{width}.png"),
                            full_page=True,
                        )
                    context.close()
            browser.close()
