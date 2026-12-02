"""Focused isolated browser QA for FACE-05 camera controls."""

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

from core.models import CoSo, DatPhong, FaceProfile, HopDong, NguoiThue, Phong


class Face05CameraControlsBrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("FACE-05 browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("face05-admin", is_staff=True)
        tenant_user = User.objects.create_user("face05-tenant")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=tenant_user,
            ho_ten="Nguyễn Minh FACE-05",
            cccd="000000005005",
            so_dien_thoai="0900005005",
        )
        facility = CoSo.objects.create(
            ten_co_so="Cơ sở kiểm thử FACE-05",
            dia_chi="Dữ liệu test database cô lập",
            quan="Quận QA",
        )
        self.room = Phong.objects.create(
            co_so=facility,
            so_phong="FACE-05",
            gia_thue=Decimal("2500000"),
            dien_tich=Decimal("24"),
            so_nguoi_toi_da=2,
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=self.room,
            ngay_nhan_phong=today,
            ngay_tra_du_kien=today + timedelta(days=90),
            so_thang_thue=3,
            trang_thai="da_duyet",
        )
        HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="FACE05-ACTIVE",
            ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=90),
            tien_thue_thang=Decimal("2500000"),
            trang_thai="dang_hieu_luc",
        )
        self.face = FaceProfile.objects.create(
            nguoi_thue=self.tenant,
            loai_chu_the="nguoi_thue",
            trang_thai="chua_co_anh",
            dong_y_du_lieu_khuon_mat=True,
            thoi_diem_dong_y_du_lieu_khuon_mat=timezone.now(),
        )
        client = Client()
        client.force_login(self.admin)
        self.admin_cookie = client.cookies[settings.SESSION_COOKIE_NAME].value
        self.output = (
            Path(settings.BASE_DIR)
            / "luu_tru"
            / "kiem_thu"
            / os.environ.get("NDT_FACE05_QA_OUTPUT", "face_05_camera_controls_20261013/browser")
        )
        self.output.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _install_camera_mock(page):
        page.add_init_script(
            """
            (() => {
                window.__face05 = { getUserMediaCalls: 0, stops: 0, draws: 0, requests: [] };
                Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
                Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: {
                    getUserMedia: async () => {
                        window.__face05.getUserMediaCalls += 1;
                        const track = new EventTarget();
                        track.stop = () => { window.__face05.stops += 1; };
                        const stream = { getTracks: () => [track] };
                        window.__face05.track = track;
                        return stream;
                    }
                }});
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
                HTMLMediaElement.prototype.pause = function () {};
                HTMLCanvasElement.prototype.getContext = () => ({
                    drawImage() { window.__face05.draws += 1; }
                });
                HTMLCanvasElement.prototype.toDataURL = () => 'data:image/jpeg;base64,face05-source-frame';
            })();
            """
        )

    def _context(self, browser, width, height):
        context = browser.new_context(viewport={"width": width, "height": height})
        context.add_cookies([{
            "name": settings.SESSION_COOKIE_NAME,
            "value": self.admin_cookie,
            "url": self.live_server_url,
        }])
        return context

    @staticmethod
    def _observe(page):
        unexpected = {"console": [], "page": [], "requests": []}
        page.on("console", lambda message: unexpected["console"].append(message.text) if message.type == "error" else None)
        page.on("pageerror", lambda error: unexpected["page"].append(str(error)))
        page.on("requestfailed", lambda request: unexpected["requests"].append(request.url))
        return unexpected

    @staticmethod
    def _state(page):
        return page.evaluate(
            """() => {
                const root = document.querySelector('[data-smart-camera]');
                const video = root.querySelector('video');
                const start = root.querySelector('[data-camera-start]');
                const stop = root.querySelector('[data-camera-stop]');
                const submit = root.querySelector('[data-camera-submit]');
                return {
                    state: root.dataset.cameraState,
                    statusText: root.querySelector('[data-camera-status]').textContent,
                    startHidden: start.hidden,
                    startDisabled: start.disabled,
                    stopHidden: stop.hidden,
                    stopDisabled: stop.disabled,
                    submitDisabled: submit.disabled,
                    videoHidden: video.hidden,
                    previewTransform: getComputedStyle(video).transform,
                    canvasTransform: getComputedStyle(root.querySelector('canvas')).transform,
                    overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
                    activeIsStart: document.activeElement === start
                };
            }"""
        )

    def test_terminal_desktop_mobile_state_machine_and_source_capture(self):
        results = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                headless=True,
            )

            context = self._context(browser, 1440, 900)
            page = context.new_page()
            self._install_camera_mock(page)
            unexpected = self._observe(page)
            page.goto(self.live_server_url + reverse("trang_xac_thuc_face_id"), wait_until="networkidle")
            initial = self._state(page)
            self.assertEqual(initial["state"], "idle")
            page.click("[data-camera-start]")
            page.wait_for_function("document.querySelector('[data-smart-camera]').dataset.cameraState === 'ready'")
            ready = self._state(page)
            self.assertFalse(ready["stopHidden"])
            self.assertFalse(ready["submitDisabled"])
            self.assertNotEqual(ready["previewTransform"], "none")
            self.assertEqual(ready["canvasTransform"], "none")
            self.assertFalse(ready["overflow"])
            page.screenshot(path=str(self.output / "terminal_ready_1440.png"), full_page=True)

            page.click("[data-camera-stop]")
            stopped = self._state(page)
            self.assertEqual(stopped["state"], "stopped")
            self.assertTrue(stopped["submitDisabled"])
            self.assertTrue(stopped["videoHidden"])
            self.assertTrue(stopped["activeIsStart"])
            self.assertEqual(page.evaluate("window.__face05.stops"), 1)
            page.screenshot(path=str(self.output / "terminal_stopped_1440.png"), full_page=True)

            page.click("[data-camera-start]")
            page.wait_for_function("document.querySelector('[data-smart-camera]').dataset.cameraState === 'ready'")
            self.assertEqual(page.evaluate("window.__face05.getUserMediaCalls"), 2)
            page.evaluate("window.__face05.track.dispatchEvent(new Event('ended'))")
            page.wait_for_function("document.querySelector('[data-smart-camera]').dataset.cameraState === 'error'")
            runtime_error = self._state(page)
            self.assertTrue(runtime_error["videoHidden"])
            page.screenshot(path=str(self.output / "terminal_runtime_error_1440.png"), full_page=True)
            self.assertEqual(unexpected, {"console": [], "page": [], "requests": []})
            results.extend([
                {"case": "terminal_initial", "status": "PASS", **initial},
                {"case": "terminal_ready_mirrored_preview", "status": "PASS", **ready},
                {"case": "terminal_explicit_stop", "status": "PASS", **stopped},
                {"case": "terminal_runtime_cleanup", "status": "PASS", **runtime_error},
            ])
            context.close()

            context = self._context(browser, 390, 844)
            page = context.new_page()
            self._install_camera_mock(page)
            unexpected = self._observe(page)
            page.goto(self.live_server_url + reverse("trang_xac_thuc_face_id"), wait_until="networkidle")
            page.select_option("[data-camera-room]", str(self.room.pk))
            page.evaluate(
                """() => { window.fetch = (url, options) => {
                    window.__face05.requests.push({
                        url, method: options.method,
                        fields: Object.fromEntries(options.body.entries())
                    });
                    return new Promise(resolve => { window.__face05.resolve = resolve; });
                }; }"""
            )
            page.click("[data-camera-start]")
            page.wait_for_function("document.querySelector('[data-smart-camera]').dataset.cameraState === 'ready'")
            page.click("[data-camera-submit]")
            page.wait_for_function("document.querySelector('[data-smart-camera]').dataset.cameraState === 'processing'")
            processing = self._state(page)
            self.assertTrue(processing["stopDisabled"])
            self.assertTrue(processing["submitDisabled"])
            self.assertFalse(processing["overflow"])
            page.screenshot(path=str(self.output / "terminal_processing_390.png"), full_page=True)
            page.evaluate(
                "window.__face05.resolve({ ok: true, status: 200, json: async () => ({ success: true, access: 'granted', message: 'Cho phép' }) })"
            )
            page.wait_for_function("document.querySelector('[data-smart-camera]').dataset.cameraState === 'ready'")
            captured = page.evaluate("window.__face05")
            self.assertEqual(captured["draws"], 1)
            self.assertEqual(len(captured["requests"]), 1)
            self.assertEqual(captured["requests"][0]["method"], "POST")
            self.assertEqual(captured["requests"][0]["fields"]["image"], "data:image/jpeg;base64,face05-source-frame")
            page.screenshot(path=str(self.output / "terminal_ready_after_capture_390.png"), full_page=True)
            page.evaluate("window.dispatchEvent(new Event('pagehide'))")
            self.assertGreaterEqual(page.evaluate("window.__face05.stops"), 1)
            self.assertEqual(unexpected, {"console": [], "page": [], "requests": []})
            results.append({"case": "terminal_processing_source_capture_mobile", "status": "PASS", **processing})
            context.close()
            browser.close()

        self._write_results("terminal", results)

    def test_enrollment_mobile_stop_restart_and_permission_denial(self):
        results = []
        detail_url = reverse("chi_tiet_face_profile", args=[self.face.pk])
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                headless=True,
            )
            context = self._context(browser, 390, 844)
            page = context.new_page()
            self._install_camera_mock(page)
            unexpected = self._observe(page)
            page.goto(self.live_server_url + detail_url, wait_until="networkidle")
            page.click("[data-camera-start]")
            page.wait_for_function("document.querySelector('[data-smart-camera]').dataset.cameraState === 'ready'")
            ready = self._state(page)
            self.assertFalse(ready["overflow"])
            page.screenshot(path=str(self.output / "enrollment_ready_390.png"), full_page=True)
            page.click("[data-camera-stop]")
            stopped = self._state(page)
            self.assertEqual(stopped["state"], "stopped")
            page.click("[data-camera-start]")
            page.wait_for_function("document.querySelector('[data-smart-camera]').dataset.cameraState === 'ready'")
            self.assertEqual(page.evaluate("window.__face05.getUserMediaCalls"), 2)
            page.screenshot(path=str(self.output / "enrollment_restarted_390.png"), full_page=True)
            page.evaluate("window.dispatchEvent(new Event('pagehide'))")
            self.assertEqual(unexpected, {"console": [], "page": [], "requests": []})
            results.extend([
                {"case": "enrollment_ready_mobile", "status": "PASS", **ready},
                {"case": "enrollment_stop_restart_mobile", "status": "PASS", **stopped},
            ])
            context.close()

            context = self._context(browser, 390, 844)
            page = context.new_page()
            page.add_init_script(
                """Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
                Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: {
                    getUserMedia: async () => { throw new DOMException('Denied', 'NotAllowedError'); }
                }});"""
            )
            unexpected = self._observe(page)
            page.goto(self.live_server_url + detail_url, wait_until="networkidle")
            page.click("[data-camera-start]")
            page.wait_for_function("document.querySelector('[data-smart-camera]').dataset.cameraState === 'denied'")
            denied = self._state(page)
            self.assertFalse(denied["startHidden"])
            self.assertTrue(denied["submitDisabled"])
            self.assertFalse(denied["overflow"])
            page.screenshot(path=str(self.output / "enrollment_permission_denied_390.png"), full_page=True)
            self.assertEqual(unexpected, {"console": [], "page": [], "requests": []})
            results.append({"case": "enrollment_permission_denied_mobile", "status": "PASS", **denied})
            context.close()
            browser.close()

        self._write_results("enrollment", results)

    def _write_results(self, group, cases):
        path = self.output / f"{group}_results.json"
        path.write_text(
            json.dumps({
                "database": connection.settings_dict["NAME"],
                "group": group,
                "overall": "PASS",
                "cases": cases,
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
