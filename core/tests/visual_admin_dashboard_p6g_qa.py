"""Explicit isolated browser QA for P6G Admin Dashboard."""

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
from django.urls import resolve, reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, HopDong, NguoiThue, Phong
from core.booking_identifiers import booking_business_reference


class AdminDashboardP6GVisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("P6G browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        self.admin = User.objects.create_user("p6g-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("p6g-tenant")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Nguyễn Minh Dashboard",
            cccd="000000000861",
            so_dien_thoai="0900000861",
        )
        self.other_tenant = NguoiThue.objects.create(
            ho_ten="Trần An Dashboard",
            cccd="000000000862",
            so_dien_thoai="0900000862",
        )
        self.facility = CoSo.objects.create(
            ten_co_so="Cơ sở Dashboard P6G",
            dia_chi="Dữ liệu kiểm thử cô lập",
            quan="Quận QA",
        )
        self.rooms = [
            Phong.objects.create(
                co_so=self.facility,
                so_phong=f"P6G-{index}",
                gia_thue=Decimal("2500000"),
                dien_tich=Decimal("24"),
                so_nguoi_toi_da=3,
                trang_thai=("bao_tri" if index == 4 else "trong"),
            )
            for index in range(1, 7)
        ]
        today = timezone.localdate()
        statuses = ("cho_duyet", "da_duyet", "tu_choi", "da_huy", "da_duyet")
        self.bookings = []
        for index, status in enumerate(statuses):
            self.bookings.append(
                DatPhong.objects.create(
                    nguoi_thue=(self.tenant if index % 2 == 0 else self.other_tenant),
                    phong=self.rooms[index],
                    ngay_nhan_phong=today + timedelta(days=index),
                    ngay_tra_du_kien=today + timedelta(days=90 + index),
                    so_thang_thue=3,
                    tien_coc_du_kien=Decimal("500000"),
                    trang_thai=status,
                    ma_hien_thi=booking_business_reference(),
                )
            )
        HopDong.objects.create(
            dat_phong=self.bookings[1],
            so_hop_dong="P6G-ACTIVE",
            ngay_bat_dau=today - timedelta(days=10),
            ngay_ket_thuc=today + timedelta(days=90),
            tien_thue_thang=Decimal("2500000"),
            trang_thai="dang_hieu_luc",
        )

    @staticmethod
    def _metric_names():
        return (
            "tong_phong", "phong_trong", "phong_da_dat", "phong_dang_thue", "phong_bao_tri",
            "tong_nguoi_thue", "tong_dat_phong", "dat_phong_cho_duyet", "dat_phong_da_duyet",
            "dat_phong_tu_choi", "dat_phong_da_huy", "tong_hop_dong", "hop_dong_dang_hieu_luc",
            "hop_dong_sap_het_han", "hop_dong_cho_hieu_luc", "hop_dong_da_het_han",
        )

    def _session_cookie(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def _expected_context(self):
        client = Client()
        client.force_login(self.admin)
        response = client.get(reverse("dashboard_admin"))
        self.assertEqual(response.status_code, 200)
        return {name: response.context[name] for name in self._metric_names()}

    def test_admin_dashboard_p6g(self):
        relative_output = os.environ.get(
            "NDT_P6G_QA_OUTPUT",
            "admin_dashboard_p6g_20261008_after/final",
        )
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / relative_output
        output.mkdir(parents=True, exist_ok=True)
        expect_p5 = os.environ.get("NDT_P6G_EXPECT_P5") == "1"
        expected_populated = self._expected_context()
        cookies = {
            self.admin.pk: self._session_cookie(self.admin),
            self.tenant_user.pk: self._session_cookie(self.tenant_user),
        }
        viewports = {
            "1440": (1440, 900),
            "1024": (1024, 768),
            "768": (768, 900),
            "390": (390, 844),
        }
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        results = []
        all_hrefs = set()

        def capture(browser, screen, user, path, viewport_name, width, height, screenshot=True):
            context = browser.new_context(viewport={"width": width, "height": height})
            if user is not None:
                context.add_cookies([{
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": cookies[user.pk],
                    "url": self.live_server_url,
                }])
            page = context.new_page()
            errors = []
            failed = []
            page.on(
                "console",
                lambda message: errors.append(f"console:{message.type}:{message.text}")
                if message.type == "error" else None,
            )
            page.on("pageerror", lambda error: errors.append(f"page:{error}"))
            page.on("requestfailed", lambda request: failed.append(request.url))
            response = page.goto(self.live_server_url + path, wait_until="networkidle")
            root = page.locator("[data-dashboard-screen]")
            data = root.evaluate(
                """root => {
                    const controls = [...root.querySelectorAll('a[href], button')];
                    const first = controls[0];
                    if (first) first.focus();
                    const focusStyle = first ? getComputedStyle(first) : null;
                    const cells = [...root.querySelectorAll('tbody td')];
                    return {
                        cw: document.documentElement.clientWidth,
                        sw: document.documentElement.scrollWidth,
                        broken: [...root.querySelectorAll('img')].filter(i => i.complete && i.naturalWidth === 0).length,
                        metrics: Object.fromEntries([...root.querySelectorAll('[data-dashboard-metric]')]
                            .map(el => [el.dataset.dashboardMetric, el.textContent.trim()])),
                        hrefs: [...root.querySelectorAll('a[href]')].map(el => el.getAttribute('href')),
                        bookingRows: root.querySelectorAll('[data-booking-id]').length,
                        text: root.innerText,
                        hasP5: root.classList.contains('ndt-f5'),
                        p5Asset: [...document.styleSheets].some(sheet => (sheet.href || '').includes('/foundation/p5.css')),
                        moduleAsset: [...document.styleSheets].some(sheet => (sheet.href || '').includes('/admin_dashboard_p6g.css')),
                        smallTargets: controls.filter(el => {
                            const rect = el.getBoundingClientRect();
                            return rect.width > 0 && rect.height > 0 && (rect.width < 40 || rect.height < 40);
                        }).length,
                        focusVisible: !first || (focusStyle.outlineStyle !== 'none' && focusStyle.outlineWidth !== '0px'),
                        cellCount: cells.length,
                        labeledCellCount: cells.filter(cell => {
                            const value = getComputedStyle(cell, '::before').content;
                            return cell.hasAttribute('data-label') && value && value !== 'none' && value !== 'normal' && value !== '\"\"';
                        }).length,
                    };
                }"""
            )
            all_hrefs.update(data["hrefs"])
            filename = f"{screen}_{viewport_name}.png"
            if screenshot:
                page.screenshot(path=str(output / filename), full_page=True)
            result = {
                "screen": screen,
                "viewport": viewport_name,
                "width": width,
                "height": height,
                "status": response.status if response else None,
                "overflow": data["sw"] > data["cw"],
                "broken_images": data["broken"],
                "errors": errors,
                "failed_requests": failed,
                "metrics": data["metrics"],
                "booking_rows": data["bookingRows"],
                "has_p5": data["hasP5"],
                "p5_asset": data["p5Asset"],
                "module_asset": data["moduleAsset"],
                "small_targets": data["smallTargets"],
                "focus_visible": data["focusVisible"],
                "cell_count": data["cellCount"],
                "labeled_cell_count": data["labeledCellCount"],
                "screenshot": filename if screenshot else None,
            }
            self.assertNotIn("cho_duyet", data["text"])
            self.assertNotIn("tu_choi", data["text"])
            self.assertNotIn("da_huy", data["text"])
            results.append(result)
            context.close()
            return result

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for viewport_name, (width, height) in viewports.items():
                capture(
                    browser, "admin_dashboard_populated", self.admin,
                    reverse("dashboard_admin"), viewport_name, width, height,
                )
            browser.close()

        HopDong.objects.all().delete()
        DatPhong.objects.all().delete()
        expected_empty = self._expected_context()

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            capture(browser, "admin_dashboard_empty", self.admin, reverse("dashboard_admin"), "1440", 1440, 900)
            capture(browser, "admin_dashboard_empty", self.admin, reverse("dashboard_admin"), "390", 390, 844)

            regression_cases = (
                ("regression_guest_home", None, reverse("home")),
                ("regression_tenant_account", self.tenant_user, reverse("tai_khoan")),
                ("regression_admin_notifications", self.admin, reverse("quan_ly_thong_bao")),
            )
            for screen, user, path in regression_cases:
                context = browser.new_context(viewport={"width": 390, "height": 844})
                if user is not None:
                    context.add_cookies([{
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": cookies[user.pk],
                        "url": self.live_server_url,
                    }])
                page = context.new_page()
                response = page.goto(self.live_server_url + path, wait_until="networkidle")
                leaked = page.locator('link[href*="admin_dashboard_p6g.css"]').count()
                results.append({
                    "screen": screen,
                    "viewport": "390",
                    "status": response.status if response else None,
                    "asset_leak": leaked,
                    "screenshot": None,
                })
                context.close()
            browser.close()

        for href in all_hrefs:
            self.assertTrue(href and href.startswith("/"), href)
            resolve(urlsplit(href).path)

        report = {
            "expected_populated": expected_populated,
            "expected_empty": expected_empty,
            "expect_p5": expect_p5,
            "results": results,
        }
        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        for result in results:
            self.assertEqual(result["status"], 200, result)
            if "asset_leak" in result:
                self.assertEqual(result["asset_leak"], 0, result)
                continue
            self.assertFalse(result["overflow"], result)
            self.assertEqual(result["broken_images"], 0, result)
            self.assertEqual(result["errors"], [], result)
            self.assertEqual(result["failed_requests"], [], result)
            if result["screen"] == "admin_dashboard_populated":
                self.assertEqual(result["booking_rows"], 5, result)
                for name, value in expected_populated.items():
                    if name in result["metrics"]:
                        self.assertEqual(result["metrics"][name], str(value), result)
            else:
                self.assertEqual(result["booking_rows"], 0, result)
            if expect_p5:
                self.assertTrue(result["has_p5"], result)
                self.assertTrue(result["p5_asset"], result)
                self.assertTrue(result["module_asset"], result)
                self.assertEqual(result["small_targets"], 0, result)
                self.assertTrue(result["focus_visible"], result)
                if result["viewport"] == "390" and result["cell_count"]:
                    self.assertEqual(result["labeled_cell_count"], result["cell_count"], result)
