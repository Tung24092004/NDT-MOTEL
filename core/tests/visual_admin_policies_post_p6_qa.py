"""Isolated browser QA for POST-P6 Admin Policies."""

import json
import os
from pathlib import Path
from urllib.parse import parse_qs

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from playwright.sync_api import sync_playwright

from core.models import ChinhSachHoTro


class AdminPoliciesPostP6BrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        print(f"ADMIN_POLICIES_BROWSER_DATABASE={connection.settings_dict['NAME']}")
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Admin Policies browser QA requires test_ndt_motel.")

    def setUp(self):
        self.admin = User.objects.create_user("policies-admin", is_staff=True)
        self.policy = ChinhSachHoTro.objects.create(
            ten_chinh_sach="Hỗ trợ sinh viên có hoàn cảnh khó khăn",
            doi_tuong="sinh_vien",
            loai_ho_tro="phan_tram",
            gia_tri_ho_tro=15,
            ngan_sach=120000000,
            so_luong_nguoi_duoc_ap_dung=80,
            ngay_bat_dau="2026-01-01",
            ngay_ket_thuc="2026-12-31",
            dieu_kien="Có thẻ sinh viên còn hiệu lực và hồ sơ xác nhận.",
            mo_ta="Chính sách dùng để kiểm chứng bố cục, form và thao tác quản trị.",
            trang_thai=True,
            nguoi_tao=self.admin,
        )
        ChinhSachHoTro.objects.create(
            ten_chinh_sach="Ưu đãi khách thuê lâu dài",
            doi_tuong="khach_thue_lau_dai",
            loai_ho_tro="so_tien",
            gia_tri_ho_tro=500000,
            ngan_sach=50000000,
            so_luong_nguoi_duoc_ap_dung=0,
            ngay_bat_dau="2026-02-01",
            ngay_ket_thuc="2026-11-30",
            trang_thai=False,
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
            const root = document.querySelector('.ndt-admin-policies');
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
                rootCount: document.querySelectorAll('.ndt-f5.ndt-admin-policies').length,
                p5Css: Boolean(document.querySelector('link[href*="foundation/p5.css"]')),
                moduleCss: Boolean(document.querySelector('link[href*="admin_policies_post_p6.css"]')),
                p5DialogJs: Boolean(document.querySelector('script[src*="foundation/p5-dialog.js"]')),
                moduleJs: Boolean(document.querySelector('script[src*="admin_policies_post_p6.js"]')),
                inlineStyles: root ? [...root.querySelectorAll('[style]')]
                    .filter(element => element.getAttribute('style').trim()).length : 0,
                overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
                brokenImages: [...document.images].filter(image => image.complete && image.naturalWidth === 0).length,
                unlabeledControls: root ? [...root.querySelectorAll('input:not([type=hidden]), select, textarea')]
                    .filter(visible).filter(control => !control.labels || !control.labels.length).length : 0,
                smallActions: root ? [...root.querySelectorAll('button, a[href]')].filter(visible)
                    .filter(element => { const box = element.getBoundingClientRect(); return box.width < 40 || box.height < 40; })
                    .map(element => element.textContent.trim().slice(0, 80)) : [],
                supportOverlaps,
            };
        }""")

    def test_admin_policies_browser_matrix(self):
        phase = os.environ.get("NDT_ADMIN_POLICIES_QA_PHASE", "after")
        if phase not in {"before", "after"}:
            self.fail("NDT_ADMIN_POLICIES_QA_PHASE must be before or after.")
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / "admin_policies_post_p6_20261010" / phase
        output.mkdir(parents=True, exist_ok=True)
        viewports = ((1440, 900), (1280, 800), (768, 900), (390, 844))
        paths = (
            ("list", reverse("quan_ly_chinh_sach")),
            ("create", reverse("tao_chinh_sach")),
            ("detail", reverse("chi_tiet_chinh_sach", args=[self.policy.pk])),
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
                        "screen": name, "viewport": f"{width}x{height}", "status": response.status if response else None,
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
                        self.assertEqual(metrics["inlineStyles"], 0)
                        self.assertFalse(metrics["overflow"])
                        self.assertEqual(metrics["brokenImages"], 0)
                        self.assertEqual(metrics["unlabeledControls"], 0)
                        self.assertEqual(metrics["smallActions"], [])
                        self.assertEqual(metrics["supportOverlaps"], [])
                    context.close()

            for name, path in (("list_empty", reverse("quan_ly_chinh_sach") + "?q=khong-co-chinh-sach"),):
                for width, height in ((1440, 900), (390, 844)):
                    context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
                    context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
                    page = context.new_page()
                    errors, failures, native_dialogs = self._watch(page)
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    screenshot = output / f"{name}_{width}x{height}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    report["states"].append({
                        "screen": name, "viewport": f"{width}x{height}", "status": response.status if response else None,
                        "errors": errors, "failed_requests": failures, "native_dialogs": native_dialogs,
                        "metrics": self._metrics(page), "screenshot": screenshot.name,
                    })
                    context.close()

            context = browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
            page = context.new_page()
            errors, failures, native_dialogs = self._watch(page)
            detail_path = reverse("chi_tiet_chinh_sach", args=[self.policy.pk])
            action_path = reverse("xu_ly_chinh_sach", args=[self.policy.pk])
            page.goto(self.live_server_url + detail_path, wait_until="networkidle")
            trigger = page.locator('form[data-policy-confirm] button').first if phase == "after" else page.locator('button[onclick*="confirm"]').first
            trigger.evaluate("element => { element.scrollIntoView({block: 'center'}); element.focus(); element.click(); }")
            if phase == "before":
                self.assertEqual(native_dialogs, ["confirm"])
                shot = output / "detail_native_dialog_trigger_390x844.png"
                page.screenshot(path=str(shot), full_page=True)
                report["states"].append({"screen": "detail_native_confirmation", "viewport": "390x844", "native_dialogs": native_dialogs, "screenshot": shot.name})
            else:
                dialog = page.locator("[data-ndt-f5-dialog]")
                confirm = page.locator("[data-ndt-f5-dialog-confirm]")
                cancel = page.locator(".ndt-f5-dialog__panel [data-ndt-f5-dialog-cancel]")
                backdrop = page.locator(".ndt-f5-dialog__backdrop")
                self.assertTrue(dialog.is_visible())
                self.assertTrue(confirm.evaluate("element => element === document.activeElement"))
                dialog_panel = dialog.locator('[role="dialog"]')
                self.assertEqual(dialog_panel.get_attribute("aria-modal"), "true")
                self.assertTrue(dialog_panel.get_attribute("aria-labelledby"))
                self.assertTrue(dialog_panel.get_attribute("aria-describedby"))
                shot = output / "detail_dialog_open_390x844.png"
                page.screenshot(path=str(shot), full_page=True)
                page.keyboard.press("Tab")
                self.assertTrue(cancel.evaluate("element => element === document.activeElement"))
                page.keyboard.press("Shift+Tab")
                self.assertTrue(confirm.evaluate("element => element === document.activeElement"))
                backdrop.evaluate("element => element.click()")
                self.assertTrue(dialog.is_hidden())
                self.assertTrue(trigger.evaluate("element => element === document.activeElement"))
                trigger.evaluate("element => element.click()")
                self.assertTrue(dialog.is_visible())
                page.keyboard.press("Escape")
                self.assertTrue(dialog.is_hidden())
                self.assertTrue(trigger.evaluate("element => element === document.activeElement"))
                posts = []

                def capture_post(request):
                    if request.method == "POST" and request.url.endswith(action_path):
                        payload = parse_qs(request.post_data or "", keep_blank_values=True)
                        posts.append({"fields": sorted(payload), "action": payload.get("hanh_dong", [None])[0], "has_csrf": "csrfmiddlewaretoken" in payload})

                page.on("request", capture_post)
                trigger.evaluate("element => { element.scrollIntoView({block: 'center'}); element.focus(); element.click(); }")
                with page.expect_navigation(wait_until="networkidle"):
                    with page.expect_request(lambda request: request.method == "POST" and action_path in request.url):
                        confirm.click()
                self.assertEqual(len(posts), 1)
                self.assertEqual(posts[0]["action"], "tat")
                self.assertTrue(posts[0]["has_csrf"])
                self.assertEqual(errors, [])
                self.assertEqual(failures, [])
                report["states"].append({
                    "screen": "detail_dialog_action", "viewport": "390x844", "dialog_initial_focus": "confirm",
                    "focus_trap": True, "backdrop_restored_focus": True, "escape_restored_focus": True,
                    "aria_modal": True, "post_requests": posts, "mutation_requests": 1,
                    "errors": errors, "failed_requests": failures, "native_dialogs": native_dialogs, "screenshot": shot.name,
                })
            context.close()

            context = browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
            page = context.new_page()
            errors, failures, native_dialogs = self._watch(page)
            page.goto(self.live_server_url + reverse("tao_chinh_sach"), wait_until="networkidle")
            page.locator("#ten_chinh_sach").fill("Chính sách lỗi kiểm chứng")
            page.locator("#ngay_bat_dau").fill("2026-12-31")
            page.locator("#ngay_ket_thuc").fill("2026-01-01")
            page.locator('button[type="submit"]').click()
            page.wait_for_load_state("networkidle")
            self.assertEqual(page.url, self.live_server_url + reverse("tao_chinh_sach"))
            shot = output / "create_validation_390x844.png"
            page.screenshot(path=str(shot), full_page=True)
            report["states"].append({
                "screen": "create_validation", "viewport": "390x844", "errors": errors,
                "failed_requests": failures, "native_dialogs": native_dialogs,
                "metrics": self._metrics(page), "screenshot": shot.name,
            })
            context.close()
            browser.close()

        if phase == "after":
            self.policy.refresh_from_db()
            self.assertFalse(self.policy.trang_thai)
            report["states"][-2]["database_side_effect"] = "trang_thai=False"
        (output / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
