"""Explicit browser QA for role sidebars and Help Center; run directly only."""

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, HoaDon, HopDong, NguoiThue, Phong


class SidebarHelpCenterVisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def setUp(self):
        self.admin = User.objects.create_user("sidebar-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("sidebar-tenant")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Nguyen Van Sidebar",
            cccd="000000009901",
            so_dien_thoai="0900009901",
        )
        facility = CoSo.objects.create(
            ten_co_so="NDT Sidebar QA",
            dia_chi="Du lieu kiem thu co lap",
            quan="Quan QA",
        )
        room = Phong.objects.create(
            co_so=facility,
            so_phong="QA-101",
            gia_thue=Decimal("2500000"),
            dien_tich=Decimal("24"),
            so_nguoi_toi_da=2,
            trang_thai="dang_thue",
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=room,
            ngay_nhan_phong=timezone.localdate() - timedelta(days=20),
            ngay_tra_du_kien=timezone.localdate() + timedelta(days=80),
            so_thang_thue=3,
            tien_coc_du_kien=Decimal("500000"),
            trang_thai="da_duyet",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="SIDEBAR-QA-001",
            ngay_bat_dau=timezone.localdate() - timedelta(days=10),
            ngay_ket_thuc=timezone.localdate() + timedelta(days=80),
            tien_thue_thang=Decimal("2500000"),
            trang_thai="dang_hieu_luc",
        )
        self.invoice = HoaDon.objects.create(
            hop_dong=self.contract,
            thang=timezone.localdate().month,
            nam=timezone.localdate().year,
            tien_phong=Decimal("2500000"),
            han_thanh_toan=timezone.localdate() + timedelta(days=5),
            trang_thai="cho_thanh_toan",
        )

    def _cookie(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def _capture_case(self, page, output, case, path, viewport, cookie=None, panel=None):
        context = page.context
        if cookie:
            context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": cookie,
                "url": self.live_server_url,
            }])

        width, height = viewport
        response = page.goto(self.live_server_url + path, wait_until="networkidle")
        if width <= 900:
            page.locator("#ndtMobileMenu").click()
            page.wait_for_timeout(150)
        if panel:
            page.locator(f'[data-panel="{panel}"]').first.click()
            page.wait_for_timeout(150)

        help_metrics = {}
        if path == reverse("trung_tam_tro_giup"):
            page.locator("#helpSearch").fill("hoa don")
            page.wait_for_timeout(100)
            help_metrics["accentless_results"] = page.locator("[data-help-search]:visible, .help-faq details:visible").count()
            page.locator("#helpSearch").fill("khongcotukhoaphuhop")
            page.wait_for_timeout(100)
            help_metrics["empty_visible"] = page.locator("#helpEmpty:visible").count()
            page.evaluate(
                """() => {
                    const input = document.getElementById('helpSearch');
                    input.value = '';
                    input.dispatchEvent(new Event('input', {bubbles: true}));
                }"""
            )
            page.wait_for_timeout(100)

        screenshot = output / f"{case}_{width}x{height}.png"
        page.screenshot(path=str(screenshot), full_page=True)

        data = page.evaluate(
            """() => ({
                url: location.pathname,
                roleClass: [...document.body.classList].filter(x => x.startsWith('ndt-role-')),
                clientWidth: document.documentElement.clientWidth,
                scrollWidth: document.documentElement.scrollWidth,
                activeLabels: [...document.querySelectorAll('.ndt-side-link.is-active .ndt-side-label')]
                    .map(el => el.textContent.trim()),
                openPanels: [...document.querySelectorAll('.ndt-flyout.is-open')]
                    .map(el => el.dataset.panelId || el.id),
                sidebarOpen: document.body.classList.contains('ndt-mobile-nav-open'),
                activeExpanded: [...document.querySelectorAll('.ndt-panel-trigger[aria-expanded="true"]')]
                    .map(el => el.dataset.panel),
            })"""
        )
        page.keyboard.press("Escape")
        page.wait_for_timeout(80)
        escaped = page.evaluate(
            """() => ({
                sidebarOpen: document.body.classList.contains('ndt-mobile-nav-open'),
                openPanels: document.querySelectorAll('.ndt-flyout.is-open').length,
            })"""
        )
        return {
            "case": case,
            "path": path,
            "viewport": {"width": width, "height": height},
            "status": response.status if response else None,
            "overflow": data["scrollWidth"] > data["clientWidth"],
            "screenshot": screenshot.name,
            "browser": data,
            "after_escape": escaped,
            "help": help_metrics,
        }

    def test_capture_sidebar_and_help_center(self):
        output = (
            Path(settings.BASE_DIR)
            / "luu_tru" / "kiem_thu" / "sidebar_help_center_20261002"
        )
        output.mkdir(parents=True, exist_ok=True)
        tenant_cookie = self._cookie(self.tenant_user)
        admin_cookie = self._cookie(self.admin)
        viewports = [(1440, 900), (1024, 768), (768, 900), (390, 844)]
        cases = [
            ("guest_home", reverse("home"), None, "public-discovery"),
            ("guest_help", reverse("trung_tam_tro_giup"), None, None),
            ("tenant_account", reverse("tai_khoan"), tenant_cookie, None),
            ("tenant_contracts", reverse("hop_dong_cua_toi"), tenant_cookie, "tenant-stay"),
            ("tenant_invoices", reverse("hoa_don_cua_toi"), tenant_cookie, "tenant-payment"),
            ("tenant_help", reverse("trung_tam_tro_giup"), tenant_cookie, "tenant-support"),
            ("admin_dashboard", reverse("dashboard_admin"), admin_cookie, "admin-operations"),
            ("admin_invoices", reverse("quan_ly_hoa_don"), admin_cookie, "admin-finance"),
            ("admin_smart", reverse("smart_room_dashboard"), admin_cookie, "admin-smart"),
            ("admin_help", reverse("trung_tam_tro_giup"), admin_cookie, "admin-system"),
        ]
        results = []
        console_errors = []
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for width, height in viewports:
                for case, path, cookie, panel in cases:
                    context = browser.new_context(viewport={"width": width, "height": height})
                    page = context.new_page()
                    page.on(
                        "console",
                        lambda message: console_errors.append(f"{case}:{message.type}:{message.text}")
                        if message.type == "error" else None,
                    )
                    page.on("pageerror", lambda error: console_errors.append(f"{case}:page:{error}"))
                    results.append(self._capture_case(page, output, case, path, (width, height), cookie, panel))
                    context.close()
            browser.close()

        report = {
            "checkpoint": "NDT_MOTEL_PUBLIC_SIDEBAR_HELP_CENTER_20261002",
            "cases": results,
            "console_errors": console_errors,
        }
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (output / "checkpoint.md").write_text(
            "# NDT_MOTEL_PUBLIC_SIDEBAR_HELP_CENTER_20261002\n\n"
            "- Browser QA: Guest/User/Admin sidebars and Help Center.\n"
            "- Viewports: 1440x900, 1024x768, 768x900, 390x844.\n"
            "- Connector backlog: Guest V13 connector retained; not reworked in this pass.\n",
            encoding="utf-8",
        )

        self.assertEqual(console_errors, [])
        for result in results:
            self.assertEqual(result["status"], 200, result)
            self.assertFalse(result["overflow"], result)
            if result["viewport"]["width"] <= 900:
                self.assertTrue(result["browser"]["sidebarOpen"], result)
            self.assertFalse(result["after_escape"]["sidebarOpen"], result)
            self.assertEqual(result["after_escape"]["openPanels"], 0, result)
            if result["path"] == reverse("trung_tam_tro_giup"):
                self.assertGreater(result["help"]["accentless_results"], 0, result)
                self.assertEqual(result["help"]["empty_visible"], 1, result)
