"""Visual acceptance for the P1 home shell; run this module directly."""

import json
import os
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import sync_playwright


@override_settings(MEDIA_ROOT=Path(settings.BASE_DIR) / "media")
class HomeShellP1VisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def test_home_shell_viewport_matrix(self):
        label = os.environ.get("HOME_SHELL_QA_LABEL", "home_shell_p1")
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / label
        output.mkdir(parents=True, exist_ok=True)
        chrome = os.environ.get(
            "CHROME_PATH",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        )
        viewports = (
            (1440, 900),
            (1024, 768),
            (768, 900),
            (390, 844),
        )
        report = {"cases": [], "console_errors": [], "failed_requests": []}

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=chrome,
                headless=True,
            )
            for width, height in viewports:
                context = browser.new_context(
                    viewport={"width": width, "height": height},
                    device_scale_factor=1,
                )
                page = context.new_page()
                console_errors = []
                failed_requests = []
                page.on(
                    "console",
                    lambda message, errors=console_errors: errors.append(message.text)
                    if message.type == "error"
                    else None,
                )
                page.on(
                    "pageerror",
                    lambda error, errors=console_errors: errors.append(str(error)),
                )
                page.on(
                    "requestfailed",
                    lambda request, failures=failed_requests: failures.append(
                        {"url": request.url, "failure": request.failure}
                    ),
                )
                response = page.goto(
                    self.live_server_url + reverse("home"),
                    wait_until="networkidle",
                )
                page.evaluate("localStorage.removeItem('ndtSidebarCollapsed')")
                page.reload(wait_until="networkidle")

                def metrics():
                    return page.evaluate(
                        """() => {
                            const rect = (selector) => {
                                const box = document.querySelector(selector).getBoundingClientRect();
                                return {
                                    left: box.left, right: box.right,
                                    top: box.top, bottom: box.bottom,
                                    width: box.width, height: box.height,
                                };
                            };
                            const body = getComputedStyle(document.body);
                            const hero = document.querySelector('.ndt-home-hero');
                            const activeSlide = document.querySelector('.ndt-home-slide.is-active');
                            const slideStyle = getComputedStyle(activeSlide);
                            return {
                                bodyPaddingLeft: parseFloat(body.paddingLeft),
                                bodyPaddingTop: parseFloat(body.paddingTop),
                                documentWidth: document.documentElement.clientWidth,
                                scrollWidth: document.documentElement.scrollWidth,
                                sidebar: rect('#ndtSidebar'),
                                topbar: rect('.ndt-shell-topbar'),
                                main: rect('.site-main'),
                                home: rect('.ndt-home'),
                                hero: rect('.ndt-home-hero'),
                                heroBorderRadius: getComputedStyle(hero).borderRadius,
                                heroBackgroundSize: slideStyle.backgroundSize,
                                heroBackgroundPosition: slideStyle.backgroundPosition,
                                collapsed: document.body.classList.contains('ndt-sidebar-collapsed'),
                                mobileOpen: document.body.classList.contains('ndt-mobile-nav-open'),
                            };
                        }"""
                    )

                initial = metrics()
                page.screenshot(
                    path=str(output / f"guest_home_{width}x{height}_expanded.png"),
                    full_page=False,
                )
                case = {
                    "viewport": f"{width}x{height}",
                    "status": response.status if response else None,
                    "initial": initial,
                    "console_errors": console_errors,
                    "failed_requests": failed_requests,
                }

                if width > 900:
                    page.locator("#ndtSidebarCollapse").click()
                    page.wait_for_timeout(250)
                    case["collapsed"] = metrics()
                    page.screenshot(
                        path=str(output / f"guest_home_{width}x{height}_collapsed.png"),
                        full_page=False,
                    )
                else:
                    page.locator("#ndtMobileMenu").click()
                    page.wait_for_timeout(250)
                    case["drawer"] = metrics()
                    page.screenshot(
                        path=str(output / f"guest_home_{width}x{height}_drawer.png"),
                        full_page=False,
                    )

                report["cases"].append(case)
                report["console_errors"].extend(console_errors)
                report["failed_requests"].extend(failed_requests)
                context.close()
            browser.close()

        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        self.assertTrue(all(case["status"] == 200 for case in report["cases"]))
        self.assertEqual(report["console_errors"], [], report["console_errors"])
        for case in report["cases"]:
            initial = case["initial"]
            self.assertEqual(initial["scrollWidth"], initial["documentWidth"], case)
            if int(case["viewport"].split("x", 1)[0]) > 900:
                viewport_height = int(case["viewport"].split("x", 1)[1])
                self.assertEqual(initial["bodyPaddingTop"], 0, case)
                self.assertAlmostEqual(
                    initial["main"]["left"],
                    initial["sidebar"]["right"],
                    delta=1,
                )
                self.assertAlmostEqual(initial["hero"]["left"], initial["sidebar"]["right"], delta=1)
                self.assertAlmostEqual(initial["hero"]["right"], initial["documentWidth"], delta=1)
                self.assertAlmostEqual(initial["hero"]["top"], 0, delta=1)
                self.assertGreaterEqual(initial["hero"]["height"], viewport_height * 0.98)
                self.assertAlmostEqual(
                    case["collapsed"]["main"]["left"],
                    case["collapsed"]["sidebar"]["right"],
                    delta=1,
                )
                self.assertAlmostEqual(
                    case["collapsed"]["hero"]["left"],
                    case["collapsed"]["sidebar"]["right"],
                    delta=1,
                )
            else:
                self.assertAlmostEqual(initial["hero"]["left"], 0, delta=1)
                self.assertAlmostEqual(initial["hero"]["right"], initial["documentWidth"], delta=1)
                self.assertAlmostEqual(initial["hero"]["top"], initial["topbar"]["bottom"], delta=1)
                self.assertTrue(case["drawer"]["mobileOpen"], case)

