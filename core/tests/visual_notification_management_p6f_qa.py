"""Explicit isolated browser QA for P6F Notification Management."""

import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import NguoiThue, ThongBao


class NotificationManagementP6FVisualQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("P6F browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        self.admin = User.objects.create_user("p6f-admin", is_staff=True)
        self.empty_admin = User.objects.create_user("p6f-empty-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("p6f-tenant")
        self.empty_tenant_user = User.objects.create_user("p6f-empty-tenant")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Nguyễn Minh Thông Báo",
            cccd="000000000761",
            so_dien_thoai="0900000761",
            email="p6f.tenant@example.com",
        )
        NguoiThue.objects.create(
            tai_khoan=self.empty_tenant_user,
            ho_ten="Trần An Empty",
            cccd="000000000762",
            so_dien_thoai="0900000762",
            email="p6f.empty@example.com",
        )
        self.tenant_notice_ids = []
        for index in range(4):
            notice = ThongBao.objects.create(
                nguoi_thue=self.tenant,
                tieu_de=f"Lịch bảo trì định kỳ P6F {index + 1}",
                noi_dung="Kỹ thuật viên sẽ kiểm tra thiết bị trong khung giờ đã thông báo.",
                loai="bao_tri",
                muc_do="quan_trong" if index == 0 else "binh_thuong",
                url_lien_ket=reverse("yeu_cau_sua_chua_cua_toi"),
            )
            self.tenant_notice_ids.append(notice.pk)
        ThongBao.objects.create(
            nguoi_thue=self.tenant,
            tieu_de="Hợp đồng đã được cập nhật",
            noi_dung="Thông tin hợp đồng của bạn đã được đồng bộ.",
            loai="hop_dong",
            da_doc=True,
            ngay_doc=timezone.now(),
        )
        self.admin_notice = ThongBao.objects.create(
            nguoi_nhan_user=self.admin,
            tieu_de="Cần đối soát thanh toán mới",
            noi_dung="Người thuê đã báo chuyển khoản và đang chờ quản trị xác nhận.",
            loai="thanh_toan",
            muc_do="khancap",
            url_lien_ket=reverse("dashboard_admin"),
        )

    def _session_cookie(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_notification_management_p6f(self):
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / "notification_management_p6f_20261008_after" / "final"
        output.mkdir(parents=True, exist_ok=True)
        viewports = {
            "1440": (1440, 900),
            "1024": (1024, 768),
            "768": (768, 900),
            "390": (390, 844),
        }
        users = (self.admin, self.empty_admin, self.tenant_user, self.empty_tenant_user)
        cookies = {user.pk: self._session_cookie(user) for user in users}
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        primary = (
            ("admin_manage_list", self.admin, lambda _: reverse("quan_ly_thong_bao")),
            ("admin_create", self.admin, lambda _: reverse("tao_thong_bao")),
            ("admin_manage_detail", self.admin, lambda _: reverse("chi_tiet_thong_bao", args=[self.tenant_notice_ids[0]])),
            ("admin_inbox_list", self.admin, lambda _: reverse("thong_bao_admin")),
            ("admin_inbox_detail", self.admin, lambda _: reverse("chi_tiet_thong_bao_admin", args=[self.admin_notice.pk])),
            ("tenant_list", self.tenant_user, lambda _: reverse("thong_bao_cua_toi")),
            ("tenant_detail", self.tenant_user, lambda index: reverse("chi_tiet_thong_bao_cua_toi", args=[self.tenant_notice_ids[index]])),
        )
        results = []

        def capture(browser, screen, user, path, viewport_name, width, height, screenshot=True):
            context = browser.new_context(viewport={"width": width, "height": height})
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[user.pk], "url": self.live_server_url}])
            page = context.new_page()
            errors = []
            failed = []
            page.on("console", lambda message: errors.append(f"console:{message.type}:{message.text}") if message.type == "error" else None)
            page.on("pageerror", lambda error: errors.append(f"page:{error}"))
            page.on("requestfailed", lambda request: failed.append(request.url))
            response = page.goto(self.live_server_url + path, wait_until="networkidle")
            metrics = page.locator(".ndt-notification-management").evaluate("""root => ({
                cw: document.documentElement.clientWidth,
                sw: document.documentElement.scrollWidth,
                broken: [...root.querySelectorAll('img')].filter(i => i.complete && i.naturalWidth === 0).length,
                unlabeled: [...root.querySelectorAll('input:not([type=hidden]), select, textarea')].filter(el => !el.labels?.length && !el.getAttribute('aria-label') && !el.getAttribute('aria-labelledby')).length
            })""")
            filename = f"{screen}_{viewport_name}.png"
            if screenshot:
                page.screenshot(path=str(output / filename), full_page=True)
            result = {
                "screen": screen, "viewport": viewport_name, "width": width, "height": height,
                "status": response.status if response else None,
                "overflow": metrics["sw"] > metrics["cw"], "broken_images": metrics["broken"],
                "unlabeled_controls": metrics["unlabeled"], "errors": errors, "failed_requests": failed,
                "screenshot": filename if screenshot else None,
            }
            results.append(result)
            context.close()
            return result

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for viewport_index, (viewport_name, (width, height)) in enumerate(viewports.items()):
                for screen, user, path_builder in primary:
                    capture(browser, screen, user, path_builder(viewport_index), viewport_name, width, height)

            capture(browser, "admin_manage_empty_filter", self.admin, reverse("quan_ly_thong_bao") + "?q=khong-co-ket-qua", "1440", 1440, 900)
            capture(browser, "admin_inbox_empty", self.empty_admin, reverse("thong_bao_admin"), "390", 390, 844)
            capture(browser, "tenant_list_empty", self.empty_tenant_user, reverse("thong_bao_cua_toi"), "390", 390, 844)

            context = browser.new_context(viewport={"width": 390, "height": 844})
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[self.admin.pk], "url": self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse("chi_tiet_thong_bao", args=[self.tenant_notice_ids[0]]), wait_until="networkidle")
            trigger = page.get_by_role("button", name="Xóa thông báo")
            trigger.focus()
            trigger.click()
            dialog = page.get_by_role("dialog")
            self.assertTrue(dialog.is_visible())
            self.assertTrue(dialog.evaluate("el => el.contains(document.activeElement)"))
            page.screenshot(path=str(output / "admin_manage_delete_dialog_390.png"), full_page=True)
            page.keyboard.press("Escape")
            self.assertFalse(dialog.is_visible())
            self.assertTrue(trigger.evaluate("el => document.activeElement === el"))
            results.append({"screen": "admin_manage_delete_dialog", "viewport": "390", "status": 200, "overflow": False, "broken_images": 0, "unlabeled_controls": 0, "errors": [], "failed_requests": [], "dialog_focus_escape": True, "screenshot": "admin_manage_delete_dialog_390.png"})
            context.close()

            for screen, user, path in (("regression_admin_dashboard", self.admin, reverse("dashboard_admin")), ("regression_tenant_account", self.tenant_user, reverse("tai_khoan"))):
                context = browser.new_context(viewport={"width": 390, "height": 844})
                context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies[user.pk], "url": self.live_server_url}])
                page = context.new_page()
                response = page.goto(self.live_server_url + path, wait_until="networkidle")
                leaked = page.locator('link[href*="notification_management_p6f.css"], script[src*="notification_management_p6f.js"]').count()
                results.append({"screen": screen, "viewport": "390", "status": response.status if response else None, "asset_leak": leaked, "screenshot": None})
                context.close()
            browser.close()

        (output / "report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        for result in results:
            self.assertEqual(result["status"], 200, result)
            if "asset_leak" in result:
                self.assertEqual(result["asset_leak"], 0, result)
                continue
            self.assertFalse(result["overflow"], result)
            self.assertEqual(result["broken_images"], 0, result)
            self.assertEqual(result["unlabeled_controls"], 0, result)
            self.assertEqual(result["errors"], [], result)
            self.assertEqual(result["failed_requests"], [], result)

        for notice_id in self.tenant_notice_ids:
            notice = ThongBao.objects.get(pk=notice_id)
            self.assertTrue(notice.da_doc)
            self.assertIsNotNone(notice.ngay_doc)
