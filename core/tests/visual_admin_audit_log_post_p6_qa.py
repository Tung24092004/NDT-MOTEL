"""Isolated browser QA for POST-P6 Admin Audit Log."""

import json
import os
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import NhatKyThaoTac


class AdminAuditLogPostP6BrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        print(f"ADMIN_AUDIT_LOG_BROWSER_DATABASE={connection.settings_dict['NAME']}")
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Admin Audit Log browser QA requires test_ndt_motel.")

    def setUp(self):
        self.admin = User.objects.create_user("audit-browser-admin", is_staff=True)
        self.operator = User.objects.create_user("audit-browser-operator")
        now = timezone.now()
        self.primary = self._log(
            self.admin,
            "cap_nhat",
            "Phòng",
            "Phong",
            42,
            "Cập nhật phòng A-102",
            "Điều chỉnh giá thuê và chuyển phòng sang trạng thái đang thuê.",
            now,
            {"gia_thue": "2500000", "trang_thai": "trong"},
            {"gia_thue": "2700000", "trang_thai": "dang_thue"},
        )
        self.empty_data = self._log(
            None,
            "khac",
            "Hệ thống",
            "",
            None,
            "Đồng bộ dữ liệu định kỳ",
            "Tác vụ nền hoàn tất mà không thay đổi dữ liệu nghiệp vụ.",
            now - timedelta(hours=1),
        )
        for index in range(24):
            self._log(
                self.operator if index % 2 else self.admin,
                "xem" if index % 3 else "tao",
                "Phòng" if index % 2 else "Hợp đồng",
                "Phong" if index % 2 else "HopDong",
                100 + index,
                f"Bản ghi kiểm chứng {index + 1:02d}",
                "Nội dung đủ dài để kiểm tra khả năng đọc, xuống dòng và bố cục responsive.",
                now - timedelta(days=index + 1),
            )

    def _cookie(self):
        client = Client()
        client.force_login(self.admin)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _watch(page):
        errors, failures, native_dialogs = [], [], []
        page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("requestfailed", lambda request: failures.append(request.url))
        page.on("dialog", lambda dialog: (native_dialogs.append(dialog.type), dialog.dismiss()))
        return errors, failures, native_dialogs

    @staticmethod
    def _metrics(page):
        return page.evaluate("""() => {
            const root = document.querySelector('.ndt-admin-audit-log') || document.querySelector('.audit-page') || document.querySelector('.audit-detail');
            const visible = element => element.getClientRects().length > 0 && getComputedStyle(element).visibility !== 'hidden';
            const support = document.querySelector('.ndt-support-toggle:not([hidden])');
            const supportBox = support ? support.getBoundingClientRect() : null;
            const supportOverlaps = root && supportBox ? [...root.querySelectorAll('button, a[href], input, select, textarea')]
                .filter(visible).filter(element => {
                    const box = element.getBoundingClientRect();
                    return box.width && box.height && box.left < supportBox.right && box.right > supportBox.left &&
                        box.top < supportBox.bottom && box.bottom > supportBox.top;
                }).map(element => element.id || element.name || element.textContent.trim().slice(0, 80)) : [];
            return {
                rootCount: document.querySelectorAll('.ndt-f5.ndt-admin-audit-log').length,
                p5Css: Boolean(document.querySelector('link[href*="foundation/p5.css"]')),
                moduleCss: Boolean(document.querySelector('link[href*="admin_audit_log_post_p6.css"]')),
                dialogJs: Boolean(document.querySelector('script[src*="p5-dialog.js"]')),
                moduleJs: Boolean(document.querySelector('script[src*="admin_audit_log_post_p6.js"]')),
                inlineStyles: root ? [...root.querySelectorAll('[style]')].filter(element => element.getAttribute('style').trim()).length : 0,
                overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
                brokenImages: [...document.images].filter(image => image.complete && image.naturalWidth === 0).length,
                unlabeledControls: root ? [...root.querySelectorAll('input:not([type=hidden]), select, textarea')]
                    .filter(visible).filter(control => !control.labels || !control.labels.length).length : 0,
                smallActions: root ? [...root.querySelectorAll('button, a[href]')].filter(visible)
                    .filter(element => { const box = element.getBoundingClientRect(); return box.width < 40 || box.height < 40; })
                    .map(element => element.textContent.trim().slice(0, 80)) : [],
                supportOverlaps,
            };
        }""")

    def test_admin_audit_log_browser_matrix(self):
        phase = os.environ.get("NDT_ADMIN_AUDIT_LOG_QA_PHASE", "after")
        if phase not in {"before", "after"}:
            self.fail("NDT_ADMIN_AUDIT_LOG_QA_PHASE must be before or after.")
        output = (
            Path(settings.BASE_DIR)
            / "luu_tru"
            / "kiem_thu"
            / "admin_audit_log_post_p6_20261010"
            / phase
        )
        output.mkdir(parents=True, exist_ok=True)
        report = {"phase": phase, "database": connection.settings_dict["NAME"], "screens": [], "states": []}
        cookie = self._cookie()
        viewports = ((1440, 900), (1280, 800), (768, 900), (390, 844))
        paths = (
            ("list", reverse("nhat_ky_thao_tac")),
            ("detail", reverse("chi_tiet_nhat_ky_thao_tac", args=[self.primary.pk])),
        )

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=os.environ.get(
                    "CHROME_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe"
                ),
                headless=True,
            )
            for name, path in paths:
                for width, height in viewports:
                    self._capture(browser, cookie, output, report["screens"], name, path, width, height, phase)

            states = (
                ("list_no_result", reverse("nhat_ky_thao_tac") + "?q=khong-co-ban-ghi", 1440, 900),
                ("list_no_result", reverse("nhat_ky_thao_tac") + "?q=khong-co-ban-ghi", 390, 844),
                ("list_filtered", reverse("nhat_ky_thao_tac") + "?module=Ph%C3%B2ng&hanh_dong=xem", 390, 844),
                ("list_pagination", reverse("nhat_ky_thao_tac") + "?page=2&module=Ph%C3%B2ng", 390, 844),
                ("detail_empty_data", reverse("chi_tiet_nhat_ky_thao_tac", args=[self.empty_data.pk]), 390, 844),
            )
            for name, path, width, height in states:
                self._capture(browser, cookie, output, report["states"], name, path, width, height, phase)

            previous_async_override = os.environ.get("DJANGO_ALLOW_ASYNC_UNSAFE")
            os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "true"
            NhatKyThaoTac.objects.all().delete()
            if previous_async_override is None:
                del os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"]
            else:
                os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = previous_async_override
            for width, height in ((1440, 900), (390, 844)):
                self._capture(
                    browser,
                    cookie,
                    output,
                    report["states"],
                    "list_empty",
                    reverse("nhat_ky_thao_tac"),
                    width,
                    height,
                    phase,
                )
            browser.close()

        (output / "results.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _capture(self, browser, cookie, output, bucket, name, path, width, height, phase):
        context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
        context.add_cookies(
            [{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}]
        )
        page = context.new_page()
        errors, failures, native_dialogs = self._watch(page)
        response = page.goto(self.live_server_url + path, wait_until="networkidle")
        screenshot = output / f"{name}_{width}x{height}.png"
        page.screenshot(path=str(screenshot), full_page=True)
        metrics = self._metrics(page)
        row = {
            "screen": name,
            "viewport": f"{width}x{height}",
            "status": response.status if response else None,
            "errors": errors,
            "failed_requests": failures,
            "native_dialogs": native_dialogs,
            "metrics": metrics,
            "screenshot": screenshot.name,
        }
        bucket.append(row)
        if phase == "after":
            self.assertEqual(row["status"], 200)
            self.assertEqual(errors, [])
            self.assertEqual(failures, [])
            self.assertEqual(native_dialogs, [])
            self.assertEqual(metrics["rootCount"], 1)
            self.assertTrue(metrics["p5Css"] and metrics["moduleCss"])
            self.assertFalse(metrics["dialogJs"] or metrics["moduleJs"])
            self.assertEqual(metrics["inlineStyles"], 0)
            self.assertFalse(metrics["overflow"])
            self.assertEqual(metrics["brokenImages"], 0)
            self.assertEqual(metrics["unlabeledControls"], 0)
            self.assertEqual(metrics["smallActions"], [])
            self.assertEqual(metrics["supportOverlaps"], [])
        context.close()

    @staticmethod
    def _log(actor, action, module, target, target_id, title, content, happened_at, old=None, new=None):
        log = NhatKyThaoTac.objects.create(
            nguoi_thuc_hien=actor,
            hanh_dong=action,
            module=module,
            doi_tuong=target,
            doi_tuong_id=target_id,
            tieu_de=title,
            noi_dung=content,
            du_lieu_cu=old,
            du_lieu_moi=new,
            dia_chi_ip="127.0.0.1",
            user_agent="Mozilla/5.0 Admin Audit Log Browser QA",
        )
        NhatKyThaoTac.objects.filter(pk=log.pk).update(thoi_diem=happened_at)
        log.refresh_from_db()
        return log
