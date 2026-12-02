from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, HoaDon, HopDong, NguoiThue, Phong


class PaymentBrowser05Tests(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def setUp(self):
        self.admin = User.objects.create_user("payment-browser-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("payment-browser-tenant")
        tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user, ho_ten="Payment Browser Tenant",
            cccd="000000008805", so_dien_thoai="0900008805",
        )
        facility = CoSo.objects.create(ten_co_so="Payment Browser QA", dia_chi="Test", quan="Test")
        room = Phong.objects.create(
            co_so=facility, so_phong="PAY-3165", gia_thue=Decimal("2600"),
            dien_tich=Decimal("24"), so_nguoi_toi_da=2, tien_dien_moi_so=4,
            tien_nuoc_moi_khoi=15, phi_dich_vu=150, tien_coc_mac_dinh=1500,
            trang_thai="dang_thue",
        )
        booking = DatPhong.objects.create(
            nguoi_thue=tenant, phong=room, ngay_nhan_phong=timezone.localdate() - timedelta(days=15),
            ngay_tra_du_kien=timezone.localdate() + timedelta(days=75), so_thang_thue=3,
            tien_coc_du_kien=1500, trang_thai="da_duyet",
        )
        contract = HopDong.objects.create(
            dat_phong=booking, so_hop_dong="PAY-BROWSER-3165",
            ngay_bat_dau=timezone.localdate() - timedelta(days=15),
            ngay_ket_thuc=timezone.localdate() + timedelta(days=75), tien_thue_thang=2600,
            trang_thai="dang_hieu_luc",
        )
        self.invoice = HoaDon.objects.create(
            hop_dong=contract, thang=timezone.localdate().month, nam=timezone.localdate().year,
            tien_phong=2600, tien_dien=400, tien_nuoc=15, tien_dich_vu=150,
            han_thanh_toan=timezone.localdate() + timedelta(days=5), trang_thai="chua_thanh_toan",
        )

    def _cookie(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_tenant_and_admin_payment_pages_render_at_desktop_and_mobile(self):
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        tenant_cookie, admin_cookie = self._cookie(self.tenant_user), self._cookie(self.admin)
        tenant_routes = (
            reverse("hoa_don_cua_toi"),
            reverse("chi_tiet_hoa_don_cua_toi", args=[self.invoice.pk]),
            reverse("thanh_toan_hoa_don_cua_toi", args=[self.invoice.pk]),
        )
        errors, failures = [], []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            try:
                for width, height in ((1440, 900), (390, 844)):
                    tenant_context = browser.new_context(viewport={"width": width, "height": height})
                    tenant_context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": tenant_cookie, "url": self.live_server_url}])
                    page = tenant_context.new_page()
                    page.route("https://img.vietqr.io/**", lambda route: route.fulfill(status=200, content_type="image/svg+xml", body="<svg xmlns='http://www.w3.org/2000/svg' width='320' height='360'/>") )
                    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("requestfailed", lambda request: failures.append(request.url))
                    for route in tenant_routes:
                        response = page.goto(self.live_server_url + route, wait_until="networkidle")
                        self.assertEqual(response.status, 200)
                    self.assertTrue(page.get_by_text("3.165").first.is_visible())
                    self.assertTrue(page.get_by_text(f"NDTMOTEL-HD{self.invoice.pk}-").first.is_visible())
                    self.assertFalse(page.get_by_text("Chế độ kiểm thử theo đơn vị nghìn").count())
                    self.assertEqual(page.locator("input[name='anh_chung_tu']").count(), 1)
                    metrics = page.evaluate("() => ({scroll: document.documentElement.scrollWidth, width: window.innerWidth})")
                    self.assertLessEqual(metrics["scroll"], metrics["width"])
                    tenant_context.close()

                admin_context = browser.new_context(viewport={"width": 1440, "height": 900})
                admin_context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": admin_cookie, "url": self.live_server_url}])
                admin_page = admin_context.new_page()
                response = admin_page.goto(self.live_server_url + reverse("chi_tiet_hoa_don", args=[self.invoice.pk]), wait_until="networkidle")
                self.assertEqual(response.status, 200)
                self.assertTrue(admin_page.get_by_text("3.165").first.is_visible())
                self.assertTrue(admin_page.get_by_text("Chưa thanh toán").first.is_visible())
                admin_context.close()
            finally:
                browser.close()
        self.assertEqual(errors, [])
        self.assertEqual(failures, [])
