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

from core.models import CoSo, DanhTinhNguoiOCung, DatPhong, HopDong, NguoiOCungPhong, NguoiThue, Phong, YeuCauNguoiOCung


class TenantCotenantWorkspaceVisualTests(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Co-tenant browser QA requires the isolated test database.")

    def setUp(self):
        today = timezone.localdate()
        self.user = User.objects.create_user("cotenant-visual")
        tenant = NguoiThue.objects.create(
            tai_khoan=self.user, ho_ten="Nguyen Minh An", cccd="000000009901",
            so_dien_thoai="0900009901",
        )
        facility = CoSo.objects.create(ten_co_so="NDT Motel Hoa Xuan", dia_chi="Da Nang", quan="Cam Le")
        room = Phong.objects.create(
            co_so=facility, so_phong="VIS-01", tang=1, loai_phong="phong_cao_cap",
            gia_thue=Decimal("3000000"), dien_tich=Decimal("24"), so_nguoi_toi_da=3,
            tien_coc_mac_dinh=Decimal("500000"), trang_thai="dang_thue",
        )
        booking = DatPhong.objects.create(
            nguoi_thue=tenant, phong=room, ngay_nhan_phong=today,
            ngay_tra_du_kien=today.replace(year=today.year + 1), so_thang_thue=12,
            so_nguoi_o=2, trang_thai="da_duyet",
        )
        contract = HopDong.objects.create(
            dat_phong=booking, so_hop_dong="HD-VIS-01", ngay_bat_dau=today,
            ngay_ket_thuc=today.replace(year=today.year + 1), tien_coc=Decimal("500000"),
            tien_thue_thang=Decimal("3000000"), ngay_thanh_toan_hang_thang=5,
            phuong_thuc_thanh_toan="chuyen_khoan", so_nguoi_o=2,
            tien_phat_tre_han=Decimal("100000"), dieu_khoan="Visual fixture", trang_thai="dang_hieu_luc",
        )
        identity = DanhTinhNguoiOCung.objects.create(cccd="000000009902")
        NguoiOCungPhong.objects.create(
            hop_dong=contract, identity=identity, ho_ten="Current Resident", cccd=identity.cccd,
            ngay_vao=today, trang_thai="dang_o", da_xac_minh_boi_admin=True,
        )
        YeuCauNguoiOCung.objects.create(
            hop_dong=contract, nguoi_yeu_cau=tenant, ho_ten="Pending Resident",
            cccd="000000009903", ngay_vao=today, ma_idempotency="cotenant-visual-pending",
        )

    def test_desktop_workspace_renders_without_overflow_or_legacy_ui(self):
        client = Client()
        client.force_login(self.user)
        cookie = client.cookies[settings.SESSION_COOKIE_NAME].value
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
            page = context.new_page()
            response = page.goto(self.live_server_url + reverse("nguoi_o_cung_cua_toi"), wait_until="networkidle")
            add_form = page.locator("#cotenant-add-form")
            add_closed_initially = add_form.evaluate("element => !element.open")
            add_form.locator("summary").click()
            add_opened = add_form.evaluate("element => element.open")
            add_form.locator("[data-cotenant-close]").click()
            add_closed_after_cancel = add_form.evaluate("element => !element.open")
            screenshot_dir = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / "tenant_cotenant_final"
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot_dir / "tenant_cotenant_pending_1440.png"), full_page=True)
            result = page.evaluate("""() => ({
                width: document.documentElement.clientWidth,
                scroll: document.documentElement.scrollWidth,
                title: document.querySelector('.ndt-cotenant-workspace h1')?.textContent.trim(),
                current: document.querySelectorAll('.cotenant-column section')[0]?.textContent.includes('Current Resident'),
                pending: document.body.textContent.includes('Pending Resident'),
                addForm: !!document.querySelector('form[action*="nguoi-o-cung"]'),
                summaryItems: document.querySelectorAll('.cotenant-summary__item').length,
                inlineSubmit: !!document.querySelector('#cotenant-add-form button[type="submit"]'),
                breadcrumb: document.querySelector('.ndt-page-breadcrumb-shell')?.textContent.includes('Lưu trú'),
                pendingNextStep: document.body.textContent.includes('Bạn chưa cần thực hiện thêm thao tác.'),
                genericRequestMenu: document.body.textContent.includes('Quản lý yêu cầu'),
                legacy: document.body.textContent.includes('Yêu cầu ở ghép'),
                badImages: [...document.images].filter(image => image.complete && image.naturalWidth === 0).length,
            })""")
            context.close()
            browser.close()
        self.assertEqual(response.status, 200)
        self.assertEqual(result["title"], "Người ở cùng")
        self.assertTrue(result["current"])
        self.assertTrue(result["pending"])
        self.assertTrue(result["addForm"])
        self.assertEqual(result["summaryItems"], 3)
        self.assertTrue(add_closed_initially)
        self.assertTrue(add_opened)
        self.assertTrue(add_closed_after_cancel)
        self.assertTrue(result["inlineSubmit"])
        self.assertTrue(result["breadcrumb"])
        self.assertTrue(result["pendingNextStep"])
        self.assertFalse(result["genericRequestMenu"])
        self.assertFalse(result["legacy"])
        self.assertEqual(result["width"], result["scroll"])
        self.assertEqual(result["badImages"], 0)
