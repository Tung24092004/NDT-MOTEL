"""Browser acceptance for P6A Admin Room Management; excluded from discovery."""

import json
import os
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client, override_settings
from django.urls import reverse
from playwright.sync_api import sync_playwright

from core.models import CoSo, NguoiThue, Phong


@override_settings(MEDIA_ROOT=Path(settings.BASE_DIR) / "media")
class RoomManagementP6AVisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("P6A browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        self.admin = User.objects.create_user("p6a-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("p6a-tenant")
        NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Người thuê kiểm chứng P6A",
            cccd="000000060001",
            so_dien_thoai="0900060001",
        )
        self.facility = CoSo.objects.create(
            ten_co_so="NDT Sơn Trà - Cơ sở kiểm chứng nội dung tiếng Việt dài",
            dia_chi="12 Ngô Quyền",
            quan="Sơn Trà",
            trang_thai="hoat_dong",
        )
        specs = (
            ("P6A-01", "phong_tieu_chuan", "trong", "3200000", "24", 2),
            ("P6A-02", "phong_cao_cap", "da_dat", "4200000", "32", 3),
            ("P6A-03", "phong_gac_lung", "dang_thue", "3800000", "30", 4),
            ("P6A-04", "can_ho_mini", "bao_tri", "5200000", "40", 4),
            ("P6A-05", "phong_tieu_chuan", "trong", "3000000", "22", 2),
            ("P6A-06", "phong_cao_cap", "trong", "4500000", "34", 3),
        )
        self.rooms = [
            Phong.objects.create(
                co_so=self.facility,
                so_phong=number,
                loai_phong=kind,
                trang_thai=status,
                tang=index,
                gia_thue=Decimal(price),
                dien_tich=Decimal(area),
                so_nguoi_toi_da=capacity,
                tien_coc_mac_dinh=Decimal("1000000"),
                tien_dien_moi_so=Decimal("3500"),
                tien_nuoc_moi_khoi=Decimal("18000"),
                phi_dich_vu=Decimal("150000"),
                tien_ich="WiFi, máy lạnh, tủ lạnh, bàn làm việc và khu lưu trữ rộng",
                mo_ta="Phòng kiểm chứng có mô tả tiếng Việt dài để xác nhận khả năng xuống dòng trên màn hình hẹp.",
            )
            for index, (number, kind, status, price, area, capacity) in enumerate(specs, start=1)
        ]

    @staticmethod
    def _cookie(user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _watch(page):
        errors, failures, native_dialogs = [], [], []
        page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("requestfailed", lambda request: failures.append({"url": request.url, "failure": request.failure}))
        page.on("dialog", lambda dialog: (native_dialogs.append(dialog.type), dialog.dismiss()))
        return errors, failures, native_dialogs

    @staticmethod
    def _metrics(page):
        return page.evaluate("""() => {
            const visible = (element) => element.getClientRects().length > 0
                && getComputedStyle(element).visibility !== 'hidden';
            const root = document.querySelector('[data-room-management-page], [data-room-admin-detail]');
            const active = document.activeElement;
            const activeStyle = active ? getComputedStyle(active) : null;
            const header = root ? root.querySelector('.ndt-f5-page-header') : null;
            const headerActions = root ? root.querySelector('.ndt-f5-page-header__actions') : null;
            const intersects = (one, two) => {
                if (!one || !two) return false;
                const a = one.getBoundingClientRect();
                const b = two.getBoundingClientRect();
                return a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
            };
            return {
                documentWidth: document.documentElement.clientWidth,
                scrollWidth: document.documentElement.scrollWidth,
                brokenImages: [...document.images].filter((image) => image.complete && image.naturalWidth === 0).length,
                p5Asset: Boolean(document.querySelector('link[href*="foundation/p5.css"]')),
                p5DialogAsset: Boolean(document.querySelector('script[src*="foundation/p5-dialog.js"]')),
                p5Root: Boolean(root && root.classList.contains('ndt-f5')),
                headerOverlap: intersects(header && header.querySelector('.ndt-f5-page-header__content'), headerActions),
                smallTargets: root ? [...root.querySelectorAll('button, a[href], input, select, textarea')]
                    .filter(visible)
                    .filter((element) => {
                        if (['INPUT', 'SELECT', 'TEXTAREA'].includes(element.tagName)) return false;
                        const box = element.getBoundingClientRect();
                        return box.width < 40 || box.height < 40;
                    }).map((element) => (element.textContent || element.getAttribute('aria-label') || '').trim()) : [],
                tableCells: root ? root.querySelectorAll('.ndt-f5-table tbody td').length : 0,
                labeledCells: root ? root.querySelectorAll('.ndt-f5-table tbody td[data-label]:not([data-label=""])').length : 0,
                visibleCells: root ? [...root.querySelectorAll('.ndt-f5-table tbody td')].filter(visible).length : 0,
                rowCards: root ? [...root.querySelectorAll('.ndt-f5-table tbody tr')]
                    .every((row) => getComputedStyle(row).display === (innerWidth <= 720 ? 'grid' : 'table-row')) : true,
                formWidth: root && root.querySelector('.room-form')
                    ? Math.round(root.querySelector('.room-form').getBoundingClientRect().width) : null,
                longTextFits: root ? [...root.querySelectorAll('h1, h2, p, td, dd')]
                    .filter(visible).every((element) => element.scrollWidth <= element.clientWidth) : true,
                longTextFailures: root ? [...root.querySelectorAll('h1, h2, p, td, dd')]
                    .filter(visible)
                    .filter((element) => element.scrollWidth > element.clientWidth)
                    .map((element) => ({
                        tag: element.tagName,
                        label: element.getAttribute('data-label'),
                        text: element.textContent.trim().slice(0, 120),
                        clientWidth: element.clientWidth,
                        scrollWidth: element.scrollWidth,
                    })) : [],
                focusVisible: Boolean(active && active !== document.body && activeStyle
                    && (activeStyle.outlineStyle !== 'none' || activeStyle.boxShadow !== 'none')),
            };
        }""")

    def test_room_management_visual_contract(self):
        baseline = os.environ.get("NDT_P6A_BASELINE") == "1"
        label = os.environ.get(
            "NDT_P6A_QA_LABEL",
            "room_management_p6a_20261004_before" if baseline else "room_management_p6a_20261004_after/final",
        )
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / label
        output.mkdir(parents=True, exist_ok=True)
        chrome = os.environ.get("CHROME_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        viewports = ((1440, 900), (1024, 768), (768, 900), (390, 844))
        admin_cookie = self._cookie(self.admin)
        tenant_cookie = self._cookie(self.tenant_user)
        core_screens = (
            ("list", reverse("quan_ly_phong")),
            ("detail", reverse("chi_tiet_phong", args=[self.rooms[0].pk])),
            ("create", reverse("tao_phong")),
            ("edit", reverse("sua_phong", args=[self.rooms[0].pk])),
        )
        state_screens = (
            ("list_filter", reverse("quan_ly_phong") + "?q=P6A-01&trang_thai=trong"),
            ("list_empty", reverse("quan_ly_phong") + "?q=khong-co-phong"),
        )
        regression_screens = (
            ("guest_home", None, reverse("home")),
            ("guest_detail", None, reverse("chi_tiet_phong", args=[self.rooms[0].pk])),
            ("tenant_bookings", tenant_cookie, reverse("dat_phong_cua_toi")),
            ("admin_dashboard", admin_cookie, reverse("dashboard_admin")),
        )
        report = {"baseline": baseline, "database": connection.settings_dict["NAME"], "screens": [], "states": [], "regression": []}

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)

            for name, path in core_screens:
                for width, height in viewports:
                    context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
                    context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
                    page = context.new_page()
                    errors, failures, native_dialogs = self._watch(page)
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    focus_target = page.locator('[data-room-management-page] a[href], [data-room-management-page] button, [data-room-admin-detail] a[href], [data-room-admin-detail] button').first
                    if focus_target.count():
                        focus_target.focus()
                    metrics = self._metrics(page)
                    screenshot = output / f"{name}_{width}x{height}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    report["screens"].append({
                        "name": name, "viewport": f"{width}x{height}",
                        "status": response.status if response else None,
                        "console_errors": errors, "failed_requests": failures,
                        "native_dialogs": native_dialogs, "metrics": metrics,
                        "screenshot": screenshot.name,
                    })
                    context.close()

            for name, path in state_screens:
                for width, height in ((1440, 900), (390, 844)):
                    context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
                    context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
                    page = context.new_page()
                    errors, failures, native_dialogs = self._watch(page)
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    screenshot = output / f"{name}_{width}x{height}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    report["states"].append({
                        "name": name, "viewport": f"{width}x{height}",
                        "status": response.status if response else None,
                        "console_errors": errors, "failed_requests": failures,
                        "native_dialogs": native_dialogs, "metrics": self._metrics(page),
                        "screenshot": screenshot.name,
                    })
                    context.close()

            for width, height in ((1440, 900), (390, 844)):
                context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
                page = context.new_page()
                errors, failures, native_dialogs = self._watch(page)
                page.goto(self.live_server_url + reverse("quan_ly_phong"), wait_until="networkidle")
                trigger = page.locator('[data-room-delete-form] button, [data-ndt-confirm-form] button').first
                trigger.focus()
                trigger.click()
                dialog = page.locator('[data-ndt-f5-dialog], [data-ndt-dialog]').first
                dialog.wait_for(state="visible")
                initial_safe = page.evaluate("document.activeElement.hasAttribute('data-ndt-f5-dialog-cancel')")
                if not baseline:
                    page.keyboard.press("Shift+Tab")
                    trapped_backward = page.evaluate("document.activeElement.hasAttribute('data-ndt-f5-dialog-confirm')")
                    page.keyboard.press("Tab")
                    trapped_forward = page.evaluate("document.activeElement.hasAttribute('data-ndt-f5-dialog-cancel')")
                else:
                    trapped_backward = dialog.locator("button").count() >= 2
                    trapped_forward = trapped_backward
                screenshot = output / f"dialog_{width}x{height}.png"
                dialog.screenshot(path=str(screenshot))
                page.keyboard.press("Escape")
                escape_closed = dialog.is_hidden()
                focus_restored = trigger.evaluate("element => element === document.activeElement")
                trigger.click()
                dialog.wait_for(state="visible")
                backdrop = page.locator('.ndt-f5-dialog__backdrop, .ndt-dialog__overlay').first
                if baseline:
                    backdrop.dispatch_event("click")
                else:
                    backdrop.click(position={"x": 2, "y": 2})
                report["states"].append({
                    "name": "dialog", "viewport": f"{width}x{height}",
                    "console_errors": errors, "failed_requests": failures,
                    "native_dialogs": native_dialogs, "initial_safe": initial_safe,
                    "trapped_backward": trapped_backward, "trapped_forward": trapped_forward,
                    "escape_closed": escape_closed, "focus_restored": focus_restored,
                    "backdrop_closed": dialog.is_hidden(), "screenshot": screenshot.name,
                })
                context.close()

            for width, height in ((1440, 900), (390, 844)):
                context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
                page = context.new_page()
                errors, failures, native_dialogs = self._watch(page)
                page.goto(self.live_server_url + reverse("tao_phong"), wait_until="networkidle")
                page.locator(".room-form [required]").evaluate_all("elements => elements.forEach((element) => element.removeAttribute('required'))")
                page.locator(".room-form button[type=submit]").click()
                page.wait_for_load_state("networkidle")
                screenshot = output / f"validation_{width}x{height}.png"
                page.screenshot(path=str(screenshot), full_page=True)
                report["states"].append({
                    "name": "validation", "viewport": f"{width}x{height}",
                    "status": page.locator("body").count() and 200,
                    "console_errors": errors, "failed_requests": failures,
                    "native_dialogs": native_dialogs,
                    "error_visible": page.get_by_text("Vui lòng chọn cơ sở.").first.is_visible(),
                    "metrics": self._metrics(page), "screenshot": screenshot.name,
                })
                context.close()

            for name, cookie, path in regression_screens:
                for width, height in ((1440, 900), (390, 844)):
                    context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
                    if cookie:
                        context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
                    page = context.new_page()
                    errors, failures, native_dialogs = self._watch(page)
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    page.add_style_tag(content="*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}")
                    page.wait_for_timeout(80)
                    screenshot = output / f"reg_{name}_{width}x{height}.png"
                    page.screenshot(path=str(screenshot), full_page=False)
                    metrics = page.evaluate("""() => ({
                        documentWidth: document.documentElement.clientWidth,
                        scrollWidth: document.documentElement.scrollWidth,
                        p5Asset: Boolean(document.querySelector('link[href*="foundation/p5.css"]')),
                        brokenImages: [...document.images].filter((image) => image.complete && image.naturalWidth === 0).length,
                    })""")
                    report["regression"].append({
                        "name": name, "viewport": f"{width}x{height}",
                        "status": response.status if response else None,
                        "console_errors": errors, "failed_requests": failures,
                        "native_dialogs": native_dialogs, "metrics": metrics,
                        "screenshot": screenshot.name,
                    })
                    context.close()
            browser.close()

        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        for case in report["screens"] + [item for item in report["states"] if "metrics" in item]:
            self.assertEqual(case.get("status", 200), 200, case)
            self.assertEqual(case["console_errors"], [], case)
            self.assertEqual(case["failed_requests"], [], case)
            self.assertEqual(case["native_dialogs"], [], case)
            self.assertEqual(case["metrics"]["scrollWidth"], case["metrics"]["documentWidth"], case)
            self.assertEqual(case["metrics"]["brokenImages"], 0, case)

        for case in report["regression"]:
            self.assertEqual(case["status"], 200, case)
            self.assertEqual(case["console_errors"], [], case)
            self.assertEqual(case["failed_requests"], [], case)
            self.assertEqual(case["native_dialogs"], [], case)
            self.assertEqual(case["metrics"]["scrollWidth"], case["metrics"]["documentWidth"], case)
            self.assertEqual(case["metrics"]["brokenImages"], 0, case)
            self.assertFalse(case["metrics"]["p5Asset"], case)

        if not baseline:
            for case in report["screens"]:
                self.assertTrue(case["metrics"]["p5Asset"], case)
                self.assertTrue(case["metrics"]["p5Root"], case)
                self.assertFalse(case["metrics"]["headerOverlap"], case)
                self.assertEqual(case["metrics"]["smallTargets"], [], case)
                self.assertTrue(case["metrics"]["longTextFits"], case)
                if case["name"] == "list":
                    self.assertEqual(case["metrics"]["tableCells"], case["metrics"]["labeledCells"], case)
                    self.assertEqual(case["metrics"]["tableCells"], case["metrics"]["visibleCells"], case)
                    self.assertTrue(case["metrics"]["rowCards"], case)
                if case["name"] in ("create", "edit") and case["viewport"] == "1440x900":
                    self.assertGreaterEqual(case["metrics"]["formWidth"], 800, case)
            for case in report["states"]:
                if case["name"] == "dialog":
                    self.assertEqual(case["native_dialogs"], [], case)
                    self.assertTrue(case["initial_safe"], case)
                    self.assertTrue(case["trapped_backward"], case)
                    self.assertTrue(case["trapped_forward"], case)
                    self.assertTrue(case["escape_closed"], case)
                    self.assertTrue(case["focus_restored"], case)
                    self.assertTrue(case["backdrop_closed"], case)
                elif case["name"] == "validation":
                    self.assertTrue(case["error_visible"], case)
