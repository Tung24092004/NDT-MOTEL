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

from core.models import CoSo, DatPhong, HopDong, NguoiThue, Phong, YeuCauGiaHanHopDong


class ContractManagementP6CVisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("P6C browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("p6c-admin", is_staff=True)
        self.user = User.objects.create_user("p6c-tenant")
        self.empty_user = User.objects.create_user("p6c-empty")
        self.tenant = self._tenant(self.user, "Nguyễn Minh An", "000000006201")
        self._tenant(self.empty_user, "Trần An Nhiên", "000000006202")
        self.facility = CoSo.objects.create(
            ten_co_so="NDT Motel Hòa Xuân - tên cơ sở dài để kiểm tra xuống dòng",
            dia_chi="125 Nguyễn Phước Lan, Cẩm Lệ, Đà Nẵng",
            quan="Cẩm Lệ",
        )
        self.active = self._contract("P6C-201", -90, 120, "dang_hieu_luc", 3400000)
        self.renewable = self._contract("P6C-202", -160, 20, "sap_het_han", 3600000)
        self.renewal = YeuCauGiaHanHopDong.objects.create(
            hop_dong=self.renewable,
            nguoi_yeu_cau=self.tenant,
            so_thang_gia_han=3,
            ngay_ket_thuc_cu=self.renewable.ngay_ket_thuc,
            ngay_ket_thuc_de_xuat=self.renewable.ngay_ket_thuc + timedelta(days=92),
            ly_do="Tiếp tục thuê phòng để làm việc lâu dài tại Đà Nẵng.",
            trang_thai="cho_duyet",
        )
        create_room = self._room("P6C-203", 3800000)
        self.create_booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=create_room,
            ngay_nhan_phong=self.today + timedelta(days=10),
            ngay_tra_du_kien=self.today + timedelta(days=190),
            so_thang_thue=6,
            so_nguoi_o=1,
            trang_thai="da_duyet",
        )

    @staticmethod
    def _tenant(user, name, cccd):
        return NguoiThue.objects.create(
            tai_khoan=user, ho_ten=name, cccd=cccd,
            so_dien_thoai="09" + cccd[-8:], email=f"{user.username}@example.com",
        )

    def _room(self, number, rent):
        return Phong.objects.create(
            co_so=self.facility, so_phong=number, tang=2,
            loai_phong="phong_cao_cap", gia_thue=Decimal(rent),
            dien_tich=Decimal("30"), so_nguoi_toi_da=3,
            tien_coc_mac_dinh=Decimal("700000"), trang_thai="trong",
        )

    def _contract(self, number, start, end, status, rent):
        room = self._room(number, rent)
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant, phong=room,
            ngay_nhan_phong=self.today + timedelta(days=start),
            ngay_tra_du_kien=self.today + timedelta(days=end),
            so_thang_thue=6, so_nguoi_o=2, trang_thai="da_duyet",
        )
        return HopDong.objects.create(
            dat_phong=booking, so_hop_dong=f"HD-{number}-P6C",
            ngay_bat_dau=booking.ngay_nhan_phong,
            ngay_ket_thuc=booking.ngay_tra_du_kien,
            tien_coc=Decimal("700000"), tien_thue_thang=Decimal(rent),
            ngay_thanh_toan_hang_thang=5,
            phuong_thuc_thanh_toan="chuyen_khoan", so_nguoi_o=2,
            tien_phat_tre_han=Decimal("100000"),
            dieu_khoan="Thanh toán đúng hạn và tuân thủ nội quy cơ sở.",
            ghi_chu="Fixture kiểm thử P6C trên database cô lập.",
            trang_thai=status, nguoi_tao=self.admin,
        )

    @staticmethod
    def _cookie(user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _metrics(page):
        return page.evaluate("""() => {
            const visible = el => { const s=getComputedStyle(el), r=el.getBoundingClientRect(); return s.display!=='none' && s.visibility!=='hidden' && r.width>0 && r.height>0; };
            const controls=[...document.querySelectorAll('.ndt-contract-management input:not([type=hidden]), .ndt-contract-management select, .ndt-contract-management textarea')].filter(visible);
            const targets=[...document.querySelectorAll('.ndt-contract-management .ndt-f5-button, .ndt-contract-management button')].filter(visible);
            const cells=[...document.querySelectorAll('.ndt-contract-management .ndt-f5-table tbody td')];
            return {
                clientWidth: document.documentElement.clientWidth,
                scrollWidth: document.documentElement.scrollWidth,
                brokenImages: [...document.images].filter(i => i.complete && i.naturalWidth === 0).length,
                unlabeled: controls.filter(el => !(el.labels && el.labels.length) && !el.getAttribute('aria-label')).map(el => el.name || el.id),
                smallTargets: targets.filter(el => { const r=el.getBoundingClientRect(); return r.width<40 || r.height<40; }).map(el => (el.innerText || el.getAttribute('aria-label') || '').trim()),
                cells: cells.length,
                labeledCells: cells.filter(el => el.dataset.label).length,
                p5: !!document.querySelector('link[href*="foundation/p5.css"]'),
                moduleAsset: !!document.querySelector('link[href*="contract_management.css"]'),
            };
        }""")

    def test_p6c_visual_matrix(self):
        label = os.environ.get("NDT_P6C_QA_LABEL", "contract_management_p6c_20261005_after/final")
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / label
        output.mkdir(parents=True, exist_ok=True)
        cookies = {"admin": self._cookie(self.admin), "tenant": self._cookie(self.user), "empty": self._cookie(self.empty_user)}
        screens = (
            ("admin_list", "admin", reverse("quan_ly_hop_dong")),
            ("admin_detail", "admin", reverse("chi_tiet_hop_dong", args=[self.renewable.pk])),
            ("admin_create", "admin", reverse("tao_hop_dong", args=[self.create_booking.pk])),
            ("admin_edit", "admin", reverse("sua_hop_dong", args=[self.active.pk])),
            ("tenant_list", "tenant", reverse("hop_dong_cua_toi")),
            ("tenant_detail", "tenant", reverse("chi_tiet_hop_dong_cua_toi", args=[self.renewable.pk])),
        )
        viewports = (("1440x900", 1440, 900), ("1024x768", 1024, 768), ("768x900", 768, 900), ("390x844", 390, 844))
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        results = []

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for screen, role, path in screens:
                for viewport, width, height in viewports:
                    context = browser.new_context(viewport={"width": width, "height": height})
                    context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[role], "url": self.live_server_url}])
                    page = context.new_page()
                    errors, failed = [], []
                    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("requestfailed", lambda request: failed.append(request.url))
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    metrics = self._metrics(page)
                    page.keyboard.press("Tab")
                    focus_visible = page.evaluate("() => document.activeElement !== document.body && document.activeElement.matches(':focus-visible')")
                    screenshot = output / f"{screen}_{viewport}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    results.append({"screen": screen, "viewport": viewport, "status": response.status, "overflow": metrics["scrollWidth"] > metrics["clientWidth"], "broken_images": metrics["brokenImages"], "unlabeled": metrics["unlabeled"], "small_targets": metrics["smallTargets"], "cells": metrics["cells"], "labeled_cells": metrics["labeledCells"], "p5": metrics["p5"], "module_asset": metrics["moduleAsset"], "focus_visible": focus_visible, "errors": errors, "failed_requests": failed, "screenshot": screenshot.name})
                    context.close()

            if os.environ.get("NDT_P6C_BASELINE") == "1":
                browser.close()
                report = {"database": connection.settings_dict["NAME"], "viewports": [v[0] for v in viewports], "results": results, "legacy_backup": True}
                (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                for item in results:
                    self.assertEqual(item["status"], 200, item)
                    self.assertFalse(item["overflow"], item)
                    self.assertEqual(item["broken_images"], 0, item)
                    self.assertEqual(item["errors"], [], item)
                    self.assertEqual(item["failed_requests"], [], item)
                    self.assertTrue(item["module_asset"], item)
                    self.assertFalse(item["p5"], item)
                return

            for name, role, path, trigger_selector in (
                ("admin_cancel_dialog", "admin", reverse("chi_tiet_hop_dong", args=[self.renewable.pk]), 'button[name="hanh_dong"][value="huy"]'),
                ("tenant_cancel_renewal_dialog", "tenant", reverse("chi_tiet_hop_dong_cua_toi", args=[self.renewable.pk]), 'form[data-contract-confirm] button[type="submit"]'),
            ):
                context = browser.new_context(viewport={"width": 390, "height": 844})
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[role], "url": self.live_server_url}])
                page = context.new_page()
                page.goto(self.live_server_url + path, wait_until="networkidle")
                trigger = page.locator(trigger_selector).first
                trigger.click()
                dialog = page.locator("[data-ndt-f5-dialog]")
                dialog.wait_for(state="visible")
                confirm = page.locator("[data-ndt-f5-dialog-confirm]")
                cancel = page.locator("[data-ndt-f5-dialog-cancel]").last
                check = {"opened": dialog.is_visible(), "initial_confirm": confirm.evaluate("el => el === document.activeElement")}
                page.keyboard.press("Tab")
                page.keyboard.press("Tab")
                check["tab_trapped"] = confirm.evaluate("el => el === document.activeElement")
                page.keyboard.press("Shift+Tab")
                check["shift_tab_trapped"] = cancel.evaluate("el => el === document.activeElement")
                page.screenshot(path=str(output / f"{name}_390x844.png"), full_page=True)
                page.keyboard.press("Escape")
                check["escape_closed"] = dialog.is_hidden()
                check["focus_restored"] = trigger.evaluate("el => el === document.activeElement")
                trigger.click()
                dialog.wait_for(state="visible")
                page.locator("[data-ndt-f5-dialog-cancel]").first.click(position={"x": 2, "y": 200})
                check["backdrop_closed"] = dialog.is_hidden()
                check["backdrop_focus_restored"] = trigger.evaluate("el => el === document.activeElement")
                results.append({"screen": name, "viewport": "390x844", "dialog": check})
                context.close()

            context = browser.new_context(viewport={"width": 390, "height": 844})
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies["admin"], "url": self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse("tao_hop_dong", args=[self.create_booking.pk]), wait_until="networkidle")
            with page.expect_navigation(wait_until="networkidle") as navigation:
                page.evaluate("""() => { const f=document.querySelector('form[data-contract-confirm]'); f.querySelector('[name=tien_coc]').value='-1'; f.submit(); }""")
            response = navigation.value
            metrics = self._metrics(page)
            page.screenshot(path=str(output / "admin_create_validation_390x844.png"), full_page=True)
            results.append({"screen": "admin_create_validation", "viewport": "390x844", "status": response.status, "overflow": metrics["scrollWidth"] > metrics["clientWidth"], "p5": metrics["p5"], "module_asset": metrics["moduleAsset"], "screenshot": "admin_create_validation_390x844.png"})
            context.close()

            for name, role, path in (
                ("admin_filter_empty", "admin", reverse("quan_ly_hop_dong") + "?q=khong-co-hop-dong"),
                ("tenant_empty", "empty", reverse("hop_dong_cua_toi")),
            ):
                context = browser.new_context(viewport={"width": 390, "height": 844})
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[role], "url": self.live_server_url}])
                page = context.new_page()
                response = page.goto(self.live_server_url + path, wait_until="networkidle")
                metrics = self._metrics(page)
                page.screenshot(path=str(output / f"{name}_390x844.png"), full_page=True)
                results.append({"screen": name, "viewport": "390x844", "status": response.status, "overflow": metrics["scrollWidth"] > metrics["clientWidth"], "p5": metrics["p5"], "module_asset": metrics["moduleAsset"], "screenshot": f"{name}_390x844.png"})
                context.close()

            regressions = (
                ("guest_home", None, reverse("home")),
                ("admin_rooms", "admin", reverse("quan_ly_phong")),
                ("admin_bookings", "admin", reverse("quan_ly_dat_phong")),
                ("tenant_bookings", "tenant", reverse("dat_phong_cua_toi")),
                ("admin_dashboard", "admin", reverse("dashboard_admin")),
            )
            for name, role, path in regressions:
                for viewport, width, height in (viewports[0], viewports[-1]):
                    context = browser.new_context(viewport={"width": width, "height": height})
                    if role:
                        context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[role], "url": self.live_server_url}])
                    page = context.new_page()
                    errors, failed = [], []
                    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
                    page.on("requestfailed", lambda request: failed.append(request.url))
                    page.route("**/media/phong_mau/**", lambda route: route.fulfill(status=200, content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360"></svg>'))
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    metrics = self._metrics(page)
                    page.screenshot(path=str(output / f"regression_{name}_{viewport}.png"), full_page=True)
                    results.append({"screen": f"regression_{name}", "viewport": viewport, "status": response.status, "overflow": metrics["scrollWidth"] > metrics["clientWidth"], "errors": errors, "failed_requests": failed, "p6c_asset": metrics["moduleAsset"]})
                    context.close()
            browser.close()

        permissions = {}
        for name, user, path, expected in (
            ("guest_admin_list", None, reverse("quan_ly_hop_dong"), reverse("dang_nhap")),
            ("tenant_admin_list", self.user, reverse("quan_ly_hop_dong"), reverse("tai_khoan")),
            ("admin_tenant_list", self.admin, reverse("hop_dong_cua_toi"), reverse("dashboard_admin")),
        ):
            client = Client()
            if user:
                client.force_login(user)
            response = client.get(path)
            permissions[name] = {"status": response.status_code, "path": urlsplit(response.url).path, "expected": expected}

        report = {"database": connection.settings_dict["NAME"], "viewports": [v[0] for v in viewports], "results": results, "permissions": permissions}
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
                self.assertFalse(item["p6c_asset"], item)
                continue
            self.assertTrue(item["p5"] and item["module_asset"], item)
            if "broken_images" in item:
                self.assertEqual(item["broken_images"], 0, item)
                self.assertEqual(item["unlabeled"], [], item)
                self.assertEqual(item["small_targets"], [], item)
                self.assertTrue(item["focus_visible"], item)
                if item["viewport"] == "390x844" and item["cells"]:
                    self.assertEqual(item["cells"], item["labeled_cells"], item)
                self.assertEqual(item["errors"], [], item)
                self.assertEqual(item["failed_requests"], [], item)
        for value in permissions.values():
            self.assertEqual(value["path"], value["expected"], value)
