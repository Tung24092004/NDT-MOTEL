"""Explicit support panel browser QA against an isolated test database."""

import json
from pathlib import Path

from django.conf import settings
from django.urls import reverse
from playwright.sync_api import sync_playwright

from core.tests.visual_sidebar_help_center_qa import SidebarHelpCenterVisualQA


class SupportPanelVisualQA(SidebarHelpCenterVisualQA):
    test_capture_sidebar_and_help_center = None

    def setUp(self):
        super().setUp()
        self.invoice.trang_thai = "chua_thanh_toan"
        self.invoice.save(update_fields=["trang_thai"])

    def test_support_panel(self):
        output = Path(settings.BASE_DIR) / "luu_tru/kiem_thu/support_panel_phase4_20261002"
        output.mkdir(parents=True, exist_ok=True)
        cookies = {"guest": None, "tenant": self._cookie(self.tenant_user), "admin": self._cookie(self.admin)}
        cases = [("guest", "home"), ("tenant", "tai_khoan"),
                 ("tenant", "thanh_toan_hoa_don_cua_toi"), ("admin", "dashboard_admin"),
                 ("admin", "tao_hoa_don"), ("admin", "smart_room_dashboard")]
        results = []
        errors = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True)
            for width, height in [(1440, 900), (1024, 768), (768, 900), (390, 844)]:
                for role, route in cases:
                    label = f"{role}_{route}_{width}x{height}"
                    context = browser.new_context(viewport={"width": width, "height": height})
                    if cookies[role]:
                        context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[role], "url": self.live_server_url}])
                    page = context.new_page()
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
                    args = [self.invoice.pk] if route == "thanh_toan_hoa_don_cua_toi" else None
                    response = page.goto(self.live_server_url + reverse(route, args=args), wait_until="networkidle")
                    self.assertEqual(response.status, 200)
                    self.assertEqual(page.url, self.live_server_url + reverse(route, args=args))
                    initial_metrics = page.evaluate("""() => ({
                        overflow:document.documentElement.scrollWidth > document.documentElement.clientWidth,
                        brokenImages:[...document.images].filter(el => !el.complete || !el.naturalWidth).length
                    })""")
                    self.assertFalse(initial_metrics["overflow"], label)
                    self.assertEqual(initial_metrics["brokenImages"], 0, label)
                    toggle = page.locator("#ndtSupportToggle")
                    panel = page.locator("#ndtSupportPanel")
                    if not toggle.is_visible():
                        page.screenshot(path=str(output / f"{label}_blocked.png"))
                        print(json.dumps(page.evaluate("""() => ({
                            body:document.body.className,
                            overlaps:[...document.querySelectorAll('a,button,input,select,textarea,video')].map(el => ({
                                text:el.textContent.trim().slice(0,60), rect:el.getBoundingClientRect().toJSON(),
                                visibility:getComputedStyle(el).visibility
                            })).filter(el => el.rect.right > innerWidth - 200 && el.rect.bottom > innerHeight - 240 && el.rect.top < innerHeight && el.rect.width)
                        })"""), ensure_ascii=True))
                    self.assertTrue(toggle.is_visible(), label)
                    self.assertFalse(panel.is_visible())
                    self.assertGreaterEqual(toggle.bounding_box()["height"], 44)
                    page.screenshot(path=str(output / f"{label}_closed.png"))
                    toggle.focus()
                    page.keyboard.press("Enter")
                    self.assertTrue(panel.is_visible())
                    self.assertEqual(toggle.get_attribute("aria-expanded"), "true")
                    self.assertTrue(page.locator("#ndtSupportClose").evaluate("el => el === document.activeElement"))
                    focus = page.locator("#ndtSupportClose").evaluate("el => ({visible:el.matches(':focus-visible'), outline:getComputedStyle(el).outlineWidth})")
                    self.assertTrue(focus["visible"])
                    self.assertEqual(focus["outline"], "3px")
                    page.screenshot(path=str(output / f"{label}_open.png"))
                    panel_box = panel.bounding_box()
                    self.assertGreaterEqual(panel_box["y"], 80)
                    self.assertLessEqual(panel_box["x"] + panel_box["width"], width)
                    page.keyboard.press("Escape")
                    self.assertFalse(panel.is_visible())
                    self.assertTrue(toggle.evaluate("el => el === document.activeElement"))
                    toggle.click()
                    page.locator("#ndtSupportClose").click()
                    self.assertFalse(panel.is_visible())
                    toggle.click()
                    page.mouse.click(width - 8, 120)
                    self.assertFalse(panel.is_visible())
                    toggle.click()
                    toggle.click()
                    self.assertFalse(panel.is_visible())
                    # Tab can leave this nonmodal navigation without trapping page controls.
                    toggle.click()
                    page.keyboard.press("Shift+Tab")
                    page.keyboard.press("Shift+Tab")
                    self.assertFalse(panel.is_visible())
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    page.wait_for_timeout(100)
                    bottom_overlap = page.evaluate("""() => {
                        const toggle = document.getElementById('ndtSupportToggle');
                        if (toggle.hidden) return false;
                        const a = toggle.getBoundingClientRect();
                        return [...document.querySelectorAll('form button, form input, video')].some(el => {
                            const b = el.getBoundingClientRect();
                            return b.width && b.height && b.left < a.right && b.right > a.left && b.top < a.bottom && b.bottom > a.top;
                        });
                    }""")
                    self.assertFalse(bottom_overlap, label)
                    page.evaluate("window.scrollTo(0, 0)")
                    page.wait_for_timeout(100)
                    toggle.click()
                    if width <= 900:
                        page.locator("#ndtMobileMenu").click()
                        page.wait_for_timeout(100)
                        self.assertFalse(panel.is_visible())
                        self.assertFalse(toggle.is_visible())
                        page.screenshot(path=str(output / f"{label}_drawer.png"))
                        page.keyboard.press("Escape")
                    else:
                        page.locator('.ndt-panel-trigger[data-panel]').first.click()
                        page.wait_for_timeout(100)
                        self.assertFalse(panel.is_visible())
                        self.assertFalse(toggle.is_visible())
                        page.keyboard.press("Escape")
                    page.wait_for_timeout(100)
                    self.assertTrue(toggle.is_visible())
                    toggle.click()
                    link = page.locator(".ndt-support-topics a").first
                    fragment = link.get_attribute("href").split("#")[1]
                    link.click()
                    page.wait_for_load_state("networkidle")
                    self.assertTrue(page.locator(f"#{fragment}").evaluate("el => el.open"))
                    self.assertFalse(panel.is_visible())
                    metrics = page.evaluate("""() => ({
                        overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
                        brokenImages: [...document.images].filter(el => !el.complete || !el.naturalWidth).length,
                        hash: location.hash,
                    })""")
                    self.assertFalse(metrics["overflow"], label)
                    self.assertEqual(metrics["brokenImages"], 0, label)
                    results.append({"case": label, "viewport": [width, height], "focus": focus,
                                    "bottom_overlap": bottom_overlap, "initial_metrics": initial_metrics, "metrics": metrics})
                    context.close()
            for role, cookie in cookies.items():
                context = browser.new_context(java_script_enabled=False)
                if cookie:
                    context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
                page = context.new_page()
                page.goto(self.live_server_url + reverse("home"))
                self.assertGreater(page.locator('#ndtSidebar a[href="' + reverse("trung_tam_tro_giup") + '"]').count(), 0)
                self.assertTrue(page.locator('.ndt-support-fallback').is_visible())
                context.close()
            browser.close()
        (output / "report.json").write_text(json.dumps({"cases": results, "console_errors": errors}, ensure_ascii=False, indent=2), encoding="utf-8")
        self.assertEqual(errors, [])


del SidebarHelpCenterVisualQA
