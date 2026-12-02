from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path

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

from core.dich_vu.hoa_don import lap_ke_hoach_hoa_don_cuoi
from core.models import (
    BuTruCongNoBangCoc,
    ChungTuThanhToan,
    CoSo,
    DatPhong,
    FaceProfile,
    HoaDon,
    HopDong,
    LichSuHopDong,
    LichSuRaVao,
    LichSuThanhToan,
    NguoiThue,
    Phong,
    QuyetToanCocTraPhong,
    QuyenRaVao,
    ThanhToanCocDatPhong,
    ThongBao,
    YeuCauTraPhong,
)


class CheckoutBrowser01FTests(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Checkout browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user(
            "checkout-browser-admin", password="x", is_staff=True,
        )
        self.user = User.objects.create_user("checkout-browser-tenant", password="x")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.user,
            ho_ten="Browser Tenant",
            so_dien_thoai="0940000001",
            cccd="094000000001",
            trang_thai_luu_tru="dang_o",
        )
        facility = CoSo.objects.create(
            ten_co_so="Browser Checkout", dia_chi="Test", quan="Test",
        )
        self.deposit_amount = Decimal("5000000")
        self.room = Phong.objects.create(
            co_so=facility,
            so_phong="F01",
            gia_thue=Decimal("3000000"),
            dien_tich=20,
            tien_coc_mac_dinh=self.deposit_amount,
            che_do_dien="phi_co_dinh",
            phi_dien_co_dinh=Decimal("20000"),
            tien_nuoc_moi_khoi=Decimal("10000"),
            phi_dich_vu=Decimal("50000"),
            trang_thai="dang_thue",
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=self.room,
            ma_hien_thi="DP-01F-01",
            ngay_nhan_phong=self.today.replace(day=1),
            ngay_tra_du_kien=self.today + timedelta(days=30),
            so_thang_thue=1,
            tien_coc_du_kien=self.deposit_amount,
            gia_thue_thang_tai_thoi_diem_dat=Decimal("3000000"),
            trang_thai="da_duyet",
        )
        payment = ThanhToanCocDatPhong.objects.create(
            dat_phong=booking,
            so_tien=self.deposit_amount,
            so_tien_thuc_nhan=self.deposit_amount,
            so_lan=1,
            trang_thai="da_xac_nhan",
            nguon_xac_nhan="admin_manual",
            thoi_diem_xac_nhan=timezone.now(),
            thoi_diem_admin_xac_nhan=timezone.now(),
            thoi_diem_thuc_nhan=timezone.now(),
            ma_giao_dich_ngan_hang_xac_nhan="DEP-BROWSER-01F",
            ma_giao_dich_ngan_hang_xac_nhan_chuan="DEP-BROWSER-01F",
            nguoi_xac_nhan=self.admin,
        )
        evidence = BytesIO()
        Image.new("RGB", (2, 2), "white").save(evidence, format="PNG")
        ChungTuThanhToan.objects.create(
            giao_dich_coc=payment,
            nguoi_tai_len=self.user,
            anh=SimpleUploadedFile(
                "deposit-browser-01f.png",
                evidence.getvalue(),
                content_type="image/png",
            ),
            mime_type="image/png",
            ma_doi_chieu=payment.ma_tham_chieu,
            trang_thai="da_chap_nhan",
            nguoi_xu_ly=self.admin,
            thoi_diem_xu_ly=timezone.now(),
            nguon_chap_nhan="admin",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="HD-01F-01",
            ngay_bat_dau=self.today.replace(day=1),
            ngay_ket_thuc=self.today + timedelta(days=30),
            tien_coc=self.deposit_amount,
            tien_coc_thuc_nhan=self.deposit_amount,
            tien_thue_thang=Decimal("3000000"),
            trang_thai="dang_hieu_luc",
        )
        self.expected_invoice = lap_ke_hoach_hoa_don_cuoi(
            contract=self.contract,
            handover_date=self.today,
        )
        self.initial_checkout_revision = (
            YeuCauTraPhong._meta.get_field("revision").get_default()
        )
        self.access_right = QuyenRaVao.objects.create(
            phong=self.room,
            nguoi_thue=self.tenant,
            hop_dong=self.contract,
            nguon_cap="thu_cong",
            loai_quyen="chu_phong",
            trang_thai="hoat_dong",
            ngay_bat_dau=self.today,
            ngay_ket_thuc=self.contract.ngay_ket_thuc,
        )
        self.face_profile = FaceProfile.objects.create(
            nguoi_thue=self.tenant,
            loai_chu_the="nguoi_thue",
            trang_thai="da_xac_thuc",
            dong_y_du_lieu_khuon_mat=True,
            thoi_diem_dong_y_du_lieu_khuon_mat=timezone.now(),
            face_encoding="[0.1]",
        )
        self.access_history = LichSuRaVao.objects.create(
            quyen_ra_vao=self.access_right,
            phong=self.room,
            nguoi_thue=self.tenant,
            loai_su_kien="vao",
            nguon="camera",
            ket_qua="cho_phep",
            thoi_diem=timezone.now(),
            ghi_chu="Lịch sử trước trả phòng phải được bảo toàn.",
        )

    @staticmethod
    def cookie(user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    @staticmethod
    def money(value):
        return f"{Decimal(value):,.0f}".replace(",", ".")

    def set_deposit_amount(self, amount):
        amount = Decimal(amount)
        booking = self.contract.dat_phong
        booking.tien_coc_du_kien = amount
        booking.save(update_fields=["tien_coc_du_kien", "ngay_cap_nhat"])
        payment = ThanhToanCocDatPhong.objects.get(dat_phong=self.contract.dat_phong)
        payment.so_tien = amount
        payment.so_tien_thuc_nhan = amount
        payment.save(update_fields=["so_tien", "so_tien_thuc_nhan", "ngay_cap_nhat"])
        self.contract.tien_coc = amount
        self.contract.tien_coc_thuc_nhan = amount
        self.contract.save(update_fields=[
            "tien_coc", "tien_coc_thuc_nhan", "ngay_cap_nhat",
        ])
        self.room.tien_coc_mac_dinh = amount
        self.room.save(update_fields=["tien_coc_mac_dinh", "ngay_cap_nhat"])
        self.deposit_amount = amount

    def run_balance_browser_flow(self, expected_shortfall):
        expected_shortfall = Decimal(expected_shortfall)
        chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        if not chrome.exists():
            self.skipTest("Chrome unavailable")
        tenant_cookie = self.cookie(self.user)
        admin_cookie = self.cookie(self.admin)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(chrome), headless=True)
            tenant_context = browser.new_context(viewport={"width": 1440, "height": 900})
            tenant_context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": tenant_cookie,
                "url": self.live_server_url,
            }])
            tenant = tenant_context.new_page()
            tenant.goto(
                self.live_server_url
                + reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.id]),
                wait_until="networkidle",
            )
            self.assertTrue(tenant.get_by_text("Yêu cầu trả phòng", exact=True).is_visible())
            tenant.locator('input[name="ngay_tra_du_kien"]').fill(self.today.isoformat())
            tenant.locator('input[name="ngan_hang_nhan"]').fill("Vietcombank")
            tenant.locator('input[name="so_tai_khoan_nhan"]').fill("0123456789")
            tenant.locator('input[name="chu_tai_khoan_nhan"]').fill("BROWSER TENANT")
            tenant.get_by_role("button", name="Gửi yêu cầu trả phòng").click()
            tenant.wait_for_load_state("networkidle")
            self.assertTrue(tenant.get_by_text("Đang chờ xác nhận", exact=True).is_visible())

            admin_context = browser.new_context(viewport={"width": 1440, "height": 900})
            admin_context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": admin_cookie,
                "url": self.live_server_url,
            }])
            admin = admin_context.new_page()
            admin.goto(
                self.live_server_url + reverse("quan_ly_yeu_cau_tra_phong"),
                wait_until="networkidle",
            )
            admin.get_by_role("link", name="Xem").click()
            admin.wait_for_load_state("networkidle")
            admin_text = admin.locator("body").inner_text()
            for value in ("Vietcombank", "0123456789", "BROWSER TENANT"):
                self.assertIn(value, admin_text)
            admin.get_by_role(
                "button", name="Xác nhận bàn giao và quyết toán",
            ).click()
            admin.wait_for_load_state("networkidle")
            self.assertTrue(admin.get_by_text("Đã hoàn tất", exact=True).is_visible())
            admin_text = admin.locator("body").inner_text()
            self.assertIn(self.money(expected_shortfall), admin_text)

            tenant.goto(
                self.live_server_url
                + reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.id]),
                wait_until="networkidle",
            )
            self.assertTrue(tenant.get_by_text("Đã trả phòng", exact=True).is_visible())
            tenant.goto(
                self.live_server_url + reverse("hoa_don_cua_toi"),
                wait_until="networkidle",
            )
            tenant_text = tenant.locator("body").inner_text()
            tenant_balance = (
                f"{expected_shortfall / Decimal('1000'):,.0f}".replace(",", ".")
                + " nghìn"
            )
            self.assertIn(tenant_balance, tenant_text)
            payment_links = tenant.get_by_role("link", name="Thanh toán hóa đơn")
            if expected_shortfall > 0:
                self.assertGreaterEqual(payment_links.count(), 1)
                self.assertEqual(
                    len(set(payment_links.evaluate_all("links => links.map(link => link.href)"))),
                    1,
                )
                invoice_id = int(
                    payment_links.first.get_attribute("href").rstrip("/").split("/")[-2]
                )
                payment_links.first.click()
                tenant.locator('input[value="tien_mat"]').check()
                tenant.get_by_role("button", name="Tiếp tục").click()
                tenant.wait_for_load_state("networkidle")
                self.assertIn(tenant_balance, tenant.locator("body").inner_text())
                tenant.locator("#payment-confirm").check()
                tenant.get_by_role("button", name="Gửi chứng từ để kiểm tra").click()
                tenant.wait_for_load_state("networkidle")
                self.assertTrue(
                    tenant.get_by_text("Chờ xác nhận thanh toán", exact=True).first.is_visible()
                )

                admin.goto(
                    self.live_server_url + reverse("chi_tiet_hoa_don", args=[invoice_id]),
                    wait_until="networkidle",
                )
                admin.locator("#so_tien_thuc_nhan_display").fill(
                    str(int(expected_shortfall))
                )
                admin.get_by_role("button", name="Xác nhận đã nhận thanh toán").click()
                admin.locator("[data-ndt-f5-dialog-confirm]").click()
                admin.wait_for_load_state("networkidle")
                self.assertTrue(admin.get_by_text("Đã thanh toán", exact=True).is_visible())

                tenant.goto(
                    self.live_server_url
                    + reverse("chi_tiet_hoa_don_cua_toi", args=[invoice_id]),
                    wait_until="networkidle",
                )
                self.assertTrue(tenant.get_by_text("Đã thanh toán", exact=True).is_visible())
            else:
                self.assertEqual(payment_links.count(), 0)
            tenant_context.close()
            admin_context.close()
            browser.close()

        checkout = YeuCauTraPhong.objects.get(hop_dong=self.contract)
        invoice = HoaDon.objects.get(hop_dong=self.contract)
        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.contract.refresh_from_db()
        self.room.refresh_from_db()
        self.tenant.refresh_from_db()
        right = QuyenRaVao.objects.get(hop_dong=self.contract)
        self.assertEqual(checkout.trang_thai, "da_hoan_tat")
        self.assertEqual(self.contract.trang_thai, "da_huy")
        self.assertEqual(self.room.trang_thai, "trong")
        self.assertEqual(self.tenant.trang_thai_luu_tru, "da_tra_phong")
        self.assertEqual(right.trang_thai, "bi_thu_hoi")
        self.assertEqual(settlement.so_con_thieu, expected_shortfall)
        self.assertEqual(invoice.con_no, Decimal("0"))
        self.assertEqual(YeuCauTraPhong.objects.count(), 1)
        self.assertEqual(HoaDon.objects.filter(hop_dong=self.contract).count(), 1)
        self.assertEqual(QuyetToanCocTraPhong.objects.count(), 1)
        self.assertEqual(
            BuTruCongNoBangCoc.objects.filter(quyet_toan=settlement).count(), 1,
        )
        self.assertEqual(
            LichSuThanhToan.objects.filter(hoa_don=invoice).count(),
            1 if expected_shortfall > 0 else 0,
        )
        self.assertEqual(ChungTuThanhToan.objects.filter(hoa_don=invoice).count(), 0)
        self.assertTrue(FaceProfile.objects.filter(pk=self.face_profile.pk).exists())
        self.assertTrue(LichSuRaVao.objects.filter(pk=self.access_history.pk).exists())
        self.assertTrue(LichSuHopDong.objects.filter(
            hop_dong=self.contract, trang_thai_moi="da_huy",
        ).exists())
        self.assertTrue(ThongBao.objects.filter(
            nguoi_thue=self.tenant,
            ma_tham_chieu=f"CHECKOUT_REQUEST:{checkout.pk}:COMPLETED",
        ).exists())
        return settlement

    def test_checkout_with_remaining_debt_completes_payment(self):
        expected_shortfall = Decimal("100000")
        self.set_deposit_amount(self.expected_invoice.tong_tien - expected_shortfall)
        settlement = self.run_balance_browser_flow(expected_shortfall)
        self.assertEqual(settlement.trang_thai_hoan, "khong_phat_sinh")

    def test_checkout_with_zero_balance_creates_no_cash_transaction(self):
        self.set_deposit_amount(self.expected_invoice.tong_tien)
        settlement = self.run_balance_browser_flow(Decimal("0"))
        self.assertEqual(settlement.trang_thai_hoan, "khong_phat_sinh")
        self.assertIsNone(settlement.ma_giao_dich_hoan_tien)

    def test_tenant_admin_tenant_checkout_and_maintenance(self):
        chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        if not chrome.exists():
            self.skipTest("Chrome unavailable")
        tenant_cookie = self.cookie(self.user)
        admin_cookie = self.cookie(self.admin)
        refund_evidence = BytesIO()
        Image.new("RGB", (2, 2), "white").save(refund_evidence, format="PNG")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(chrome), headless=True)
            tenant_context = browser.new_context(viewport={"width": 1440, "height": 900})
            tenant_context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": tenant_cookie,
                "url": self.live_server_url,
            }])
            tenant = tenant_context.new_page()
            tenant.goto(
                self.live_server_url
                + reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.id]),
                wait_until="networkidle",
            )
            self.assertTrue(tenant.get_by_text("Yêu cầu trả phòng", exact=True).is_visible())
            tenant.screenshot(path=r"D:\NDT_MOTEL\checkout_01f_tenant_before.png")
            tenant.locator('input[name="ngay_tra_du_kien"]').fill(self.today.isoformat())
            tenant.locator('input[name="ngan_hang_nhan"]').fill("Vietcombank")
            tenant.locator('input[name="so_tai_khoan_nhan"]').fill("0123456789")
            tenant.locator('input[name="chu_tai_khoan_nhan"]').fill("BROWSER TENANT")
            tenant.get_by_role("button", name="Gửi yêu cầu trả phòng").click()
            tenant.wait_for_load_state("networkidle")
            self.assertTrue(tenant.get_by_text("Đang chờ xác nhận", exact=True).is_visible())
            tenant.screenshot(path=r"D:\NDT_MOTEL\checkout_01f_tenant_pending.png")

            admin_context = browser.new_context(viewport={"width": 1440, "height": 900})
            admin_context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": admin_cookie,
                "url": self.live_server_url,
            }])
            admin = admin_context.new_page()
            admin.goto(
                self.live_server_url + reverse("quan_ly_yeu_cau_tra_phong"),
                wait_until="networkidle",
            )
            admin.get_by_role("link", name="Xem").click()
            admin.wait_for_load_state("networkidle")
            admin.get_by_text(
                "Chi tiết tiền thuê và dịch vụ đến ngày trả", exact=True,
            ).click()
            before_text = admin.locator("body").inner_text()
            for amount in (
                self.expected_invoice.tien_phong,
                self.expected_invoice.tien_dien,
                self.expected_invoice.tien_nuoc,
                self.expected_invoice.tien_dich_vu,
                self.expected_invoice.tong_tien,
                self.deposit_amount,
            ):
                self.assertIn(self.money(amount), before_text)
            admin.screenshot(path=r"D:\NDT_MOTEL\checkout_01f_admin_before.png")
            admin.locator('select[name="tinh_trang_ban_giao"]').select_option("can_bao_tri")
            admin.get_by_role(
                "button", name="Xác nhận bàn giao và quyết toán",
            ).click()
            admin.wait_for_load_state("networkidle")
            self.assertTrue(
                admin.get_by_text("Đã hoàn tất", exact=True).is_visible(),
                admin.locator("body").inner_text(),
            )
            after_text = admin.locator("body").inner_text()
            self.assertIn(self.money(self.deposit_amount), after_text)
            self.assertIn(self.money(self.expected_invoice.tong_tien), after_text)
            expected_refund = self.deposit_amount - self.expected_invoice.tong_tien
            self.assertIn(self.money(expected_refund), after_text)
            self.assertIn("Chờ hoàn tiền", after_text)
            for value in ("Vietcombank", "0123456789", "BROWSER TENANT"):
                self.assertIn(value, after_text)

            admin.locator('input[name="ma_giao_dich_hoan_tien"]').fill(
                "REFUND-CHECKOUT-01F"
            )
            admin.locator('input[name="chung_tu_hoan_tien"]').set_input_files({
                "name": "refund-checkout-01f.png",
                "mimeType": "image/png",
                "buffer": refund_evidence.getvalue(),
            })
            admin.get_by_role("button", name="Xác nhận đã hoàn tiền").click()
            admin.wait_for_load_state("networkidle")
            refund_text = admin.locator("body").inner_text()
            self.assertIn("Đã hoàn tiền", refund_text)
            self.assertIn("REFUND-CHECKOUT-01F", refund_text)
            admin.screenshot(path=r"D:\NDT_MOTEL\checkout_01f_admin_after.png")

            tenant.goto(
                self.live_server_url
                + reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.id]),
                wait_until="networkidle",
            )
            self.assertTrue(tenant.get_by_text("Đã trả phòng", exact=True).is_visible())
            tenant_text = tenant.locator("body").inner_text()
            self.assertIn("Đã hoàn tiền", tenant_text)
            self.assertIn("Vietcombank · ****6789 · BROWSER TENANT", tenant_text)
            tenant.goto(
                self.live_server_url + reverse("thong_bao_cua_toi"),
                wait_until="networkidle",
            )
            notification_text = tenant.locator("body").inner_text()
            self.assertIn("Đã xác nhận hoàn tiền cọc", notification_text)
            self.assertIn(f"{expected_refund:,.0f}", notification_text)
            tenant.goto(
                self.live_server_url
                + reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.id]),
                wait_until="networkidle",
            )
            tenant.screenshot(path=r"D:\NDT_MOTEL\checkout_01f_tenant_completed.png")
            self.assertLessEqual(
                tenant.evaluate("document.documentElement.scrollWidth"),
                tenant.evaluate("document.documentElement.clientWidth"),
            )
            tenant.set_viewport_size({"width": 390, "height": 844})
            self.assertLessEqual(
                tenant.evaluate("document.documentElement.scrollWidth"),
                tenant.evaluate("window.innerWidth"),
            )
            tenant.screenshot(path=r"D:\NDT_MOTEL\checkout_01f_tenant_completed_390.png")
            tenant_context.close()
            admin_context.close()
            browser.close()

        self.contract.refresh_from_db()
        self.room.refresh_from_db()
        checkout = YeuCauTraPhong.objects.get(hop_dong=self.contract)
        invoice = HoaDon.objects.get(hop_dong=self.contract)
        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.assertEqual(checkout.trang_thai, "da_hoan_tat")
        self.assertEqual(checkout.revision, self.initial_checkout_revision + 1)
        self.assertEqual(self.contract.trang_thai, "da_huy")
        self.assertEqual(self.room.trang_thai, "bao_tri")
        self.assertEqual(HoaDon.objects.filter(hop_dong=self.contract).count(), 1)
        self.assertEqual(
            QuyetToanCocTraPhong.objects.filter(yeu_cau_tra_phong=checkout).count(), 1,
        )
        self.assertEqual(invoice.tien_phong, self.expected_invoice.tien_phong)
        self.assertEqual(invoice.tien_dien, self.expected_invoice.tien_dien)
        self.assertEqual(invoice.tien_nuoc, self.expected_invoice.tien_nuoc)
        self.assertEqual(invoice.tien_dich_vu, self.expected_invoice.tien_dich_vu)
        self.assertEqual(invoice.tong_tien, self.expected_invoice.tong_tien)
        self.assertEqual(settlement.tien_coc_thuc_nhan, self.deposit_amount)
        self.assertEqual(settlement.cong_no_chot, invoice.tong_tien)
        self.assertEqual(
            settlement.tien_hoan, self.deposit_amount - invoice.tong_tien,
        )
        self.assertEqual(settlement.trang_thai_hoan, "da_hoan_tien")
        self.assertEqual(settlement.ma_giao_dich_hoan_tien, "REFUND-CHECKOUT-01F")
        self.assertEqual(
            ChungTuThanhToan.objects.filter(
                quyet_toan_coc_tra_phong=settlement,
            ).count(),
            1,
        )
        self.assertEqual(LichSuThanhToan.objects.filter(hoa_don=invoice).count(), 0)
        self.assertEqual(
            QuyenRaVao.objects.get(pk=self.access_right.pk).trang_thai,
            "bi_thu_hoi",
        )
        self.assertTrue(FaceProfile.objects.filter(pk=self.face_profile.pk).exists())
        self.assertTrue(LichSuRaVao.objects.filter(pk=self.access_history.pk).exists())
        self.assertTrue(LichSuHopDong.objects.filter(
            hop_dong=self.contract, trang_thai_moi="da_huy",
        ).exists())
        self.assertTrue(ThongBao.objects.filter(
            nguoi_thue=self.tenant,
            ma_tham_chieu=f"CHECKOUT_REQUEST:{checkout.pk}:COMPLETED",
        ).exists())
        self.assertEqual(YeuCauTraPhong.objects.count(), 1)
