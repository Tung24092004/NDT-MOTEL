"""Browser acceptance for the four-slide P2 home hero; run directly only."""

import json
import os
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings
from django.urls import reverse
from playwright.sync_api import sync_playwright

from core.models import NguoiThue


@override_settings(MEDIA_ROOT=Path(settings.BASE_DIR) / "media")
class HomeSliderP2VisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def setUp(self):
        self.tenant_user = User.objects.create_user("p2-tenant")
        NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Tenant P2",
            cccd="000000010402",
            so_dien_thoai="0900010402",
        )

    def _tenant_cookie(self):
        client = Client()
        client.force_login(self.tenant_user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _metrics(page):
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
                const slides = [...document.querySelectorAll('[data-home-slide]')];
                const controls = [...document.querySelectorAll('[data-home-go]')];
                const activeSlide = slides.find((slide) => slide.classList.contains('is-active'));
                const activeControl = controls.find((button) => button.classList.contains('is-active'));
                const activeIndex = slides.indexOf(activeSlide);
                const activeCopy = activeSlide.querySelector('.ndt-home-copy');
                const cta = activeSlide.querySelector('.ndt-home-cta');
                return {
                    activeIndex,
                    activeCount: slides.filter((slide) => slide.classList.contains('is-active')).length,
                    activeControlCount: controls.filter((button) => button.classList.contains('is-active')).length,
                    activeCurrent: activeControl && activeControl.getAttribute('aria-current'),
                    activeLabel: activeControl && activeControl.getAttribute('aria-label'),
                    activeTitle: activeCopy.querySelector('h1, h2').textContent.trim(),
                    activeDescription: activeCopy.querySelector('p').textContent.trim(),
                    ctaText: cta.textContent.trim(),
                    ctaHref: cta.getAttribute('href'),
                    backgroundImage: getComputedStyle(activeSlide).backgroundImage,
                    backgroundPosition: getComputedStyle(activeSlide).backgroundPosition,
                    hiddenStates: slides.map((slide) => slide.getAttribute('aria-hidden')),
                    inertStates: slides.map((slide) => slide.inert),
                    controlTexts: controls.map((button) => button.textContent.trim()),
                    controlCurrent: controls.map((button) => button.getAttribute('aria-current')),
                    controlFontSizes: controls.map((button) => parseFloat(getComputedStyle(button).fontSize)),
                    controlHeights: controls.map((button) => button.getBoundingClientRect().height),
                    progressTransform: getComputedStyle(document.querySelector('.ndt-home-progress-bar')).transform,
                    pauseText: document.querySelector('.ndt-home-pause').textContent.trim(),
                    pausePressed: document.querySelector('.ndt-home-pause').getAttribute('aria-pressed'),
                    hero: rect('.ndt-home-hero'),
                    sidebar: rect('#ndtSidebar'),
                    documentWidth: document.documentElement.clientWidth,
                    scrollWidth: document.documentElement.scrollWidth,
                    bodyPaddingTop: parseFloat(getComputedStyle(document.body).paddingTop),
                };
            }"""
        )

    def test_slider_matrix(self):
        label = os.environ.get("HOME_SLIDER_QA_LABEL", "home_slider_p2")
        strict = os.environ.get("HOME_SLIDER_QA_STRICT", "1") == "1"
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / label
        output.mkdir(parents=True, exist_ok=True)
        chrome = os.environ.get(
            "CHROME_PATH",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        )
        viewports = ((1440, 900), (1024, 768), (768, 900), (390, 844))
        report = {"cases": [], "console_errors": [], "failed_requests": []}
        tenant_cookie = self._tenant_cookie()

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for role, cookie, sizes in (
                ("guest", None, viewports),
                ("tenant", tenant_cookie, ((1440, 900),)),
            ):
                for width, height in sizes:
                    context = browser.new_context(
                        viewport={"width": width, "height": height},
                        device_scale_factor=1,
                        has_touch=width <= 768,
                    )
                    if cookie:
                        context.add_cookies([{
                            "name": settings.SESSION_COOKIE_NAME,
                            "value": cookie,
                            "url": self.live_server_url,
                        }])
                    page = context.new_page()
                    errors = []
                    failures = []
                    page.on(
                        "console",
                        lambda message, errors=errors: errors.append(message.text)
                        if message.type == "error"
                        else None,
                    )
                    page.on("pageerror", lambda error, errors=errors: errors.append(str(error)))
                    page.on(
                        "requestfailed",
                        lambda request, failures=failures: failures.append({
                            "url": request.url,
                            "failure": request.failure,
                        }),
                    )
                    response = page.goto(
                        self.live_server_url + reverse("home"),
                        wait_until="networkidle",
                    )
                    page.evaluate("localStorage.removeItem('ndtSidebarCollapsed')")
                    page.reload(wait_until="networkidle")
                    case = {
                        "role": role,
                        "viewport": f"{width}x{height}",
                        "status": response.status if response else None,
                        "slides": [],
                    }

                    for index in range(4):
                        page.locator(f'[data-home-go="{index}"]').click()
                        page.wait_for_timeout(650)
                        slide = self._metrics(page)
                        case["slides"].append(slide)
                        page.screenshot(
                            path=str(output / f"{role}_{width}x{height}_slide_{index + 1:02d}.png"),
                            full_page=False,
                        )

                    page.locator(".ndt-home-pause").click()
                    case["pause"] = self._metrics(page)
                    page.locator(".ndt-home-pause").click()
                    case["resume"] = self._metrics(page)

                    if strict:
                        if role == "guest" and width == 1440:
                            page.locator('[data-home-go="0"]').click()
                            page.wait_for_timeout(6800)
                            case["auto_play"] = self._metrics(page)

                        page.locator('[data-home-go="1"]').focus()
                        page.keyboard.press("ArrowRight")
                        page.wait_for_timeout(650)
                        case["keyboard"] = self._metrics(page)

                        if width <= 768:
                            hero = page.locator(".ndt-home-hero")
                            box = hero.bounding_box()
                            start_x = box["x"] + box["width"] * 0.75
                            end_x = box["x"] + box["width"] * 0.25
                            y = box["y"] + box["height"] * 0.55
                            page.mouse.move(start_x, y)
                            page.mouse.down()
                            page.mouse.move(end_x, y, steps=8)
                            page.mouse.up()
                            page.wait_for_timeout(650)
                            case["swipe"] = self._metrics(page)

                    report["cases"].append(case)
                    report["console_errors"].extend(errors)
                    report["failed_requests"].extend(failures)
                    context.close()
            browser.close()

        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        self.assertEqual(report["console_errors"], [], report["console_errors"])
        if strict:
            self.assertEqual(report["failed_requests"], [], report["failed_requests"])
            for case in report["cases"]:
                self.assertEqual(case["status"], 200, case)
                self.assertEqual(len(case["slides"]), 4, case)
                for index, slide in enumerate(case["slides"]):
                    self.assertEqual(slide["activeIndex"], index, slide)
                    self.assertEqual(slide["activeCount"], 1, slide)
                    self.assertEqual(slide["activeControlCount"], 1, slide)
                    self.assertEqual(slide["activeCurrent"], "true", slide)
                    active_size = slide["controlFontSizes"][index]
                    inactive_sizes = [
                        size for control_index, size in enumerate(slide["controlFontSizes"])
                        if control_index != index
                    ]
                    self.assertGreater(active_size, max(inactive_sizes), slide)
                    self.assertEqual(len(set(slide["controlHeights"])), 1, slide)
                    self.assertEqual(slide["scrollWidth"], slide["documentWidth"], slide)
                    self.assertIn("/media/phong_mau/", slide["backgroundImage"], slide)
                    self.assertEqual(slide["hero"], case["slides"][0]["hero"], slide)
                self.assertEqual(case["pause"]["pauseText"], "Tiếp tục", case)
                self.assertEqual(case["pause"]["pausePressed"], "true", case)
                self.assertEqual(case["resume"]["pauseText"], "Tạm dừng", case)
                self.assertEqual(case["resume"]["pausePressed"], "false", case)
                if "auto_play" in case:
                    self.assertEqual(case["auto_play"]["activeIndex"], 1, case)
                self.assertEqual(case["keyboard"]["activeIndex"], 2, case)
                width = int(case["viewport"].split("x", 1)[0])
                if width > 900:
                    self.assertEqual(case["slides"][0]["bodyPaddingTop"], 0, case)
                    self.assertAlmostEqual(
                        case["slides"][0]["hero"]["left"],
                        case["slides"][0]["sidebar"]["right"],
                        delta=1,
                    )
                else:
                    self.assertAlmostEqual(case["slides"][0]["hero"]["left"], 0, delta=1)
                    self.assertEqual(case["swipe"]["activeIndex"], 3, case)

