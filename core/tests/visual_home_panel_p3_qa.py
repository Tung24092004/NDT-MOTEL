"""Browser acceptance for the role-aware P3 homepage function panel; run directly."""

import json
import os
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, HoaDon, HopDong, NguoiThue, Phong, QuyenRaVao


@override_settings(MEDIA_ROOT=Path(settings.BASE_DIR) / "media")
class HomePanelP3VisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def setUp(self):
        today = timezone.localdate()
        self.admin_user = User.objects.create_user("p3-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("p3-tenant-data")
        self.empty_user = User.objects.create_user("p3-tenant-empty")
        tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Tenant P3 co du lieu",
            cccd="000000010403",
            so_dien_thoai="0900010403",
        )
        NguoiThue.objects.create(
            tai_khoan=self.empty_user,
            ho_ten="Tenant P3 rong",
            cccd="000000010404",
            so_dien_thoai="0900010404",
        )
        facility = CoSo.objects.create(
            ten_co_so="NDT Hai Chau",
            dia_chi="01 Bach Dang",
            quan="Hai Chau",
        )
        room = Phong.objects.create(
            co_so=facility,
            so_phong="P3-301",
            gia_thue=Decimal("3200000"),
            dien_tich=Decimal("28"),
            so_nguoi_toi_da=2,
        )
        booking = DatPhong.objects.create(
            nguoi_thue=tenant,
            phong=room,
            ngay_nhan_phong=today,
            ngay_tra_du_kien=today + timedelta(days=90),
            so_thang_thue=3,
            trang_thai="da_duyet",
        )
        contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="P3-HD-301",
            ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=90),
            tien_thue_thang=Decimal("3200000"),
            trang_thai="dang_hieu_luc",
        )
        HoaDon.objects.create(
            hop_dong=contract,
            thang=today.month,
            nam=today.year,
            tien_phong=Decimal("3200000"),
            han_thanh_toan=today + timedelta(days=7),
        )
        QuyenRaVao.objects.create(
            phong=room,
            nguoi_thue=tenant,
            hop_dong=contract,
            nguon_cap="face_id",
            loai_quyen="chu_phong",
            trang_thai="hoat_dong",
            ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=90),
        )
        self.contract = contract

    @staticmethod
    def _cookie(user):
        if user is None:
            return None
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _metrics(page):
        return page.evaluate(
            """() => {
                const box = (element) => {
                    const r = element.getBoundingClientRect();
                    return {left:r.left, right:r.right, top:r.top, bottom:r.bottom,
                            width:r.width, height:r.height};
                };
                const intersects = (a, b) => !(
                    a.right <= b.left || a.left >= b.right || a.bottom <= b.top || a.top >= b.bottom
                );
                const root = document.querySelector('[data-home-tools]');
                const tabs = [...root.querySelectorAll('[role="tab"]')];
                const panels = [...root.querySelectorAll('[role="tabpanel"]')];
                const panelBox = box(root);
                const ctaBox = box(document.querySelector('.ndt-home-slide.is-active .ndt-home-cta'));
                const indexBox = box(document.querySelector('.ndt-home-index'));
                return {
                    ready: root.dataset.tabsReady,
                    selected: tabs.map((tab) => tab.getAttribute('aria-selected')),
                    tabIndexes: tabs.map((tab) => tab.tabIndex),
                    hidden: panels.map((panel) => panel.hidden),
                    inert: panels.map((panel) => panel.inert),
                    visiblePanels: panels.filter((panel) => !panel.hidden).length,
                    activePanel: panels.findIndex((panel) => !panel.hidden),
                    tabMinHeight: Math.min(...tabs.map((tab) => tab.getBoundingClientRect().height)),
                    panel: panelBox,
                    hero: box(document.querySelector('.ndt-home-hero')),
                    sidebar: box(document.querySelector('#ndtSidebar')),
                    ctaOverlap: intersects(panelBox, ctaBox),
                    sliderControlOverlap: intersects(panelBox, indexBox),
                    documentWidth: document.documentElement.clientWidth,
                    scrollWidth: document.documentElement.scrollWidth,
                };
            }"""
        )

    def test_home_panel_role_viewport_matrix(self):
        label = os.environ.get("HOME_PANEL_QA_LABEL", "home_panel_p3_20261004_after")
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / label
        output.mkdir(parents=True, exist_ok=True)
        chrome = os.environ.get(
            "CHROME_PATH",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        )
        viewports = ((1440, 900), (1024, 768), (768, 900), (390, 844))
        role_cases = (
            ("guest", None, viewports),
            ("tenant_data", self.tenant_user, ((1440, 900), (390, 844))),
            ("tenant_empty", self.empty_user, ((1440, 900), (390, 844))),
            ("admin", self.admin_user, ((1440, 900), (390, 844))),
        )
        safe_links = {
            "guest": (reverse("danh_sach_phong"), reverse("trung_tam_tro_giup")),
            "tenant_data": (
                reverse("dat_phong_cua_toi"),
                reverse("yeu_cau_sua_chua_cua_toi"),
                reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.pk]),
            ),
            "tenant_empty": (reverse("dat_phong_cua_toi"), reverse("hop_dong_cua_toi")),
            "admin": (
                reverse("quan_ly_dat_phong"),
                reverse("quan_ly_sua_chua"),
                reverse("quan_ly_phong"),
            ),
        }
        role_cookies = {
            "guest": None,
            "tenant_data": self._cookie(self.tenant_user),
            "tenant_empty": self._cookie(self.empty_user),
            "admin": self._cookie(self.admin_user),
        }
        report = {"cases": [], "console_errors": [], "failed_requests": [], "link_checks": []}

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for role, user, sizes in role_cases:
                cookie = role_cookies[role]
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
                    page.on("console", lambda message, errors=errors: errors.append(message.text)
                            if message.type == "error" else None)
                    page.on("pageerror", lambda error, errors=errors: errors.append(str(error)))
                    page.on("requestfailed", lambda request, failures=failures: failures.append({
                        "url": request.url, "failure": request.failure,
                    }))
                    response = page.goto(self.live_server_url + reverse("home"), wait_until="networkidle")
                    page.evaluate("localStorage.removeItem('ndtSidebarCollapsed')")
                    page.reload(wait_until="networkidle")
                    case = {
                        "role": role,
                        "viewport": f"{width}x{height}",
                        "status": response.status if response else None,
                        "tabs": [],
                    }

                    for index in range(5):
                        tab = page.locator('[role="tab"]').nth(index)
                        tab.click()
                        page.wait_for_timeout(120)
                        metrics = self._metrics(page)
                        case["tabs"].append(metrics)
                        if role == "guest" or width == 1440:
                            page.locator("[data-home-tools]").evaluate(
                                "element => element.scrollIntoView({block: 'center'})"
                            )
                            page.wait_for_timeout(80)
                            page.screenshot(
                                path=str(output / f"{role}_{width}x{height}_tab_{index + 1:02d}.png"),
                                full_page=False,
                            )

                    first_tab = page.locator('[role="tab"]').first
                    first_tab.focus()
                    page.keyboard.press("ArrowRight")
                    case["keyboard_arrow"] = self._metrics(page)
                    page.keyboard.press("End")
                    case["keyboard_end"] = self._metrics(page)
                    page.keyboard.press("Home")
                    case["keyboard_home"] = self._metrics(page)

                    if role == "guest" and (width, height) == (1440, 900):
                        page.locator("#home-q").fill("P3-301")
                        page.locator("#home-price").fill("3200000")
                        page.locator(".ndt-home-tools-search button").click()
                        page.wait_for_load_state("networkidle")
                        parsed = urlparse(page.url)
                        case["search_submit"] = {
                            "path": parsed.path,
                            "query": parse_qs(parsed.query),
                            "status": page.locator("body").count(),
                        }

                    if width == 1440:
                        for href in safe_links[role]:
                            check_page = context.new_page()
                            link_response = check_page.goto(self.live_server_url + href, wait_until="networkidle")
                            report["link_checks"].append({
                                "role": role,
                                "href": href,
                                "status": link_response.status if link_response else None,
                                "final_url": check_page.url,
                            })
                            check_page.close()

                    report["cases"].append(case)
                    report["console_errors"].extend(errors)
                    report["failed_requests"].extend(failures)
                    context.close()

            no_js = browser.new_context(viewport={"width": 1440, "height": 900}, java_script_enabled=False)
            no_js_page = no_js.new_page()
            no_js_response = no_js_page.goto(self.live_server_url + reverse("home"), wait_until="load")
            report["no_js"] = no_js_page.evaluate(
                """() => ({
                    status: document.body ? 200 : 0,
                    panels: document.querySelectorAll('[role="tabpanel"]').length,
                    hiddenPanels: [...document.querySelectorAll('[role="tabpanel"]')]
                        .filter((panel) => panel.hidden).length,
                    links: document.querySelectorAll('[data-home-tools] a[href]').length,
                })"""
            )
            report["no_js"]["http_status"] = no_js_response.status if no_js_response else None
            no_js.close()
            browser.close()

        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        self.assertEqual(report["console_errors"], [], report["console_errors"])
        self.assertEqual(report["failed_requests"], [], report["failed_requests"])
        self.assertEqual(report["no_js"]["http_status"], 200)
        self.assertEqual(report["no_js"]["panels"], 5)
        self.assertEqual(report["no_js"]["hiddenPanels"], 0)
        self.assertGreater(report["no_js"]["links"], 0)
        for link in report["link_checks"]:
            self.assertEqual(link["status"], 200, link)
        for case in report["cases"]:
            self.assertEqual(case["status"], 200, case)
            self.assertEqual(len(case["tabs"]), 5, case)
            for index, metrics in enumerate(case["tabs"]):
                self.assertEqual(metrics["ready"], "true", metrics)
                self.assertEqual(metrics["visiblePanels"], 1, metrics)
                self.assertEqual(metrics["activePanel"], index, metrics)
                self.assertEqual(metrics["selected"].count("true"), 1, metrics)
                self.assertEqual(metrics["tabIndexes"].count(0), 1, metrics)
                self.assertTrue(all(state == (panel_index != index)
                                    for panel_index, state in enumerate(metrics["hidden"])), metrics)
                self.assertTrue(all(state == (panel_index != index)
                                    for panel_index, state in enumerate(metrics["inert"])), metrics)
                self.assertGreaterEqual(metrics["tabMinHeight"], 44, metrics)
                self.assertEqual(metrics["scrollWidth"], metrics["documentWidth"], metrics)
                self.assertFalse(metrics["ctaOverlap"], metrics)
                self.assertFalse(metrics["sliderControlOverlap"], metrics)
                self.assertEqual(metrics["hero"]["width"], case["tabs"][0]["hero"]["width"], metrics)
                self.assertEqual(metrics["hero"]["height"], case["tabs"][0]["hero"]["height"], metrics)
                self.assertEqual(metrics["hero"]["left"], case["tabs"][0]["hero"]["left"], metrics)
                self.assertEqual(metrics["hero"]["right"], case["tabs"][0]["hero"]["right"], metrics)
            self.assertEqual(case["keyboard_arrow"]["activePanel"], 1, case)
            self.assertEqual(case["keyboard_end"]["activePanel"], 4, case)
            self.assertEqual(case["keyboard_home"]["activePanel"], 0, case)
            if "search_submit" in case:
                self.assertEqual(case["search_submit"]["path"], reverse("danh_sach_phong"))
                self.assertEqual(case["search_submit"]["query"]["q"], ["P3-301"])
                self.assertEqual(case["search_submit"]["query"]["gia_max"], ["3200000"])

