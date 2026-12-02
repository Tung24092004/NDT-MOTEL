"""Explicit isolated browser QA for POST-P6 Admin Facilities."""

import json
import os
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from playwright.sync_api import sync_playwright

from core.models import CoSo, NguoiThue, Phong


class AdminFacilitiesPostP6BrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        print(f"ADMIN_FACILITIES_BROWSER_DATABASE={connection.settings_dict['NAME']}")
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Admin Facilities browser QA requires test_ndt_motel.")

    def setUp(self):
        self.admin = User.objects.create_user("facilities-admin", is_staff=True)
        tenant_user = User.objects.create_user("facilities-tenant")
        NguoiThue.objects.create(
            tai_khoan=tenant_user,
            ho_ten="Người thuê kiểm chứng cơ sở",
            cccd="000000000611",
            so_dien_thoai="0900000611",
        )
        self.facility = CoSo.objects.create(
            ten_co_so="NDT Motel Sơn Trà — Cơ sở kiểm chứng nội dung dài",
            dia_chi="125 đường Ngô Quyền, phường An Hải Bắc",
            quan="Sơn Trà",
            so_dien_thoai="02363888888",
            email="sontra@example.com",
            nguoi_quan_ly="Nguyễn Minh An",
            sdt_quan_ly="0905123456",
            so_tang=5,
            so_phong=4,
            tien_ich_chung="Bãi xe, Wi-Fi, khu giặt sấy và camera an ninh",
            mo_ta="Cơ sở kiểm chứng giao diện quản trị trên nhiều kích thước màn hình.",
            trang_thai="hoat_dong",
        )
        self.empty_facility = CoSo.objects.create(
            ten_co_so="NDT Motel chưa có phòng",
            dia_chi="Khu vực kiểm chứng trạng thái rỗng",
            quan="Cẩm Lệ",
            trang_thai="tam_ngung",
        )
        for index, status in enumerate(("trong", "da_dat", "dang_thue", "bao_tri"), start=1):
            Phong.objects.create(
                co_so=self.facility,
                so_phong=f"AF-{index:02d}",
                tang=index,
                trang_thai=status,
                gia_thue=Decimal("3500000"),
                dien_tich=Decimal("28"),
                so_nguoi_toi_da=3,
                tien_coc_mac_dinh=Decimal("1000000"),
            )

    def _cookie(self):
        client = Client()
        client.force_login(self.admin)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _watch(page):
        errors, failures, native_dialogs = [], [], []
        page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("requestfailed", lambda request: failures.append(request.url))
        page.on("dialog", lambda dialog: (native_dialogs.append(dialog.type), dialog.dismiss()))
        return errors, failures, native_dialogs

    @staticmethod
    def _metrics(page):
        return page.evaluate("""() => {
            const root = document.querySelector('.ndt-admin-facilities');
            const visible = element => element.getClientRects().length > 0 && getComputedStyle(element).visibility !== 'hidden';
            const support = document.querySelector('.ndt-support-toggle:not([hidden])');
            const supportBox = support ? support.getBoundingClientRect() : null;
            const supportOverlaps = root && supportBox ? [...root.querySelectorAll('button, a[href], input, select, textarea')]
                .filter(visible).filter(element => {
                    const box = element.getBoundingClientRect();
                    return box.width && box.height && box.left < supportBox.right && box.right > supportBox.left &&
                        box.top < supportBox.bottom && box.bottom > supportBox.top;
                }).map(element => element.id || element.name || element.textContent.trim().slice(0, 80)) : [];
            return {
                rootCount: document.querySelectorAll('.ndt-f5.ndt-admin-facilities').length,
                p5Css: Boolean(document.querySelector('link[href*="foundation/p5.css"]')),
                moduleCss: Boolean(document.querySelector('link[href*="admin_facilities_post_p6.css"]')),
                p5DialogJs: Boolean(document.querySelector('script[src*="foundation/p5-dialog.js"]')),
                moduleJs: Boolean(document.querySelector('script[src*="admin_facilities_post_p6.js"]')),
                legacyRoomCss: Boolean(document.querySelector('link[href*="room_management.css"]')),
                legacyDialogJs: Boolean(document.querySelector('script[src*="foundation/dialog.js"]')),
                inlineStyles: root ? [...root.querySelectorAll('[style]')]
                    .filter(element => element.getAttribute('style').trim()).length : 0,
                inlineStyleDetails: root ? [...root.querySelectorAll('[style]')]
                    .map(element => ({tag: element.tagName, className: element.className, style: element.getAttribute('style')})) : [],
                styleBlocks: document.querySelectorAll('style').length,
                overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
                brokenImages: [...document.images].filter(image => image.complete && image.naturalWidth === 0).length,
                unlabeledControls: root ? [...root.querySelectorAll('input:not([type=hidden]), select, textarea')]
                    .filter(visible).filter(control => !control.labels || !control.labels.length).length : 0,
                smallActions: root ? [...root.querySelectorAll('button, a[href]')].filter(visible)
                    .filter(element => { const box = element.getBoundingClientRect(); return box.width < 40 || box.height < 40; })
                    .map(element => element.textContent.trim().slice(0, 80)) : [],
                supportOverlaps: supportOverlaps,
            };
        }""")

    def test_admin_facilities_browser_matrix(self):
        phase = os.environ.get("NDT_ADMIN_FACILITIES_QA_PHASE", "after")
        if phase not in {"before", "after"}:
            self.fail("NDT_ADMIN_FACILITIES_QA_PHASE must be before or after.")
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / "admin_facilities_post_p6_20261009" / phase
        output.mkdir(parents=True, exist_ok=True)
        viewports = ((1440, 900), (1280, 800), (768, 900), (390, 844))
        paths = (
            ("list", reverse("quan_ly_co_so")),
            ("create", reverse("tao_co_so")),
            ("detail", reverse("chi_tiet_co_so", args=[self.facility.pk])),
        )
        report = {"phase": phase, "database": connection.settings_dict["NAME"], "screens": [], "states": []}
        cookie = self._cookie()

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=os.environ.get("CHROME_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
                headless=True,
            )
            for name, path in paths:
                for width, height in viewports:
                    context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
                    context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
                    page = context.new_page()
                    errors, failures, native_dialogs = self._watch(page)
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    screenshot = output / f"{name}_{width}x{height}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    metrics = self._metrics(page)
                    row = {
                        "screen": name, "viewport": f"{width}x{height}",
                        "status": response.status if response else None,
                        "errors": errors, "failed_requests": failures, "native_dialogs": native_dialogs,
                        "metrics": metrics, "screenshot": screenshot.name,
                    }
                    report["screens"].append(row)
                    if phase == "after":
                        self.assertEqual(row["status"], 200)
                        self.assertEqual(errors, [])
                        self.assertEqual(failures, [])
                        self.assertEqual(native_dialogs, [])
                        self.assertEqual(metrics["rootCount"], 1)
                        self.assertTrue(metrics["p5Css"] and metrics["moduleCss"])
                        self.assertFalse(metrics["legacyRoomCss"] or metrics["legacyDialogJs"])
                        self.assertEqual(metrics["inlineStyles"], 0, row)
                        self.assertFalse(metrics["overflow"])
                        self.assertEqual(metrics["brokenImages"], 0)
                        self.assertEqual(metrics["unlabeledControls"], 0)
                        self.assertEqual(metrics["smallActions"], [])
                        self.assertEqual(metrics["supportOverlaps"], [])
                    context.close()

            for name, path in (
                ("list_empty", reverse("quan_ly_co_so") + "?q=khong-co-co-so"),
                ("detail_empty", reverse("chi_tiet_co_so", args=[self.empty_facility.pk])),
            ):
                for width, height in ((1440, 900), (390, 844)):
                    context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
                    context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
                    page = context.new_page()
                    errors, failures, native_dialogs = self._watch(page)
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    screenshot = output / f"{name}_{width}x{height}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    report["states"].append({
                        "screen": name, "viewport": f"{width}x{height}",
                        "status": response.status if response else None, "errors": errors,
                        "failed_requests": failures, "native_dialogs": native_dialogs,
                        "metrics": self._metrics(page), "screenshot": screenshot.name,
                    })
                    context.close()

            if phase == "after":
                context = browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
                page = context.new_page()
                errors, failures, native_dialogs = self._watch(page)
                detail_path = reverse("chi_tiet_co_so", args=[self.facility.pk])
                action_path = reverse("xu_ly_co_so", args=[self.facility.pk])
                page.goto(self.live_server_url + detail_path, wait_until="networkidle")
                page.locator(".facility-edit").scroll_into_view_if_needed()
                edit_shot = output / "detail_edit_visible_390x844.png"
                page.screenshot(path=str(edit_shot), full_page=True)

                trigger = page.locator('form[data-facility-confirm] button').first
                trigger.click()
                dialog = page.locator("[data-ndt-f5-dialog]")
                confirm = page.locator("[data-ndt-f5-dialog-confirm]")
                self.assertTrue(dialog.is_visible())
                self.assertTrue(confirm.evaluate("element => element === document.activeElement"))
                dialog_shot = output / "detail_dialog_open_390x844.png"
                page.screenshot(path=str(dialog_shot), full_page=True)
                page.keyboard.press("Escape")
                self.assertTrue(dialog.is_hidden())
                self.assertTrue(trigger.evaluate("element => element === document.activeElement"))

                posts = []
                def capture_post(request):
                    if request.method == "POST" and request.url.endswith(action_path):
                        payload = parse_qs(request.post_data or "", keep_blank_values=True)
                        posts.append({
                            "fields": sorted(payload),
                            "action": payload.get("hanh_dong", [None])[0],
                            "has_csrf": "csrfmiddlewaretoken" in payload,
                        })
                page.on("request", capture_post)
                trigger.click()
                with page.expect_request(lambda request: request.method == "POST" and action_path in request.url):
                    confirm.evaluate("element => { element.click(); element.click(); }")
                page.wait_for_load_state("networkidle")
                self.assertEqual(len(posts), 1)
                self.assertEqual(posts[0]["action"], "tam_ngung")
                self.assertTrue(posts[0]["has_csrf"])
                report["states"].append({
                    "screen": "detail_interactions", "viewport": "390x844",
                    "dialog_initial_focus": "confirm", "escape_restored_focus": True,
                    "post_requests": posts, "double_confirm_mutations": 1,
                    "database_side_effect": "checked after Playwright context",
                    "errors": errors, "failed_requests": failures, "native_dialogs": native_dialogs,
                    "screenshots": [edit_shot.name, dialog_shot.name],
                })
                context.close()

                context = browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
                page = context.new_page()
                errors, failures, native_dialogs = self._watch(page)
                page.goto(self.live_server_url + reverse("tao_co_so"), wait_until="networkidle")
                page.locator("#ten_co_so").fill("Cơ sở lỗi kiểm chứng")
                page.locator("#dia_chi").fill("Địa chỉ kiểm chứng")
                page.locator("#quan").fill("Hải Châu")
                page.locator("#so_tang").evaluate("element => element.removeAttribute('min')")
                page.locator("#so_tang").fill("0")
                page.locator('button[type="submit"]').click()
                page.wait_for_load_state("networkidle")
                self.assertEqual(page.url, self.live_server_url + reverse("tao_co_so"))
                validation_message = page.locator(".ndt-toast-body").first
                self.assertTrue(validation_message.is_visible())
                self.assertIn("Số tầng", validation_message.inner_text())
                validation_shot = output / "create_validation_390x844.png"
                page.screenshot(path=str(validation_shot), full_page=True)
                report["states"].append({
                    "screen": "create_validation", "viewport": "390x844",
                    "message_visible": True, "errors": errors,
                    "failed_requests": failures, "native_dialogs": native_dialogs,
                    "metrics": self._metrics(page), "screenshot": validation_shot.name,
                })
                context.close()
            browser.close()

        if phase == "after":
            self.facility.refresh_from_db()
            self.assertEqual(self.facility.trang_thai, "tam_ngung")
            report["states"][-2]["database_side_effect"] = "trang_thai=tam_ngung"

        (output / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
