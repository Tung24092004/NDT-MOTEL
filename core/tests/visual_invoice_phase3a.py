"""Browser QA for Phase 3A invoice redesign."""

import json
import os
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, HoaDon, HopDong, LichSuThanhToan, NguoiThue, Phong


class InvoicePhase3AVisualAudit(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Visual audit requires isolated test_ndt_motel.")

    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("phase3a-admin", is_staff=True)
        self.user = User.objects.create_user("phase3a-tenant")
        self.empty_user = User.objects.create_user("phase3a-empty")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.user,
            ho_ten="Nguyen Minh Anh",
            cccd="000000005001",
            so_dien_thoai="0900005001",
            email="phase3a-tenant@example.com",
        )
        NguoiThue.objects.create(
            tai_khoan=self.empty_user,
            ho_ten="Tran An Nhien",
            cccd="000000005002",
            so_dien_thoai="0900005002",
            email="phase3a-empty@example.com",
        )
        self.facility = CoSo.objects.create(
            ten_co_so="NDT Motel Hoa Xuan",
            dia_chi="125 Nguyen Phuoc Lan",
            quan="Cam Le",
        )
        self.room = Phong.objects.create(
            co_so=self.facility,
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
            nguoi_thue=self.tenant,
            phong=self.room,
            ngay_nhan_phong=self.today - timedelta(days=90),
            ngay_tra_du_kien=self.today + timedelta(days=270),
            so_thang_thue=12,
            so_nguoi_o=2,
            trang_thai="da_duyet",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="HD-PHASE3A-001",
            ngay_bat_dau=self.today - timedelta(days=90),
            ngay_ket_thuc=self.today + timedelta(days=270),
            tien_coc=Decimal("700000"),
            tien_thue_thang=Decimal("3500000"),
            ngay_thanh_toan_hang_thang=5,
            phuong_thuc_thanh_toan="chuyen_khoan",
            so_nguoi_o=2,
            trang_thai="dang_hieu_luc",
            nguoi_tao=self.admin,
        )
        self.unpaid = self._invoice(9, 2026, "chua_thanh_toan", 5)
        self.pending = self._invoice(8, 2026, "cho_xac_nhan", -2)
        self.paid = self._invoice(7, 2026, "da_thanh_toan", -32)
        self.overdue = self._invoice(6, 2026, "qua_han", -62)
        LichSuThanhToan.objects.create(
            hoa_don=self.paid,
            so_tien=self.paid.tong_tien,
            phuong_thuc="chuyen_khoan",
            ma_giao_dich="PHASE3A-OK",
            noi_dung="Admin da doi soat va xac nhan tien ve.",
            nguoi_thuc_hien=self.admin,
        )

    def _invoice(self, month, year, status, due_delta):
        return HoaDon.objects.create(
            hop_dong=self.contract,
            thang=month,
            nam=year,
            tien_phong=Decimal("3500000"),
            tien_dien=Decimal("286000"),
            tien_nuoc=Decimal("120000"),
            tien_dich_vu=Decimal("180000"),
            phi_khac=Decimal("75000"),
            chi_tiet_phi="Phi khac: ve sinh may lanh dinh ky.",
            han_thanh_toan=self.today + timedelta(days=due_delta),
            trang_thai=status,
            nguoi_lap=self.admin,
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
                const visible = element => {
                    const style = getComputedStyle(element);
                    const rect = element.getBoundingClientRect();
                    return style.display !== 'none' && style.visibility !== 'hidden'
                        && rect.width > 0 && rect.height > 0;
                };
                const roots = [...document.querySelectorAll('.invoice-management, .billing-page, .invoice-page, .payment-page')];
                const inScope = element => roots.some(root => root.contains(element));
                const controls = [...document.querySelectorAll('input, select, textarea')]
                    .filter(element => element.type !== 'hidden' && visible(element) && inScope(element));
                const unlabeled = controls.filter(element => {
                    if (element.getAttribute('aria-label') || element.getAttribute('aria-labelledby')) return false;
                    if (element.closest('label')) return false;
                    return !element.id || !document.querySelector(`label[for="${CSS.escape(element.id)}"]`);
                }).map(element => element.name || element.id);
                const actions = [...document.querySelectorAll('a[href], button')]
                    .filter(element => visible(element) && inScope(element));
                return {
                    client_width: document.documentElement.clientWidth,
                    scroll_width: document.documentElement.scrollWidth,
                    broken_images: [...document.images].filter(image => image.complete && image.naturalWidth === 0).length,
                    unlabeled,
                    small_buttons: actions.filter(element => {
                        const rect = element.getBoundingClientRect();
                        return rect.width < 40 || rect.height < 40;
                    }).map(element => (element.innerText || element.getAttribute('aria-label') || '').trim()),
                };
            }"""
        )

    def test_phase3a_invoice_screens(self):
        artifact_label = os.environ.get("NDT_INVOICE_PHASE3A_LABEL", "phase3a_final")
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / artifact_label
        output.mkdir(parents=True, exist_ok=True)
        tenant_cookie = self._cookie(self.user)
        empty_cookie = self._cookie(self.empty_user)
        admin_cookie = self._cookie(self.admin)
        screens = (
            ("tenant_list", tenant_cookie, reverse("hoa_don_cua_toi"), None),
            ("tenant_detail", tenant_cookie, reverse("chi_tiet_hoa_don_cua_toi", args=[self.pending.pk]), None),
            ("tenant_payment", tenant_cookie, reverse("thanh_toan_hoa_don_cua_toi", args=[self.unpaid.pk]), "payment_review"),
            ("admin_list", admin_cookie, reverse("quan_ly_hoa_don"), None),
            ("admin_create", admin_cookie, reverse("tao_hoa_don"), None),
            ("admin_detail", admin_cookie, reverse("chi_tiet_hoa_don", args=[self.pending.pk]), None),
        )
        viewports = (
            ("1440x900", 1440, 900),
            ("1024x768", 1024, 768),
            ("768x900", 768, 900),
            ("390x844", 390, 844),
        )
        png = bytes.fromhex(
            "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
            "0000000d49444154789c6360000000020001e221bc330000000049454e44ae426082"
        )
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        results = []
        extras = []

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for name, cookie, path, mode in screens:
                for label, width, height in viewports:
                    context = browser.new_context(viewport={"width": width, "height": height})
                    context.add_cookies([{
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": cookie,
                        "url": self.live_server_url,
                    }])
                    context.route(
                        "https://img.vietqr.io/**",
                        lambda route: route.fulfill(status=200, content_type="image/png", body=png),
                    )
                    page = context.new_page()
                    errors = []
                    failed = []
                    page.on("console", lambda message: errors.append(f"console:{message.type}:{message.text}") if message.type == "error" else None)
                    page.on("pageerror", lambda error: errors.append(f"page:{error}"))
                    page.on("requestfailed", lambda request: failed.append(request.url))
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    if mode == "payment_review":
                        page.locator('input[name="phuong_thuc"][value="chuyen_khoan"]').check(force=True)
                        page.get_by_role("button", name="Tiếp tục").click()
                        page.locator(".qr-image").wait_for(state="visible")
                    page.evaluate("window.scrollTo(0, 0)")
                    metrics = self._metrics(page)
                    screenshot = output / f"{name}_{label}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    qr_src = page.locator(".qr-image").get_attribute("src") if mode == "payment_review" else ""
                    qr_query = parse_qs(urlsplit(qr_src).query) if qr_src else {}
                    result = {
                        "case": name,
                        "viewport": label,
                        "path": path,
                        "status": response.status if response else None,
                        "overflow": metrics["scroll_width"] > metrics["client_width"],
                        "broken_images": metrics["broken_images"],
                        "unlabeled": metrics["unlabeled"],
                        "small_buttons": metrics["small_buttons"],
                        "errors": errors,
                        "failed_requests": failed,
                        "screenshot": screenshot.name,
                    }
                    if mode == "payment_review":
                        result["qr_amount"] = qr_query.get("amount", [None])[0]
                        result["qr_content"] = qr_query.get("addInfo", [None])[0]
                    results.append(result)
                    context.close()

            for name, cookie, path in (
                ("admin_filter_empty", admin_cookie, reverse("quan_ly_hoa_don") + "?q=khong-co-hoa-don&trang_thai=qua_han"),
                ("tenant_empty", empty_cookie, reverse("hoa_don_cua_toi")),
                ("admin_paid_history", admin_cookie, reverse("chi_tiet_hoa_don", args=[self.paid.pk])),
                ("tenant_paid_history", tenant_cookie, reverse("chi_tiet_hoa_don_cua_toi", args=[self.paid.pk])),
            ):
                context = browser.new_context(viewport={"width": 390, "height": 844})
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
                page = context.new_page()
                response = page.goto(self.live_server_url + path, wait_until="networkidle")
                metrics = self._metrics(page)
                screenshot = output / f"{name}_390x844.png"
                page.screenshot(path=str(screenshot), full_page=True)
                extras.append({
                    "case": name,
                    "status": response.status if response else None,
                    "overflow": metrics["scroll_width"] > metrics["client_width"],
                    "broken_images": metrics["broken_images"],
                    "screenshot": screenshot.name,
                })
                context.close()

            context = browser.new_context(viewport={"width": 390, "height": 844})
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse("tao_hoa_don"), wait_until="networkidle")
            page.locator('[name="hop_dong"]').select_option(str(self.contract.pk))
            page.locator('[name="thang"]').fill("13")
            page.locator('[name="nam"]').fill("2026")
            page.locator('[name="han_thanh_toan"]').fill(self.today.isoformat())
            page.locator('[name="tien_phong"]').fill("3500000")
            page.locator('[name="chi_tiet_phi"]').fill("Du lieu phai duoc giu lai sau loi validation")
            with page.expect_navigation(wait_until="networkidle") as navigation:
                page.locator("form").evaluate("form => { form.noValidate = true; form.requestSubmit(); }")
            response = navigation.value
            metrics = self._metrics(page)
            retained = page.locator('[name="chi_tiet_phi"]').input_value()
            screenshot = output / "admin_create_validation_390x844.png"
            page.screenshot(path=str(screenshot), full_page=True)
            extras.append({
                "case": "admin_create_validation",
                "status": response.status if response else None,
                "overflow": metrics["scroll_width"] > metrics["client_width"],
                "retained": retained,
                "screenshot": screenshot.name,
            })
            context.close()

            for name, invoice, expected_class in (
                ("admin_confirm_dialog", self.pending, "ndt-f5-button--primary"),
                ("admin_cancel_confirmation_dialog", self.paid, "ndt-f5-button--danger"),
            ):
                context = browser.new_context(viewport={"width": 390, "height": 844})
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
                page = context.new_page()
                page.goto(self.live_server_url + reverse("chi_tiet_hoa_don", args=[invoice.pk]), wait_until="networkidle")
                trigger = page.locator("form[data-invoice-confirm] button[type=submit]")
                trigger.click()
                dialog = page.locator("[data-ndt-f5-dialog]")
                dialog.wait_for(state="visible")
                confirm = page.locator("[data-ndt-f5-dialog-confirm]")
                cancel = page.locator("[data-ndt-f5-dialog-cancel]").last
                check = {
                    "opened": dialog.is_visible(),
                    "initial_confirm": confirm.evaluate("element => element === document.activeElement"),
                    "semantic_action": expected_class in (confirm.get_attribute("class") or ""),
                }
                page.keyboard.press("Tab")
                check["tab_trapped"] = cancel.evaluate("element => element === document.activeElement")
                page.keyboard.press("Shift+Tab")
                check["shift_tab_trapped"] = confirm.evaluate("element => element === document.activeElement")
                screenshot = output / f"{name}_390x844.png"
                page.screenshot(path=str(screenshot), full_page=True)
                page.keyboard.press("Escape")
                check["escape_closed"] = dialog.is_hidden()
                check["escape_focus_return"] = trigger.evaluate("element => element === document.activeElement")
                trigger.click()
                dialog.wait_for(state="visible")
                page.locator(".ndt-f5-dialog__backdrop").click(position={"x": 2, "y": 2})
                check["backdrop_closed"] = dialog.is_hidden()
                check["backdrop_focus_return"] = trigger.evaluate("element => element === document.activeElement")
                extras.append({"case": name, "dialog": check, "screenshot": screenshot.name})
                context.close()

            context = browser.new_context(viewport={"width": 390, "height": 844})
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": tenant_cookie, "url": self.live_server_url}])
            context.route(
                "https://img.vietqr.io/**",
                lambda route: route.fulfill(status=200, content_type="image/png", body=png),
            )
            page = context.new_page()
            payment_path = reverse("thanh_toan_hoa_don_cua_toi", args=[self.overdue.pk])
            payment_posts = []
            page.on("request", lambda request: payment_posts.append(request.url) if request.method == "POST" and urlsplit(request.url).path == payment_path else None)
            page.goto(self.live_server_url + payment_path, wait_until="networkidle")
            page.locator('input[name="phuong_thuc"][value="chuyen_khoan"]').check(force=True)
            page.locator('button[type="submit"]').click()
            page.locator(".qr-image").wait_for(state="visible")
            page.locator("#payment-confirm").check()
            with page.expect_navigation(wait_until="networkidle"):
                page.locator("#payment-submit").evaluate("button => { button.click(); button.click(); }")
            tenant_flow_ok = urlsplit(page.url).path == reverse("chi_tiet_hoa_don_cua_toi", args=[self.overdue.pk])
            screenshot = output / "tenant_payment_double_submit_390x844.png"
            page.screenshot(path=str(screenshot), full_page=True)
            extras.append({
                "case": "tenant_payment_double_submit",
                "status": 200,
                "overflow": self._metrics(page)["scroll_width"] > self._metrics(page)["client_width"],
                "post_count": len(payment_posts),
                "flow_ok": tenant_flow_ok,
                "screenshot": screenshot.name,
            })
            context.close()

            context = browser.new_context(viewport={"width": 390, "height": 844})
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
            page = context.new_page()
            action_path = reverse("xu_ly_hoa_don", args=[self.overdue.pk])
            action_posts = []
            page.on("request", lambda request: action_posts.append(request.url) if request.method == "POST" and urlsplit(request.url).path == action_path else None)
            page.goto(self.live_server_url + reverse("chi_tiet_hoa_don", args=[self.overdue.pk]), wait_until="networkidle")
            page.locator("form[data-invoice-confirm] button[type=submit]").click()
            with page.expect_navigation(wait_until="networkidle"):
                page.locator("[data-ndt-f5-dialog-confirm]").evaluate("button => { button.click(); button.click(); }")
            paid_visible = page.get_by_text("Đã thanh toán", exact=True).first.is_visible()
            page.locator("form[data-invoice-confirm] button[type=submit]").click()
            with page.expect_navigation(wait_until="networkidle"):
                page.locator("[data-ndt-f5-dialog-confirm]").evaluate("button => { button.click(); button.click(); }")
            reversed_visible = page.get_by_text("Quá hạn", exact=True).first.is_visible()
            screenshot = output / "admin_confirm_reverse_double_submit_390x844.png"
            page.screenshot(path=str(screenshot), full_page=True)
            extras.append({
                "case": "admin_confirm_reverse_double_submit",
                "status": 200,
                "overflow": self._metrics(page)["scroll_width"] > self._metrics(page)["client_width"],
                "post_count": len(action_posts),
                "paid_visible": paid_visible,
                "reversed_visible": reversed_visible,
                "screenshot": screenshot.name,
            })
            context.close()

            regressions = (
                ("guest_home", None, reverse("home")),
                ("tenant_booking", tenant_cookie, reverse("dat_phong_cua_toi")),
                ("admin_dashboard", admin_cookie, reverse("dashboard_admin")),
                ("tenant_contract_entry", tenant_cookie, reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.pk])),
            )
            for name, cookie, path in regressions:
                for label, width, height in (viewports[0], viewports[-1]):
                    context = browser.new_context(viewport={"width": width, "height": height})
                    if cookie:
                        context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
                    page = context.new_page()
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    has_p6d_asset = page.locator('link[href*="invoice_management_p6d.css"]').count() > 0
                    invoice_entry = page.locator(f'a[href="{reverse("hoa_don_cua_toi")}"]').count() > 0 if name == "tenant_contract_entry" else True
                    metrics = self._metrics(page)
                    screenshot = output / f"regression_{name}_{label}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    extras.append({
                        "case": f"regression_{name}",
                        "viewport": label,
                        "status": response.status if response else None,
                        "overflow": metrics["scroll_width"] > metrics["client_width"],
                        "p6d_asset": has_p6d_asset,
                        "invoice_entry": invoice_entry,
                        "screenshot": screenshot.name,
                    })
                    context.close()
            browser.close()

        (output / "results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (output / "qa_report.json").write_text(
            json.dumps({
                "database": connection.settings_dict["NAME"],
                "main_results": results,
                "extra_results": extras,
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        for result in results:
            self.assertEqual(result["status"], 200, result)
            self.assertFalse(result["overflow"], result)
            self.assertEqual(result["broken_images"], 0, result)
            self.assertEqual(result["unlabeled"], [], result)
            self.assertEqual(result["small_buttons"], [], result)
            self.assertEqual(result["errors"], [], result)
            self.assertEqual(result["failed_requests"], [], result)
            if result["case"] == "tenant_payment":
                self.assertEqual(result["qr_amount"], str(int(self.unpaid.tong_tien)), result)
                self.assertEqual(result["qr_content"], f"NDTMOTEL HD{self.unpaid.pk}", result)
        for result in extras:
            if "dialog" in result:
                self.assertTrue(all(result["dialog"].values()), result)
                continue
            self.assertEqual(result["status"], 200, result)
            self.assertFalse(result["overflow"], result)
            if result["case"] == "admin_create_validation":
                self.assertEqual(result["retained"], "Du lieu phai duoc giu lai sau loi validation", result)
            if result["case"] == "tenant_payment_double_submit":
                self.assertEqual(result["post_count"], 2, result)
                self.assertTrue(result["flow_ok"], result)
            if result["case"] == "admin_confirm_reverse_double_submit":
                self.assertEqual(result["post_count"], 2, result)
                self.assertTrue(result["paid_visible"], result)
                self.assertTrue(result["reversed_visible"], result)
            if result["case"].startswith("regression_"):
                self.assertFalse(result["p6d_asset"], result)
                self.assertTrue(result["invoice_entry"], result)
