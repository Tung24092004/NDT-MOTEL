"""Focused browser QA for the POST-P6 admin invoice header contrast hotfix."""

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

from core.models import CoSo, DatPhong, HoaDon, HopDong, NguoiThue, Phong


class AdminInvoiceHeaderHotfixBrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("invoice-header-admin", is_staff=True)
        tenant_user = User.objects.create_user("invoice-header-tenant")
        tenant = NguoiThue.objects.create(
            tai_khoan=tenant_user,
            ho_ten="Nguyễn Minh Anh",
            cccd="000000009901",
            so_dien_thoai="0900009901",
            email="invoice-header@example.test",
        )
        facility = CoSo.objects.create(
            ten_co_so="NDT Motel Hòa Xuân",
            dia_chi="125 Nguyễn Phước Lan",
            quan="Cẩm Lệ",
        )
        room = Phong.objects.create(
            co_so=facility,
            so_phong="A301",
            tang=3,
            loai_phong="phong_cao_cap",
            gia_thue=Decimal("3500000"),
            dien_tich=Decimal("30"),
            so_nguoi_toi_da=3,
            tien_coc_mac_dinh=Decimal("700000"),
            trang_thai="dang_thue",
        )
        booking = DatPhong.objects.create(
            nguoi_thue=tenant,
            phong=room,
            ngay_nhan_phong=today - timedelta(days=90),
            ngay_tra_du_kien=today + timedelta(days=270),
            so_thang_thue=12,
            so_nguoi_o=2,
            trang_thai="da_duyet",
        )
        contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="HD-HOTFIX-001",
            ngay_bat_dau=today - timedelta(days=90),
            ngay_ket_thuc=today + timedelta(days=270),
            tien_coc=Decimal("700000"),
            tien_thue_thang=Decimal("3500000"),
            ngay_thanh_toan_hang_thang=5,
            phuong_thuc_thanh_toan="chuyen_khoan",
            so_nguoi_o=2,
            trang_thai="dang_hieu_luc",
            nguoi_tao=self.admin,
        )
        self.invoice = HoaDon.objects.create(
            hop_dong=contract,
            thang=9,
            nam=2026,
            tien_phong=Decimal("3500000"),
            tien_dien=Decimal("286000"),
            tien_nuoc=Decimal("120000"),
            tien_dich_vu=Decimal("180000"),
            han_thanh_toan=today + timedelta(days=5),
            trang_thai="chua_thanh_toan",
            nguoi_lap=self.admin,
        )

    def _cookie(self):
        client = Client()
        client.force_login(self.admin)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _inspect(page):
        return page.evaluate(
            """() => {
                const header = document.querySelector('.ndt-f5-page-header');
                const targets = {
                    breadcrumb: header?.querySelector('.ndt-breadcrumb, .ndt-f5-breadcrumb'),
                    title: header?.querySelector('.ndt-f5-page-header__title'),
                    description: header?.querySelector('.ndt-f5-page-header__description'),
                };
                const parse = value => {
                    const match = value && value.match(/rgba?\\(([^)]+)\\)/);
                    if (!match) return null;
                    const parts = match[1].split(',').map(Number);
                    return {r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1};
                };
                const effectiveBackground = element => {
                    let node = element;
                    while (node) {
                        const style = getComputedStyle(node);
                        const color = parse(style.backgroundColor);
                        if (color && color.a > 0) {
                            return {color: style.backgroundColor, image: style.backgroundImage,
                                element: node.tagName.toLowerCase() + (node.className ? '.' + String(node.className).trim().replace(/\\s+/g, '.') : '')};
                        }
                        node = node.parentElement;
                    }
                    return {color: 'rgb(255, 255, 255)', image: 'none', element: 'viewport'};
                };
                const luminance = color => {
                    const rgb = [color.r, color.g, color.b].map(value => {
                        value /= 255;
                        return value <= .03928 ? value / 12.92 : Math.pow((value + .055) / 1.055, 2.4);
                    });
                    return .2126 * rgb[0] + .7152 * rgb[1] + .0722 * rgb[2];
                };
                const contrast = (foreground, background) => {
                    const fg = parse(foreground);
                    const bg = parse(background);
                    if (!fg || !bg) return null;
                    const light = Math.max(luminance(fg), luminance(bg));
                    const dark = Math.min(luminance(fg), luminance(bg));
                    return Number(((light + .05) / (dark + .05)).toFixed(2));
                };
                const matched = element => {
                    const found = [];
                    const visit = (rules, href) => {
                        for (const rule of rules) {
                            if (rule.cssRules && !rule.selectorText) { visit(rule.cssRules, href); continue; }
                            if (!rule.selectorText) continue;
                            let matches = false;
                            try { matches = element.matches(rule.selectorText); } catch (_) {}
                            if (!matches) continue;
                            const declarations = {};
                            for (const property of ['color', 'background', 'background-color', 'background-image']) {
                                const value = rule.style.getPropertyValue(property);
                                if (value) declarations[property] = value + (rule.style.getPropertyPriority(property) ? ' !important' : '');
                            }
                            if (Object.keys(declarations).length) found.push({href, selector: rule.selectorText, declarations});
                        }
                    };
                    for (const sheet of document.styleSheets) {
                        try { visit(sheet.cssRules, sheet.href || 'inline'); } catch (_) {}
                    }
                    return found;
                };
                const background = effectiveBackground(header);
                const text = {};
                for (const [name, element] of Object.entries(targets)) {
                    const style = element ? getComputedStyle(element) : null;
                    text[name] = element ? {
                        value: element.textContent.trim(),
                        color: style.color,
                        contrast: contrast(style.color, background.color),
                        matched_rules: matched(element),
                    } : null;
                }
                const content = header?.querySelector('.ndt-f5-page-header__content')?.getBoundingClientRect();
                const actions = header?.querySelector('.ndt-f5-page-header__actions')?.getBoundingClientRect();
                const overlaps = content && actions
                    ? !(content.right <= actions.left || actions.right <= content.left || content.bottom <= actions.top || actions.bottom <= content.top)
                    : false;
                return {
                    href: location.href,
                    stylesheet_order: Array.from(document.styleSheets).map((sheet, index) => ({
                        index,
                        href: sheet.href || 'inline',
                    })),
                    header: header ? {
                        computed_color: getComputedStyle(header).color,
                        computed_background: getComputedStyle(header).backgroundColor,
                        computed_background_image: getComputedStyle(header).backgroundImage,
                        effective_background: background,
                        matched_rules: matched(header),
                    } : null,
                    text,
                    overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
                    overlap: overlaps,
                    clipped: Object.fromEntries(Object.entries(targets).map(([name, element]) => [
                        name,
                        element ? (() => {
                            const style = getComputedStyle(element);
                            const clipsX = ['hidden', 'clip'].includes(style.overflowX)
                                && element.scrollWidth > element.clientWidth + 1;
                            const clipsY = ['hidden', 'clip'].includes(style.overflowY)
                                && element.scrollHeight > element.clientHeight + 1;
                            return clipsX || clipsY;
                        })() : null,
                    ])),
                    invoice_asset: !!document.querySelector('link[href*="invoice_management_p6d.css"]'),
                };
            }"""
        )

    def test_admin_invoice_headers(self):
        stage = os.environ.get("NDT_INVOICE_HEADER_STAGE", "after")
        root = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / "admin_invoice_header_contrast_hotfix_20261010"
        output = root / stage
        output.mkdir(parents=True, exist_ok=True)
        viewports = (("1440x900", 1440, 900), ("1280x800", 1280, 800), ("768x900", 768, 900), ("390x844", 390, 844))
        screens = (
            ("admin_invoice_list", reverse("quan_ly_hoa_don")),
            ("admin_invoice_detail", reverse("chi_tiet_hoa_don", args=[self.invoice.pk])),
            ("admin_audit_reference", reverse("nhat_ky_thao_tac")),
        )
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        cookie = self._cookie()
        results = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for screen, path in screens:
                selected = viewports if screen != "admin_audit_reference" else (viewports[0], viewports[-1])
                for label, width, height in selected:
                    context = browser.new_context(viewport={"width": width, "height": height})
                    context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
                    page = context.new_page()
                    console_errors = []
                    failed_requests = []
                    page.on("console", lambda message: console_errors.append(f"{message.type}:{message.text}") if message.type == "error" else None)
                    page.on("pageerror", lambda error: console_errors.append(f"page:{error}"))
                    page.on("requestfailed", lambda request: failed_requests.append(request.url))
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    metrics = self._inspect(page)
                    screenshot = output / f"{screen}_{label}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    results.append({
                        "screen": screen, "path": path, "viewport": label,
                        "status": response.status if response else None,
                        "console_errors": console_errors, "failed_requests": failed_requests,
                        "screenshot": screenshot.name, **metrics,
                    })
                    context.close()
            browser.close()
        (output / "results.json").write_text(json.dumps({"database": connection.settings_dict["NAME"], "stage": stage, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")

        for result in results:
            self.assertEqual(result["status"], 200, result)
            self.assertEqual(result["console_errors"], [], result)
            self.assertEqual(result["failed_requests"], [], result)
            self.assertFalse(result["overflow"], result)
            self.assertFalse(result["overlap"], result)
            if stage == "after" and result["screen"].startswith("admin_invoice"):
                for text in result["text"].values():
                    self.assertIsNotNone(text, result)
                    self.assertGreaterEqual(text["contrast"], 4.5, result)
                self.assertFalse(any(result["clipped"].values()), result)
            if result["screen"] == "admin_audit_reference":
                self.assertFalse(result["invoice_asset"], result)
