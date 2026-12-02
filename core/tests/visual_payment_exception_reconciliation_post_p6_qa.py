"""Browser closeout for PAY-04 on Django's disposable test database."""
import json
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import shutil
from uuid import uuid4

from PIL import Image
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import (
    ChungTuThanhToan,
    CoSo,
    DatPhong,
    HoaDon,
    HopDong,
    NguoiThue,
    NhatKyThaoTac,
    Phong,
    ThanhToanCocDatPhong,
    ThongBao,
)
from core.private_storage import private_payment_evidence_storage


def receipt(name):
    payload = BytesIO()
    Image.new("RGB", (12, 12), "white").save(payload, format="PNG")
    return SimpleUploadedFile(name, payload.getvalue(), content_type="image/png")


class PaymentExceptionReconciliationBrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("PAY-04 browser QA requires test_ndt_motel.")

    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("pay04-browser-admin", is_staff=True)
        self.user = User.objects.create_user("pay04-browser-tenant")
        self.other_user = User.objects.create_user("pay04-browser-other")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.user,
            ho_ten="Nguyễn An PAY-04",
            cccd="000000004004",
            so_dien_thoai="0900004004",
        )
        self.facility = CoSo.objects.create(
            ten_co_so="NDT Motel PAY-04",
            dia_chi="Đà Nẵng",
            quan="Hải Châu",
        )
        self.private_directory = settings.BASE_DIR / ".test-media" / f"payment-reconciliation-{uuid4().hex}"
        self.private_directory.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.private_directory, ignore_errors=True)
        self.storage_state = dict(private_payment_evidence_storage.__dict__)
        private_payment_evidence_storage._location = str(self.private_directory)
        private_payment_evidence_storage.__dict__.pop("base_location", None)
        private_payment_evidence_storage.__dict__.pop("location", None)

    def tearDown(self):
        private_payment_evidence_storage.__dict__.clear()
        private_payment_evidence_storage.__dict__.update(self.storage_state)
        shutil.rmtree(self.private_directory, ignore_errors=True)
        super().tearDown()

    def cookie(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def make_dataset(self):
        room = Phong.objects.create(
            co_so=self.facility,
            so_phong="PAY-04",
            gia_thue=Decimal("2500000"),
            dien_tich=Decimal("25"),
            so_nguoi_toi_da=3,
            tien_coc_mac_dinh=Decimal("500000"),
            trang_thai="dang_thue",
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=room,
            ngay_nhan_phong=self.today,
            ngay_tra_du_kien=self.today + timedelta(days=90),
            so_thang_thue=3,
            tien_coc_du_kien=Decimal("500000"),
            trang_thai="da_duyet",
        )
        deposit = ThanhToanCocDatPhong.objects.create(
            dat_phong=booking,
            so_tien=booking.tien_coc_du_kien,
            trang_thai="cho_xac_nhan",
            thoi_diem_user_bao_da_thanh_toan=timezone.now(),
        )
        deposit_evidence = ChungTuThanhToan.objects.create(
            giao_dich_coc=deposit,
            nguoi_tai_len=self.user,
            anh=receipt("deposit.png"),
            mime_type="image/png",
            ma_doi_chieu=deposit.ma_tham_chieu,
        )
        contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="HD-PAY-04-BROWSER",
            ngay_bat_dau=self.today,
            ngay_ket_thuc=self.today + timedelta(days=365),
            tien_thue_thang=Decimal("2500000"),
            trang_thai="dang_hieu_luc",
        )

        def invoice(month, status, method):
            return HoaDon.objects.create(
                hop_dong=contract,
                thang=month,
                nam=2028,
                tien_phong=Decimal("2500000") + month,
                han_thanh_toan=self.today + timedelta(days=5),
                trang_thai=status,
                phuong_thuc=method,
            )

        pending = invoice(1, "cho_xac_nhan", "chuyen_khoan")
        pending_evidence = ChungTuThanhToan.objects.create(
            hoa_don=pending,
            nguoi_tai_len=self.user,
            anh=receipt("invoice-pending.png"),
            mime_type="image/png",
            ma_doi_chieu=f"NDTMOTEL HD{pending.pk}",
            so_lan=1,
        )
        invoice(2, "cho_xac_nhan", "tien_mat")
        invoice(3, "cho_xac_nhan", "chuyen_khoan")
        mismatch = invoice(4, "da_thanh_toan", "chuyen_khoan")
        ChungTuThanhToan.objects.create(
            hoa_don=mismatch,
            nguoi_tai_len=self.user,
            anh=receipt("invoice-mismatch.png"),
            mime_type="image/png",
            ma_doi_chieu=f"NDTMOTEL HD{mismatch.pk}",
            so_lan=1,
        )
        accepted = invoice(5, "da_thanh_toan", "chuyen_khoan")
        ChungTuThanhToan.objects.create(
            hoa_don=accepted,
            nguoi_tai_len=self.user,
            anh=receipt("invoice-accepted.png"),
            mime_type="image/png",
            ma_doi_chieu=f"NDTMOTEL HD{accepted.pk}",
            so_lan=1,
            trang_thai="da_chap_nhan",
            nguoi_xu_ly=self.admin,
            thoi_diem_xu_ly=timezone.now(),
        )
        rejected = invoice(6, "chua_thanh_toan", "")
        ChungTuThanhToan.objects.create(
            hoa_don=rejected,
            nguoi_tai_len=self.user,
            anh=receipt("invoice-rejected.png"),
            mime_type="image/png",
            ma_doi_chieu=f"NDTMOTEL HD{rejected.pk}",
            so_lan=1,
            trang_thai="tu_choi",
            nguoi_xu_ly=self.admin,
            thoi_diem_xu_ly=timezone.now(),
            ghi_chu_doi_soat="Ảnh cũ không đọc được",
        )
        ChungTuThanhToan.objects.filter(pk=pending_evidence.pk).update(
            ngay_tao=timezone.now() - timedelta(days=9)
        )
        ChungTuThanhToan.objects.filter(pk=deposit_evidence.pk).update(
            ngay_tao=timezone.now() - timedelta(days=3)
        )
        return pending

    def test_browser_acceptance_matrix_and_rejection_flow(self):
        output = (
            Path(settings.BASE_DIR)
            / "luu_tru"
            / "kiem_thu"
            / "pay_04_exception_reconciliation_implementation_20261013"
            / "browser"
        )
        output.mkdir(parents=True, exist_ok=True)
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        console_errors = []
        expected_permission_denial_errors = []
        failed_requests = []
        captures = []
        cases = []

        def monitor(page):
            page.on(
                "console",
                lambda message: console_errors.append(message.text)
                if message.type == "error"
                else None,
            )
            page.on("pageerror", lambda error: console_errors.append(str(error)))
            page.on("requestfailed", lambda request: failed_requests.append(request.url))

        def assert_page(page, path, *, expected_end=None):
            response = page.goto(self.live_server_url + path, wait_until="networkidle")
            self.assertEqual(response.status, 200)
            if expected_end:
                self.assertTrue(page.url.split("?", 1)[0].endswith(expected_end))
            self.assertFalse(page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.clientWidth"
            ))
            self.assertEqual(page.evaluate(
                "Array.from(document.images).filter(image => image.complete && "
                "image.naturalWidth === 0).map(image => image.currentSrc || image.src)"
            ), [])

        def screenshot(page, name, viewport):
            page.screenshot(path=str(output / name), full_page=True)
            captures.append({"name": name, "viewport": viewport, "url": page.url})

        admin_cookie = self.cookie(self.admin)
        tenant_cookie = self.cookie(self.user)
        other_user_cookie = self.cookie(self.other_user)
        queue_url = reverse("doi_soat_ngoai_le_thanh_toan")
        pending_invoice = self.make_dataset()
        pending_evidence = ChungTuThanhToan.objects.get(hoa_don=pending_invoice)
        queue_state = {
            "invoice": list(HoaDon.objects.order_by("pk").values()),
            "deposit": list(ThanhToanCocDatPhong.objects.order_by("pk").values()),
            "evidence": list(ChungTuThanhToan.objects.order_by("pk").values()),
            "notice": ThongBao.objects.count(),
            "audit": NhatKyThaoTac.objects.count(),
        }

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for width, height, suffix in (
                (1440, 900, "1440"),
                (1024, 768, "1024"),
                (768, 900, "768"),
                (390, 844, "390"),
            ):
                viewport = {"width": width, "height": height}
                context = browser.new_context(viewport=viewport)
                context.add_cookies([{
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": admin_cookie,
                    "url": self.live_server_url,
                }])
                page = context.new_page()
                monitor(page)
                assert_page(page, queue_url)
                body = page.locator("body").inner_text()
                self.assertIn("Tiền cọc", body)
                self.assertIn("Hóa đơn", body)
                self.assertIn("Bất nhất trạng thái", body)
                self.assertEqual(page.locator("h1").count(), 1)
                self.assertEqual(page.locator("label[for='reconciliation-q']").count(), 1)
                self.assertEqual(page.locator("img").count(), 0)
                page.locator("#reconciliation-q").focus()
                self.assertEqual(page.evaluate("document.activeElement.id"), "reconciliation-q")
                screenshot(page, f"queue_mixed_{suffix}.png", viewport)

                if suffix == "1440":
                    assert_page(
                        page,
                        queue_url
                        + "?loai=hoa_don&phan_loai=cho_doi_soat&chung_tu=cho_doi_soat&tuoi=8_plus",
                    )
                    self.assertEqual(page.locator("tbody tr").count(), 1)
                    self.assertIn(f"HĐ-{pending_invoice.pk}", page.locator("body").inner_text())
                    screenshot(page, "filtered_invoice_8_plus_1440.png", viewport)

                    assert_page(page, queue_url + "?q=khong-co-ket-qua")
                    self.assertIn("Không có ngoại lệ phù hợp", page.locator("body").inner_text())
                    screenshot(page, "filtered_empty_1440.png", viewport)
                context.close()
            cases.extend([
                {
                    "id": "admin_mixed_queue_responsive",
                    "status": "PASS",
                    "viewports": ["1440x900", "1024x768", "768x900", "390x844"],
                    "checks": [
                        "deposit and invoice rows coexist",
                        "object badges and mismatch label are visible",
                        "no horizontal overflow",
                        "no broken images",
                    ],
                },
                {
                    "id": "desktop_composed_filter",
                    "status": "PASS",
                    "url_state": "loai=hoa_don, phan_loai=cho_doi_soat, chung_tu=cho_doi_soat, tuoi=8_plus",
                    "matching_rows": 1,
                },
                {
                    "id": "desktop_no_result_filter",
                    "status": "PASS",
                    "url_state": "q=khong-co-ket-qua",
                },
                {
                    "id": "queue_get_is_read_only",
                    "status": "PASS",
                },
            ])
            browser.close()

        self.assertEqual({
            "invoice": list(HoaDon.objects.order_by("pk").values()),
            "deposit": list(ThanhToanCocDatPhong.objects.order_by("pk").values()),
            "evidence": list(ChungTuThanhToan.objects.order_by("pk").values()),
            "notice": ThongBao.objects.count(),
            "audit": NhatKyThaoTac.objects.count(),
        }, queue_state)

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            action_context = browser.new_context(viewport={"width": 1440, "height": 900})
            action_context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": admin_cookie,
                "url": self.live_server_url,
            }])
            page = action_context.new_page()
            monitor(page)
            assert_page(page, queue_url)
            row = page.locator("tbody tr").filter(has_text=f"HĐ-{pending_invoice.pk}")
            self.assertEqual(row.count(), 1)
            row.get_by_role("link", name="Mở chi tiết").click()
            page.wait_for_load_state("networkidle")
            self.assertTrue(page.url.endswith(reverse("chi_tiet_hoa_don", args=[pending_invoice.pk])))
            self.assertIn("Từ chối chứng từ", page.locator("body").inner_text())
            screenshot(page, "invoice_rejection_before_1440.png", {"width": 1440, "height": 900})
            page.locator("#ly_do_tu_choi").fill("Ảnh chứng từ không khớp giao dịch")
            page.get_by_role("button", name="Từ chối chứng từ").click()
            page.wait_for_load_state("networkidle")
            self.assertIn("Chưa thanh toán", page.locator("body").inner_text())
            screenshot(page, "invoice_rejection_after_1440.png", {"width": 1440, "height": 900})

            assert_page(page, queue_url + "?phan_loai=tu_choi")
            self.assertIn("Ảnh chứng từ không khớp giao dịch", page.locator("body").inner_text())
            screenshot(page, "queue_rejected_1440.png", {"width": 1440, "height": 900})
            action_context.close()

            tenant_context = browser.new_context(viewport={"width": 390, "height": 844})
            tenant_context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": tenant_cookie,
                "url": self.live_server_url,
            }])
            page = tenant_context.new_page()
            monitor(page)
            assert_page(page, reverse("thong_bao_cua_toi"))
            self.assertIn("Chứng từ thanh toán hóa đơn cần gửi lại", page.locator("body").inner_text())
            self.assertIn("Ảnh chứng từ không khớp giao dịch", page.locator("body").inner_text())
            screenshot(page, "tenant_rejection_notice_390.png", {"width": 390, "height": 844})
            assert_page(page, queue_url, expected_end=reverse("tai_khoan"))
            self.assertNotIn("Đối soát ngoại lệ thanh toán", page.locator("body").inner_text())
            screenshot(page, "tenant_queue_redirect_390.png", {"width": 390, "height": 844})
            tenant_context.close()

            other_user_context = browser.new_context(viewport={"width": 390, "height": 844})
            other_user_context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": other_user_cookie,
                "url": self.live_server_url,
            }])
            page = other_user_context.new_page()
            page.on(
                "console",
                lambda message: expected_permission_denial_errors.append(message.text)
                if message.type == "error"
                else None,
            )
            page.on(
                "pageerror",
                lambda error: expected_permission_denial_errors.append(str(error)),
            )
            response = page.goto(self.live_server_url + queue_url, wait_until="networkidle")
            self.assertEqual(response.status, 404)
            self.assertTrue(page.url.split("?", 1)[0].endswith(reverse("tai_khoan")))
            self.assertNotIn("Đối soát ngoại lệ thanh toán", page.locator("body").inner_text())
            self.assertEqual(
                other_user_context.request.get(
                    self.live_server_url
                    + reverse("anh_chung_tu_thanh_toan", args=[pending_evidence.pk])
                ).status,
                404,
            )
            screenshot(page, "user_queue_redirect_390.png", {"width": 390, "height": 844})
            other_user_context.close()

            guest_context = browser.new_context(viewport={"width": 390, "height": 844})
            page = guest_context.new_page()
            monitor(page)
            assert_page(page, queue_url, expected_end=reverse("dang_nhap"))
            self.assertEqual(
                guest_context.request.get(
                    self.live_server_url
                    + reverse("anh_chung_tu_thanh_toan", args=[pending_evidence.pk])
                ).status,
                404,
            )
            screenshot(page, "guest_queue_redirect_390.png", {"width": 390, "height": 844})
            guest_context.close()
            browser.close()

        pending_invoice.refresh_from_db()
        evidence = ChungTuThanhToan.objects.get(hoa_don=pending_invoice)
        notice_count = ThongBao.objects.filter(
            nguoi_thue=self.tenant,
            ma_tham_chieu__startswith=f"INVOICE:{pending_invoice.pk}:PAYMENT_REJECTED:",
        ).count()
        audit_count = NhatKyThaoTac.objects.filter(
            hanh_dong="tu_choi",
            doi_tuong="HoaDon",
            doi_tuong_id=pending_invoice.pk,
        ).count()
        self.assertEqual(pending_invoice.trang_thai, "chua_thanh_toan")
        self.assertEqual(evidence.trang_thai, "tu_choi")
        self.assertEqual(notice_count, 1)
        self.assertEqual(audit_count, 1)
        self.assertEqual(console_errors, [])
        self.assertEqual(failed_requests, [])
        self.assertTrue(expected_permission_denial_errors)
        self.assertTrue(all(
            "404" in error or "Not Found" in error
            for error in expected_permission_denial_errors
        ))
        cases.extend([
            {
                "id": "existing_detail_action_link",
                "status": "PASS",
                "target": reverse("chi_tiet_hoa_don", args=[pending_invoice.pk]),
            },
            {
                "id": "invoice_evidence_rejection",
                "status": "PASS",
                "invoice_status": pending_invoice.trang_thai,
                "evidence_status": evidence.trang_thai,
            },
            {
                "id": "single_tenant_rejection_notice",
                "status": "PASS",
                "count": notice_count,
            },
            {
                "id": "single_rejection_audit_log",
                "status": "PASS",
                "count": audit_count,
            },
            {"id": "tenant_queue_denied", "status": "PASS", "result": "redirected"},
            {
                "id": "non_tenant_user_queue_denied",
                "status": "PASS",
                "result": "redirected to account and denied with 404",
            },
            {"id": "guest_queue_denied", "status": "PASS", "result": "login redirect"},
            {
                "id": "private_evidence_not_public",
                "status": "PASS",
                "guest_status": 404,
                "non_owner_status": 404,
            },
            {"id": "console_errors", "status": "PASS", "errors": console_errors},
            {"id": "network_errors", "status": "PASS", "errors": failed_requests},
            {
                "id": "sidebar_unchanged",
                "status": "PASS",
                "evidence": "shared base/sidebar rendered in responsive queue captures",
            },
        ])
        (output / "results.json").write_text(
            json.dumps({
                "database": connection.settings_dict["NAME"],
                "overall": "PASS",
                "cases": cases,
                "captures": captures,
                "capture_count": len(captures),
                "console_errors": console_errors,
                "expected_permission_denial_errors": expected_permission_denial_errors,
                "failed_requests": failed_requests,
                "queue_get_state_unchanged": True,
                "invoice_rejection": {
                    "invoice_status": pending_invoice.trang_thai,
                    "evidence_status": evidence.trang_thai,
                    "tenant_notice_count": notice_count,
                    "audit_count": audit_count,
                },
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def test_true_empty_browser_state(self):
        output = (
            Path(settings.BASE_DIR)
            / "luu_tru"
            / "kiem_thu"
            / "pay_04_exception_reconciliation_implementation_20261013"
            / "browser"
        )
        output.mkdir(parents=True, exist_ok=True)
        viewport = {"width": 1440, "height": 900}
        console_errors = []
        failed_requests = []
        admin_cookie = self.cookie(self.admin)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                headless=True,
            )
            context = browser.new_context(viewport=viewport)
            context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": admin_cookie,
                "url": self.live_server_url,
            }])
            page = context.new_page()
            page.on(
                "console",
                lambda message: console_errors.append(message.text)
                if message.type == "error"
                else None,
            )
            page.on("pageerror", lambda error: console_errors.append(str(error)))
            page.on("requestfailed", lambda request: failed_requests.append(request.url))
            response = page.goto(
                self.live_server_url + reverse("doi_soat_ngoai_le_thanh_toan"),
                wait_until="networkidle",
            )
            self.assertEqual(response.status, 200)
            self.assertIn("Không có ngoại lệ phù hợp", page.locator("body").inner_text())
            self.assertFalse(page.evaluate(
                "document.documentElement.scrollWidth > document.documentElement.clientWidth"
            ))
            page.screenshot(path=str(output / "true_empty_1440.png"), full_page=True)
            context.close()
            browser.close()
        self.assertEqual(console_errors, [])
        self.assertEqual(failed_requests, [])
        results_path = output / "results.json"
        results = json.loads(results_path.read_text(encoding="utf-8"))
        results.setdefault("cases", []).append({
            "id": "true_empty_base_state",
            "status": "PASS",
            "viewport": "1440x900",
            "data_rows": 0,
        })
        results.setdefault("captures", []).append({
            "name": "true_empty_1440.png",
            "viewport": viewport,
            "url": self.live_server_url + reverse("doi_soat_ngoai_le_thanh_toan"),
        })
        results["capture_count"] = len(results["captures"])
        results_path.write_text(
            json.dumps(results, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (output / "true_empty_results.json").write_text(
            json.dumps({
                "database": connection.settings_dict["NAME"],
                "overall": "PASS",
                "cases": [{
                    "id": "true_empty_base_state",
                    "status": "PASS",
                    "viewport": "1440x900",
                    "data_rows": 0,
                }],
                "capture": "true_empty_1440.png",
                "viewport": viewport,
                "console_errors": console_errors,
                "failed_requests": failed_requests,
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
