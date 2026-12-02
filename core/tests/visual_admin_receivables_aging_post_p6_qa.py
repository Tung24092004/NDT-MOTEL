"""Browser closeout for PAY-05, isolated to Django's disposable test database."""
import csv
import json
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, HoaDon, HopDong, NguoiThue, Phong


class AdminReceivablesAgingBrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("PAY-05 browser QA requires test_ndt_motel.")

    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("pay05-admin", is_staff=True)
        self.user = User.objects.create_user("pay05-tenant")
        tenant = NguoiThue.objects.create(
            tai_khoan=self.user,
            ho_ten="Nguyễn An PAY-05",
            cccd="000000005005",
            so_dien_thoai="0900005005",
        )
        facility = CoSo.objects.create(
            ten_co_so="NDT Motel PAY-05",
            dia_chi="Đà Nẵng",
            quan="Hải Châu",
        )
        room = Phong.objects.create(
            co_so=facility,
            so_phong="PAY-05",
            gia_thue=Decimal("2500000"),
            dien_tich=Decimal("25"),
            so_nguoi_toi_da=3,
            tien_coc_mac_dinh=Decimal("500000"),
            trang_thai="dang_thue",
        )
        booking = DatPhong.objects.create(
            nguoi_thue=tenant,
            phong=room,
            ngay_nhan_phong=self.today - timedelta(days=90),
            ngay_tra_du_kien=self.today + timedelta(days=270),
            so_thang_thue=12,
            trang_thai="da_duyet",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="HD-PAY-05",
            ngay_bat_dau=self.today - timedelta(days=90),
            ngay_ket_thuc=self.today + timedelta(days=270),
            tien_thue_thang=Decimal("2500000"),
            trang_thai="dang_hieu_luc",
        )

        definitions = (
            (1, 2026, 2, "chua_thanh_toan", Decimal("1000000")),
            (2, 2026, -1, "chua_thanh_toan", Decimal("2000000")),
            (3, 2026, -7, "cho_xac_nhan", Decimal("3000000")),
            (4, 2026, -8, "qua_han", Decimal("4000000")),
            (5, 2026, -30, "qua_han", Decimal("5000000")),
            (6, 2026, -31, "qua_han", Decimal("6000000")),
        )
        for month, year, due_delta, status, amount in definitions:
            HoaDon.objects.create(
                hop_dong=self.contract,
                thang=month,
                nam=year,
                tien_phong=amount,
                han_thanh_toan=self.today + timedelta(days=due_delta),
                trang_thai=status,
            )
        for index in range(20):
            HoaDon.objects.create(
                hop_dong=self.contract,
                thang=(index % 12) + 1,
                nam=2027 + (index // 12),
                tien_phong=Decimal("1000") + index,
                han_thanh_toan=self.today + timedelta(days=10 + index),
                trang_thai="chua_thanh_toan",
            )

    def cookie(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_receivables_browser_matrix(self):
        output = (
            Path(settings.BASE_DIR)
            / "luu_tru"
            / "kiem_thu"
            / "admin_receivables_aging_post_p6_20261012"
            / "browser"
        )
        output.mkdir(parents=True, exist_ok=True)
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        console_errors = []
        failed_requests = []
        captures = []
        initial_state = list(
            HoaDon.objects.order_by("pk").values_list(
                "pk", "trang_thai", "ngay_thanh_toan", "ngay_cap_nhat"
            )
        )

        def monitor(page):
            page.on(
                "console",
                lambda message: console_errors.append(message.text)
                if message.type == "error"
                else None,
            )
            page.on("pageerror", lambda error: console_errors.append(str(error)))
            page.on(
                "requestfailed",
                lambda request: failed_requests.append(request.url)
                if "xuat=csv" not in request.url
                else None,
            )

        def assert_page(page, expected_path):
            response = page.goto(
                self.live_server_url + expected_path,
                wait_until="networkidle",
            )
            self.assertEqual(response.status, 200)
            self.assertFalse(
                page.evaluate(
                    "document.documentElement.scrollWidth > "
                    "document.documentElement.clientWidth"
                )
            )
            self.assertEqual(
                page.evaluate(
                    "Array.from(document.images)"
                    ".filter(image => image.complete && image.naturalWidth === 0)"
                    ".map(image => image.currentSrc || image.src)"
                ),
                [],
            )

        def screenshot(page, name, viewport):
            path = output / name
            page.screenshot(path=str(path), full_page=True)
            captures.append({"name": name, "viewport": viewport, "url": page.url})

        admin_cookie = self.cookie(self.admin)
        tenant_cookie = self.cookie(self.user)

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)

            for width, height, suffix in ((1440, 900, "1440"), (390, 844, "390")):
                viewport = {"width": width, "height": height}
                context = browser.new_context(viewport=viewport, accept_downloads=True)
                context.add_cookies([{
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": admin_cookie,
                    "url": self.live_server_url,
                }])
                page = context.new_page()
                monitor(page)

                assert_page(page, reverse("bao_cao_cong_no"))
                self.assertIn("Báo cáo tuổi nợ", page.locator("body").inner_text())
                self.assertIn("26 hóa đơn chưa tất toán", page.locator("body").inner_text())
                self.assertEqual(page.locator("tbody tr").count(), 20)
                screenshot(page, f"populated_{suffix}.png", viewport)

                page.select_option("#receivables-age", "qua_han_8_30")
                page.locator('form[action="/quan-ly-hoa-don/bao-cao-cong-no/"] button[type="submit"]').click()
                page.wait_for_load_state("networkidle")
                self.assertEqual(page.locator("tbody tr").count(), 2)
                self.assertIn("2 kết quả", page.locator("body").inner_text())
                screenshot(page, f"filtered_8_30_{suffix}.png", viewport)

                if suffix == "1440":
                    with page.expect_download() as download_info:
                        page.get_by_role("link", name="Xuất CSV").click()
                    download = download_info.value
                    csv_path = output / "filtered_8_30.csv"
                    download.save_as(csv_path)
                    csv_text = csv_path.read_text(encoding="utf-8-sig")
                    rows = list(csv.reader(StringIO(csv_text)))
                    self.assertEqual(len(rows), 3)
                    self.assertEqual(rows[0][0], "Mã hóa đơn")

                assert_page(page, reverse("bao_cao_cong_no") + "?page=2")
                self.assertEqual(page.locator("tbody tr").count(), 6)
                self.assertIn("Trang 2 / 2", page.locator("body").inner_text())
                screenshot(page, f"page_2_{suffix}.png", viewport)

                assert_page(page, reverse("bao_cao_cong_no") + "?q=khong-co-ket-qua")
                self.assertIn(
                    "Không có khoản phải thu phù hợp",
                    page.locator("body").inner_text(),
                )
                screenshot(page, f"empty_filter_{suffix}.png", viewport)
                context.close()

            tenant_context = browser.new_context(viewport={"width": 1440, "height": 900})
            tenant_context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": tenant_cookie,
                "url": self.live_server_url,
            }])
            page = tenant_context.new_page()
            monitor(page)
            assert_page(page, reverse("bao_cao_cong_no"))
            self.assertTrue(page.url.endswith(reverse("tai_khoan")))
            self.assertNotIn("Báo cáo tuổi nợ", page.locator("body").inner_text())
            screenshot(page, "tenant_redirect_1440.png", {"width": 1440, "height": 900})
            tenant_context.close()

            guest_context = browser.new_context(viewport={"width": 390, "height": 844})
            page = guest_context.new_page()
            monitor(page)
            assert_page(page, reverse("bao_cao_cong_no"))
            self.assertTrue(page.url.endswith(reverse("dang_nhap")))
            self.assertNotIn("Báo cáo tuổi nợ", page.locator("body").inner_text())
            screenshot(page, "guest_redirect_390.png", {"width": 390, "height": 844})
            guest_context.close()
            browser.close()

        final_state = list(
            HoaDon.objects.order_by("pk").values_list(
                "pk", "trang_thai", "ngay_thanh_toan", "ngay_cap_nhat"
            )
        )
        self.assertEqual(final_state, initial_state)
        self.assertEqual(console_errors, [])
        self.assertEqual(failed_requests, [])
        (output / "results.json").write_text(
            json.dumps(
                {
                    "database": connection.settings_dict["NAME"],
                    "captures": captures,
                    "capture_count": len(captures),
                    "console_errors": console_errors,
                    "failed_requests": failed_requests,
                    "invoice_state_unchanged": final_state == initial_state,
                    "csv_rows_including_header": 3,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
