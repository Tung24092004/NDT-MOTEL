"""Isolated browser QA for the P6H Smart Room migration."""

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

from core.models import CoSo, DatPhong, FaceProfile, HopDong, LichSuRaVao, NguoiThue, Phong, QuyenRaVao


class SmartRoomP6HBrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("P6H browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("p6h-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("p6h-tenant")
        self.ineligible_user = User.objects.create_user("p6h-ineligible")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Nguyễn Minh P6H có tên rất dài để kiểm tra khả năng xuống dòng an toàn",
            cccd="000000000951",
            so_dien_thoai="0900000951",
        )
        NguoiThue.objects.create(
            tai_khoan=self.ineligible_user,
            ho_ten="Trần An chưa có hợp đồng",
            cccd="000000000952",
            so_dien_thoai="0900000952",
        )
        self.facility = CoSo.objects.create(
            ten_co_so="Cơ sở kiểm thử Smart Room P6H với tên dài",
            dia_chi="Dữ liệu kiểm thử cô lập",
            quan="Quận QA",
        )
        self.room = Phong.objects.create(
            co_so=self.facility,
            so_phong="P6H-01",
            gia_thue=Decimal("2500000"),
            dien_tich=Decimal("24"),
            so_nguoi_toi_da=3,
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=self.room,
            ngay_nhan_phong=today,
            ngay_tra_du_kien=today + timedelta(days=90),
            so_thang_thue=3,
            trang_thai="da_duyet",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="P6H-ACTIVE",
            ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=90),
            tien_thue_thang=Decimal("2500000"),
            trang_thai="dang_hieu_luc",
        )
        self.face = FaceProfile.objects.create(
            nguoi_thue=self.tenant,
            loai_chu_the="nguoi_thue",
            trang_thai="da_xac_thuc",
            face_encoding="p6h-vector",
            dong_y_du_lieu_khuon_mat=True,
            thoi_diem_dong_y_du_lieu_khuon_mat=timezone.now(),
        )
        self.permission = QuyenRaVao.objects.create(
            phong=self.room,
            nguoi_thue=self.tenant,
            loai_quyen="chu_phong",
            trang_thai="hoat_dong",
            ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=90),
            hop_dong=self.contract,
            nguon_cap="thu_cong",
            nguoi_tao=self.admin,
            ghi_chu="Ghi chú dài dùng để kiểm tra wrapping trên màn hình nhỏ.",
        )
        self.access_log = LichSuRaVao.objects.create(
            quyen_ra_vao=self.permission,
            phong=self.room,
            nguoi_thue=self.tenant,
            ten_nguoi=self.tenant.ho_ten,
            loai_su_kien="vao",
            nguon="camera",
            ket_qua="cho_phep",
            thoi_diem=timezone.now(),
            ghi_chu="[CHO PHÉP] Dữ liệu kiểm thử P6H",
        )

    def _cookie(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def _output(self):
        relative = os.environ.get("NDT_P6H_QA_OUTPUT", "smart_room_p6h_20261008_after/final")
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / relative
        output.mkdir(parents=True, exist_ok=True)
        return output

    @staticmethod
    def _install_camera_mock(page):
        page.add_init_script(
            """
            (() => {
                window.__p6hRequests = [];
                window.__p6hStops = 0;
                const track = { stop() { window.__p6hStops += 1; } };
                const stream = { getTracks: () => [track] };
                Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
                Object.defineProperty(navigator, 'mediaDevices', {
                    configurable: true,
                    value: { getUserMedia: async () => stream }
                });
                Object.defineProperty(HTMLMediaElement.prototype, 'srcObject', {
                    configurable: true,
                    get() { return this.__stream || null; },
                    set(value) { this.__stream = value; }
                });
                Object.defineProperty(HTMLVideoElement.prototype, 'videoWidth', {
                    configurable: true, get() { return this.srcObject ? 640 : 0; }
                });
                Object.defineProperty(HTMLVideoElement.prototype, 'videoHeight', {
                    configurable: true, get() { return this.srcObject ? 480 : 0; }
                });
                HTMLMediaElement.prototype.play = async function () {};
                HTMLCanvasElement.prototype.getContext = () => ({ drawImage() {} });
                HTMLCanvasElement.prototype.toDataURL = () => 'data:image/jpeg;base64,p6hmock';
            })();
            """
        )

    def test_browser_matrix_and_interactions(self):
        output = self._output()
        cookies = {
            "admin": self._cookie(self.admin),
            "tenant": self._cookie(self.tenant_user),
            "ineligible": self._cookie(self.ineligible_user),
        }
        viewports = {
            "1440": (1440, 900),
            "1024": (1024, 768),
            "768": (768, 900),
            "390": (390, 844),
        }
        screens = (
            ("dashboard", "admin", reverse("smart_room_dashboard")),
            ("access", "admin", reverse("smart_access_control")),
            ("terminal", "admin", reverse("trang_xac_thuc_face_id")),
            ("face_list", "admin", reverse("quan_ly_face_profile")),
            ("face_create", "admin", reverse("tao_face_profile")),
            ("face_detail", "admin", reverse("chi_tiet_face_profile", args=[self.face.pk])),
            ("face_unavailable", "ineligible", reverse("nhan_dien_su_dung_phong")),
            ("permission_list", "admin", reverse("quan_ly_quyen_ra_vao")),
            ("permission_create", "admin", reverse("tao_quyen_ra_vao")),
            ("permission_detail", "admin", reverse("chi_tiet_quyen_ra_vao", args=[self.permission.pk])),
            ("history_list", "admin", reverse("quan_ly_lich_su_ra_vao")),
            ("history_create", "admin", reverse("tao_lich_su_ra_vao")),
            ("history_detail", "admin", reverse("chi_tiet_lich_su_ra_vao", args=[self.access_log.pk])),
        )
        extra = (
            ("face_filter_empty", "admin", reverse("quan_ly_face_profile") + "?trang_thai=khong-ton-tai"),
            ("permission_filter_empty", "admin", reverse("quan_ly_quyen_ra_vao") + "?trang_thai=khong-ton-tai"),
            ("history_filter_empty", "admin", reverse("quan_ly_lich_su_ra_vao") + "?loai=khong-ton-tai"),
            ("face_detail_tenant", "tenant", reverse("chi_tiet_face_profile", args=[self.face.pk])),
        )
        results = []
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)

            def capture(name, role, path, viewport_name, width, height, expect_module=True):
                context = browser.new_context(viewport={"width": width, "height": height})
                if role:
                    context.add_cookies([{
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": cookies[role],
                        "url": self.live_server_url,
                    }])
                page = context.new_page()
                errors = []
                failed = []
                bad_responses = []
                page.on("console", lambda message: errors.append(f"console:{message.type}:{message.text}") if message.type == "error" else None)
                page.on("pageerror", lambda error: errors.append(f"page:{error}"))
                page.on("requestfailed", lambda request: failed.append(request.url))
                page.on("response", lambda item: bad_responses.append(f"{item.status}:{item.url}") if item.status >= 400 else None)
                response = page.goto(self.live_server_url + path, wait_until="networkidle")
                data = page.evaluate(
                    """expectModule => {
                        const root = document.querySelector('.ndt-smart-room-management');
                        const scope = root || document;
                        const controls = [...scope.querySelectorAll('a.ndt-f5-button[href], button, input:not([type="radio"]):not([type="checkbox"]):not([type="hidden"]), select, textarea')]
                            .filter(el => !el.hidden && getComputedStyle(el).display !== 'none');
                        const first = controls[0];
                        if (first) first.focus();
                        const focus = first ? getComputedStyle(first) : null;
                        const cells = [...scope.querySelectorAll('tbody td:not([colspan])')];
                        return {
                            rootCount: document.querySelectorAll('.ndt-f5.ndt-smart-room-management').length,
                            cw: document.documentElement.clientWidth,
                            sw: document.documentElement.scrollWidth,
                            broken: [...scope.querySelectorAll('img')].filter(i => i.complete && i.naturalWidth === 0).length,
                            textLength: document.body.innerText.trim().length,
                            p5: [...document.styleSheets].some(s => (s.href || '').includes('/foundation/p5.css')),
                            module: [...document.styleSheets].some(s => (s.href || '').includes('/smart_room_p6h.css')),
                            legacy: [...document.styleSheets].some(s => (s.href || '').includes('/smart_room.css')),
                            smallTargets: controls.filter(el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && (r.width < 44 || r.height < 44); }).map(el => { const r = el.getBoundingClientRect(); return `${el.tagName.toLowerCase()}#${el.id || ''}.${el.className || ''}:${Math.round(r.width)}x${Math.round(r.height)}`; }),
                            focusVisible: !first || ((focus.outlineStyle !== 'none' && focus.outlineWidth !== '0px') || focus.boxShadow !== 'none'),
                            cellCount: cells.length,
                            labeledCells: cells.filter(c => c.hasAttribute('data-label')).length,
                            expectModule,
                        };
                    }""",
                    expect_module,
                )
                filename = f"{name}_{viewport_name}.png"
                page.screenshot(path=str(output / filename), full_page=True)
                item = {
                    "screen": name,
                    "role": role or "guest",
                    "requested_url": path,
                    "final_url": page.url,
                    "viewport": viewport_name,
                    "status": response.status if response else None,
                    "overflow": data["sw"] > data["cw"],
                    "broken_images": data["broken"],
                    "console_errors": errors,
                    "failed_requests": failed,
                    "bad_responses": bad_responses,
                    "root_count": data["rootCount"],
                    "p5_asset": data["p5"],
                    "module_asset": data["module"],
                    "legacy_asset": data["legacy"],
                    "small_targets": data["smallTargets"],
                    "focus_visible": data["focusVisible"],
                    "table_cells": data["cellCount"],
                    "labeled_cells": data["labeledCells"],
                    "screenshot": filename,
                }
                expected_legacy_responses = []
                if name == "regression_home":
                    expected_suffixes = (
                        "/media/phong_mau/phong_tieu_chuan/TC01/01_toan_canh.jpg",
                        "/media/phong_mau/can_ho_mini/01_toan_canh.jpg",
                        "/media/phong_mau/phong_gac_lung/01_toan_canh.jpg",
                        "/media/phong_mau/phong_cao_cap/01_toan_canh.jpg",
                    )
                    expected_legacy_responses = [
                        value for value in bad_responses
                        if any(value.endswith(suffix) for suffix in expected_suffixes)
                    ]
                    if len(expected_legacy_responses) == len(errors) == 4:
                        item["expected_legacy_console_errors"] = errors
                        item["console_errors"] = []
                results.append(item)
                case = f"{name}/{viewport_name}"
                self.assertEqual(item["status"], 200, case)
                self.assertFalse(item["overflow"], case)
                self.assertEqual(item["broken_images"], 0, case)
                self.assertEqual(item["console_errors"], [], f"{case}: {item['bad_responses']}")
                self.assertEqual(item["failed_requests"], [], case)
                self.assertGreater(data["textLength"], 40)
                if expect_module:
                    self.assertEqual(item["root_count"], 1)
                    self.assertTrue(item["p5_asset"] and item["module_asset"])
                    self.assertFalse(item["legacy_asset"])
                    self.assertEqual(item["small_targets"], [], f"{name}/{viewport_name}: {item['small_targets']}")
                    self.assertTrue(item["focus_visible"])
                    self.assertEqual(item["table_cells"], item["labeled_cells"])
                else:
                    self.assertFalse(item["module_asset"])
                context.close()

            for name, role, path in screens:
                for viewport_name, (width, height) in viewports.items():
                    capture(name, role, path, viewport_name, width, height)
            for name, role, path in extra:
                for viewport_name in ("1440", "390"):
                    width, height = viewports[viewport_name]
                    capture(name, role, path, viewport_name, width, height)

            regressions = (
                ("regression_module05", "admin", reverse("quan_ly_nguoi_o_cung")),
                ("regression_p6g", "admin", reverse("dashboard_admin")),
                ("regression_home", None, reverse("home")),
                ("regression_account", "tenant", reverse("tai_khoan")),
                ("regression_notifications", "admin", reverse("quan_ly_thong_bao")),
            )
            for name, role, path in regressions:
                capture(name, role, path, "390", 390, 844, expect_module=False)

            context = browser.new_context(viewport={"width": 1024, "height": 768})
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies["admin"], "url": self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse("chi_tiet_quyen_ra_vao", args=[self.permission.pk]), wait_until="networkidle")
            trigger = page.locator("form[data-smart-confirm] button").first
            trigger.focus()
            trigger.click()
            dialog_open = page.locator('[role="dialog"]:visible').count() == 1
            page.keyboard.press("Escape")
            dialog_closed = page.locator('[role="dialog"]:visible').count() == 0
            focus_restored = trigger.evaluate("el => document.activeElement === el")
            results.append({"interaction": "dialog_escape", "open": dialog_open, "closed": dialog_closed, "focus_restored": focus_restored})
            self.assertTrue(
                dialog_open and dialog_closed and focus_restored,
                f"dialog_open={dialog_open}, dialog_closed={dialog_closed}, focus_restored={focus_restored}",
            )
            context.close()

            context = browser.new_context(viewport={"width": 1024, "height": 768})
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookies["admin"], "url": self.live_server_url}])
            page = context.new_page()
            self._install_camera_mock(page)
            page.goto(self.live_server_url + reverse("trang_xac_thuc_face_id"), wait_until="networkidle")
            page.select_option("[data-camera-room]", str(self.room.pk))
            page.evaluate(
                """() => { window.fetch = (url, options) => { window.__p6hRequests.push({ url, method: options.method, csrf: options.headers['X-CSRFToken'], fields: Object.fromEntries(options.body.entries()) }); return new Promise(resolve => { window.__p6hResolve = resolve; }); }; }"""
            )
            page.click("[data-camera-start]")
            page.click("[data-camera-submit]")
            page.wait_for_function("window.__p6hRequests.length === 1")
            page.evaluate("document.querySelector('[data-camera-submit]').click()")
            page.wait_for_timeout(50)
            self.assertEqual(page.evaluate("window.__p6hRequests.length"), 1)
            page.evaluate("window.__p6hResolve({ ok: true, status: 200, json: async () => ({ success: true, access: 'granted', message: 'Cho phép' }) })")
            page.wait_for_function("document.querySelector('[data-camera-status]').textContent.includes('Cho phép')")
            camera = page.evaluate("() => ({ requests: window.__p6hRequests, disabled: document.querySelector('[data-camera-submit]').disabled, status: document.querySelector('[data-camera-status]').textContent })")
            page.evaluate("window.dispatchEvent(new Event('pagehide'))")
            camera["stops"] = page.evaluate("window.__p6hStops")
            results.append({"interaction": "camera_mock", **camera})
            self.assertEqual(len(camera["requests"]), 1)
            for request in camera["requests"]:
                self.assertEqual(request["method"], "POST")
                self.assertTrue(request["csrf"])
                self.assertEqual(request["fields"]["phong"], str(self.room.pk))
                self.assertEqual(request["fields"]["loai_su_kien"], "vao")
                self.assertTrue(request["fields"]["image"].startswith("data:image/jpeg"))
            self.assertGreaterEqual(camera["stops"], 1)
            context.close()
            browser.close()

        (output / "browser_results.json").write_text(
            json.dumps({"database": connection.settings_dict["NAME"], "cases": results}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def test_empty_validation_and_camera_error_states(self):
        output = self._output()
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        admin_cookie = self._cookie(self.admin)
        evidence = []

        def context_for(browser, width=390, height=844):
            context = browser.new_context(viewport={"width": width, "height": height})
            context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": admin_cookie,
                "url": self.live_server_url,
            }])
            return context

        def screenshot(page, name):
            path = output / f"{name}.png"
            page.screenshot(path=str(path), full_page=True)
            evidence.append({"state": name, "screenshot": path.name})

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)

            for route_name, prefix in (
                ("tao_face_profile", "face_create_validation"),
                ("tao_quyen_ra_vao", "permission_create_validation"),
                ("tao_lich_su_ra_vao", "history_create_validation"),
            ):
                context = context_for(browser)
                page = context.new_page()
                page.goto(self.live_server_url + reverse(route_name), wait_until="networkidle")
                page.locator('button[type="submit"]').first.click()
                invalid = page.locator(":invalid")
                self.assertGreater(invalid.count(), 0)
                self.assertTrue(page.evaluate("document.activeElement && document.activeElement.matches(':invalid')"))
                screenshot(page, prefix + "_390")
                context.close()

            context = context_for(browser, 1024, 768)
            page = context.new_page()
            page.add_init_script(
                """Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
                Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: {
                    getUserMedia: async () => { throw new DOMException('Denied', 'NotAllowedError'); }
                }});"""
            )
            page.goto(self.live_server_url + reverse("trang_xac_thuc_face_id"), wait_until="networkidle")
            page.click("[data-camera-start]")
            page.wait_for_function("document.querySelector('[data-camera-status]').textContent.includes('chưa cấp quyền')")
            screenshot(page, "terminal_permission_denied_1024")
            context.close()

            for state, response_status, payload in (
                ("denied", 200, {"success": False, "access": "denied", "message": "Từ chối truy cập"}),
                ("backend_500", 500, {"success": False, "access": "error", "message": "Lỗi dịch vụ"}),
            ):
                context = context_for(browser, 1024, 768)
                page = context.new_page()
                self._install_camera_mock(page)
                page.goto(self.live_server_url + reverse("trang_xac_thuc_face_id"), wait_until="networkidle")
                page.select_option("[data-camera-room]", str(self.room.pk))
                page.evaluate(
                    "([status, payload]) => { window.fetch = async () => ({ ok: status < 400, status, json: async () => payload }); }",
                    [response_status, payload],
                )
                page.click("[data-camera-start]")
                page.click("[data-camera-submit]")
                page.wait_for_function("document.querySelector('[data-camera-result]').hidden === false")
                screenshot(page, f"terminal_{state}_1024")
                context.close()

            context = context_for(browser, 1024, 768)
            page = context.new_page()
            self._install_camera_mock(page)
            page.add_init_script(
                """(() => { const native = window.setTimeout.bind(window); window.setTimeout = (fn, delay, ...args) => native(fn, delay === 30000 ? 25 : delay, ...args); })();"""
            )
            page.goto(self.live_server_url + reverse("trang_xac_thuc_face_id"), wait_until="networkidle")
            page.select_option("[data-camera-room]", str(self.room.pk))
            page.evaluate(
                """() => { window.fetch = (url, options) => new Promise((resolve, reject) => options.signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))); }"""
            )
            page.click("[data-camera-start]")
            page.click("[data-camera-submit]")
            page.wait_for_function("document.querySelector('[data-camera-status]').textContent.includes('quá thời gian')")
            screenshot(page, "terminal_timeout_1024")
            context.close()
            browser.close()

        LichSuRaVao.objects.all().delete()
        QuyenRaVao.objects.all().delete()
        FaceProfile.objects.all().delete()
        HopDong.objects.all().delete()
        DatPhong.objects.all().delete()
        Phong.objects.all().delete()

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for route_name, prefix in (
                ("smart_room_dashboard", "dashboard_true_empty"),
                ("quan_ly_face_profile", "face_list_true_empty"),
                ("quan_ly_quyen_ra_vao", "permission_list_true_empty"),
                ("quan_ly_lich_su_ra_vao", "history_list_true_empty"),
            ):
                for viewport, width, height in (("1440", 1440, 900), ("390", 390, 844)):
                    context = context_for(browser, width, height)
                    page = context.new_page()
                    response = page.goto(self.live_server_url + reverse(route_name), wait_until="networkidle")
                    self.assertEqual(response.status, 200)
                    self.assertFalse(page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth"))
                    screenshot(page, f"{prefix}_{viewport}")
                    context.close()
            browser.close()

        (output / "additional_states.json").write_text(
            json.dumps({"database": connection.settings_dict["NAME"], "cases": evidence}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

