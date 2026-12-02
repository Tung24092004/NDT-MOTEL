import json
import os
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

from core.models import CoSo, DatPhong, HopDong, NguoiThue, Phong, YeuCauSuaChua


class RepairManagementP6EVisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("P6E browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("p6e-admin", is_staff=True)
        self.user = User.objects.create_user("p6e-tenant")
        self.empty_user = User.objects.create_user("p6e-empty")
        self.tenant = self._tenant(self.user, "Nguyen Minh An", "000000006501")
        self._tenant(self.empty_user, "Tran An Nhien", "000000006502")
        self.facility = CoSo.objects.create(
            ten_co_so="NDT Motel Hoa Xuan - ten co so dai de kiem tra xuong dong",
            dia_chi="125 Nguyen Phuoc Lan, Cam Le, Da Nang",
            quan="Cam Le",
        )
        self.room = Phong.objects.create(
            co_so=self.facility,
            so_phong="P6E-301",
            tang=3,
            loai_phong="phong_cao_cap",
            gia_thue=Decimal("3500000"),
            dien_tich=Decimal("30"),
            so_nguoi_toi_da=3,
            tien_coc_mac_dinh=Decimal("700000"),
            trang_thai="dang_thue",
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=self.room,
            ngay_nhan_phong=self.today - timedelta(days=60),
            ngay_tra_du_kien=self.today + timedelta(days=305),
            so_thang_thue=12,
            so_nguoi_o=2,
            trang_thai="da_duyet",
        )
        HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="HD-P6E-001",
            ngay_bat_dau=booking.ngay_nhan_phong,
            ngay_ket_thuc=booking.ngay_tra_du_kien,
            tien_coc=Decimal("700000"),
            tien_thue_thang=Decimal("3500000"),
            ngay_thanh_toan_hang_thang=5,
            phuong_thuc_thanh_toan="chuyen_khoan",
            so_nguoi_o=2,
            trang_thai="dang_hieu_luc",
            nguoi_tao=self.admin,
        )
        self.repair = YeuCauSuaChua.objects.create(
            nguoi_thue=self.tenant,
            phong=self.room,
            tieu_de="May lanh khong lam mat sau khi khoi dong",
            noi_dung=(
                "May lanh van chay nhung khong co hoi lanh. "
                "Tinh trang xay ra lien tuc tu toi qua va can duoc kiem tra som."
            ),
            loai_su_co="thiet_bi",
            muc_do="cao",
            trang_thai="dang_xu_ly",
            nguoi_xu_ly="Ky thuat vien Nguyen Van B",
            chi_phi=Decimal("350000"),
            chi_tiet_chi_phi="Ve sinh va nap bo sung gas may lanh.",
            ghi_chu_admin="Da hen kiem tra trong buoi sang.",
            ngay_bat_dau_xu_ly=timezone.now(),
        )
        for index, status in enumerate(("moi", "cho_thay_the", "hoan_thanh", "tu_choi"), start=1):
            YeuCauSuaChua.objects.create(
                nguoi_thue=self.tenant,
                phong=self.room,
                tieu_de=f"Yeu cau sua chua P6E {index} voi tieu de dai",
                noi_dung="Noi dung fixture de kiem tra danh sach responsive.",
                loai_su_co="dien",
                muc_do="khan_cap" if status == "moi" else "trung_binh",
                trang_thai=status,
            )

    @staticmethod
    def _tenant(user, name, cccd):
        return NguoiThue.objects.create(
            tai_khoan=user,
            ho_ten=name,
            cccd=cccd,
            so_dien_thoai="09" + cccd[-8:],
            email=f"{user.username}@example.com",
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
                const visible = el => {
                    const style = getComputedStyle(el), rect = el.getBoundingClientRect();
                    return style.display !== 'none' && style.visibility !== 'hidden'
                        && rect.width > 0 && rect.height > 0;
                };
                const root = document.querySelector('.ndt-repair-management');
                const controls = root
                    ? [...root.querySelectorAll('input:not([type=hidden]), select, textarea')].filter(visible)
                    : [];
                const targets = root
                    ? [...root.querySelectorAll('.ndt-f5-button, button, a[href]')].filter(visible)
                    : [];
                const cells = root ? [...root.querySelectorAll('.ndt-f5-table tbody td')] : [];
                return {
                    clientWidth: document.documentElement.clientWidth,
                    scrollWidth: document.documentElement.scrollWidth,
                    brokenImages: [...document.images].filter(i => i.complete && i.naturalWidth === 0).length,
                    unlabeled: controls.filter(el => !(el.labels && el.labels.length) && !el.getAttribute('aria-label'))
                        .map(el => el.name || el.id),
                    smallTargets: targets.filter(el => {
                        const rect = el.getBoundingClientRect();
                        return rect.width < 40 || rect.height < 40;
                    }).map(el => (el.innerText || el.getAttribute('aria-label') || '').trim()),
                    cells: cells.length,
                    labeledCells: cells.filter(el => el.dataset.label).length,
                    p5: !!document.querySelector('link[href*="foundation/p5.css"]'),
                    moduleAsset: !!document.querySelector('link[href*="repair_management_p6e.css"]'),
                };
            }"""
        )

    def test_p6e_visual_matrix(self):
        label = os.environ.get("NDT_P6E_QA_LABEL", "repair_management_p6e_20261008_after/final")
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / label
        output.mkdir(parents=True, exist_ok=True)
        cookies = {
            "admin": self._cookie(self.admin),
            "tenant": self._cookie(self.user),
            "empty": self._cookie(self.empty_user),
        }
        screens = (
            ("admin_list", "admin", reverse("quan_ly_sua_chua")),
            ("admin_detail", "admin", reverse("chi_tiet_sua_chua", args=[self.repair.pk])),
            ("admin_create", "admin", reverse("tao_sua_chua")),
            ("tenant_list", "tenant", reverse("yeu_cau_sua_chua_cua_toi")),
            ("tenant_detail", "tenant", reverse("chi_tiet_yeu_cau_sua_chua_cua_toi", args=[self.repair.pk])),
            ("tenant_create", "tenant", reverse("tao_yeu_cau_sua_chua")),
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
                    context.add_cookies([{
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": cookies[role],
                        "url": self.live_server_url,
                    }])
                    page = context.new_page()
                    errors, failed = [], []
                    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("requestfailed", lambda request: failed.append(request.url))
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    metrics = self._metrics(page)
                    page.keyboard.press("Tab")
                    focus_visible = page.evaluate(
                        "() => document.activeElement !== document.body && document.activeElement.matches(':focus-visible')"
                    )
                    screenshot = output / f"{screen}_{viewport}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    results.append({
                        "screen": screen,
                        "viewport": viewport,
                        "status": response.status if response else None,
                        "overflow": metrics["scrollWidth"] > metrics["clientWidth"],
                        "broken_images": metrics["brokenImages"],
                        "unlabeled": metrics["unlabeled"],
                        "small_targets": metrics["smallTargets"],
                        "cells": metrics["cells"],
                        "labeled_cells": metrics["labeledCells"],
                        "p5": metrics["p5"],
                        "module_asset": metrics["moduleAsset"],
                        "focus_visible": focus_visible,
                        "errors": errors,
                        "failed_requests": failed,
                        "screenshot": screenshot.name,
                    })
                    context.close()

            for name, role, path in (
                ("admin_filter_empty", "admin", reverse("quan_ly_sua_chua") + "?q=khong-co-yeu-cau"),
                ("tenant_filter_empty", "tenant", reverse("yeu_cau_sua_chua_cua_toi") + "?trang_thai=tu_choi"),
                ("tenant_empty", "empty", reverse("yeu_cau_sua_chua_cua_toi")),
            ):
                context = browser.new_context(viewport={"width": 390, "height": 844})
                context.add_cookies([{
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": cookies[role],
                    "url": self.live_server_url,
                }])
                page = context.new_page()
                response = page.goto(self.live_server_url + path, wait_until="networkidle")
                metrics = self._metrics(page)
                screenshot = output / f"{name}_390x844.png"
                page.screenshot(path=str(screenshot), full_page=True)
                results.append({
                    "screen": name,
                    "viewport": "390x844",
                    "status": response.status if response else None,
                    "overflow": metrics["scrollWidth"] > metrics["clientWidth"],
                    "broken_images": metrics["brokenImages"],
                    "p5": metrics["p5"],
                    "module_asset": metrics["moduleAsset"],
                    "screenshot": screenshot.name,
                })
                context.close()

            context = browser.new_context(viewport={"width": 390, "height": 844})
            context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": cookies["admin"],
                "url": self.live_server_url,
            }])
            page = context.new_page()
            page.goto(
                self.live_server_url + reverse("chi_tiet_sua_chua", args=[self.repair.pk]),
                wait_until="networkidle",
            )
            trigger = page.locator('form[data-repair-confirm] button[type="submit"]')
            trigger.click()
            dialog = page.locator("[data-ndt-f5-dialog]")
            dialog.wait_for(state="visible")
            confirm = page.locator("[data-ndt-f5-dialog-confirm]")
            cancel = page.locator("[data-ndt-f5-dialog-cancel]").last
            dialog_check = {
                "opened": dialog.is_visible(),
                "initial_confirm": confirm.evaluate("el => el === document.activeElement"),
            }
            page.keyboard.press("Tab")
            page.keyboard.press("Tab")
            dialog_check["tab_trapped"] = confirm.evaluate("el => el === document.activeElement")
            page.keyboard.press("Shift+Tab")
            dialog_check["shift_tab_trapped"] = cancel.evaluate("el => el === document.activeElement")
            page.screenshot(path=str(output / "admin_update_dialog_390x844.png"), full_page=True)
            page.keyboard.press("Escape")
            dialog_check["escape_closed"] = dialog.is_hidden()
            dialog_check["focus_restored"] = trigger.evaluate("el => el === document.activeElement")
            results.append({"screen": "admin_update_dialog", "viewport": "390x844", "dialog": dialog_check})
            context.close()

            regressions = (
                ("guest_home", None, reverse("home")),
                ("admin_rooms", "admin", reverse("quan_ly_phong")),
                ("tenant_bookings", "tenant", reverse("dat_phong_cua_toi")),
            )
            for name, role, path in regressions:
                context = browser.new_context(viewport={"width": 390, "height": 844})
                if role:
                    context.add_cookies([{
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": cookies[role],
                        "url": self.live_server_url,
                    }])
                page = context.new_page()
                page.route(
                    "**/media/phong_mau/**",
                    lambda route: route.fulfill(
                        status=200,
                        content_type="image/svg+xml",
                        body='<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360"></svg>',
                    ),
                )
                response = page.goto(self.live_server_url + path, wait_until="networkidle")
                leaked = page.locator('link[href*="repair_management_p6e.css"]').count() > 0
                results.append({
                    "screen": f"regression_{name}",
                    "viewport": "390x844",
                    "status": response.status if response else None,
                    "p6e_asset": leaked,
                })
                context.close()
            browser.close()

        report = {
            "database": connection.settings_dict["NAME"],
            "viewports": [item[0] for item in viewports],
            "results": results,
        }
        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        matrix = [item for item in results if item.get("screen") in {row[0] for row in screens}]
        for item in matrix:
            self.assertEqual(item["status"], 200, item)
            self.assertFalse(item["overflow"], item)
            self.assertEqual(item["broken_images"], 0, item)
            self.assertEqual(item["unlabeled"], [], item)
            self.assertEqual(item["small_targets"], [], item)
            self.assertTrue(item["p5"], item)
            self.assertTrue(item["module_asset"], item)
            self.assertTrue(item["focus_visible"], item)
            self.assertEqual(item["errors"], [], item)
            self.assertEqual(item["failed_requests"], [], item)
            if item["cells"]:
                self.assertEqual(item["cells"], item["labeled_cells"], item)
        for item in results:
            if item["screen"].startswith("regression_"):
                self.assertEqual(item["status"], 200, item)
                self.assertFalse(item["p6e_asset"], item)
            elif "dialog" in item:
                self.assertTrue(all(item["dialog"].values()), item)
            elif item not in matrix:
                self.assertEqual(item["status"], 200, item)
                self.assertFalse(item["overflow"], item)
                self.assertEqual(item["broken_images"], 0, item)
                self.assertTrue(item["p5"], item)
                self.assertTrue(item["module_asset"], item)
