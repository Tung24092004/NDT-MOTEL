"""Browser QA for immutable contract snapshots and appendices (test DB only)."""
import json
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

from core.dich_vu.phu_luc_hop_dong import (
    dam_bao_ban_chup_hop_dong,
    ghi_nhan_thay_doi_cu_tru,
    snapshot_nguoi_o_cung_khi_ky,
)
from core.models import (
    CoSo, DatPhong, HopDong, KhaiBaoNguoiOCungDatPhong, NguoiOCungPhong,
    NguoiThue, Phong,
)


class ContractAppendixBrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("appendix-admin", is_staff=True)
        self.user = User.objects.create_user("appendix-tenant")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.user, ho_ten="Tenant Snapshot", cccd="000000009001",
            so_dien_thoai="0900009001", email="snapshot@example.test",
        )
        facility = CoSo.objects.create(
            ten_co_so="NDT Snapshot QA", dia_chi="Test only", quan="Test"
        )
        room = Phong.objects.create(
            co_so=facility, so_phong="APP-01", gia_thue=Decimal("3000000"),
            dien_tich=Decimal("25"), so_nguoi_toi_da=3,
            tien_coc_mac_dinh=Decimal("500000"),
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant, phong=room, ngay_nhan_phong=today - timedelta(days=80),
            ngay_tra_du_kien=today + timedelta(days=10), so_thang_thue=3,
            so_nguoi_o=2, trang_thai="da_duyet",
        )
        declaration = KhaiBaoNguoiOCungDatPhong.objects.create(
            dat_phong=booking, ho_ten="Signed Companion", cccd="000000009002",
            trang_thai_xac_minh="da_xac_minh",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking, so_hop_dong="HD-APPENDIX-QA",
            ngay_bat_dau=booking.ngay_nhan_phong, ngay_ket_thuc=booking.ngay_tra_du_kien,
            tien_coc=Decimal("500000"), tien_thue_thang=Decimal("3000000"),
            so_nguoi_o=2, trang_thai="sap_het_han", ngay_ky=timezone.now(),
            nguoi_tao=self.admin, nguoi_cap_nhat=self.admin,
        )
        dam_bao_ban_chup_hop_dong(self.contract, actor=self.admin)
        snapshot_nguoi_o_cung_khi_ky(self.contract)
        self.assertEqual(declaration.ban_chup_hop_dong.count(), 1)
        resident = NguoiOCungPhong.objects.create(
            hop_dong=self.contract, ho_ten="Current Companion", cccd="000000009003",
            ngay_vao=today, trang_thai="dang_o", da_xac_minh_boi_admin=True,
        )
        ghi_nhan_thay_doi_cu_tru(
            resident=resident, event="them_sau_ky", actor=self.admin,
            reason="Browser QA test data",
        )

    @staticmethod
    def cookie(user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def metrics(page):
        return page.evaluate("""() => ({
            clientWidth: document.documentElement.clientWidth,
            scrollWidth: document.documentElement.scrollWidth,
            privateLeak: document.documentElement.innerHTML.includes('/media/face_profiles/'),
            brokenImages: [...document.images].filter(i => i.complete && !i.naturalWidth).length
        })""")

    def test_browser_contract_appendix_flow(self):
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / "post_p6_contract_appendix_20261011" / "browser"
        output.mkdir(parents=True, exist_ok=True)
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        results = []
        tenant_cookie = self.cookie(self.user)
        admin_cookie = self.cookie(self.admin)

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            tenant_context = browser.new_context(viewport={"width": 1440, "height": 900})
            tenant_context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME, "value": tenant_cookie,
                "url": self.live_server_url,
            }])
            page = tenant_context.new_page()
            errors, failed = [], []
            page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("requestfailed", lambda request: failed.append(request.url))
            response = page.goto(
                self.live_server_url + reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.pk]),
                wait_until="networkidle",
            )
            page.screenshot(path=str(output / "tenant_detail_1440.png"), full_page=True)
            results.append({"screen": "tenant_detail", "viewport": 1440, "status": response.status,
                            "metrics": self.metrics(page), "errors": errors, "failed": failed})
            page.locator("#so_thang_gia_han").fill("2")
            page.locator("#ly_do").fill("Browser QA renewal")
            page.locator('form[action*="gia-han"] button[type="submit"]').click()
            page.wait_for_load_state("networkidle")
            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path=str(output / "tenant_renewal_submitted_390.png"), full_page=True)
            results.append({"screen": "tenant_renewal_submitted", "viewport": 390, "status": 200,
                            "metrics": self.metrics(page), "errors": errors, "failed": failed})
            tenant_context.close()

            admin_context = browser.new_context(viewport={"width": 1440, "height": 900})
            admin_context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME, "value": admin_cookie,
                "url": self.live_server_url,
            }])
            page = admin_context.new_page()
            errors, failed = [], []
            page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("requestfailed", lambda request: failed.append(request.url))
            response = page.goto(
                self.live_server_url + reverse("chi_tiet_hop_dong", args=[self.contract.pk]),
                wait_until="networkidle",
            )
            page.screenshot(path=str(output / "admin_renewal_pending_1440.png"), full_page=True)
            results.append({"screen": "admin_renewal_pending", "viewport": 1440, "status": response.status,
                            "metrics": self.metrics(page), "errors": errors, "failed": failed})
            page.locator('button[name="hanh_dong"][value="duyet"]').click()
            page.locator("[data-ndt-f5-dialog-confirm]").click()
            page.wait_for_load_state("networkidle")
            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path=str(output / "admin_appendix_approved_390.png"), full_page=True)
            results.append({"screen": "admin_appendix_approved", "viewport": 390, "status": 200,
                            "metrics": self.metrics(page), "errors": errors, "failed": failed})

            appendix_path = page.locator('a[href*="/hop-dong/phu-luc/"]').first.get_attribute("href")
            for name, path in (
                ("contract_pdf", reverse("xuat_hop_dong_pdf", args=[self.contract.pk])),
                ("appendix_pdf", appendix_path),
            ):
                pdf = admin_context.request.get(self.live_server_url + path)
                results.append({"screen": name, "status": pdf.status,
                                "content_type": pdf.headers.get("content-type"), "size": len(pdf.body())})
            admin_context.close()
            browser.close()

        (output / "report.json").write_text(
            json.dumps({"database": connection.settings_dict["NAME"], "results": results}, indent=2),
            encoding="utf-8",
        )
        for item in results:
            self.assertEqual(item["status"], 200, item)
            if "metrics" in item:
                self.assertLessEqual(item["metrics"]["scrollWidth"], item["metrics"]["clientWidth"], item)
                self.assertFalse(item["metrics"]["privateLeak"], item)
                self.assertEqual(item["metrics"]["brokenImages"], 0, item)
                self.assertEqual(item["errors"], [], item)
                self.assertEqual(item["failed"], [], item)
            else:
                self.assertEqual(item["content_type"], "application/pdf", item)
                self.assertGreater(item["size"], 1000, item)
