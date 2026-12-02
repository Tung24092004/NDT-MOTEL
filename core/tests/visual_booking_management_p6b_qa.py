"""Isolated browser acceptance for P6B Booking Management."""

import json
import os
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.dich_vu.dat_phong import create_booking
from core.dich_vu.tien_coc import get_or_create_deposit, report_paid
from core.models import CoSo, NguoiThue, Phong


class BookingManagementP6BVisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("P6B browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        self.admin = User.objects.create_user("p6b-admin", is_staff=True)
        self.user = User.objects.create_user("p6b-tenant")
        self.empty_user = User.objects.create_user("p6b-empty")
        self.tenant = self._tenant(self.user, "Nguyễn Minh An", "000000006101")
        self._tenant(self.empty_user, "Trần An Nhiên", "000000006102")
        self.facility = CoSo.objects.create(
            ten_co_so="NDT Motel Hòa Xuân - tên cơ sở dài để kiểm tra xuống dòng",
            dia_chi="125 Nguyễn Phước Lan, phường Hòa Xuân, quận Cẩm Lệ, Đà Nẵng",
            quan="Cẩm Lệ",
        )
        self.create_room = self._room("P6B-101", 3100000)
        self.unpaid_room = self._room("P6B-102", 3300000)
        self.pending_room = self._room("P6B-103", 3500000)
        self.unpaid = self._booking(self.unpaid_room, "Yêu cầu chưa thanh toán phục vụ QA.")
        get_or_create_deposit(actor=self.user, booking_id=self.unpaid.pk)
        self.pending = self._booking(self.pending_room, "Yêu cầu đã báo chuyển khoản phục vụ QA.")
        payment = get_or_create_deposit(actor=self.user, booking_id=self.pending.pk)
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction="P6B-QA-001")

    @staticmethod
    def _tenant(user, name, cccd):
        return NguoiThue.objects.create(
            tai_khoan=user, ho_ten=name, cccd=cccd,
            so_dien_thoai="09" + cccd[-8:], email=f"{user.username}@example.com",
        )

    def _room(self, number, rent):
        return Phong.objects.create(
            co_so=self.facility, so_phong=number, gia_thue=Decimal(rent),
            dien_tich=Decimal("28"), so_nguoi_toi_da=3,
            tien_coc_mac_dinh=Decimal("600000"), trang_thai="trong",
        )

    def _booking(self, room, note):
        return create_booking(
            actor=self.user, room_id=room.pk,
            checkin=timezone.localdate() + timedelta(days=8), months=6,
            people=1, companions=[], accept_terms=True,
            allow_sharing=False, note=note,
        )

    @staticmethod
    def _cookie(user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _metrics(page):
        return page.evaluate("""() => {
            const visible = el => {
                const s = getComputedStyle(el), r = el.getBoundingClientRect();
                return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0;
            };
            const controls = [...document.querySelectorAll('input:not([type=hidden]), select, textarea')].filter(visible);
            const targets = [...document.querySelectorAll('.ndt-booking-management .ndt-f5-button, .ndt-booking-management button')].filter(visible);
            const cells = [...document.querySelectorAll('.ndt-f5-table tbody td')];
            return {
                clientWidth: document.documentElement.clientWidth,
                scrollWidth: document.documentElement.scrollWidth,
                brokenImages: [...document.images].filter(i => i.complete && i.naturalWidth === 0).length,
                unlabeled: controls.filter(el => !(el.labels && el.labels.length) && !el.getAttribute('aria-label')).map(el => el.name || el.id),
                smallTargets: targets.filter(el => { const r = el.getBoundingClientRect(); return r.width < 40 || r.height < 40; }).map(el => (el.innerText || el.getAttribute('aria-label') || '').trim()),
                cells: cells.length,
                labeledCells: cells.filter(el => el.dataset.label).length,
                p5: !!document.querySelector('link[href*="foundation/p5.css"]'),
                moduleAsset: !!document.querySelector('link[href*="booking_management_p6b.css"]'),
            };
        }""")

    def test_booking_p6b_visual_matrix(self):
        label = os.environ.get("NDT_P6B_QA_LABEL", "booking_management_p6b_20261005_after/final")
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / label
        output.mkdir(parents=True, exist_ok=True)
        cookies = {"tenant": self._cookie(self.user), "empty": self._cookie(self.empty_user), "admin": self._cookie(self.admin)}
        screens = (
            ("tenant_create", "tenant", reverse("dat_phong", args=[self.create_room.pk])),
            ("tenant_list", "tenant", reverse("dat_phong_cua_toi")),
            ("tenant_detail", "tenant", reverse("chi_tiet_dat_phong_cua_toi", args=[self.unpaid.pk])),
            ("tenant_deposit", "tenant", reverse("thanh_toan_coc_cua_toi", args=[self.unpaid.pk])),
            ("admin_list", "admin", reverse("quan_ly_dat_phong")),
            ("admin_detail", "admin", reverse("chi_tiet_dat_phong", args=[self.pending.pk])),
        )
        viewports = (("1440x900", 1440, 900), ("1024x768", 1024, 768), ("768x900", 768, 900), ("390x844", 390, 844))
        results = []
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for screen, role, path in screens:
                for viewport, width, height in viewports:
                    context = browser.new_context(viewport={"width": width, "height": height})
                    context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[role], "url": self.live_server_url}])
                    page = context.new_page()
                    errors, failed = [], []
                    page.on("console", lambda message: errors.append(f"console:{message.type}:{message.text}") if message.type == "error" else None)
                    page.on("pageerror", lambda error: errors.append(f"page:{error}"))
                    page.on("requestfailed", lambda request: failed.append(request.url))
                    page.route("https://img.vietqr.io/**", lambda route: route.fulfill(status=200, content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="360"><rect width="100%" height="100%" fill="white"/><text x="50%" y="50%" text-anchor="middle">VietQR test fixture</text></svg>'))
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    metrics = self._metrics(page)
                    page.keyboard.press("Tab")
                    focus_visible = page.evaluate("() => document.activeElement !== document.body && document.activeElement.matches(':focus-visible')")
                    screenshot = output / f"{screen}_{viewport}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    result = {"screen": screen, "viewport": viewport, "status": response.status, "overflow": metrics["scrollWidth"] > metrics["clientWidth"], "broken_images": metrics["brokenImages"], "unlabeled": metrics["unlabeled"], "small_targets": metrics["smallTargets"], "cells": metrics["cells"], "labeled_cells": metrics["labeledCells"], "p5": metrics["p5"], "module_asset": metrics["moduleAsset"], "focus_visible": focus_visible, "errors": errors, "failed_requests": failed, "screenshot": screenshot.name}
                    results.append(result)
                    context.close()

            context = browser.new_context(viewport={"width": 390, "height": 844})
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies["tenant"], "url": self.live_server_url}])
            page = context.new_page()
            errors, failed = [], []
            page.on("console", lambda message: errors.append(
                f"console:{message.type}:{message.text}:{message.location.get('url', '')}"
            ) if message.type == "error" else None)
            page.on("pageerror", lambda error: errors.append(f"page:{error}"))
            page.on("requestfailed", lambda request: failed.append(request.url))
            page.on("response", lambda response: failed.append(response.url) if response.status >= 400 else None)
            page.route("**/favicon.ico", lambda route: route.fulfill(status=204, body=""))
            page.goto(self.live_server_url + reverse("dat_phong", args=[self.create_room.pk]), wait_until="networkidle")
            with page.expect_navigation(wait_until="networkidle") as navigation:
                page.evaluate("""() => {
                    const form = document.querySelector('#booking-create');
                    form.querySelector('[name=ngay_nhan_phong]').value = '2020-01-01';
                    form.querySelector('[name=so_thang_thue]').value = '0';
                    form.querySelector('[name=so_nguoi_o]').value = '9';
                    form.submit();
                }""")
            response = navigation.value
            metrics = self._metrics(page)
            page.locator(".booking-alert[role=alert]").wait_for(state="visible")
            page.keyboard.press("Tab")
            focus_visible = page.evaluate("() => document.activeElement !== document.body && document.activeElement.matches(':focus-visible')")
            screenshot = output / "tenant_validation_390x844.png"
            page.screenshot(path=str(screenshot), full_page=True)
            results.append({"screen": "tenant_validation", "viewport": "390x844", "status": response.status, "overflow": metrics["scrollWidth"] > metrics["clientWidth"], "broken_images": metrics["brokenImages"], "unlabeled": metrics["unlabeled"], "small_targets": metrics["smallTargets"], "cells": metrics["cells"], "labeled_cells": metrics["labeledCells"], "p5": metrics["p5"], "module_asset": metrics["moduleAsset"], "focus_visible": focus_visible, "errors": errors, "failed_requests": failed, "screenshot": screenshot.name})
            context.close()

            dialog_cases = (
                ("tenant_cancel_dialog", "tenant", reverse("chi_tiet_dat_phong_cua_toi", args=[self.unpaid.pk]), "[data-cancel-booking-form] button[type=submit]", "#cancel-reason"),
                ("admin_confirm_dialog", "admin", reverse("chi_tiet_dat_phong", args=[self.pending.pk]), "[data-admin-booking-confirm] button[type=submit]", None),
            )
            for name, role, path, trigger_selector, required_selector in dialog_cases:
                context = browser.new_context(viewport={"width": 390, "height": 844})
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[role], "url": self.live_server_url}])
                page = context.new_page()
                page.goto(self.live_server_url + path, wait_until="networkidle")
                if required_selector:
                    page.locator(required_selector).fill("Kiểm tra dialog P6B trên test database")
                trigger = page.locator(trigger_selector).first
                trigger.click()
                dialog = page.locator("[data-ndt-f5-dialog]")
                dialog.wait_for(state="visible")
                cancel = page.locator("[data-ndt-f5-dialog-cancel]").last
                check = {"initial_cancel": cancel.evaluate("el => el === document.activeElement")}
                page.keyboard.press("Shift+Tab")
                check["shift_tab_trapped"] = page.locator("[data-ndt-f5-dialog-confirm]").evaluate("el => el === document.activeElement")
                page.keyboard.press("Tab")
                check["tab_trapped"] = cancel.evaluate("el => el === document.activeElement")
                page.screenshot(path=str(output / f"{name}_390x844.png"), full_page=True)
                page.keyboard.press("Escape")
                check["escape_closed"] = dialog.is_hidden()
                check["focus_restored"] = trigger.evaluate("el => el === document.activeElement")
                results.append({"screen": name, "viewport": "390x844", "dialog": check})
                context.close()

            state_cases = (
                ("tenant_empty", "empty", reverse("dat_phong_cua_toi")),
                ("tenant_filter_empty", "tenant", reverse("dat_phong_cua_toi") + "?status=cancelled"),
                ("admin_filter_empty", "admin", reverse("quan_ly_dat_phong") + "?q=khong-co-ket-qua"),
            )
            for name, role, path in state_cases:
                context = browser.new_context(viewport={"width": 390, "height": 844})
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[role], "url": self.live_server_url}])
                page = context.new_page()
                response = page.goto(self.live_server_url + path, wait_until="networkidle")
                metrics = self._metrics(page)
                page.screenshot(path=str(output / f"{name}_390x844.png"), full_page=True)
                results.append({"screen": name, "viewport": "390x844", "status": response.status, "overflow": metrics["scrollWidth"] > metrics["clientWidth"], "screenshot": f"{name}_390x844.png"})
                context.close()

            regression = (
                ("guest_home", None, reverse("home")),
                ("guest_room", None, reverse("chi_tiet_phong", args=[self.create_room.pk])),
                ("tenant_account", "tenant", reverse("tai_khoan")),
                ("admin_dashboard", "admin", reverse("dashboard_admin")),
                ("admin_rooms", "admin", reverse("quan_ly_phong")),
            )
            for name, role, path in regression:
                for viewport, width, height in (viewports[0], viewports[-1]):
                    context = browser.new_context(viewport={"width": width, "height": height})
                    if role:
                        context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[role], "url": self.live_server_url}])
                    page = context.new_page()
                    errors, failed = [], []
                    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
                    page.on("requestfailed", lambda request: failed.append(request.url))
                    page.on("response", lambda response: failed.append(response.url) if response.status >= 400 else None)
                    page.route("**/media/phong_mau/**", lambda route: route.fulfill(
                        status=200,
                        content_type="image/svg+xml",
                        body='<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360"><rect width="100%" height="100%" fill="#e8f2f3"/><text x="50%" y="50%" text-anchor="middle">Room fixture</text></svg>',
                    ))
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    metrics = self._metrics(page)
                    page.screenshot(path=str(output / f"regression_{name}_{viewport}.png"), full_page=True)
                    results.append({"screen": f"regression_{name}", "viewport": viewport, "status": response.status, "overflow": metrics["scrollWidth"] > metrics["clientWidth"], "errors": errors, "failed_requests": failed, "p6b_asset": metrics["moduleAsset"]})
                    context.close()
            browser.close()

        permissions = {}
        for name, user, path, expected in (
            ("guest_tenant_list", None, reverse("dat_phong_cua_toi"), reverse("dang_nhap")),
            ("admin_tenant_list", self.admin, reverse("dat_phong_cua_toi"), reverse("dashboard_admin")),
            ("tenant_admin_list", self.user, reverse("quan_ly_dat_phong"), reverse("tai_khoan")),
        ):
            client = Client()
            if user:
                client.force_login(user)
            response = client.get(path)
            permissions[name] = {"status": response.status_code, "path": urlsplit(response.url).path, "expected": expected}

        report = {"database": connection.settings_dict["NAME"], "viewports": [item[0] for item in viewports], "results": results, "permissions": permissions}
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        for item in results:
            if "dialog" in item:
                self.assertTrue(all(item["dialog"].values()), item)
                continue
            self.assertEqual(item["status"], 200, item)
            self.assertFalse(item["overflow"], item)
            if item["screen"].startswith("regression_"):
                self.assertEqual(item["errors"], [], item)
                self.assertEqual(item["failed_requests"], [], item)
                self.assertFalse(item["p6b_asset"], item)
                continue
            if item["screen"] in {"tenant_empty", "tenant_filter_empty", "admin_filter_empty"}:
                continue
            self.assertEqual(item["broken_images"], 0, item)
            self.assertEqual(item["unlabeled"], [], item)
            self.assertEqual(item["small_targets"], [], item)
            self.assertTrue(item["p5"] and item["module_asset"], item)
            self.assertTrue(item["focus_visible"], item)
            if item["viewport"] == "390x844" and item["cells"]:
                self.assertEqual(item["cells"], item["labeled_cells"], item)
            self.assertEqual(item["errors"], [], item)
            self.assertEqual(item["failed_requests"], [], item)
        for value in permissions.values():
            self.assertEqual(value["path"], value["expected"], value)
