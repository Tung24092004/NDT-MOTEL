"""Browser QA for BILL-03 bulk meter close on disposable test_ndt_motel."""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from playwright.sync_api import sync_playwright

from core.models import (
    CoSo,
    DatPhong,
    HoaDon,
    HopDong,
    NguoiThue,
    NhatKyThaoTac,
    Phong,
    ThongBao,
)


class BulkMeterCloseBrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("BILL-03 browser QA requires test_ndt_motel.")

    def setUp(self):
        self.admin = User.objects.create_user("bill03-admin", is_staff=True)
        facility = CoSo.objects.create(
            ten_co_so="NDT Bulk Meter",
            dia_chi="Đà Nẵng",
            quan="Hải Châu",
        )
        self.contracts = []
        for index, config in enumerate((
            ("A101", "3500", "15000", "100000", "2500000", 2),
            ("A102", "4000", "20000", "50000", "3000000", 1),
        ), start=1):
            room_no, electricity, water, service, rent, people = config
            user = User.objects.create_user(f"bill03-tenant-{index}")
            tenant = NguoiThue.objects.create(
                tai_khoan=user,
                ho_ten=f"Người thuê chốt số {index}",
                so_dien_thoai=f"09000061{index:02d}",
                cccd=f"0000000061{index:02d}",
            )
            room = Phong.objects.create(
                co_so=facility,
                so_phong=room_no,
                gia_thue=Decimal(rent),
                dien_tich=Decimal("25"),
                so_nguoi_toi_da=3,
                tien_dien_moi_so=Decimal(electricity),
                tien_nuoc_moi_khoi=Decimal(water),
                phi_dich_vu=Decimal(service),
                tien_coc_mac_dinh=Decimal("500000"),
            )
            booking = DatPhong.objects.create(
                nguoi_thue=tenant,
                phong=room,
                ngay_nhan_phong=date(2026, 1, 1),
                ngay_tra_du_kien=date(2027, 1, 31),
                so_thang_thue=12,
                trang_thai="da_duyet",
            )
            contract = HopDong.objects.create(
                dat_phong=booking,
                so_hop_dong=f"HD-BILL03-{index}",
                ngay_bat_dau=date(2026, 1, 1),
                ngay_ket_thuc=date(2027, 1, 31),
                tien_thue_thang=Decimal(rent),
                so_nguoi_o=people,
                trang_thai="dang_hieu_luc",
            )
            self.contracts.append(contract)
        HoaDon.objects.create(
            hop_dong=self.contracts[0],
            thang=9,
            nam=2026,
            tien_phong=Decimal("2500000"),
            tien_dien=Decimal("350000"),
            chi_so_dien_cu=Decimal("0"),
            chi_so_dien_moi=Decimal("100"),
            don_gia_dien=Decimal("3500"),
            han_thanh_toan=date(2026, 9, 20),
        )

    def cookie(self):
        client = Client()
        client.force_login(self.admin)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_bulk_meter_close_browser_flow(self):
        output = (
            Path(settings.BASE_DIR)
            / "luu_tru"
            / "kiem_thu"
            / "bulk_meter_close_post_p6_20261012"
            / "browser"
        )
        output.mkdir(parents=True, exist_ok=True)
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        errors = []
        failed_requests = []
        captures = []
        admin_cookie = self.cookie()
        url = reverse("chot_chi_so_dien_hang_loat") + "?thang=10&nam=2026"

        def monitor(page):
            page.on(
                "console",
                lambda message: errors.append(message.text)
                if message.type == "error"
                else None,
            )
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("requestfailed", lambda request: failed_requests.append(request.url))

        def assert_layout(page):
            self.assertFalse(page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.clientWidth"
            ))
            self.assertEqual(page.evaluate(
                "Array.from(document.images)"
                ".filter(image => image.complete && image.naturalWidth === 0)"
                ".map(image => image.currentSrc || image.src)"
            ), [])

        def capture(page, name, viewport):
            page.evaluate("window.scrollTo(0, 0)")
            page.screenshot(path=str(output / name), full_page=True)
            captures.append({"name": name, "viewport": viewport, "url": page.url})

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            desktop_page = None
            for width, height, suffix in ((1440, 900, "1440"), (390, 844, "390")):
                viewport = {"width": width, "height": height}
                context = browser.new_context(viewport=viewport)
                context.add_cookies([{
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": admin_cookie,
                    "url": self.live_server_url,
                }])
                page = context.new_page()
                monitor(page)
                response = page.goto(self.live_server_url + url, wait_until="networkidle")
                self.assertEqual(response.status, 200)
                self.assertIn("Chốt chỉ số điện hàng loạt", page.locator("body").inner_text())
                self.assertEqual(page.locator("[data-row-check]").count(), 2)
                first_id = self.contracts[0].pk
                second_id = self.contracts[1].pk
                self.assertEqual(page.locator(f"#old-{first_id}").input_value(), "100")
                self.assertIsNotNone(
                    page.locator(f"#old-{first_id}").get_attribute("readonly")
                )
                assert_layout(page)
                capture(page, f"ready_{suffix}.png", viewport)

                page.check("[data-select-all]")
                page.fill(f"#new-{first_id}", "150")
                page.fill(f"#old-{second_id}", "0")
                page.fill(f"#new-{second_id}", "20")
                page.fill("#bulk-due-date", "2026-10-20")
                self.assertEqual(page.locator("[data-selected-count]").inner_text(), "2")
                self.assertIn("2.805.000 VNĐ", page.locator("tr[data-meter-row]").nth(0).inner_text())
                self.assertIn("3.150.000 VNĐ", page.locator("tr[data-meter-row]").nth(1).inner_text())
                self.assertFalse(page.locator("[data-submit-bulk]").is_disabled())
                assert_layout(page)
                capture(page, f"selected_preview_{suffix}.png", viewport)

                if suffix == "1440":
                    desktop_page = (context, page)
                else:
                    context.close()

            desktop_context, page = desktop_page
            page.locator("[data-submit-bulk]").click()
            page.wait_for_load_state("networkidle")
            self.assertTrue(page.url.endswith(reverse("quan_ly_hoa_don")))
            self.assertIn("Đã chốt chỉ số và tạo 2 hóa đơn", page.locator("body").inner_text())
            self.assertEqual(page.locator("tbody tr").count(), 3)
            assert_layout(page)
            capture(page, "created_1440.png", {"width": 1440, "height": 900})
            desktop_context.close()
            browser.close()

        invoices = HoaDon.objects.filter(thang=10, nam=2026).order_by("hop_dong_id")
        self.assertEqual(invoices.count(), 2)
        self.assertEqual(invoices[0].tien_dien, Decimal("175000"))
        self.assertEqual(invoices[1].tien_dien, Decimal("80000"))
        self.assertEqual(ThongBao.objects.filter(loai="thanh_toan").count(), 2)
        self.assertEqual(NhatKyThaoTac.objects.filter(hanh_dong="Tạo hàng loạt").count(), 2)
        self.assertEqual(errors, [])
        self.assertEqual(failed_requests, [])
        (output / "results.json").write_text(
            json.dumps({
                "database": connection.settings_dict["NAME"],
                "capture_count": len(captures),
                "captures": captures,
                "console_errors": errors,
                "failed_requests": failed_requests,
                "created_invoice_count": invoices.count(),
                "transaction_side_effects": {
                    "notifications": 2,
                    "audit_rows": 2,
                },
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
