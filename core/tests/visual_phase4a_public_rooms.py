"""Browser evidence and data regression checks for Phase 4A public rooms."""

import json
import os
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from playwright.sync_api import sync_playwright

from core.models import CoSo, NguoiThue, Phong


class PublicRoomSyncPhase4AVisualAudit(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Phase 4A audit requires isolated test_ndt_motel.")

    def setUp(self):
        self.admin = User.objects.create_user("phase4a-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("phase4a-tenant")
        NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Phase 4A Tenant",
            cccd="000000004001",
            so_dien_thoai="0900004001",
        )
        facility_a = CoSo.objects.create(
            ten_co_so="Phase 4A Alpha", quan="Hai Chau", dia_chi="1 Duong Alpha"
        )
        facility_b = CoSo.objects.create(
            ten_co_so="Phase 4A Bravo", quan="Cam Le", dia_chi="2 Duong Bravo"
        )
        states = ("trong", "dang_thue", "da_dat", "bao_tri")
        for number in range(1, 14):
            Phong.objects.create(
                co_so=facility_a if number % 2 else facility_b,
                so_phong=f"P4A-{number:02d}",
                loai_phong="phong_tieu_chuan",
                tang=number % 5 + 1,
                gia_thue=Decimal("2000000") + number * 100000,
                dien_tich=20 + number,
                so_nguoi_toi_da=2,
                trang_thai=states[number % len(states)],
            )

    @staticmethod
    def _cookie(user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_public_room_pages_are_visible_for_every_role(self):
        label = os.environ.get("PHASE4A_AUDIT_LABEL", "phase4a")
        output = Path("luu_tru") / "kiem_thu" / label
        output.mkdir(parents=True, exist_ok=True)
        chrome = os.environ.get(
            "CHROME_PATH", r"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
        )
        roles = (("guest", None), ("tenant", self.tenant_user), ("admin", self.admin))
        pages = (("home", reverse("home")), ("rooms", reverse("danh_sach_phong")))
        viewports = (("1440", {"width": 1440, "height": 900}), ("390", {"width": 390, "height": 844}))
        cookies = {role: self._cookie(user) for role, user in roles if user}
        results = []

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for role, user in roles:
                for page_name, path in pages:
                    for viewport_name, viewport in viewports:
                        context = browser.new_context(viewport=viewport)
                        if user:
                            context.add_cookies([{
                                "name": settings.SESSION_COOKIE_NAME,
                                "value": cookies[role],
                                "url": self.live_server_url,
                            }])
                        page = context.new_page()
                        response = page.goto(self.live_server_url + path, wait_until="networkidle")
                        metrics = page.evaluate("""() => ({
                            clientWidth: document.documentElement.clientWidth,
                            scrollWidth: document.documentElement.scrollWidth,
                            roomNumbers: [...document.querySelectorAll('[data-room]')].map(node => node.dataset.room),
                            imageSources: [...document.querySelectorAll('[data-room] img')].map(node => node.currentSrc || node.src),
                            roomCards: document.querySelectorAll('.ndt-room-card').length,
                            bookingLinks: [...document.querySelectorAll('.ndt-home-book')].map(node => node.getAttribute('href')),
                            brokenImages: [...document.images].filter(image => image.complete && image.naturalWidth === 0).length,
                        })""")
                        screenshot = output / f"{role}_{page_name}_{viewport_name}.png"
                        page.screenshot(path=str(screenshot), full_page=True)
                        results.append({
                            "role": role,
                            "page": page_name,
                            "viewport": viewport_name,
                            "status": response.status if response else None,
                            "overflow": metrics["scrollWidth"] > metrics["clientWidth"],
                            "room_numbers": metrics["roomNumbers"],
                            "image_sources": metrics["imageSources"],
                            "room_cards": metrics["roomCards"],
                            "booking_links": metrics["bookingLinks"],
                            "broken_images": metrics["brokenImages"],
                            "screenshot": screenshot.name,
                        })
                        context.close()
            browser.close()

        (output / "results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self.assertEqual(len(results), 12)
        for result in results:
            self.assertEqual(result["status"], 200, result)
            self.assertFalse(result["overflow"], result)
            self.assertEqual(result["broken_images"], 0, result)
            self.assertGreater(result["room_cards"] if result["page"] == "rooms" else len(result["room_numbers"]), 0, result)

        home_results = {
            result["role"]: result
            for result in results
            if result["page"] == "home" and result["viewport"] == "1440"
        }
        self.assertTrue(all(link.startswith("/dang-nhap/") for link in home_results["guest"]["booking_links"]))
        self.assertTrue(all("/dat/" in link for link in home_results["tenant"]["booking_links"]))
        self.assertEqual(home_results["admin"]["booking_links"], [])

        for role in ("guest", "tenant", "admin"):
            home = home_results[role]
            rooms = next(
                result for result in results
                if result["role"] == role and result["page"] == "rooms" and result["viewport"] == "1440"
            )
            self.assertLessEqual(len(home["room_numbers"]), 6)
            self.assertTrue(set(home["room_numbers"]).issubset(rooms["room_numbers"]))

    def test_home_uses_public_room_suggestions_for_every_role(self):
        expected = list(
            Phong.objects.order_by("co_so__quan", "co_so__ten_co_so", "so_phong")
            .values_list("pk", flat=True)
        )
        for user in (None, self.tenant_user, self.admin):
            client = Client()
            if user:
                client.force_login(user)
            home = client.get(reverse("home"))
            rooms = client.get(reverse("danh_sach_phong"))
            home_ids = [room.pk for room in home.context["phong_goi_y"]]
            list_ids = [room.pk for room in rooms.context["phong"]]
            self.assertLessEqual(len(home_ids), 6)
            self.assertTrue(set(home_ids).issubset(set(expected)))
            self.assertEqual(list_ids, expected[:12])
