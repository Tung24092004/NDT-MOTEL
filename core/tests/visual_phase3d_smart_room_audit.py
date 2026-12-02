"""Read-only browser baseline for the complete Phase 3D Smart Room UI audit."""

import json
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
    LichSuRaVao,
    NguoiOCungPhong,
    NguoiThue,
    Phong,
    QuyenRaVao,
)


class SmartRoomPhase3DFullAudit(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Phase 3D audit requires isolated test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("phase3d-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("phase3d-tenant")
        self.unavailable_user = User.objects.create_user("phase3d-unavailable")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Nguyen Minh Phase 3D",
            cccd="000000003001",
            so_dien_thoai="0900003001",
        )
        NguoiThue.objects.create(
            tai_khoan=self.unavailable_user,
            ho_ten="Tran An Chua Du Dieu Kien",
            cccd="000000003002",
            so_dien_thoai="0900003002",
        )
        self.facility = CoSo.objects.create(
            ten_co_so="NDT Smart Room Phase 3D",
            dia_chi="3 Duong Kiem Thu",
            quan="Hai Chau",
        )
        self.room = Phong.objects.create(
            co_so=self.facility,
            so_phong="P3D-01",
            loai_phong="phong_tieu_chuan",
            tang=2,
            gia_thue=Decimal("3200000"),
            dien_tich=Decimal("28"),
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
        self.contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="P3D-CONTRACT-01",
            ngay_bat_dau=today - timedelta(days=30),
            ngay_ket_thuc=today + timedelta(days=60),
            tien_thue_thang=Decimal("3200000"),
            tien_coc=Decimal("500000"),
            trang_thai="dang_hieu_luc",
            so_nguoi_o=2,
            cho_phep_ghep=True,
        )
        self.roommate = NguoiOCungPhong.objects.create(
            hop_dong=self.contract,
            ho_ten="Vo Hoang Nguoi O Cung",
            cccd="000000003003",
            so_dien_thoai="0900003003",
            quan_he="Ban be",
            ngay_vao=today - timedelta(days=20),
            trang_thai="dang_o",
        )
        self.face_profile = FaceProfile.objects.create(
            nguoi_thue=self.tenant,
            loai_chu_the="nguoi_thue",
            trang_thai="chua_co_anh",
        )
        self.permission = QuyenRaVao.objects.create(
            hop_dong=self.contract,
            nguon_cap="thu_cong",
            phong=self.room,
            nguoi_thue=self.tenant,
            loai_quyen="chu_phong",
            trang_thai="hoat_dong",
            ngay_bat_dau=today - timedelta(days=30),
            ngay_ket_thuc=today + timedelta(days=60),
            nguoi_tao=self.admin,
        )
        self.access_log = LichSuRaVao.objects.create(
            quyen_ra_vao=self.permission,
            phong=self.room,
            nguoi_thue=self.tenant,
            ten_nguoi=self.tenant.ho_ten,
            loai_su_kien="vao",
            nguon="thu_cong",
            thoi_diem=timezone.now(),
            ghi_chu="[CHO PHEP] Baseline Phase 3D.",
        )

    @staticmethod
    def _cookie(user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_capture_all_smart_room_html_pages(self):
        output = Path("luu_tru") / "kiem_thu" / "phase3d_audit"
        output.mkdir(parents=True, exist_ok=True)
        admin_screens = (
            ("admin_dashboard", "smart_room_dashboard", ()),
            ("admin_access_control", "smart_access_control", ()),
            ("admin_roommate_list", "quan_ly_nguoi_o_cung", ()),
            ("admin_roommate_create", "tao_nguoi_o_cung", ()),
            ("admin_roommate_detail", "chi_tiet_nguoi_o_cung", (self.roommate.pk,)),
            ("admin_face_list", "quan_ly_face_profile", ()),
            ("admin_face_create", "tao_face_profile", ()),
            ("admin_face_detail", "chi_tiet_face_profile", (self.face_profile.pk,)),
            ("admin_face_terminal", "trang_xac_thuc_face_id", ()),
            ("admin_permission_list", "quan_ly_quyen_ra_vao", ()),
            ("admin_permission_create", "tao_quyen_ra_vao", ()),
            ("admin_permission_detail", "chi_tiet_quyen_ra_vao", (self.permission.pk,)),
            ("admin_history_list", "quan_ly_lich_su_ra_vao", ()),
            ("admin_history_create", "tao_lich_su_ra_vao", ()),
            ("admin_history_detail", "chi_tiet_lich_su_ra_vao", (self.access_log.pk,)),
        )
        screens = [(name, self.admin, reverse(route, args=args)) for name, route, args in admin_screens]
        screens.extend((
            ("tenant_face_available", self.tenant_user, reverse("nhan_dien_su_dung_phong")),
            ("tenant_face_unavailable", self.unavailable_user, reverse("nhan_dien_su_dung_phong")),
        ))
        cookies = {user.pk: self._cookie(user) for _, user, _ in screens}
        viewports = (("1440x900", {"width": 1440, "height": 900}), ("390x844", {"width": 390, "height": 844}))
        chrome = r"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
        results = []

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for name, user, path in screens:
                for label, viewport in viewports:
                    context = browser.new_context(viewport=viewport)
                    context.add_cookies([{
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": cookies[user.pk],
                        "url": self.live_server_url,
                    }])
                    page = context.new_page()
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    metrics = page.evaluate("""() => ({
                        clientWidth: document.documentElement.clientWidth,
                        scrollWidth: document.documentElement.scrollWidth,
                        brokenImages: [...document.images].filter(image => image.complete && image.naturalWidth === 0).length,
                        title: document.title,
                    })""")
                    filename = f"{name}_{label}.png"
                    page.screenshot(path=str(output / filename), full_page=True)
                    results.append({
                        "screen": name,
                        "role": "admin" if user.is_staff else "tenant",
                        "path": path,
                        "viewport": label,
                        "status": response.status if response else None,
                        "overflow": metrics["scrollWidth"] > metrics["clientWidth"],
                        "broken_images": metrics["brokenImages"],
                        "title": metrics["title"],
                        "screenshot": filename,
                    })
                    context.close()
            browser.close()

        (output / "baseline_results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self.assertEqual(len(results), len(screens) * len(viewports))
        for result in results:
            self.assertEqual(result["status"], 200, result)
            self.assertFalse(result["overflow"], result)
            self.assertEqual(result["broken_images"], 0, result)
