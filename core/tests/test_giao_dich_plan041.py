import os
from datetime import timedelta
from decimal import Decimal
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.dat_phong import create_booking
from core.models import (
    CoSo, DuThuaThanhToanHoaDon, HoaDon, HopDong, LichSuThanhToan, NguoiThue, PayOSBankEvent,
    PayOSPaymentRequest, Phong,
)


@override_settings(PAYOS_ENABLED=False)
class TransactionHistoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        database = str(connection.settings_dict["NAME"])
        if database != "test_ndt_motel" and not (
            connection.vendor == "sqlite" and database.startswith(("file:memorydb_", ":memory:"))
        ):
            raise RuntimeError("Transaction history tests require an isolated database.")
        user_model = get_user_model()
        cls.tenant = user_model.objects.create_user("history-tenant")
        cls.other = user_model.objects.create_user("history-other")
        cls.admin = user_model.objects.create_superuser("history-admin")
        facility = CoSo.objects.create(ten_co_so="QA", dia_chi="QA", quan="QA")
        today = timezone.localdate()
        cls.invoices = []
        for number, user in enumerate((cls.tenant, cls.other), start=1):
            NguoiThue.objects.create(tai_khoan=user, ho_ten="QA", cccd=f"{number:012}", so_dien_thoai=f"09000000{number:02}")
            room = Phong.objects.create(co_so=facility, so_phong=f"QA{number}", gia_thue=20000,
                                         dien_tich=20, so_nguoi_toi_da=2, tien_coc_mac_dinh=10000)
            booking = create_booking(actor=user, room_id=room.pk, checkin=today,
                                     months=3, people=1, companions=[], accept_terms=True)
            contract = HopDong.objects.create(dat_phong=booking, so_hop_dong=f"HISTORY-{number}",
                ngay_bat_dau=today, ngay_ket_thuc=today + timedelta(days=90),
                tien_thue_thang=20000, tien_coc=10000, trang_thai="dang_hieu_luc")
            cls.invoices.append(HoaDon.objects.create(hop_dong=contract, thang=1, nam=2030, tien_phong=20000,
                han_thanh_toan=today + timedelta(days=4), trang_thai="chua_thanh_toan"))

    def receipt(self, number, *, invoice=None, void=False):
        return LichSuThanhToan.objects.create(
            hoa_don=invoice or self.invoices[0], phuong_thuc="chuyen_khoan", so_tien=100,
            ma_giao_dich=f"PAY-QA-{number}", da_vo_hieu=void,
        )

    def event(self, reference, state):
        order = PayOSPaymentRequest.objects.create(
            invoice=self.invoices[0], order_code=170000000000001, requested_amount=100,
            expires_at=timezone.now() + timedelta(minutes=30), active_slot=1,
        )
        return PayOSBankEvent.objects.create(
            payment_request=order, fingerprint=reference, order_code=order.order_code,
            link_id="test-link", bank_reference=reference, amount=100, state=state,
        )

    def test_scope_deduplication_and_totals_span_pages(self):
        mine = self.receipt(1)
        foreign = self.receipt(999, invoice=self.invoices[1])
        applied = self.event(mine.ma_giao_dich, PayOSBankEvent.State.APPLIED)
        PayOSBankEvent.objects.create(
            payment_request=applied.payment_request, fingerprint="pending-event",
            order_code=applied.order_code, link_id="test-link", bank_reference="PAY-QA-PENDING",
            amount=300, state=PayOSBankEvent.State.REVIEW,
        )
        self.receipt(0, void=True)
        self.client.force_login(self.tenant)
        url = reverse("giao_dich_cua_toi")
        with CaptureQueriesContext(connection) as small:
            first = self.client.get(url)
        self.assertNotContains(first, "Kết quả tra cứu")
        for number in range(2, 24):
            self.receipt(number)
        with CaptureQueriesContext(connection) as large:
            default = self.client.get(url)
        self.assertEqual(len(large), len(small), [q["sql"] for q in large])
        self.assertEqual(default.context["page"].paginator.count, 25)
        self.assertEqual(len(default.context["page"]), 20)
        self.assertNotContains(default, foreign.ma_giao_dich)
        paged = self.client.get(url, {"lookup": "1", "page": "2", "q": "PAY-QA"})
        self.assertEqual(paged.context["page"].number, 2)
        self.assertEqual(paged.context["totals"]["paid"], Decimal(2300))
        self.assertEqual(sum(row["txn_reference"] == mine.ma_giao_dich for row in paged.context["page"]), 1)
        self.assertEqual(self.client.get(reverse("giao_dich_detail", args=["receipt", foreign.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("giao_dich_detail", args=["receipt", mine.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("payos_bank_history")).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("payos_bank_history"), {"q": foreign.ma_giao_dich}), foreign.ma_giao_dich)

    def test_refund_is_outbound_and_staff_permissions_are_checked_per_source(self):
        receipt = self.receipt(1)
        refund = DuThuaThanhToanHoaDon.objects.create(
            lich_su_thanh_toan=receipt, so_tien=40, trang_thai="da_hoan_tien",
            ma_giao_dich_hoan="REF-QA-1", nguoi_xu_ly=self.admin, thoi_diem_xu_ly=timezone.now(),
        )
        detail = reverse("giao_dich_detail", args=["invoice-refund", refund.pk])
        self.client.force_login(self.tenant)
        history = self.client.get(reverse("giao_dich_cua_toi"), {"lookup": "1"})
        self.assertEqual(history.context["totals"]["paid"], Decimal(100))
        self.assertEqual(history.context["totals"]["refund"], Decimal(40))
        self.assertContains(self.client.get(detail), "Đã hoàn tiền")
        staff = get_user_model().objects.create_user("bank-readonly", is_staff=True)
        staff.user_permissions.add(Permission.objects.get(content_type__app_label="core", codename="view_payosbankevent"))
        self.client.force_login(staff)
        self.assertNotContains(self.client.get(reverse("payos_bank_history")), "REF-QA-1")
        self.assertEqual(self.client.get(detail).status_code, 404)

    @skipUnless(connection.vendor == "mysql", "MariaDB collation regression")
    def test_mariadb_union_normalizes_all_text_projections(self):
        self.receipt(1)
        self.client.force_login(self.tenant)
        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(reverse("giao_dich_cua_toi"), {"q": "PAY-QA"})

        self.assertEqual(response.status_code, 200)
        union_sql = next(query["sql"] for query in captured if " UNION ALL " in query["sql"])
        self.assertIn("utf8mb4_unicode_ci", union_sql)
        self.assertGreaterEqual(union_sql.count("utf8mb4_unicode_ci"), 7)

    @skipUnless(os.environ.get("NDT_PLAN041_BROWSER_TESTS") == "1", "Opt-in browser acceptance")
    def test_real_pages_modal_drawer_and_keyboard(self):
        from mimetypes import guess_type
        from pathlib import Path
        from urllib.parse import urlsplit

        from django.contrib.staticfiles import finders
        from playwright.sync_api import expect, sync_playwright

        receipt = self.receipt(1)
        second_receipt = self.receipt(2)
        event = self.event("QA-REVIEW", PayOSBankEvent.State.REVIEW)
        PayOSBankEvent.objects.filter(pk=event.pk).update(reason="underpayment")
        detail = reverse("giao_dich_detail", args=["receipt", receipt.pk])
        second_detail = reverse("giao_dich_detail", args=["receipt", second_receipt.pk])
        review = reverse("payos_bank_event", args=[event.pk])
        review_post = reverse("payos_bank_review", args=[event.pk])
        self.client.force_login(self.admin)
        review_html = self.client.get(review).content
        scenarios = []
        for actor, route, width, height in (
            (self.tenant, "giao_dich_cua_toi", 560, 600),
            (self.admin, "payos_bank_history", 520, None),
        ):
            client = Client()
            client.force_login(actor)
            url = reverse(route)
            detail_pages = {detail: client.get(detail).content, second_detail: client.get(second_detail).content}
            listing_response = client.get(url, {"q": "PAY-QA"})
            self.assertEqual(listing_response.status_code, 200)
            if route == "payos_bank_history":
                self.assertEqual(listing_response.context["window_mode"], "drawer")
                self.assertIn(b"ndt-f5-window--drawer", listing_response.content)
            scenarios.append((url, listing_response.content, detail_pages, width, height, route))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for url, listing, detail_pages, width, height, route in scenarios:
                for vw, vh in ((1366, 768), (1920, 1080), (1440, 900), (768, 1024), (390, 844)):
                    page = browser.new_page(viewport={"width": vw, "height": vh})
                    errors, detail_loads = [], []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("requestfailed", lambda request: errors.append(request.url))
                    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)

                    def intercept(route):
                        location = urlsplit(route.request.url)
                        if location.hostname != "testserver":
                            route.abort()
                        elif location.path == url:
                            route.fulfill(body=listing, content_type="text/html; charset=utf-8")
                        elif location.path in detail_pages:
                            detail_loads.append(location.path)
                            route.fulfill(body=detail_pages[location.path], content_type="text/html; charset=utf-8")
                        elif location.path.startswith("/static/") and (asset := finders.find(location.path[8:])):
                            route.fulfill(body=Path(asset).read_bytes(), content_type=guess_type(asset)[0])
                        else:
                            route.fulfill(status=204)

                    page.route("**/*", intercept)
                    page.goto(f"https://testserver{url}?q=PAY-QA")
                    link = page.locator(f'a[data-ndt-f5-detail-link][href="{detail}"]')
                    self.assertFalse(detail_loads)
                    link.focus()
                    start_scroll = page.evaluate("window.scrollY")
                    sidebar = page.locator("#ndtSidebar")
                    sidebar_before = sidebar.bounding_box() if route == "payos_bank_history" and vw > 900 else None
                    page.keyboard.press("Enter")
                    dialog = page.locator("[data-ndt-f5-window]")
                    expect(dialog.get_by_text("Biên nhận nội bộ", exact=False)).to_be_visible()
                    page.wait_for_timeout(250)
                    box = dialog.bounding_box()
                    self.assertAlmostEqual(box["width"], min(width, vw - (24 if height else 0)), delta=1)
                    self.assertAlmostEqual(box["height"], height or vh, delta=1)
                    if route == "payos_bank_history":
                        self.assertAlmostEqual(
                            box["x"] + box["width"], vw, delta=1,
                            msg=f"Drawer is not right-aligned: class={dialog.get_attribute('class')!r}, box={box}",
                        )
                        if vw > 900:
                            self.assertEqual(sidebar.bounding_box(), sidebar_before)
                    expect(dialog.get_by_text("PAY-QA-1", exact=True)).to_be_visible()
                    for label in ("Trạng thái", "Loại giao dịch", "Số tiền", "Thời gian", "Nguồn", "Phương thức"):
                        expect(dialog.get_by_text(label, exact=True)).to_be_visible()
                    full_page_link = dialog.locator("[data-ndt-f5-window-link]")
                    expect(full_page_link).to_be_visible()
                    expect(full_page_link).to_have_text("Mở trang đầy đủ")
                    expect(full_page_link).to_have_attribute("href", f"https://testserver{detail}")
                    body = dialog.locator("[data-ndt-f5-window-body]")
                    header = dialog.locator("header")
                    footer = dialog.locator("footer")
                    before = footer.bounding_box()
                    self.assertAlmostEqual(header.bounding_box()["height"], 56, delta=1)
                    self.assertAlmostEqual(before["height"], 64, delta=1)
                    body.evaluate("(body) => { body.firstElementChild.style.minHeight = '2000px'; body.scrollTop = 400; }")
                    self.assertGreater(body.evaluate("(body) => body.scrollTop"), 0)
                    self.assertEqual(footer.bounding_box(), before)
                    page.keyboard.press("Tab")
                    self.assertTrue(dialog.evaluate("(dialog) => dialog.contains(document.activeElement)"))
                    page.keyboard.press("Shift+Tab")
                    self.assertTrue(dialog.evaluate("(dialog) => dialog.contains(document.activeElement)"))
                    page.keyboard.press("Escape")
                    expect(link).to_be_focused()
                    expect(page.locator("[name=q]")).to_have_value("PAY-QA")
                    self.assertEqual(page.evaluate("window.scrollY"), start_scroll)
                    self.assertEqual(detail_loads, [detail])
                    if route == "payos_bank_history":
                        second_link = page.locator(f'a[data-ndt-f5-detail-link][href="{second_detail}"]')
                        second_link.click()
                        expect(dialog.get_by_text("PAY-QA-2", exact=True)).to_be_visible()
                        expect(dialog.locator("[data-ndt-f5-window-link]")).to_have_attribute(
                            "href", f"https://testserver{second_detail}"
                        )
                        self.assertEqual(detail_loads, [detail, second_detail])
                        dialog.locator("[data-ndt-f5-window-close]").click()
                        expect(dialog).not_to_be_visible()
                        expect(second_link).to_be_focused()
                        if vw >= 768:
                            link.click()
                            expect(dialog.get_by_text("PAY-QA-1", exact=True)).to_be_visible()
                            page.wait_for_timeout(250)
                            page.mouse.click(10, vh // 2)
                            expect(dialog).not_to_be_visible()
                            expect(link).to_be_focused()
                            self.assertEqual(detail_loads, [detail, second_detail, detail])
                        else:
                            self.assertEqual(detail_loads, [detail, second_detail])
                    self.assertFalse(errors, errors)
                    page.close()
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            submissions = []

            def review_intercept(route):
                location = urlsplit(route.request.url)
                if location.hostname != "testserver":
                    route.abort()
                elif location.path == review:
                    route.fulfill(body=review_html, content_type="text/html; charset=utf-8")
                elif location.path == review_post:
                    submissions.append(route.request.post_data)
                    route.fulfill(status=204)
                elif location.path.startswith("/static/") and (asset := finders.find(location.path[8:])):
                    route.fulfill(body=Path(asset).read_bytes(), content_type=guess_type(asset)[0])
                else:
                    route.fulfill(status=204)

            page.route("**/*", review_intercept)
            page.goto(f"https://testserver{review}")
            page.locator("#payos-note").fill("Kiểm tra chứng từ QA")
            page.locator("button[name=action][value=apply]").click()
            confirmation = page.locator("[data-ndt-f5-dialog]")
            expect(confirmation).to_be_visible()
            box = confirmation.locator(".ndt-f5-dialog__panel").bounding_box()
            self.assertAlmostEqual(box["width"], 420, delta=1)
            self.assertAlmostEqual(box["height"], 240, delta=1)
            page.keyboard.press("Escape")
            expect(page.locator("button[name=action][value=apply]")).to_be_focused()
            page.locator("button[name=action][value=close]").click()
            with page.expect_request(lambda request: request.method == "POST" and request.url.endswith(review_post)):
                confirmation.locator("[data-ndt-f5-dialog-confirm]").click()
            page.locator("button[name=action][value=apply]").evaluate("(button) => button.form.requestSubmit(button)")
            self.assertEqual(len(submissions), 1)
            self.assertIn("action=close", submissions[0])
            browser.close()
