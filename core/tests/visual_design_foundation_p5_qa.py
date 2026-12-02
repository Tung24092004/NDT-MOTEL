"""Browser QA for the isolated P5 foundation and representative regressions."""

import json
import os
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.template.loader import render_to_string
from django.test import Client, override_settings
from django.urls import reverse
from playwright.sync_api import sync_playwright

from core.models import CoSo, NguoiThue, Phong


@override_settings(MEDIA_ROOT=Path(settings.BASE_DIR) / "media")
class DesignFoundationP5VisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def setUp(self):
        self.tenant_user = User.objects.create_user("p5-tenant")
        self.admin_user = User.objects.create_user("p5-admin", is_staff=True)
        NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Người thuê kiểm chứng P5",
            cccd="000000010505",
            so_dien_thoai="0900010505",
        )
        facility = CoSo.objects.create(
            ten_co_so="NDT Sơn Trà",
            dia_chi="12 Ngô Quyền",
            quan="Sơn Trà",
        )
        for index, kind in enumerate((
            "phong_tieu_chuan", "phong_cao_cap", "phong_gac_lung", "can_ho_mini"
        ), start=1):
            Phong.objects.create(
                co_so=facility,
                so_phong=f"P5-{index:02d}",
                loai_phong=kind,
                gia_thue=Decimal("3000000") + index * Decimal("200000"),
                dien_tich=Decimal("24") + index,
                so_nguoi_toi_da=2,
            )

    @staticmethod
    def _cookie(user):
        if user is None:
            return None
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _watch(page):
        errors, failures = [], []
        page.on("console", lambda message: errors.append(message.text)
                if message.type == "error" else None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("requestfailed", lambda request: failures.append({
            "url": request.url,
            "failure": request.failure,
        }))
        return errors, failures

    def test_foundation_and_representative_screens(self):
        baseline = os.environ.get("NDT_P5_BASELINE") == "1"
        label = os.environ.get("NDT_P5_QA_LABEL", "design_foundation_p5_20261004_after")
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / label
        output.mkdir(parents=True, exist_ok=True)
        chrome = os.environ.get(
            "CHROME_PATH",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        )
        viewports = ((1440, 900), (1024, 768), (768, 900), (390, 844))
        cookies = {
            "guest": None,
            "tenant": self._cookie(self.tenant_user),
            "admin": self._cookie(self.admin_user),
        }
        screens = (
            ("guest_home", "guest", reverse("home")),
            ("tenant_bookings", "tenant", reverse("dat_phong_cua_toi")),
            ("admin_rooms", "admin", reverse("quan_ly_phong")),
        )
        report = {"baseline": baseline, "screens": [], "harness": []}

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)

            # Representative screens prove that opt-in P5 files do not alter legacy pages.
            for name, role, path in screens:
                for width, height in ((1440, 900), (390, 844)):
                    context = browser.new_context(viewport={"width": width, "height": height})
                    if cookies[role]:
                        context.add_cookies([{
                            "name": settings.SESSION_COOKIE_NAME,
                            "value": cookies[role],
                            "url": self.live_server_url,
                        }])
                    page = context.new_page()
                    errors, failures = self._watch(page)
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    page.screenshot(path=str(output / f"{name}_{width}x{height}.png"), full_page=False)
                    metrics = page.evaluate("""() => ({
                        documentWidth: document.documentElement.clientWidth,
                        scrollWidth: document.documentElement.scrollWidth,
                        foundationLoaded: Boolean(document.querySelector('link[href*="foundation/p5.css"]')),
                    })""")
                    report["screens"].append({
                        "name": name,
                        "role": role,
                        "viewport": f"{width}x{height}",
                        "status": response.status if response else None,
                        "console_errors": errors,
                        "failed_requests": failures,
                        "metrics": metrics,
                    })
                    context.close()

            if not baseline:
                markup = render_to_string(
                    "core/tests/design_foundation_p5_harness.html",
                    {"live_server_url": self.live_server_url},
                )
                for width, height in viewports:
                    context = browser.new_context(
                        viewport={"width": width, "height": height},
                        reduced_motion="reduce",
                    )
                    page = context.new_page()
                    errors, failures = self._watch(page)
                    page.set_content(markup, wait_until="networkidle")
                    primary = page.locator(".ndt-f5-button--primary").first
                    page.mouse.move(width - 1, height - 1)
                    page.wait_for_timeout(30)
                    primary_default = primary.evaluate("element => getComputedStyle(element).backgroundColor")
                    primary.hover()
                    page.wait_for_timeout(30)
                    primary_hover = primary.evaluate("element => getComputedStyle(element).backgroundColor")
                    invalid_control = page.locator('[aria-invalid="true"]')
                    invalid_control.focus()
                    focus_outline = invalid_control.evaluate("element => getComputedStyle(element).outlineStyle")
                    page.screenshot(
                        path=str(output / f"foundation_{width}x{height}_full.png"),
                        full_page=True,
                    )

                    opener = page.locator("[data-ndt-f5-dialog-open]")
                    opener.focus()
                    page.keyboard.press("Enter")
                    dialog = page.locator("[data-ndt-f5-dialog]")
                    page.wait_for_timeout(80)
                    dialog.screenshot(path=str(output / f"foundation_{width}x{height}_dialog.png"))
                    focus_open = page.evaluate("document.activeElement.dataset.ndtF5DialogConfirm === ''")
                    page.keyboard.press("Tab")
                    trapped_forward = page.evaluate("document.activeElement.hasAttribute('data-ndt-f5-dialog-cancel')")
                    page.keyboard.press("Shift+Tab")
                    trapped_backward = page.evaluate("document.activeElement.hasAttribute('data-ndt-f5-dialog-confirm')")
                    dialog_copy = page.evaluate("""() => ({
                        title: document.querySelector('[data-ndt-f5-dialog-title]').textContent.trim(),
                        message: document.querySelector('[data-ndt-f5-dialog-message]').textContent.trim(),
                        buttonsVisible: [...document.querySelectorAll('.ndt-f5-dialog__actions .ndt-f5-button')]
                            .every((button) => button.getClientRects().length > 0),
                    })""")
                    page.keyboard.press("Escape")
                    escape_closed = dialog.get_attribute("hidden") is not None
                    focus_restored = page.evaluate("document.activeElement.hasAttribute('data-ndt-f5-dialog-open')")
                    opener.click()
                    page.locator(".ndt-f5-dialog__backdrop").click(position={"x": 2, "y": 2})
                    backdrop_closed = dialog.get_attribute("hidden") is not None
                    backdrop_focus_restored = page.evaluate(
                        "document.activeElement.hasAttribute('data-ndt-f5-dialog-open')"
                    )

                    metrics = page.evaluate("""() => ({
                        documentWidth: document.documentElement.clientWidth,
                        scrollWidth: document.documentElement.scrollWidth,
                        rootCount: document.querySelectorAll('.ndt-f5').length,
                        buttons: document.querySelectorAll('.ndt-f5-button').length,
                        badges: document.querySelectorAll('.ndt-f5-badge').length,
                        alerts: document.querySelectorAll('.ndt-f5-alert').length,
                        tableRows: document.querySelectorAll('.ndt-f5-table tbody tr').length,
                        mobileCards: [...document.querySelectorAll('.ndt-f5-table tbody tr')]
                            .every((row) => getComputedStyle(row).display === (innerWidth <= 720 ? 'grid' : 'table-row')),
                        smallTargets: [...document.querySelectorAll('[data-p5-target]')]
                            .filter((element) => element.getClientRects().length > 0)
                            .filter((element) => {
                                const box = element.getBoundingClientRect();
                                return box.width < 40 || box.height < 40;
                            }).map((element) => element.textContent.trim() || element.getAttribute('aria-label')),
                        dataCells: document.querySelectorAll('.ndt-f5-table tbody td').length,
                        labeledDataCells: document.querySelectorAll('.ndt-f5-table tbody td[data-label]:not([data-label=""])').length,
                        visibleDataCells: [...document.querySelectorAll('.ndt-f5-table tbody td')]
                            .filter((cell) => cell.getClientRects().length > 0).length,
                        longTextFits: [...document.querySelectorAll('.ndt-f5-page-header__description, .ndt-f5-table tbody td')]
                            .every((element) => element.scrollWidth <= element.clientWidth),
                        disabledState: document.querySelector('.ndt-f5-button:disabled').disabled,
                        loadingState: (() => {
                            const button = document.querySelector('.ndt-f5-button[aria-busy="true"]');
                            return button.getAttribute('aria-disabled') === 'true'
                                && getComputedStyle(button, '::before').content !== 'none';
                        })(),
                        ordinaryButtonBorder: getComputedStyle(document.querySelector('.ndt-f5-button--neutral')).borderTopStyle,
                        primaryIsFilled: getComputedStyle(document.querySelector('.ndt-f5-button--primary')).backgroundColor
                            !== 'rgba(0, 0, 0, 0)',
                        invalidBorder: getComputedStyle(document.querySelector('[aria-invalid="true"]')).borderColor,
                        activePage: document.querySelector('.ndt-f5-pagination [aria-current="page"]').textContent.trim(),
                    })""")
                    report["harness"].append({
                        "viewport": f"{width}x{height}",
                        "console_errors": errors,
                        "failed_requests": failures,
                        "focus_open": focus_open,
                        "dialog_copy": dialog_copy,
                        "primary_default": primary_default,
                        "primary_hover": primary_hover,
                        "focus_outline": focus_outline,
                        "trapped_forward": trapped_forward,
                        "trapped_backward": trapped_backward,
                        "escape_closed": escape_closed,
                        "focus_restored": focus_restored,
                        "backdrop_closed": backdrop_closed,
                        "backdrop_focus_restored": backdrop_focus_restored,
                        "metrics": metrics,
                    })
                    context.close()

            browser.close()

        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        for screen in report["screens"]:
            self.assertEqual(screen["status"], 200, screen)
            self.assertEqual(screen["console_errors"], [], screen)
            self.assertEqual(screen["failed_requests"], [], screen)
            self.assertEqual(screen["metrics"]["scrollWidth"], screen["metrics"]["documentWidth"], screen)
            self.assertFalse(screen["metrics"]["foundationLoaded"], screen)
        if not baseline:
            self.assertEqual(len(report["harness"]), 4)
            for case in report["harness"]:
                self.assertEqual(case["console_errors"], [], case)
                self.assertEqual(case["failed_requests"], [], case)
                self.assertEqual(case["metrics"]["scrollWidth"], case["metrics"]["documentWidth"], case)
                self.assertGreaterEqual(case["metrics"]["buttons"], 7, case)
                self.assertGreaterEqual(case["metrics"]["badges"], 5, case)
                self.assertGreaterEqual(case["metrics"]["alerts"], 4, case)
                self.assertTrue(case["metrics"]["mobileCards"], case)
                self.assertEqual(case["metrics"]["smallTargets"], [], case)
                self.assertEqual(case["metrics"]["dataCells"], case["metrics"]["labeledDataCells"], case)
                self.assertEqual(case["metrics"]["dataCells"], case["metrics"]["visibleDataCells"], case)
                self.assertTrue(case["metrics"]["longTextFits"], case)
                self.assertTrue(case["metrics"]["disabledState"], case)
                self.assertTrue(case["metrics"]["loadingState"], case)
                self.assertEqual(case["metrics"]["ordinaryButtonBorder"], "solid", case)
                self.assertTrue(case["metrics"]["primaryIsFilled"], case)
                self.assertEqual(case["metrics"]["activePage"], "2", case)
                self.assertNotEqual(case["primary_default"], case["primary_hover"], case)
                self.assertEqual(case["focus_outline"], "solid", case)
                self.assertTrue(case["focus_open"], case)
                self.assertEqual(case["dialog_copy"]["title"], "Xóa bản ghi này?", case)
                self.assertIn("hậu quả", case["dialog_copy"]["message"], case)
                self.assertTrue(case["dialog_copy"]["buttonsVisible"], case)
                self.assertTrue(case["trapped_forward"], case)
                self.assertTrue(case["trapped_backward"], case)
                self.assertTrue(case["escape_closed"], case)
                self.assertTrue(case["focus_restored"], case)
                self.assertTrue(case["backdrop_closed"], case)
                self.assertTrue(case["backdrop_focus_restored"], case)
