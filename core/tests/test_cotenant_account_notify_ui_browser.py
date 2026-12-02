"""Chrome E2E for one-time co-tenant account handover on the tenant card."""

from pathlib import Path
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from playwright.sync_api import sync_playwright

from core.dich_vu.yeu_cau_nguoi_o_cung import approve_request
from core.booking_identifiers import booking_business_reference
from core.models import (
    CoSo,
    DatPhong,
    HopDong,
    NguoiThue,
    Phong,
    ThongBao,
    YeuCauNguoiOCung,
)


class CotenantAccountNotifyUIBrowserTests(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def setUp(self):
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("These tests require isolated test_ndt_motel.")
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("notify-browser-admin", is_staff=True)
        self.user = User.objects.create_user("notify-browser-tenant")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.user,
            ho_ten="Notify Browser Tenant",
            so_dien_thoai="0900009351",
            cccd="000000009350",
        )
        facility = CoSo.objects.create(
            ten_co_so="Notify Browser Facility",
            dia_chi="Test",
            quan="Test",
        )
        room = Phong.objects.create(
            co_so=facility,
            so_phong="NOTIFY-BROWSER",
            gia_thue=Decimal("2500000"),
            dien_tich=Decimal("25"),
            so_nguoi_toi_da=3,
            tien_coc_mac_dinh=Decimal("500000"),
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=room,
            ngay_nhan_phong=self.today,
            ngay_tra_du_kien=self.today + timedelta(days=90),
            so_thang_thue=3,
            trang_thai="da_duyet",
            ma_hien_thi=booking_business_reference(),
        )
        self.contract_obj = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="NOTIFY-BROWSER-CONTRACT",
            ngay_bat_dau=self.today,
            ngay_ket_thuc=self.today + timedelta(days=90),
            tien_thue_thang=Decimal("2500000"),
            trang_thai="dang_hieu_luc",
            cho_phep_ghep=True,
        )
        room.dong_bo_trang_thai()
        request = YeuCauNguoiOCung.objects.create(
            hop_dong=self.contract_obj,
            nguoi_yeu_cau=self.tenant,
            ho_ten="Browser Handover Resident",
            cccd="000000009351",
            ngay_vao=self.today,
            ma_idempotency="notify-ui-browser",
        )
        approved, changed = approve_request(
            request_id=request.pk,
            actor=self.admin,
            expected_revision=request.revision,
        )
        self.assertTrue(changed)
        self.resident = approved.residency
        self.notice = ThongBao.objects.get(
            nguoi_thue=self.tenant,
            ma_tham_chieu=f"COTENANT_REQUEST:{request.pk}:APPROVED",
        )

    def session_cookie(self):
        client = Client()
        client.force_login(self.user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_notification_to_inline_credentials_then_reload_forgets_password(self):
        chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        if not chrome.exists():
            self.skipTest("Chrome is not installed for account handover E2E.")

        session_cookie = self.session_cookie()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=str(chrome),
                headless=True,
            )
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": session_cookie,
                "url": self.live_server_url,
            }])
            page = context.new_page()
            browser_errors = []
            page.on("console", lambda message: browser_errors.append(message.text))
            page.on("pageerror", lambda error: browser_errors.append(str(error)))

            response = page.goto(
                self.live_server_url + reverse("thong_bao_cua_toi"),
                wait_until="networkidle",
            )
            self.assertEqual(response.status, 200)
            page.locator(
                f'a[href="{reverse("chi_tiet_thong_bao_cua_toi", args=[self.notice.pk])}"]'
            ).click()
            page.locator(
                f'a[href="{self.notice.url_lien_ket}"]'
            ).click()
            card = page.locator(f"#nguoi-o-cung-{self.resident.pk}")
            self.assertTrue(card.is_visible())

            card.locator("[data-account-handover-form] button").click()
            result = card.locator("[data-account-handover-result]")
            result.wait_for(state="visible")
            username = result.locator("[data-account-username]").inner_text()
            password = result.locator("[data-account-password]").inner_text()
            self.assertTrue(username)
            self.assertTrue(password)
            self.assertEqual(card.locator("[data-account-handover-form]").count(), 0)

            page.reload(wait_until="networkidle")
            reloaded = page.locator(f"#nguoi-o-cung-{self.resident.pk}")
            self.assertEqual(reloaded.locator("[data-account-handover-form]").count(), 0)
            self.assertNotIn(password, reloaded.inner_text())
            self.assertEqual(browser_errors, [])

            context.close()
            browser.close()

    def test_not_found_and_conflict_show_only_generic_inline_error(self):
        chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        if not chrome.exists():
            self.skipTest("Chrome is not installed for account handover E2E.")

        session_cookie = self.session_cookie()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=str(chrome),
                headless=True,
            )
            for status, code in ((404, "not_found"), (409, "existing_account")):
                def reject_handover(
                    route,
                    _request,
                    response_status=status,
                    response_code=code,
                ):
                    route.fulfill(
                        status=response_status,
                        content_type="application/json",
                        body=(
                            '{"ok":false,"code":"'
                            + response_code
                            + '"}'
                        ),
                    )

                context = browser.new_context(viewport={"width": 1440, "height": 900})
                context.add_cookies([{
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": session_cookie,
                    "url": self.live_server_url,
                }])
                context.route(
                    "**/cap-tai-khoan/",
                    reject_handover,
                )
                page = context.new_page()
                page.goto(
                    self.live_server_url + reverse("nguoi_o_cung_cua_toi"),
                    wait_until="networkidle",
                )
                card = page.locator(f"#nguoi-o-cung-{self.resident.pk}")
                card.locator("[data-account-handover-form] button").click()
                error = card.locator("[data-account-handover-error]")
                error.wait_for(state="visible")
                self.assertEqual(
                    error.inner_text(),
                    "Không thể cấp tài khoản lúc này. "
                    "Vui lòng tải lại trang và thử lại.",
                )
                self.assertNotIn(code, error.inner_text())
                self.assertEqual(
                    card.locator("[data-account-handover-result]:visible").count(),
                    0,
                )
                context.close()
            browser.close()

