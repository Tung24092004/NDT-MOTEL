"""Isolated browser QA for POST-P6 Public Discovery/Support."""

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote, urlparse

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import ChinhSachHoTro, CoSo, NguoiThue, Phong


@override_settings(
    DEBUG=True,
    MEDIA_ROOT=Path(settings.BASE_DIR) / "media",
    ROOT_URLCONF="core.tests.urls_public_discovery_support_post_p6",
)
class PublicDiscoverySupportPostP6BrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        print(f"PUBLIC_DISCOVERY_BROWSER_DATABASE={connection.settings_dict['NAME']}")
        print(f"PUBLIC_DISCOVERY_MEDIA_ROOT={settings.MEDIA_ROOT}")
        print(
            "PUBLIC_DISCOVERY_MEDIA_SAMPLE="
            f"{(Path(settings.MEDIA_ROOT) / 'phong_mau/phong_tieu_chuan/TC01/01_toan_canh.jpg').is_file()}"
        )
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Public Discovery browser QA requires test_ndt_motel.")

    def setUp(self):
        self.admin = User.objects.create_user("public-browser-admin", is_staff=True)
        self.user = User.objects.create_user("public-browser-tenant")
        NguoiThue.objects.create(
            tai_khoan=self.user,
            ho_ten="Tenant Browser QA",
            so_dien_thoai="0900000091",
            cccd="000000000091",
        )
        facility = CoSo.objects.create(
            ten_co_so="NDT Browser Residence",
            dia_chi="12 Test Street",
            quan="Hải Châu",
        )
        self.room = Phong.objects.create(
            co_so=facility,
            so_phong="QA-101",
            tang=1,
            loai_phong="phong_tieu_chuan",
            dien_tich=Decimal("24"),
            so_nguoi_toi_da=2,
            gia_thue=Decimal("2800000"),
            tien_coc_mac_dinh=Decimal("500000"),
            trang_thai="trong",
            tien_ich="Điều hòa, bàn làm việc, tủ quần áo",
            mo_ta="Phòng sáng, thông thoáng và phù hợp cho một đến hai người.",
        )
        today = timezone.localdate()
        ChinhSachHoTro.objects.create(
            ten_chinh_sach="Hỗ trợ người thuê mới",
            doi_tuong="khach_thue_moi",
            loai_ho_tro="so_tien",
            gia_tri_ho_tro=Decimal("300000"),
            ngay_bat_dau=today - timedelta(days=1),
            ngay_ket_thuc=today + timedelta(days=30),
            trang_thai=True,
            mo_ta="Chính sách dùng cho kiểm chứng giao diện cô lập.",
        )

    def _cookie(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _watch(page):
        errors, failures, http_errors = [], [], []
        page.on(
            "console",
            lambda message: errors.append(
                {"text": message.text, "location": message.location}
            )
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("requestfailed", lambda request: failures.append(request.url))
        page.on(
            "response",
            lambda response: http_errors.append(
                {"status": response.status, "url": response.url}
            )
            if response.status >= 400
            else None,
        )
        return errors, failures, http_errors

    @staticmethod
    def _metrics(page):
        return page.evaluate(
            """() => ({
                publicRoots: document.querySelectorAll('.ndt-f5.ndt-public-discovery[data-public-context]').length,
                adminRoots: document.querySelectorAll('[data-room-admin-detail]').length,
                p5Css: Boolean(document.querySelector('link[href*="foundation/p5.css"]')),
                moduleCss: Boolean(document.querySelector('link[href*="public_discovery_support_post_p6.css"]')),
                adminCss: Boolean(document.querySelector('link[href*="room_management_p6a.css"]')),
                overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
                brokenImages: [...document.images].filter(image => image.complete && image.naturalWidth === 0).length,
                privateEvidence: document.body.innerText.includes('private_payment_evidence') ||
                    [...document.querySelectorAll('a, img')].some(element => /thanh-toan\\/chung-tu|private/i.test(element.href || element.src || '')),
                sliderButtons: document.querySelectorAll('[data-home-go]').length,
                filterForm: Boolean(document.querySelector('form[action="/phong/"]')),
                helpSearch: Boolean(document.querySelector('#helpSearch')),
                focusVisible: (() => {
                    const active = document.activeElement;
                    if (!active || active === document.body) return false;
                    const style = getComputedStyle(active);
                    return (style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0) ||
                        style.boxShadow !== 'none';
                })(),
            })"""
        )

    def test_public_discovery_support_browser_matrix(self):
        output = (
            Path(settings.BASE_DIR)
            / "luu_tru"
            / "kiem_thu"
            / "public_discovery_support_post_p6_20261011"
            / "browser"
        )
        output.mkdir(parents=True, exist_ok=True)
        report = {"database": connection.settings_dict["NAME"], "screens": []}
        tenant_cookie = self._cookie(self.user)
        admin_cookie = self._cookie(self.admin)
        guest_cases = (
            ("home_guest", reverse("home")),
            ("rooms_guest", reverse("danh_sach_phong") + "?q=QA-101&gia_max=3000000"),
            ("room_detail_guest", reverse("chi_tiet_phong", args=[self.room.pk])),
            ("guide_guest", reverse("huong_dan_thue_phong")),
            ("help_guest", reverse("trung_tam_tro_giup")),
            ("policy_guest", reverse("chinh_sach_ho_tro")),
        )

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            for width, height in ((1440, 900), (390, 844)):
                for name, path in guest_cases:
                    self._capture(
                        browser, output, report["screens"], name, path, width, height
                    )
                self._capture(
                    browser,
                    output,
                    report["screens"],
                    "room_detail_tenant",
                    reverse("chi_tiet_phong", args=[self.room.pk]),
                    width,
                    height,
                    cookie=tenant_cookie,
                )
                self._capture(
                    browser,
                    output,
                    report["screens"],
                    "room_detail_admin",
                    reverse("chi_tiet_phong", args=[self.room.pk]),
                    width,
                    height,
                    cookie=admin_cookie,
                    admin=True,
                )
            browser.close()

        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _capture(
        self,
        browser,
        output,
        bucket,
        name,
        path,
        width,
        height,
        cookie=None,
        admin=False,
    ):
        context = browser.new_context(
            viewport={"width": width, "height": height}, reduced_motion="reduce"
        )
        if cookie:
            context.add_cookies(
                [
                    {
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": cookie,
                        "url": self.live_server_url,
                    }
                ]
            )
        context.route("**/*", self._route_request)
        page = context.new_page()
        errors, failures, http_errors = self._watch(page)
        response = page.goto(self.live_server_url + path, wait_until="networkidle")

        if name == "home_guest":
            buttons = page.locator("[data-home-go]")
            if buttons.count() > 1:
                buttons.nth(1).click()
                self.assertEqual(buttons.nth(1).get_attribute("aria-current"), "true")
        elif name == "help_guest":
            page.locator("#helpSearch").fill("hợp đồng")
            self.assertNotEqual(page.locator("#helpSearchStatus").inner_text().strip(), "")

        page.keyboard.press("Tab")
        focus_target = page.locator(
            ".ndt-public-discovery :is(a, button, input, select, summary)"
            if not admin
            else "[data-room-admin-detail] :is(a, button, input, select, summary)"
        ).first
        self.assertGreater(focus_target.count(), 0)
        focus_target.focus()
        metrics = self._metrics(page)
        self.assertTrue(metrics["focusVisible"])
        page.evaluate("document.activeElement && document.activeElement.blur()")

        screenshot = output / f"{name}_{width}x{height}.png"
        page.screenshot(path=str(screenshot), full_page=True)
        row = {
            "screen": name,
            "viewport": f"{width}x{height}",
            "status": response.status if response else None,
            "errors": errors,
            "failed_requests": failures,
            "http_errors": http_errors,
            "metrics": metrics,
            "screenshot": screenshot.name,
        }
        bucket.append(row)
        self.assertEqual(row["status"], 200)
        self.assertEqual(errors, [])
        self.assertEqual(failures, [])
        self.assertEqual(http_errors, [])
        self.assertFalse(metrics["overflow"])
        self.assertEqual(metrics["brokenImages"], 0)
        self.assertFalse(metrics["privateEvidence"])
        self.assertTrue(metrics["p5Css"])
        if admin:
            self.assertEqual(metrics["adminRoots"], 1)
            self.assertTrue(metrics["adminCss"])
            self.assertEqual(metrics["publicRoots"], 0)
            self.assertFalse(metrics["moduleCss"])
        else:
            self.assertEqual(metrics["publicRoots"], 1)
            self.assertTrue(metrics["moduleCss"])
            self.assertFalse(metrics["adminCss"])
        context.close()

    @staticmethod
    def _route_request(route):
        if urlparse(route.request.url).path.startswith("/media/"):
            PublicDiscoverySupportPostP6BrowserQA._serve_media(route)
        else:
            route.fallback()

    @staticmethod
    def _serve_media(route):
        relative = unquote(urlparse(route.request.url).path).removeprefix("/media/")
        media_root = Path(settings.MEDIA_ROOT).resolve()
        candidate = (media_root / Path(relative)).resolve()
        try:
            candidate.relative_to(media_root)
        except ValueError:
            route.abort()
            return
        if candidate.is_file():
            route.fulfill(path=str(candidate))
        else:
            route.fallback()
