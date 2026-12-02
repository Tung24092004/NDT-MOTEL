"""Isolated responsive browser evidence for the Phase 3B Smart Room redesign."""

import json
import os
import re
from pathlib import Path

from django.conf import settings
from django.urls import reverse
from playwright.sync_api import sync_playwright

from core.tests.visual_module09_smart_room_audit import Module09SmartRoomVisualAudit


class SmartRoomPhase3BVisualAudit(Module09SmartRoomVisualAudit):
    test_capture_all_module_09_screens = None
    test_camera_contracts_with_mocked_media = None

    def test_phase3b_responsive_screens(self):
        label = os.environ.get("SMART_ROOM_AUDIT_LABEL", "phase3b_final")
        label = re.sub(r"[^a-zA-Z0-9_-]", "_", label)
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / label
        output.mkdir(parents=True, exist_ok=True)

        viewports = {
            "1440x900": (1440, 900),
            "1024x768": (1024, 768),
            "768x900": (768, 900),
            "390x844": (390, 844),
        }
        screens = [
            ("admin_dashboard", "admin", reverse("smart_room_dashboard")),
            ("admin_access_simulator", "admin", reverse("smart_access_control")),
            ("admin_face_terminal", "admin", reverse("trang_xac_thuc_face_id")),
            ("admin_face_list", "admin", reverse("quan_ly_face_profile")),
            ("admin_face_create", "admin", reverse("tao_face_profile")),
            ("admin_face_detail", "admin", reverse("chi_tiet_face_profile", args=[self.face.pk])),
            ("admin_permission_list", "admin", reverse("quan_ly_quyen_ra_vao")),
            ("admin_permission_create", "admin", reverse("tao_quyen_ra_vao")),
            ("admin_permission_detail", "admin", reverse("chi_tiet_quyen_ra_vao", args=[self.permission.pk])),
            ("admin_history_list", "admin", reverse("quan_ly_lich_su_ra_vao")),
            ("admin_history_create", "admin", reverse("tao_lich_su_ra_vao")),
            ("admin_history_detail", "admin", reverse("chi_tiet_lich_su_ra_vao", args=[self.access_log.pk])),
            ("tenant_face_detail", "tenant", reverse("chi_tiet_face_profile", args=[self.face.pk])),
            ("tenant_face_unavailable", "ineligible", reverse("nhan_dien_su_dung_phong")),
        ]
        cookies = {
            "admin": self._cookie(self.admin),
            "tenant": self._cookie(self.tenant_user),
            "ineligible": self._cookie(self.ineligible_user),
        }
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        results = []

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for screen, role, path in screens:
                for viewport, (width, height) in viewports.items():
                    context = browser.new_context(viewport={"width": width, "height": height})
                    context.add_cookies([{
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": cookies[role],
                        "url": self.live_server_url,
                    }])
                    page = context.new_page()
                    errors = []
                    page.on("console", lambda message: errors.append(
                        f"console:{message.type}:{message.text}"
                    ) if message.type == "error" else None)
                    page.on("pageerror", lambda error: errors.append(f"page:{error}"))
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    metrics = page.evaluate("""() => {
                        const visible = element => {
                            const rect = element.getBoundingClientRect();
                            const style = getComputedStyle(element);
                            const clippedHidden = style.position === 'absolute'
                                && rect.width <= 2
                                && rect.height <= 2
                                && (style.overflow === 'hidden' || style.clip !== 'auto');
                            return rect.width > 0
                                && rect.height > 0
                                && style.visibility !== 'hidden'
                                && style.display !== 'none'
                                && !clippedHidden;
                        };
                        const allowedShellOverflow = element => {
                            const sidebar = element.closest('aside.ndt-sidebar');
                            return Boolean(sidebar && sidebar.contains(element));
                        };
                        const internalOverflow = [...document.querySelectorAll('body *')]
                            .filter(element => visible(element) && element.scrollWidth > element.clientWidth + 2)
                            .filter(element => !['BODY', 'HTML'].includes(element.tagName))
                            .filter(element => !allowedShellOverflow(element))
                            .map(element => ({
                                tag: element.tagName,
                                className: String(element.className || '').slice(0, 100),
                                delta: element.scrollWidth - element.clientWidth,
                            })).slice(0, 12);
                        const smallControls = [...document.querySelectorAll(
                            'button, input:not([type="hidden"]), select, textarea, a.btn, a.face-btn, a.access-btn, a.detail-btn, a.detail-link'
                        )].filter(visible).map(element => {
                            const rect = element.getBoundingClientRect();
                            return {tag: element.tagName, text: (element.innerText || element.value || '').trim().slice(0, 50), width: rect.width, height: rect.height};
                        }).filter(item => item.height < 40 || item.width < 40);
                        return {
                            clientWidth: document.documentElement.clientWidth,
                            scrollWidth: document.documentElement.scrollWidth,
                            brokenImages: [...document.images].filter(image => image.complete && image.naturalWidth === 0).length,
                            internalOverflow,
                            smallControls,
                            textLength: document.body.innerText.trim().length,
                        };
                    }""")
                    screenshot = output / f"{screen}_{viewport}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    results.append({
                        "screen": screen,
                        "role": role,
                        "viewport": viewport,
                        "status": response.status if response else None,
                        "document_overflow": metrics["scrollWidth"] > metrics["clientWidth"],
                        "internal_overflow": metrics["internalOverflow"],
                        "small_controls": metrics["smallControls"],
                        "broken_images": metrics["brokenImages"],
                        "errors": errors,
                        "text_length": metrics["textLength"],
                        "screenshot": screenshot.name,
                    })
                    context.close()
            browser.close()

        (output / "results.json").write_text(
            json.dumps({"label": label, "cases": results}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self.assertEqual(len(results), len(screens) * len(viewports))
        for result in results:
            with self.subTest(screen=result["screen"], viewport=result["viewport"]):
                self.assertEqual(result["status"], 200)
                self.assertFalse(result["document_overflow"])
                self.assertEqual(result["internal_overflow"], [])
                self.assertEqual(result["broken_images"], 0)
                self.assertEqual(result["errors"], [])
                self.assertGreater(result["text_length"], 40)

del Module09SmartRoomVisualAudit
