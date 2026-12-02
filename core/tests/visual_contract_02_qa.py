"""End-to-end browser QA for the CONTRACT-02 review and activation journey.

The test server is Django's StaticLiveServerTestCase and fails closed unless it
uses the disposable test_ndt_motel database.
"""
import json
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

from core.dich_vu.dat_phong import create_booking
from core.dich_vu.hop_dong import create_draft_contract, respond_to_contract_review, send_contract_for_tenant_confirmation
from core.dich_vu.tien_coc import get_or_create_deposit
from core.models import CoSo, NguoiThue, PhanHoiHopDong, Phong


class Contract02BrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("CONTRACT-02 browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("contract02-admin", password="fixture-only", is_staff=True)
        self.user = User.objects.create_user("contract02-tenant", password="fixture-only")
        # Explicitly persist the credential used by the browser acceptance check.
        # This also keeps the fixture independent of custom manager defaults.
        self.user.set_password("fixture-only")
        self.user.save(update_fields=["password"])
        self.assertTrue(self.user.check_password("fixture-only"))
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.user, ho_ten="Contract QA Tenant", cccd="000000002201",
            so_dien_thoai="0900002201", email="contract02@example.test",
        )
        facility = CoSo.objects.create(ten_co_so="Contract QA Facility", dia_chi="QA only", quan="QA")
        self.room = Phong.objects.create(
            co_so=facility, so_phong="C02-QA-01", gia_thue=3000000, dien_tich=24,
            so_nguoi_toi_da=3, tien_coc_mac_dinh=500000,
        )
        self.booking = create_booking(
            actor=self.user, room_id=self.room.pk, checkin=self.today, months=3,
            people=2, companions=[{"ho_ten": "Snapshot Companion", "cccd": "000000002202"}],
            accept_terms=True,
        )
        payment = get_or_create_deposit(actor=self.user, booking_id=self.booking.pk)
        payment.trang_thai = "da_xac_nhan"
        payment.so_tien_thuc_nhan = payment.so_tien
        payment.thoi_diem_admin_xac_nhan = timezone.now()
        payment.nguoi_xac_nhan = self.admin
        payment.save()
        self.contract, _ = create_draft_contract(actor=self.admin, booking_id=self.booking.pk)
        self.output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / "contract_02_browser_qa_20261015"
        self.output.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _cookie(user):
        client = Client(); client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def _metrics(page):
        return page.evaluate("""() => ({
            width: document.documentElement.clientWidth,
            scroll: document.documentElement.scrollWidth,
            broken: [...document.images].filter(i => i.complete && !i.naturalWidth).length,
            labels: [...document.querySelectorAll('input:not([type=hidden]), textarea')].filter(e => !(e.labels && e.labels.length)).map(e => e.name),
            wide: [...document.querySelectorAll('*')].filter(e => e.getBoundingClientRect().right > document.documentElement.clientWidth + 1).slice(0, 8).map(e => ({tag: e.tagName, cls: e.className, width: Math.round(e.getBoundingClientRect().width)})),
        })""")

    def _screen(self, page, name, viewport, results, errors, failed):
        metrics = self._metrics(page)
        path = self.output / f"{name}_{viewport[0]}x{viewport[1]}.png"
        page.screenshot(path=str(path), full_page=True)
        results.append({"screen": name, "viewport": list(viewport), "url": page.url,
                        "overflow": metrics["scroll"] > metrics["width"], "broken": metrics["broken"],
                        "unlabeled": metrics["labels"], "wide": metrics["wide"], "console": list(errors),
                        "failed": list(failed), "screenshot": path.name})

    def test_review_revision_acceptance_activation_browser_journey(self):
        admin_cookie, tenant_cookie = self._cookie(self.admin), self._cookie(self.user)
        results = []
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            admin = browser.new_context(viewport={"width": 1440, "height": 900})
            tenant = browser.new_context(viewport={"width": 1440, "height": 900})
            admin.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
            tenant.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": tenant_cookie, "url": self.live_server_url}])
            ap, tp = admin.new_page(), tenant.new_page()
            errors, failed = [], []
            for page in (ap, tp):
                page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.on("requestfailed", lambda req: failed.append(req.url))

            # Draft -> first immutable version -> browser revision request.
            ap.goto(self.live_server_url + reverse("chi_tiet_hop_dong", args=[self.contract.pk]), wait_until="networkidle")
            ap.locator('form[action*="gui-xac-nhan"] button').click(); ap.wait_for_load_state("networkidle")
            tp.goto(self.live_server_url + reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.pk]), wait_until="networkidle")
            self._screen(tp, "tenant_waiting_review", (1440, 900), results, errors, failed)
            tp.locator('textarea[name="ly_do"]').fill("  Cần làm rõ điều khoản QA.  ")
            tp.locator('form[action*="yeu-cau-chinh-sua"] button').click(); tp.wait_for_load_state("networkidle")
            self._screen(tp, "tenant_revision_success", (1440, 900), results, errors, failed)
            ap.goto(self.live_server_url + reverse("chi_tiet_hop_dong", args=[self.contract.pk]), wait_until="networkidle")
            self._screen(ap, "admin_revision_request", (1440, 900), results, errors, failed)
            self.assertTrue(ap.get_by_text("Cần làm rõ điều khoản QA.").is_visible())

            # Admin reopens, edits via the browser, and sends version two.
            ap.get_by_role("button", name="Chỉnh sửa hợp đồng").click(); ap.wait_for_load_state("networkidle")
            ap.locator("#dieu_khoan").fill("Điều khoản QA đã được chỉnh sửa cho phiên bản hai.")
            ap.get_by_role("button", name="Lưu thay đổi").click()
            ap.locator("[data-ndt-f5-dialog-confirm]").click(); ap.wait_for_load_state("networkidle")
            ap.locator('form[action*="gui-xac-nhan"] button').click(); ap.wait_for_load_state("networkidle")
            tp.goto(self.live_server_url + reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.pk]), wait_until="networkidle")

            # Browser validation keeps the form; success needs checkbox + current password.
            tp.locator('form[action*="chap-thuan"] button').click(); tp.wait_for_load_state("networkidle")
            self._screen(tp, "tenant_accept_missing_checkbox", (1440, 900), results, errors, failed)
            tp.locator('input[name="da_doc_va_chap_thuan"]').check()
            tp.locator('input[name="mat_khau"]').fill("wrong")
            tp.locator('form[action*="chap-thuan"] button').click(); tp.wait_for_load_state("networkidle")
            self.assertTrue(tp.locator('form[action*="chap-thuan"]').is_visible())
            # The invalid-password redirect rebuilds this required checkbox.
            tp.locator('input[name="da_doc_va_chap_thuan"]').check()
            tp.locator('input[name="mat_khau"]').fill("fixture-only")
            tp.locator('form[action*="chap-thuan"] button').click(); tp.wait_for_load_state("networkidle")
            self._screen(tp, "tenant_accept_success", (1440, 900), results, errors, failed)
            self.assertFalse(tp.locator('form[action*="chap-thuan"]').is_visible())

            # Admin sees checklist, confirms P5 dialog, and activates through the POST route.
            ap.goto(self.live_server_url + reverse("chi_tiet_hop_dong", args=[self.contract.pk]), wait_until="networkidle")
            self._screen(ap, "admin_activation_checklist", (1440, 900), results, errors, failed)
            trigger = ap.get_by_role("button", name="Kích hoạt hợp đồng")
            trigger.click(); ap.locator("[data-ndt-f5-dialog-confirm]").click(); ap.wait_for_load_state("networkidle")
            self._screen(ap, "admin_activation_success", (1440, 900), results, errors, failed)
            tp.goto(self.live_server_url + reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.pk]), wait_until="networkidle")
            self._screen(tp, "tenant_active_contract", (1440, 900), results, errors, failed)
            tenant_tablet = browser.new_context(viewport={"width": 768, "height": 1024})
            tenant_tablet.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": tenant_cookie, "url": self.live_server_url}])
            tablet_page = tenant_tablet.new_page()
            tablet_page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            tablet_page.on("pageerror", lambda err: errors.append(str(err)))
            tablet_page.on("requestfailed", lambda req: failed.append(req.url))
            tablet_page.goto(self.live_server_url + reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.pk]), wait_until="networkidle")
            self._screen(tablet_page, "tenant_active_tablet", (768, 1024), results, errors, failed)
            tenant_tablet.close()

            admin.close(); tenant.close(); browser.close()

        self.contract.refresh_from_db()
        self.assertEqual(PhanHoiHopDong.objects.filter(phien_ban__hop_dong=self.contract).count(), 2)
        self.assertEqual(self.contract.trang_thai, "dang_hieu_luc")
        for item in results:
            self.assertFalse(item["overflow"], item)
            self.assertEqual(item["broken"], 0, item)
            self.assertEqual(item["unlabeled"], [], item)
            self.assertEqual(item["console"], [], item)
            self.assertEqual(item["failed"], [], item)
        (self.output / "report.json").write_text(json.dumps({"database": connection.settings_dict["NAME"], "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_future_start_blocked_browser_states(self):
        """Build this isolated future fixture before entering Playwright's event loop."""
        version, _ = send_contract_for_tenant_confirmation(actor=self.admin, contract_id=self.contract.pk)
        respond_to_contract_review(
            actor=self.user, contract_id=self.contract.pk, version_id=version.pk,
            version_hash=version.ma_bam_sha256, action="chap_thuan", password="fixture-only",
        )
        self.contract.refresh_from_db()
        self.contract.ngay_bat_dau = self.today + timedelta(days=3)
        self.contract.ngay_ket_thuc = self.today + timedelta(days=93)
        self.contract.ngay_ky = None
        self.contract.save(update_fields=["ngay_bat_dau", "ngay_ket_thuc", "ngay_ky", "ngay_cap_nhat"])

        results, errors, failed = [], [], []
        admin_cookie = self._cookie(self.admin)
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            admin = browser.new_context(viewport={"width": 1280, "height": 720})
            admin.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
            page = admin.new_page()
            page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("requestfailed", lambda req: failed.append(req.url))
            page.goto(self.live_server_url + reverse("chi_tiet_hop_dong", args=[self.contract.pk]), wait_until="networkidle")
            self._screen(page, "admin_future_start_blocked", (1280, 720), results, errors, failed)
            self.assertTrue(page.get_by_text("Có thể kích hoạt từ").is_visible())
            self.assertFalse(page.get_by_role("button", name="Kích hoạt hợp đồng").is_visible())
            admin.close()
            mobile = browser.new_context(viewport={"width": 390, "height": 844})
            mobile.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
            mobile_page = mobile.new_page()
            mobile_page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            mobile_page.on("pageerror", lambda err: errors.append(str(err)))
            mobile_page.on("requestfailed", lambda req: failed.append(req.url))
            mobile_page.goto(self.live_server_url + reverse("chi_tiet_hop_dong", args=[self.contract.pk]), wait_until="networkidle")
            self._screen(mobile_page, "admin_future_blocked_mobile", (390, 844), results, errors, failed)
            mobile.close(); browser.close()

        for item in results:
            self.assertFalse(item["overflow"], item)
            self.assertEqual(item["broken"], 0, item)
            self.assertEqual(item["unlabeled"], [], item)
            self.assertEqual(item["console"], [], item)
            self.assertEqual(item["failed"], [], item)
        (self.output / "future_start_report.json").write_text(json.dumps({"database": connection.settings_dict["NAME"], "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
