"""Explicit browser QA for POST-P6 Shared Release Hardening."""

import json
import os
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright

from core.tests.visual_sidebar_help_center_qa import SidebarHelpCenterVisualQA


@override_settings(
    DEBUG=True,
    MEDIA_ROOT=Path(settings.BASE_DIR) / "media",
    ROOT_URLCONF="core.tests.urls_public_discovery_support_post_p6",
)
class SharedReleaseHardeningVisualQA(SidebarHelpCenterVisualQA):
    test_capture_sidebar_and_help_center = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        print(f"SHARED_RELEASE_BROWSER_DATABASE={connection.settings_dict['NAME']}")
        print(f"SHARED_RELEASE_BROWSER_PID={os.getpid()}")
        print(f"SHARED_RELEASE_BROWSER_SERVER={cls.live_server_url}")
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Shared release browser QA requires test_ndt_motel.")

    def test_shared_release_matrix(self):
        output = (
            Path(settings.BASE_DIR)
            / "luu_tru" / "kiem_thu"
            / "shared_release_hardening_post_p6_20261012" / "browser"
        )
        output.mkdir(parents=True, exist_ok=True)
        cookies = {
            "guest": None,
            "tenant": self._cookie(self.tenant_user),
            "admin": self._cookie(self.admin),
        }
        cases = [
            ("guest_home", "guest", "home", None, "public-discovery", "Trang chủ"),
            ("tenant_account", "tenant", "tai_khoan", None, "tenant-support", "Tài khoản"),
            ("admin_dashboard", "admin", "dashboard_admin", None, "admin-operations", "Tổng quan quản trị"),
            ("tenant_invoice", "tenant", "hoa_don_cua_toi", None, "tenant-payment", "Tài chính"),
            ("admin_rooms", "admin", "quan_ly_phong", None, "admin-operations", "Vận hành"),
        ]
        results = []
        console_errors = []
        failed_requests = []
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for width, height in ((1440, 900), (390, 844)):
                for label, role, route, args, panel_name, active_label in cases:
                    case = f"{label}_{width}x{height}"
                    context = browser.new_context(viewport={"width": width, "height": height})
                    if cookies[role]:
                        context.add_cookies([{
                            "name": settings.SESSION_COOKIE_NAME,
                            "value": cookies[role],
                            "url": self.live_server_url,
                        }])
                    page = context.new_page()
                    page.on(
                        "console",
                        lambda message, case=case: console_errors.append(
                            f"{case}:console:{message.text}"
                        ) if message.type == "error" else None,
                    )
                    page.on(
                        "pageerror",
                        lambda error, case=case: console_errors.append(f"{case}:page:{error}"),
                    )
                    page.on(
                        "requestfailed",
                        lambda request, case=case: failed_requests.append(
                            f"{case}:failed:{request.url}"
                        ),
                    )
                    page.on(
                        "response",
                        lambda response, case=case: failed_requests.append(
                            f"{case}:http-{response.status}:{response.url}"
                        ) if response.status >= 400 else None,
                    )

                    path = reverse(route, args=args)
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    self.assertIsNotNone(response, case)
                    self.assertEqual(response.status, 200, case)
                    page.locator("#ndtSupportToggle").wait_for(state="visible")
                    closed_shot = output / f"{case}_closed.png"
                    page.screenshot(path=str(closed_shot))

                    # Trigger native lazy loading before deciding whether an image is broken.
                    page.evaluate(
                        """async () => {
                            const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
                            const step = Math.max(300, Math.floor(innerHeight * .75));
                            const bottom = Math.max(0, document.documentElement.scrollHeight - innerHeight);
                            for (let y = 0; y <= bottom; y += step) {
                                window.scrollTo(0, y);
                                await pause(60);
                            }
                            window.scrollTo(0, bottom);
                            await pause(150);
                            window.scrollTo(0, 0);
                            await pause(100);
                        }"""
                    )
                    page.wait_for_function(
                        "[...document.images].every(image => image.complete)", timeout=5000
                    )

                    base = page.evaluate(
                        """({role}) => {
                            const icon = document.querySelector('link[rel~="icon"]');
                            const navRoots = [...document.querySelectorAll('#ndtSidebar,.ndt-flyout,.ndt-shell-topbar')];
                            const hrefs = navRoots.flatMap(root => [...root.querySelectorAll('a[href]')].map(a => a.getAttribute('href')));
                            const toggle = document.getElementById('ndtSupportToggle');
                            const t = toggle.getBoundingClientRect();
                            const overlappingControls = [...document.querySelectorAll('button,a,input,select,textarea,[role="button"]')]
                                .filter(el => !el.closest('#ndtSupport') && getComputedStyle(el).visibility === 'visible')
                                .filter(el => {
                                    const r = el.getBoundingClientRect();
                                    return r.width && r.height && r.left < t.right && r.right > t.left && r.top < t.bottom && r.bottom > t.top;
                                }).length;
                            return {
                                role,
                                bodyRole: [...document.body.classList].find(name => name.startsWith('ndt-role-')),
                                overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
                                brokenImages: [...document.images]
                                    .filter(img => !img.complete || !img.naturalWidth)
                                    .map(img => img.currentSrc || img.src),
                                favicon: icon ? icon.href : null,
                                activeLabels: [...document.querySelectorAll('.ndt-side-link.is-active .ndt-side-label')].map(el => el.textContent.trim()),
                                hrefs,
                                supportHeight: t.height,
                                overlappingControls,
                                skipTarget: document.querySelector('.ndt-skip-link')?.getAttribute('href'),
                                mainLandmark: document.querySelector('main#ndtMainContent')?.getAttribute('tabindex'),
                            };
                        }""",
                        {"role": role},
                    )
                    self.assertFalse(base["overflow"], case)
                    self.assertEqual(base["brokenImages"], [], case)
                    self.assertTrue(base["favicon"].endswith("/static/favicon.svg"), case)
                    self.assertGreaterEqual(base["supportHeight"], 44, case)
                    self.assertEqual(base["overlappingControls"], 0, case)
                    self.assertEqual(base["skipTarget"], "#ndtMainContent", case)
                    self.assertEqual(base["mainLandmark"], "-1", case)
                    self.assertIn(active_label, base["activeLabels"], case)
                    if role == "tenant":
                        self.assertFalse(any(href.startswith("/quan-ly-") or href.startswith("/smart-room/") for href in base["hrefs"]), case)
                    if role == "admin":
                        self.assertFalse(any("-cua-toi" in href or href.startswith("/tai-khoan/") for href in base["hrefs"]), case)

                    page.keyboard.press("Tab")
                    skip = page.locator(".ndt-skip-link")
                    self.assertTrue(skip.evaluate("el => el === document.activeElement"), case)
                    self.assertNotEqual(skip.evaluate("el => getComputedStyle(el).outlineStyle"), "none", case)
                    page.keyboard.press("Enter")
                    self.assertTrue(page.locator("#ndtMainContent").evaluate("el => el === document.activeElement"), case)

                    support = page.locator("#ndtSupportToggle")
                    support.focus()
                    page.keyboard.press("Enter")
                    self.assertTrue(page.locator("#ndtSupportPanel").is_visible(), case)
                    self.assertTrue(page.locator("#ndtSupportClose").evaluate("el => el === document.activeElement"), case)
                    support_box = page.locator("#ndtSupportPanel").bounding_box()
                    self.assertIsNotNone(support_box, case)
                    self.assertGreaterEqual(support_box["x"], 0, case)
                    self.assertGreaterEqual(support_box["y"], 0, case)
                    self.assertLessEqual(support_box["x"] + support_box["width"], width, case)
                    self.assertLessEqual(support_box["y"] + support_box["height"], height, case)
                    page.screenshot(path=str(output / f"{case}_support.png"))
                    page.keyboard.press("Escape")
                    self.assertTrue(support.evaluate("el => el === document.activeElement"), case)

                    page.evaluate(
                        """() => {
                            const toast = document.createElement('div');
                            toast.id = 'sharedReleaseToastProbe';
                            toast.className = 'ndt-toast is-visible';
                            document.getElementById('ndtToastRegion').appendChild(toast);
                        }"""
                    )
                    page.wait_for_timeout(100)
                    self.assertFalse(support.is_visible(), case)
                    page.evaluate("document.getElementById('sharedReleaseToastProbe').remove()")
                    support.wait_for(state="visible")

                    if width <= 900:
                        page.locator("#ndtMobileMenu").click()
                        self.assertTrue(page.locator("#ndtSidebarMobileClose").evaluate("el => el === document.activeElement"), case)
                        self.assertFalse(support.is_visible(), case)
                    trigger = page.locator(f'.ndt-panel-trigger[data-panel="{panel_name}"]').first
                    trigger.click()
                    panel = page.locator(f'.ndt-flyout[data-panel-id="{panel_name}"]')
                    panel.wait_for(state="visible", timeout=1000)
                    self.assertEqual(panel.get_attribute("role"), "dialog", case)
                    self.assertEqual(panel.get_attribute("aria-modal"), "true", case)
                    try:
                        page.wait_for_function(
                            """panelName => document.activeElement === document.querySelector(
                                `.ndt-flyout[data-panel-id="${panelName}"] .ndt-flyout-close`
                            )""",
                            arg=panel_name,
                            timeout=1000,
                        )
                    except PlaywrightTimeoutError:
                        active = page.evaluate(
                            """panelName => {
                                const close = document.querySelector(
                                    `.ndt-flyout[data-panel-id="${panelName}"] .ndt-flyout-close`
                                );
                                const before = document.activeElement;
                                close?.focus({preventScroll: true});
                                return {
                                    before: {tag: before?.tagName, id: before?.id, classes: before?.className},
                                    after: {
                                        tag: document.activeElement?.tagName,
                                        id: document.activeElement?.id,
                                        classes: document.activeElement?.className,
                                    },
                                    closeVisible: close ? getComputedStyle(close).visibility : null,
                                    closeDisabled: close?.disabled,
                                    inertAncestors: close ? [...document.querySelectorAll('[inert]')]
                                        .filter(node => node.contains(close)).map(node => node.className) : [],
                                };
                            }""",
                            panel_name,
                        )
                        self.fail(f"{case}: flyout focus escaped to {active}")
                    page.wait_for_timeout(250)
                    close_box = panel.locator(".ndt-flyout-close").bounding_box()
                    self.assertIsNotNone(close_box, case)
                    self.assertGreaterEqual(close_box["width"], 44, case)
                    self.assertGreaterEqual(close_box["height"], 44, case)
                    self.assertFalse(support.is_visible(), case)
                    page.screenshot(path=str(output / f"{case}_navigation.png"))
                    page.keyboard.press("Shift+Tab")
                    self.assertTrue(panel.evaluate("el => el.contains(document.activeElement)"), case)
                    page.keyboard.press("Escape")
                    panel.wait_for(state="hidden", timeout=1000)
                    self.assertFalse(page.locator("body").evaluate("el => el.classList.contains('ndt-mobile-nav-open')"), case)
                    if width <= 900:
                        self.assertTrue(page.locator("#ndtMobileMenu").evaluate("el => el === document.activeElement"), case)
                    else:
                        self.assertTrue(trigger.evaluate("el => el === document.activeElement"), case)

                    results.append({
                        "case": case,
                        "role": role,
                        "route": path,
                        "viewport": [width, height],
                        "status": response.status,
                        "closed": closed_shot.name,
                        "base": base,
                        "panel": panel_name,
                        "server": self.live_server_url,
                    })
                    context.close()
            browser.close()

        report = {
            "boundary": "POST-P6 — SHARED RELEASE HARDENING",
            "server": self.live_server_url,
            "cases": results,
            "console_errors": console_errors,
            "failed_requests": failed_requests,
        }
        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self.assertEqual(console_errors, [])
        self.assertEqual(failed_requests, [])


del SidebarHelpCenterVisualQA
