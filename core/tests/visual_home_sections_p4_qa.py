"""Isolated browser QA for the P4 homepage sections; run directly."""

import json
import os
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, HopDong, NguoiThue, Phong, QuyenRaVao


@override_settings(MEDIA_ROOT=Path(settings.BASE_DIR) / "media")
class HomeSectionsP4VisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def setUp(self):
        self.admin = User.objects.create_user("p4-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("p4-tenant")
        tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Tenant P4",
            cccd="000000010405",
            so_dien_thoai="0900010405",
        )
        facility = CoSo.objects.create(
            ten_co_so="NDT Hải Châu",
            dia_chi="01 Bạch Đằng",
            quan="Hải Châu",
            tien_ich_chung="Wifi, bãi giữ xe, máy giặt",
        )
        kinds = ("phong_tieu_chuan", "phong_cao_cap", "phong_gac_lung", "can_ho_mini")
        self.rooms = []
        for index in range(6):
            self.rooms.append(Phong.objects.create(
                co_so=facility,
                so_phong=f"P4-{index + 1:02d}",
                loai_phong=kinds[index % len(kinds)],
                gia_thue=Decimal("2800000") + index * Decimal("250000"),
                dien_tich=Decimal("24") + index,
                so_nguoi_toi_da=2,
                tien_ich="Điều hòa, nóng lạnh",
            ))
        today = timezone.localdate()
        booking = DatPhong.objects.create(
            nguoi_thue=tenant,
            phong=self.rooms[0],
            ngay_nhan_phong=today,
            ngay_tra_du_kien=today + timedelta(days=90),
            so_thang_thue=3,
            trang_thai="da_duyet",
        )
        contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="P4-HD-01",
            ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=90),
            tien_thue_thang=Decimal("2800000"),
            trang_thai="dang_hieu_luc",
        )
        QuyenRaVao.objects.create(
            phong=self.rooms[0],
            nguoi_thue=tenant,
            hop_dong=contract,
            nguon_cap="face_id",
            loai_quyen="chu_phong",
            trang_thai="hoat_dong",
            ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=90),
        )

    @staticmethod
    def _cookie(user):
        if user is None:
            return None
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_home_sections(self):
        baseline = os.environ.get("HOME_SECTIONS_P4_BASELINE") == "1"
        skip_capture = os.environ.get("HOME_SECTIONS_P4_SKIP_CAPTURE") == "1"
        label = os.environ.get(
            "HOME_SECTIONS_P4_QA_LABEL",
            "home_sections_p4_20261004_after",
        )
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / label
        output.mkdir(parents=True, exist_ok=True)
        chrome = os.environ.get(
            "CHROME_PATH",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        )
        viewports = ((1440, 900), (1024, 768), (768, 900), (390, 844))
        cases = [("guest", None, size) for size in viewports]
        if not baseline:
            cases.extend((role, user, size) for role, user in (
                ("tenant", self.tenant_user), ("admin", self.admin)
            ) for size in ((1440, 900), (390, 844)))
        role_cookies = {
            "guest": None,
            "tenant": self._cookie(self.tenant_user),
            "admin": self._cookie(self.admin),
        }

        report = {"baseline": baseline, "cases": [], "links": []}
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for role, user, (width, height) in cases:
                context = browser.new_context(
                    viewport={"width": width, "height": height},
                    device_scale_factor=1,
                    has_touch=width <= 768,
                )
                cookie = role_cookies[role]
                if cookie:
                    context.add_cookies([{
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": cookie,
                        "url": self.live_server_url,
                    }])
                page = context.new_page()
                errors, failures = [], []
                page.on("console", lambda message, errors=errors: errors.append(message.text)
                        if message.type == "error" else None)
                page.on("pageerror", lambda error, errors=errors: errors.append(str(error)))
                page.on("requestfailed", lambda request, failures=failures: failures.append({
                    "url": request.url, "failure": request.failure,
                }))
                response = page.goto(self.live_server_url + reverse("home"), wait_until="networkidle")
                page.evaluate("localStorage.removeItem('ndtSidebarCollapsed')")
                page.reload(wait_until="networkidle")
                if not skip_capture:
                    page.screenshot(
                        path=str(output / f"{role}_{width}x{height}_full.png"),
                        full_page=True,
                    )

                section_selector = "[data-p4-section]" if not baseline else ".ndt-home-section, .ndt-home-final"
                sections = page.locator(section_selector)
                section_count = sections.count()
                for index in range(section_count):
                    section = sections.nth(index)
                    section.scroll_into_view_if_needed()
                    page.wait_for_timeout(80)
                    if not skip_capture:
                        section.screenshot(
                            path=str(output / f"{role}_{width}x{height}_section_{index + 1:02d}.png")
                        )
                footer = page.locator(".ndt-public-footer")
                footer.scroll_into_view_if_needed()
                if not skip_capture:
                    footer.screenshot(path=str(output / f"{role}_{width}x{height}_footer.png"))

                metrics = page.evaluate(
                    """() => ({
                        documentWidth: document.documentElement.clientWidth,
                        scrollWidth: document.documentElement.scrollWidth,
                        p4Sections: document.querySelectorAll('[data-p4-section]').length,
                        rooms: document.querySelectorAll('[data-p4-room]').length,
                        roomTypes: document.querySelectorAll('[data-p4-room-type]').length,
                        steps: document.querySelectorAll('[data-p4-step]').length,
                        brokenImages: [...document.images].filter((image) => !image.complete || !image.naturalWidth)
                            .map((image) => image.currentSrc || image.src),
                        smallActions: [...document.querySelectorAll('[data-p4-action]')]
                            .filter((element) => element.getBoundingClientRect().height < 44)
                            .map((element) => ({text: element.textContent.trim(), height: element.getBoundingClientRect().height})),
                        roleActions: [...document.querySelectorAll('[data-p4-role-action]')]
                            .map((element) => ({text: element.textContent.trim(), href: element.getAttribute('href')})),
                        footerColumns: document.querySelectorAll('.ndt-public-footer .footer-column').length,
                    })"""
                )
                report["cases"].append({
                    "role": role,
                    "viewport": f"{width}x{height}",
                    "status": response.status if response else None,
                    "section_captures": section_count,
                    "console_errors": errors,
                    "failed_requests": failures,
                    "metrics": metrics,
                })
                context.close()

            if not baseline:
                safe_paths = (
                    reverse("danh_sach_phong"),
                    reverse("huong_dan_thue_phong"),
                    reverse("trung_tam_tro_giup"),
                    reverse("chinh_sach_ho_tro"),
                )
                check_context = browser.new_context()
                for path in safe_paths:
                    check_page = check_context.new_page()
                    response = check_page.goto(self.live_server_url + path, wait_until="networkidle")
                    report["links"].append({
                        "path": path,
                        "status": response.status if response else None,
                        "final_url": check_page.url,
                    })
                    check_page.close()
                check_context.close()
            browser.close()

        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        for case in report["cases"]:
            self.assertEqual(case["status"], 200, case)
            self.assertEqual(case["console_errors"], [], case)
            self.assertEqual(case["failed_requests"], [], case)
            self.assertEqual(case["metrics"]["scrollWidth"], case["metrics"]["documentWidth"], case)
            self.assertEqual(case["metrics"]["brokenImages"], [], case)
            if not baseline:
                self.assertEqual(case["metrics"]["p4Sections"], 6, case)
                self.assertEqual(case["metrics"]["rooms"], 6, case)
                self.assertEqual(case["metrics"]["roomTypes"], 4, case)
                self.assertEqual(case["metrics"]["steps"], 5, case)
                self.assertEqual(case["metrics"]["smallActions"], [], case)
                self.assertGreaterEqual(case["metrics"]["footerColumns"], 3, case)
        for link in report["links"]:
            self.assertEqual(link["status"], 200, link)
