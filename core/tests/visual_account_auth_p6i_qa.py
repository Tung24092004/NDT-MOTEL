"""Isolated browser evidence for P6I Account & Authentication.

This module is intentionally excluded from normal Django test discovery. Run it
explicitly with NDT_P6I_QA_PHASE=before or after.
"""

import json
import os
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, NguoiThue, Phong


class AccountAuthP6IBrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        actual_database = connection.settings_dict["NAME"]
        print(f"P6I_BROWSER_DATABASE={actual_database}")
        if actual_database != "test_ndt_motel":
            raise RuntimeError("P6I browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        self.password = "P6I-test-password"
        self.tenant_user = User.objects.create_user(
            "p6i-tenant", password=self.password
        )
        self.admin = User.objects.create_user(
            "p6i-admin", password=self.password, is_staff=True
        )
        self.empty_user = User.objects.create_user(
            "p6i-empty", password=self.password
        )
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Nguyễn Minh An — dữ liệu P6I cô lập",
            cccd="000000006201",
            so_dien_thoai="0900006201",
            email="p6i-tenant@example.com",
            que_quan="Đà Nẵng",
            dia_chi_thuong_tru="125 Nguyễn Phước Lan, Cẩm Lệ, Đà Nẵng",
            nghe_nghiep="Kỹ sư kiểm thử",
            nguoi_lien_he="Trần An Nhiên",
            sdt_nguoi_lien_he="0900006202",
        )
        NguoiThue.objects.create(
            tai_khoan=self.empty_user,
            ho_ten="Tài khoản P6I rỗng",
            cccd="000000006202",
            so_dien_thoai="0900006202",
            email="p6i-empty@example.com",
        )
        facility = CoSo.objects.create(
            ten_co_so="NDT Motel P6I — cơ sở thử nghiệm cô lập",
            dia_chi="Dữ liệu chỉ tồn tại trong test_ndt_motel",
            quan="Cẩm Lệ",
        )
        room = Phong.objects.create(
            co_so=facility,
            so_phong="P6I-101",
            loai_phong="phong_tieu_chuan",
            gia_thue=Decimal("3200000"),
            dien_tich=Decimal("28"),
            so_nguoi_toi_da=3,
            tien_coc_mac_dinh=Decimal("600000"),
            trang_thai="trong",
        )
        self.booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=room,
            ngay_nhan_phong=timezone.localdate() + timedelta(days=8),
            ngay_tra_du_kien=timezone.localdate() + timedelta(days=188),
            so_thang_thue=6,
            so_nguoi_o=1,
            trang_thai="cho_duyet",
        )
        for index, status in enumerate(("da_duyet", "tu_choi", "da_huy"), start=2):
            DatPhong.objects.create(
                nguoi_thue=self.tenant,
                phong=room,
                ngay_nhan_phong=timezone.localdate() + timedelta(days=8 + index),
                ngay_tra_du_kien=timezone.localdate() + timedelta(days=188 + index),
                so_thang_thue=6,
                so_nguoi_o=1,
                trang_thai=status,
                ly_do_tu_choi="Không còn phòng phù hợp" if status == "tu_choi" else "",
            )

    @staticmethod
    def _cookie(user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _metrics(page):
        return page.evaluate(
            """() => {
                const visible = element => {
                    const style = getComputedStyle(element);
                    const rect = element.getBoundingClientRect();
                    return style.display !== 'none' && style.visibility !== 'hidden'
                        && rect.width > 0 && rect.height > 0;
                };
                const root = document.querySelector('.ndt-f5.ndt-account-auth');
                const targets = root
                    ? [...root.querySelectorAll('button, a[href], input:not([type=hidden]), select, textarea')].filter(visible)
                    : [];
                return {
                    clientWidth: document.documentElement.clientWidth,
                    scrollWidth: document.documentElement.scrollWidth,
                    brokenImages: [...document.images].filter(image => image.complete && image.naturalWidth === 0).length,
                    smallTargets: targets.filter(element => {
                        const rect = element.getBoundingClientRect();
                        return rect.width < 44 || rect.height < 44;
                    }).map(element => (element.innerText || element.name || element.getAttribute('aria-label') || element.tagName).trim()),
                    p5Assets: [...document.querySelectorAll('link[rel=stylesheet], script[src]')]
                        .map(element => element.href || element.src)
                        .filter(url => url.includes('foundation/p5') || url.includes('account_auth_p6i')),
                    p5Roots: document.querySelectorAll('.ndt-f5.ndt-account-auth').length,
                };
            }"""
        )

    def test_login_submit_probe(self):
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            page = browser.new_page(viewport={"width": 390, "height": 844})
            posts = []
            page.on(
                "request",
                lambda request: posts.append(request.url)
                if request.method == "POST" else None,
            )
            page.goto(self.live_server_url + reverse("dang_nhap"), wait_until="networkidle")
            page.locator('[data-p6i-form] [name="username"]').fill(self.tenant_user.username)
            page.locator('[data-p6i-form] [name="password"]').fill("mat-khau-sai")
            page.evaluate(
                """() => {
                    window.__p6iSubmitEvents = 0;
                    document.querySelector('[data-p6i-form]').addEventListener(
                        'submit', () => { window.__p6iSubmitEvents += 1; }
                    );
                }"""
            )
            before = page.locator("[data-p6i-form]").evaluate(
                """form => ({
                    valid: form.checkValidity(),
                    action: form.action,
                    method: form.method,
                    submitting: form.dataset.submitting || null,
                    buttonDisabled: form.querySelector('button[type=submit]').disabled
                })"""
            )
            page.locator('[data-p6i-form] button[type="submit"]').click(no_wait_after=True)
            page.wait_for_timeout(1000)
            after = page.locator("[data-p6i-form]").evaluate(
                """form => ({
                    valid: form.checkValidity(),
                    submitting: form.dataset.submitting || null,
                    submitEvents: window.__p6iSubmitEvents,
                    buttonDisabled: form.querySelector('button[type=submit]').disabled,
                    ariaDisabled: form.querySelector('button[type=submit]').getAttribute('aria-disabled'),
                    ariaBusy: form.querySelector('button[type=submit]').getAttribute('aria-busy')
                })"""
            )
            print("P6I_LOGIN_SUBMIT_PROBE=" + json.dumps({"before": before, "after": after, "posts": posts}))
            browser.close()

    def test_account_auth_visual_matrix_and_dialog(self):
        phase = os.environ.get("NDT_P6I_QA_PHASE", "after")
        if phase not in {"before", "after", "final"}:
            self.fail("NDT_P6I_QA_PHASE must be 'before', 'after', or 'final'.")
        output_name = os.environ.get("NDT_P6I_QA_OUTPUT", phase)
        if Path(output_name).name != output_name:
            self.fail("NDT_P6I_QA_OUTPUT must be a single directory name.")
        output = (
            Path(settings.BASE_DIR)
            / "luu_tru"
            / "kiem_thu"
            / "account_auth_p6i_20261009_after"
            / output_name
        )
        output.mkdir(parents=True, exist_ok=True)
        cookies = {
            "tenant": self._cookie(self.tenant_user),
            "admin": self._cookie(self.admin),
            "empty": self._cookie(self.empty_user),
        }
        screens = (
            ("login", None, reverse("dang_nhap")),
            ("register", None, reverse("dang_ky")),
            ("account", "tenant", reverse("tai_khoan")),
            ("profile", "tenant", reverse("cap_nhat_thong_tin")),
            ("password_tenant", "tenant", reverse("doi_mat_khau_user")),
            ("password_admin", "admin", reverse("doi_mat_khau")),
        )
        viewports = (
            ("1440x900", 1440, 900),
            ("1024x768", 1024, 768),
            ("768x900", 768, 900),
            ("390x844", 390, 844),
        )
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        results = []

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for screen, role, path in screens:
                for viewport, width, height in viewports:
                    context = browser.new_context(viewport={"width": width, "height": height})
                    if role:
                        context.add_cookies(
                            [{
                                "name": settings.SESSION_COOKIE_NAME,
                                "value": cookies[role],
                                "url": self.live_server_url,
                            }]
                        )
                    page = context.new_page()
                    errors = []
                    failed_requests = []
                    page.on(
                        "console",
                        lambda message, errors=errors: errors.append(
                            f"console:{message.type}:{message.text}"
                        ) if message.type == "error" else None,
                    )
                    page.on(
                        "pageerror",
                        lambda error, errors=errors: errors.append(f"page:{error}"),
                    )
                    page.on(
                        "requestfailed",
                        lambda request, failed_requests=failed_requests: failed_requests.append(request.url),
                    )
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    metrics = self._metrics(page)
                    screenshot = output / f"{screen}_{viewport}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    results.append(
                        {
                            "screen": screen,
                            "role": role or "guest",
                            "viewport": viewport,
                            "requested_url": path,
                            "final_url": page.url,
                            "status": response.status,
                            "overflow": metrics["scrollWidth"] > metrics["clientWidth"],
                            "broken_images": metrics["brokenImages"],
                            "small_targets": metrics["smallTargets"],
                            "p5_assets": metrics["p5Assets"],
                            "p5_roots": metrics["p5Roots"],
                            "errors": errors,
                            "failed_requests": failed_requests,
                            "screenshot": screenshot.name,
                        }
                    )
                    context.close()

            if phase in {"after", "final"}:
                regression_screens = (
                    ("regression_home", None, reverse("home")),
                    ("regression_p6b", "tenant", reverse("chi_tiet_dat_phong_cua_toi", args=[self.booking.pk])),
                    ("regression_p6f", "tenant", reverse("thong_bao_cua_toi")),
                    ("regression_p6g", "admin", reverse("dashboard_admin")),
                    ("regression_p6h", "empty", reverse("nhan_dien_su_dung_phong")),
                )
                for screen, role, path in regression_screens:
                    for viewport, width, height in (viewports[0], viewports[-1]):
                        context = browser.new_context(viewport={"width": width, "height": height})
                        if role:
                            context.add_cookies([{
                                "name": settings.SESSION_COOKIE_NAME,
                                "value": cookies[role],
                                "url": self.live_server_url,
                            }])
                        page = context.new_page()
                        page.route("**/favicon.ico", lambda route: route.fulfill(status=204, body=""))
                        errors = []
                        failed_requests = []
                        http_errors = []
                        page.on("pageerror", lambda error, errors=errors: errors.append(f"page:{error}"))
                        page.on("console", lambda message, errors=errors: errors.append(message.text) if message.type == "error" else None)
                        page.on("requestfailed", lambda request, failed_requests=failed_requests: failed_requests.append(request.url))
                        page.on("response", lambda response, http_errors=http_errors: http_errors.append({"status": response.status, "url": response.url}) if response.status >= 400 else None)
                        response = page.goto(self.live_server_url + path, wait_until="networkidle")
                        screenshot = output / f"{screen}_{viewport}.png"
                        page.screenshot(path=str(screenshot), full_page=True)
                        results.append({
                            "screen": screen,
                            "kind": "regression",
                            "role": role or "guest",
                            "viewport": viewport,
                            "status": response.status,
                            "overflow": page.evaluate("() => document.documentElement.scrollWidth > document.documentElement.clientWidth"),
                            "p6i_asset_leak": page.locator('link[href*="account_auth_p6i"], script[src*="account_auth_p6i"]').count(),
                            "p6i_root_leak": page.locator(".ndt-account-auth").count(),
                            "errors": errors,
                            "failed_requests": failed_requests,
                            "http_errors": http_errors,
                            "screenshot": screenshot.name,
                        })
                        context.close()

                state_cases = (
                    ("state_login_next", None, reverse("dang_nhap") + "?next=/phong/"),
                    ("state_account_empty", "empty", reverse("tai_khoan")),
                )
                for screen, role, path in state_cases:
                    context = browser.new_context(viewport={"width": 390, "height": 844})
                    if role:
                        context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[role], "url": self.live_server_url}])
                    page = context.new_page()
                    page.route("**/favicon.ico", lambda route: route.fulfill(status=204, body=""))
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    screenshot = output / f"{screen}_390x844.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    results.append({"screen": screen, "kind": "state", "status": response.status, "screenshot": screenshot.name})
                    context.close()

                context = browser.new_context(viewport={"width": 390, "height": 844})
                page = context.new_page()
                login_posts = []
                page.on("request", lambda request: login_posts.append(request.url) if request.method == "POST" else None)
                page.goto(self.live_server_url + reverse("dang_nhap"), wait_until="networkidle")
                page.locator('[data-p6i-form] [name="username"]').fill(self.tenant_user.username)
                page.locator('[data-p6i-form] [name="password"]').fill("mat-khau-sai")
                with page.expect_response(
                    lambda response: response.request.method == "POST"
                    and response.url.endswith(reverse("dang_nhap"))
                ):
                    page.locator('[data-p6i-form] button[type="submit"]').dblclick()
                page.get_by_text(
                    "Tên đăng nhập hoặc mật khẩu không đúng",
                    exact=False,
                ).first.wait_for()
                page.wait_for_load_state("networkidle")
                screenshot = output / "state_login_invalid_double_submit_390x844.png"
                page.screenshot(path=str(screenshot), full_page=True)
                results.append({"screen": "state_login_invalid_double_submit", "kind": "state", "status": 200, "post_count": len(login_posts), "message_visible": "Tên đăng nhập hoặc mật khẩu không đúng" in page.locator("body").inner_text(), "screenshot": screenshot.name})
                context.close()

                context = browser.new_context(viewport={"width": 390, "height": 844})
                page = context.new_page()
                register_posts = []
                page.on("request", lambda request: register_posts.append(request.url) if request.method == "POST" else None)
                page.goto(self.live_server_url + reverse("dang_ky"), wait_until="networkidle")
                page.locator('[data-p6i-form] button[type="submit"]').click()
                page.evaluate("window.scrollTo(0, 0)")
                page.wait_for_timeout(100)
                screenshot = output / "state_register_native_validation_390x844.png"
                page.screenshot(path=str(screenshot), full_page=True)
                results.append({"screen": "state_register_native_validation", "kind": "state", "post_count": len(register_posts), "invalid_field": page.locator("[data-p6i-form] :invalid").first.get_attribute("name"), "screenshot": screenshot.name})
                context.close()

                context = browser.new_context(viewport={"width": 390, "height": 844})
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies["tenant"], "url": self.live_server_url}])
                page = context.new_page()
                page.goto(self.live_server_url + reverse("cap_nhat_thong_tin"), wait_until="networkidle")
                values = {
                    "ho_ten": "Tên vừa nhập trên browser", "so_dien_thoai": "0909999999",
                    "email": "email-khong-hop-le", "que_quan": "Quê vừa nhập",
                    "dia_chi_thuong_tru": "Địa chỉ vừa nhập", "nghe_nghiep": "Nghề vừa nhập",
                    "nguoi_lien_he": "Liên hệ vừa nhập", "sdt_nguoi_lien_he": "0911111111",
                }
                for name, value in values.items():
                    page.locator(f'[data-p6i-form] [name="{name}"]').evaluate("(element, value) => element.value = value", value)
                with page.expect_navigation(wait_until="networkidle"):
                    page.locator("form[data-p6i-form]").evaluate("form => form.submit()")
                screenshot = output / "state_profile_invalid_retained_390x844.png"
                page.screenshot(path=str(screenshot), full_page=True)
                retained = all(page.locator(f'[data-p6i-form] [name="{name}"]').input_value() == value for name, value in values.items())
                results.append({"screen": "state_profile_invalid_retained", "kind": "state", "status": 200, "retained": retained, "aria_invalid": page.locator('[data-p6i-form] [name="email"]').get_attribute("aria-invalid"), "screenshot": screenshot.name})
                context.close()

            context = browser.new_context(viewport={"width": 390, "height": 844})
            context.add_cookies(
                [{
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": cookies["tenant"],
                    "url": self.live_server_url,
                }]
            )
            page = context.new_page()
            page.route("**/favicon.ico", lambda route: route.fulfill(status=204, body=""))
            dialog_errors = []
            dialog_http_errors = []
            mutation_requests = []

            def record_mutation(request):
                if request.method in {"GET", "HEAD", "OPTIONS"}:
                    return
                post_fields = sorted(
                    parse_qs(request.post_data or "", keep_blank_values=True)
                )
                mutation_requests.append({
                    "method": request.method,
                    "url": request.url,
                    "post_fields": post_fields,
                    "has_csrf": "csrfmiddlewaretoken" in post_fields,
                })

            page.on("pageerror", lambda error: dialog_errors.append(f"page:{error}"))
            page.on(
                "console",
                lambda message: dialog_errors.append(
                    f"console:{message.type}:{message.text}:{message.location.get('url', '')}"
                ) if message.type == "error" else None,
            )
            page.on(
                "response",
                lambda response: dialog_http_errors.append(
                    {"status": response.status, "url": response.url}
                ) if response.status >= 400 else None,
            )
            page.on("request", record_mutation)
            page.goto(self.live_server_url + reverse("tai_khoan"), wait_until="networkidle")
            trigger = page.locator("[data-cancel-booking-form] button[type=submit]").first
            trigger.focus()
            trigger.click()
            page.wait_for_timeout(150)
            dialog = page.locator("[data-ndt-f5-dialog]")
            dialog_opened = dialog.count() == 1 and dialog.is_visible()
            dialog_open_screenshot = output / "dialog_open_390x844.png"
            if dialog_opened:
                page.screenshot(path=str(dialog_open_screenshot), full_page=True)
            dialog_checks = {}
            if phase in {"after", "final"} and dialog_opened:
                cancel = page.locator(".ndt-f5-dialog__actions [data-ndt-f5-dialog-cancel]")
                confirm = page.locator("[data-ndt-f5-dialog-confirm]")
                dialog_checks["initial_focus_cancel"] = cancel.evaluate(
                    "element => element === document.activeElement"
                )
                page.keyboard.press("Shift+Tab")
                dialog_checks["shift_tab_trapped"] = confirm.evaluate(
                    "element => element === document.activeElement"
                )
                page.keyboard.press("Tab")
                dialog_checks["tab_trapped"] = cancel.evaluate(
                    "element => element === document.activeElement"
                )
                page.keyboard.press("Escape")
                dialog_checks["escape_closed"] = dialog.is_hidden()
                dialog_checks["escape_focus_restored"] = trigger.evaluate(
                    "element => element === document.activeElement"
                )

                trigger.click()
                page.locator(".ndt-f5-dialog__backdrop").click(position={"x": 2, "y": 2})
                dialog_checks["backdrop_closed"] = dialog.is_hidden()
                dialog_checks["backdrop_focus_restored"] = trigger.evaluate(
                    "element => element === document.activeElement"
                )

                trigger.click()
                cancel.click()
                dialog_checks["cancel_closed"] = dialog.is_hidden()
                dialog_checks["cancel_focus_restored"] = trigger.evaluate(
                    "element => element === document.activeElement"
                )

                trigger.click()
                with page.expect_navigation(wait_until="networkidle"):
                    confirm.evaluate("element => { element.click(); element.click(); }")
                dialog_checks["confirm_final_url"] = page.url
            dialog_screenshot = output / "dialog_interaction_390x844.png"
            page.screenshot(path=str(dialog_screenshot), full_page=True)
            dialog_result = {
                "screen": "dialog_interaction",
                "viewport": "390x844",
                "dialog_opened": dialog_opened,
                "dialog_checks": dialog_checks,
                "errors": dialog_errors,
                "http_errors": dialog_http_errors,
                "mutation_requests": mutation_requests,
                "booking_status_before_refresh": self.booking.trang_thai,
                "open_screenshot": dialog_open_screenshot.name if dialog_opened else None,
                "screenshot": dialog_screenshot.name,
            }
            results.append(dialog_result)
            context.close()
            browser.close()

        self.booking.refresh_from_db()
        dialog_result["booking_status"] = self.booking.trang_thai

        (output / "results.json").write_text(
            json.dumps(
                {
                    "phase": phase,
                    "database": connection.settings_dict["NAME"],
                    "results": results,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        if phase == "before":
            self.assertFalse(dialog_result["dialog_opened"])
            self.assertTrue(
                any(
                    "NDTFoundationDialog" in error
                    or "undefined (reading 'confirm')" in error
                    for error in dialog_result["errors"]
                ),
                dialog_result,
            )
            self.assertEqual(dialog_result["mutation_requests"], [])
        else:
            matrix_results = [
                result for result in results
                if not result.get("kind") and result["screen"] != "dialog_interaction"
            ]
            for result in matrix_results:
                self.assertEqual(result["status"], 200, result)
                self.assertFalse(result["overflow"], result)
                self.assertEqual(result["broken_images"], 0, result)
                self.assertEqual(result["small_targets"], [], result)
                self.assertEqual(result["p5_roots"], 1, result)
                self.assertEqual(result["errors"], [], result)
                self.assertEqual(result["failed_requests"], [], result)
            for result in [item for item in results if item.get("kind") == "regression"]:
                self.assertEqual(result["status"], 200, result)
                self.assertFalse(result["overflow"], result)
                self.assertEqual(result["p6i_asset_leak"], 0, result)
                self.assertEqual(result["p6i_root_leak"], 0, result)
                self.assertEqual(result["failed_requests"], [], result)
                if result["screen"] == "regression_home":
                    self.assertEqual(len(result["http_errors"]), 4, result)
                    self.assertTrue(all(item["status"] == 404 and "/media/phong_mau/" in item["url"] for item in result["http_errors"]), result)
                else:
                    self.assertEqual(result["errors"], [], result)
                    self.assertEqual(result["http_errors"], [], result)
            states = {item["screen"]: item for item in results if item.get("kind") == "state"}
            self.assertEqual(states["state_login_next"]["status"], 200)
            self.assertEqual(states["state_account_empty"]["status"], 200)
            self.assertEqual(states["state_login_invalid_double_submit"]["post_count"], 1)
            self.assertTrue(states["state_login_invalid_double_submit"]["message_visible"])
            self.assertEqual(states["state_register_native_validation"]["post_count"], 0)
            self.assertEqual(states["state_register_native_validation"]["invalid_field"], "username")
            self.assertTrue(states["state_profile_invalid_retained"]["retained"])
            self.assertEqual(states["state_profile_invalid_retained"]["aria_invalid"], "true")
            self.assertTrue(dialog_result["dialog_opened"], dialog_result)
            self.assertEqual(dialog_result["errors"], [])
            self.assertEqual(dialog_result["http_errors"], [])
            self.assertTrue(all(dialog_result["dialog_checks"].values()), dialog_result)
            post_requests = [
                request for request in dialog_result["mutation_requests"]
                if request["method"] == "POST"
            ]
            self.assertEqual(len(post_requests), 1, dialog_result)
            self.assertTrue(post_requests[0]["has_csrf"])
            self.assertEqual(dialog_result["booking_status"], "cho_duyet")

