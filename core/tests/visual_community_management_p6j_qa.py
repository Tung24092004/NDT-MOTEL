"""Explicit isolated browser audit for Module 05; not part of normal discovery."""

import json
import os
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, HopDong, NguoiOCungPhong, NguoiThue, Phong, YeuCauGhepNguoi


class CommunityManagementP6JBrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        print(f"P6J_BROWSER_DATABASE={connection.settings_dict['NAME']}")
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Visual audit requires isolated test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("community-admin", is_staff=True)
        self.owner_user = User.objects.create_user("community-owner")
        self.applicant_user = User.objects.create_user("community-applicant")
        self.visitor_user = User.objects.create_user("community-visitor")
        self.owner = NguoiThue.objects.create(
            tai_khoan=self.owner_user,
            ho_ten="Nguyen Minh Chu",
            cccd="000000000501",
            so_dien_thoai="0900000501",
            email="owner.community@example.com",
        )
        self.applicant = NguoiThue.objects.create(
            tai_khoan=self.applicant_user,
            ho_ten="Tran Gia Han",
            cccd="000000000502",
            so_dien_thoai="0900000502",
            email="applicant.community@example.com",
        )
        NguoiThue.objects.create(
            tai_khoan=self.visitor_user,
            ho_ten="Pham Ngoc Mai",
            cccd="000000000504",
            so_dien_thoai="0900000504",
            email="visitor.community@example.com",
        )
        facility = CoSo.objects.create(ten_co_so="NDT Motel Test", dia_chi="Moi truong test", quan="Cam Le")
        self.room = Phong.objects.create(
            co_so=facility,
            so_phong="M05-501",
            gia_thue=Decimal("3200000"),
            dien_tich=Decimal("28"),
            so_nguoi_toi_da=4,
            tien_coc_mac_dinh=Decimal("500000"),
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.owner,
            phong=self.room,
            ngay_nhan_phong=today,
            ngay_tra_du_kien=today + timedelta(days=180),
            so_thang_thue=6,
            trang_thai="da_duyet",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="M05-QA-501",
            ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=180),
            tien_thue_thang=Decimal("3200000"),
            trang_thai="dang_hieu_luc",
            cho_phep_ghep=True,
        )
        self.resident = NguoiOCungPhong.objects.create(
            hop_dong=self.contract,
            ho_ten="Le Hoang Nam",
            cccd="000000000503",
            so_dien_thoai="0900000503",
            quan_he="Ban be",
            ngay_vao=today,
        )
        self.sharing = YeuCauGhepNguoi.objects.create(
            hop_dong=self.contract,
            nguoi_dang_ky=self.applicant,
            ho_ten=self.applicant.ho_ten,
            cccd=self.applicant.cccd,
            so_dien_thoai=self.applicant.so_dien_thoai,
            quan_he="Dong nghiep",
            ngay_du_kien_vao=today + timedelta(days=2),
        )

    def _session_cookie(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_community_management_matrix(self):
        phase = os.environ.get("NDT_P6J_QA_PHASE", "after")
        output_name = os.environ.get("NDT_P6J_QA_OUTPUT", phase)
        if Path(output_name).name != output_name:
            self.fail("NDT_P6J_QA_OUTPUT must be a single directory name.")
        output = (
            Path(__file__).resolve().parents[2]
            / "luu_tru"
            / "kiem_thu"
            / "community_management_p6j_20261009_after"
            / output_name
        )
        output.mkdir(parents=True, exist_ok=True)
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        viewports = {"1440": (1440, 900), "1024": (1024, 768), "768": (768, 900), "390": (390, 844)}
        cookies = {
            self.admin.pk: self._session_cookie(self.admin),
            self.owner_user.pk: self._session_cookie(self.owner_user),
            self.applicant_user.pk: self._session_cookie(self.applicant_user),
            self.visitor_user.pk: self._session_cookie(self.visitor_user),
        }
        pages = [
            ("admin_tenants", self.admin, reverse("quan_ly_nguoi_thue")),
            ("admin_tenant_detail", self.admin, reverse("chi_tiet_nguoi_thue", args=[self.owner.pk])),
            ("admin_residents", self.admin, reverse("quan_ly_nguoi_o_cung")),
            ("admin_resident_create", self.admin, reverse("tao_nguoi_o_cung")),
            ("admin_resident_detail", self.admin, reverse("chi_tiet_nguoi_o_cung", args=[self.resident.pk])),
            ("admin_sharing", self.admin, reverse("quan_ly_yeu_cau_ghep")),
            ("admin_sharing_detail", self.admin, reverse("chi_tiet_yeu_cau_ghep", args=[self.sharing.pk])),
            ("tenant_sharing", self.owner_user, reverse("yeu_cau_ghep_cua_toi")),
            ("tenant_sharing_detail", self.applicant_user, reverse("chi_tiet_yeu_cau_ghep", args=[self.sharing.pk])),
            ("tenant_sharing_register", self.visitor_user, reverse("dang_ky_ghep_phong", args=[self.room.pk])),
        ]
        results = []
        interactions = []

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for viewport_name, (width, height) in viewports.items():
                for screen, user, path in pages:
                    context = browser.new_context(viewport={"width": width, "height": height})
                    context.add_cookies([{
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": cookies[user.pk],
                        "url": self.live_server_url,
                    }])
                    page = context.new_page()
                    errors = []
                    failed_requests = []
                    page.on("console", lambda message: errors.append(f"console:{message.type}:{message.text}") if message.type == "error" else None)
                    page.on("pageerror", lambda error: errors.append(f"page:{error}"))
                    page.on("requestfailed", lambda request: failed_requests.append(request.url))
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    metrics = page.evaluate("""() => {
                        const visible = e => { const r=e.getBoundingClientRect(); const s=getComputedStyle(e); return r.width>0 && r.height>0 && s.visibility!=='hidden' && s.display!=='none'; };
                        const small = [...document.querySelectorAll('button, a[href], input, select, textarea')].filter(visible).filter(e => { const r=e.getBoundingClientRect(); return r.width < 40 || r.height < 40; }).map(e => e.outerHTML.slice(0,120));
                        const assets = [...document.querySelectorAll('link[rel=stylesheet],script[src]')].map(e => e.href || e.src);
                        return {cw: document.documentElement.clientWidth, sw: document.documentElement.scrollWidth, broken: [...document.images].filter(i => i.complete && i.naturalWidth === 0).length, small, assets, p6jRoots: document.querySelectorAll('.ndt-f5.ndt-community-management').length};
                    }""")
                    screenshot = output / f"{screen}_{viewport_name}.png"
                    page.screenshot(path=str(screenshot), full_page=True)
                    results.append({
                        "screen": screen,
                        "width": width,
                        "status": response.status if response else None,
                        "overflow": metrics["sw"] > metrics["cw"],
                        "broken_images": metrics["broken"],
                        "errors": errors,
                        "failed_requests": failed_requests,
                        "small_targets": metrics["small"],
                        "assets": metrics["assets"],
                        "p6j_roots": metrics["p6jRoots"],
                        "screenshot": screenshot.name,
                    })
                    context.close()

            if phase != "before":
                context = browser.new_context(viewport={"width": 390, "height": 844})
                context.add_cookies([{
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": cookies[self.admin.pk],
                    "url": self.live_server_url,
                }])
                page = context.new_page()
                detail_path = reverse("chi_tiet_yeu_cau_ghep", args=[self.sharing.pk])
                action_path = reverse("xu_ly_yeu_cau_ghep", args=[self.sharing.pk])
                page.goto(self.live_server_url + detail_path, wait_until="networkidle")

                reject = page.locator(
                    f'form[action="{action_path}"] button[name="hanh_dong"][value="tu_choi"]'
                )
                reject.click()
                self.assertTrue(page.locator("#sharing-reject-reason").evaluate("element => !element.validity.valid"))
                self.assertTrue(page.locator("[data-ndt-f5-dialog]").is_hidden())
                validation_shot = output / "interaction_native_validation_390.png"
                page.screenshot(path=str(validation_shot), full_page=True)

                approve = page.locator(
                    f'form[action="{action_path}"] button[name="hanh_dong"][value="duyet"]'
                )
                approve.click()
                dialog = page.locator("[data-ndt-f5-dialog]")
                confirm = page.locator("[data-ndt-f5-dialog-confirm]")
                cancel = page.locator(".ndt-f5-dialog__actions [data-ndt-f5-dialog-cancel]")
                self.assertTrue(dialog.is_visible())
                self.assertTrue(confirm.evaluate("element => element === document.activeElement"))
                dialog_shot = output / "interaction_dialog_open_390.png"
                page.screenshot(path=str(dialog_shot), full_page=True)
                page.keyboard.press("Tab")
                self.assertTrue(cancel.evaluate("element => element === document.activeElement"))
                page.keyboard.press("Escape")
                self.assertTrue(dialog.is_hidden())
                self.assertTrue(approve.evaluate("element => element === document.activeElement"))

                approve.click()
                cancel.click()
                self.assertTrue(dialog.is_hidden())
                self.assertTrue(approve.evaluate("element => element === document.activeElement"))
                approve.click()
                page.locator(".ndt-f5-dialog__backdrop").click(position={"x": 2, "y": 2})
                self.assertTrue(dialog.is_hidden())
                self.assertTrue(approve.evaluate("element => element === document.activeElement"))

                posts = []
                def capture_post(request):
                    if request.method != "POST" or not request.url.endswith(action_path):
                        return
                    payload = parse_qs(request.post_data or "", keep_blank_values=True)
                    posts.append({
                        "method": request.method,
                        "path": action_path,
                        "field_names": sorted(payload),
                        "has_csrf": "csrfmiddlewaretoken" in payload,
                        "hanh_dong": payload.get("hanh_dong", [None])[0],
                    })
                page.on("request", capture_post)
                approve.click()
                with page.expect_request(
                    lambda request: request.method == "POST" and action_path in request.url,
                    timeout=5000,
                ):
                    page.locator("[data-ndt-f5-dialog-confirm]").evaluate(
                        "element => { element.click(); element.click(); }"
                    )
                page.wait_for_load_state("networkidle")
                self.assertEqual(len(posts), 1)
                self.assertEqual(posts[0]["hanh_dong"], "duyet")
                self.assertTrue(posts[0]["has_csrf"])
                interactions.append({
                    "native_validation_blocked_dialog": True,
                    "dialog_initial_focus": "confirm",
                    "focus_trap": True,
                    "escape_restored_trigger": True,
                    "cancel_restored_trigger": True,
                    "backdrop_restored_trigger": True,
                    "post_requests": posts,
                    "double_confirm_mutations": 1,
                    "side_effect": "sharing approved; exactly one matching resident created",
                    "screenshots": [validation_shot.name, dialog_shot.name],
                })
                context.close()
            browser.close()

        if phase != "before":
            self.sharing.refresh_from_db()
            self.assertEqual(self.sharing.trang_thai, "da_duyet")
            self.assertEqual(
                NguoiOCungPhong.objects.filter(hop_dong=self.contract, cccd=self.applicant.cccd).count(),
                1,
            )

        (output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        (output / "interactions.json").write_text(
            json.dumps(interactions, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        for result in results:
            self.assertEqual(result["status"], 200)
            self.assertFalse(result["overflow"])
            self.assertEqual(result["broken_images"], 0)
            self.assertEqual(result["errors"], [])
            self.assertEqual(result["failed_requests"], [])
            if phase != "before":
                self.assertEqual(result["p6j_roots"], 1)
                self.assertTrue(any("foundation/p5.css" in asset for asset in result["assets"]))
                self.assertTrue(any("community_management_p6j.css" in asset for asset in result["assets"]))
