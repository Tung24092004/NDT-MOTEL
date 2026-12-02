"""Module 02 presentation contracts for the tenant booking experience."""

from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture
from core.models import DatPhong, HopDong, YeuCauHuyDatPhong


class TenantBookingFoundationUITests(Phase5BookingFixture):
    foundation_assets = ("css/foundation/p5.css", "css/booking_management_p6b.css")

    def assert_foundation(self, response):
        for asset in self.foundation_assets:
            self.assertContains(response, asset)
        self.assertContains(response, 'data-tenant-booking-ui="p6b"')

    def test_booking_create_renders_six_real_steps_and_display_cover(self):
        response = self.client.get(reverse("dat_phong", args=[self.room.pk]))
        self.assertEqual(response.status_code, 200)
        self.assert_foundation(response)
        self.assertEqual(response.content.count(b"booking-progress-index"), 6)
        self.assertContains(response, "Thông tin thuê")
        self.assertContains(response, "Người đi cùng")
        self.assertContains(response, "Điều khoản")
        self.assertContains(response, "Xác nhận thông tin và chuyển đến thanh toán cọc")
        summary = Path(settings.BASE_DIR, "templates/core/tenant/booking/components/room_summary.html").read_text(encoding="utf-8")
        self.assertIn("anh_dai_dien_hien_thi", summary)

    def test_my_bookings_and_empty_state_use_foundation(self):
        response = self.client.get(reverse("dat_phong_cua_toi"))
        self.assert_foundation(response)
        self.assertContains(response, "ndt-f5-empty")
        self.assertContains(response, reverse("danh_sach_phong"))
        self.assertContains(response, "Bạn chưa có yêu cầu đặt phòng")
        booking, _ = self.new_booking()
        response = self.client.get(reverse("dat_phong_cua_toi"))
        self.assertContains(response, booking.ma_hien_thi)
        self.assertNotContains(response, booking.ma_yeu_cau)
        self.assertContains(response, "Chuyển khoản tiền cọc")
        self.assertContains(response, 'data-label="Hành động"')

    def test_detail_uses_labels_and_cancel_dialog_without_changing_condition(self):
        booking, _ = self.new_booking()
        response = self.client.get(reverse("chi_tiet_dat_phong_cua_toi", args=[booking.pk]))
        self.assert_foundation(response)
        self.assertContains(response, "Chờ thanh toán")
        self.assertNotContains(response, ">chua_thanh_toan<")
        self.assertContains(response, "data-cancel-booking-form")
        self.assertContains(response, "ndt-f5-button--danger")
        self.assertContains(response, 'class="booking-cancel__details"')
        DatPhong.objects.filter(pk=booking.pk).update(trang_thai="da_duyet")
        response = self.client.get(reverse("chi_tiet_dat_phong_cua_toi", args=[booking.pk]))
        self.assertNotContains(response, "data-cancel-booking-form")

    def test_deposit_copy_and_pending_language_are_explicit(self):
        booking, payment = self.new_booking()
        response = self.client.get(reverse("thanh_toan_coc_cua_toi", args=[booking.pk]))
        self.assert_foundation(response)
        self.assertContains(response, payment.noi_dung_chuyen_khoan)
        self.assertNotContains(response, payment.ma_tham_chieu)
        self.assertContains(response, 'data-copy-target="transfer-content"')
        self.assertContains(response, "Gửi xác nhận chuyển khoản")
        self.assertNotContains(response, "Thanh toán thành công")

    def test_booking_css_has_no_important_and_js_wires_foundation_dialog(self):
        css = Path(settings.BASE_DIR, "static/css/booking_management_p6b.css").read_text(encoding="utf-8")
        js = Path(settings.BASE_DIR, "static/js/tenant/booking.js").read_text(encoding="utf-8")
        self.assertNotIn("!important", css)
        self.assertIn("navigator.clipboard.writeText", js)
        self.assertIn("window.NDTFoundationDialog.confirm", js)
        self.assertIn("requestSubmit", js)

    def test_detail_state_actions_and_timeline_are_explicit(self):
        booking, payment = self.new_booking()
        detail_url = reverse("chi_tiet_dat_phong_cua_toi", args=[booking.pk])
        response = self.client.get(detail_url)
        self.assertContains(response, "Đặt phòng")
        self.assertContains(response, ">Hoàn tất<")
        self.assertNotContains(response, "Quy trình đặt phòng")
        self.assertContains(response, "Tiến trình")
        self.assertContains(response, f"Mã đặt phòng: {booking.ma_hien_thi}")
        self.assertContains(response, "Số tiền cọc")
        self.assertContains(response, "Giá thuê / tháng")
        self.assertContains(response, "Hạn thanh toán")
        self.assertContains(response, "Mã giao dịch")
        self.assertContains(response, "Chuyển khoản cọc")

        payment.trang_thai = "cho_xac_nhan"
        payment.thoi_diem_user_bao_da_thanh_toan = timezone.now()
        payment.save()
        response = self.client.get(detail_url)
        self.assertContains(response, "Đang chờ quản lý đối soát")

        DatPhong.objects.filter(pk=booking.pk).update(han_thanh_toan_coc=timezone.now() - timedelta(seconds=1))
        payment.refresh_from_db()
        payment.trang_thai = "chua_thanh_toan"
        payment.thoi_diem_user_bao_da_thanh_toan = None
        payment.save()
        response = self.client.get(detail_url)
        self.assertContains(response, "Yêu cầu này không còn chấp nhận giao dịch thanh toán mới")
        self.assertContains(response, "Xem phòng khác")

    def _create_contract(self, booking, status):
        return HopDong.objects.create(
            dat_phong=booking, so_hop_dong=f"4C3B-{booking.pk}-{status}",
            ngay_bat_dau=self.today, ngay_ket_thuc=self.today + timedelta(days=90),
            tien_thue_thang=booking.gia_thue_thang_tai_thoi_diem_dat, trang_thai=status,
        )

    def _pending_payment(self, payment):
        payment.trang_thai = "cho_xac_nhan"
        payment.thoi_diem_user_bao_da_thanh_toan = timezone.now()
        payment.save(update_fields=["trang_thai", "thoi_diem_user_bao_da_thanh_toan"])

    def test_money_dependent_cancellation_post_reuses_request_and_keeps_booking_open(self):
        booking, payment = self.new_booking()
        self._pending_payment(payment)
        url = reverse("huy_dat_phong_cua_toi", args=[booking.pk])
        response = self.client.post(url, {"ly_do_huy": "Cần quản lý kiểm tra tiền cọc."}, follow=True)
        self.assertContains(response, "Đã gửi yêu cầu xử lý hủy cho quản lý.")
        self.assertContains(response, "Đơn và cọc giữ nguyên chờ đối soát")
        self.assertNotContains(response, "Đã hủy yêu cầu.")
        self.assertNotContains(response, "Yêu cầu đặt phòng đã kết thúc")
        first = YeuCauHuyDatPhong.objects.get(dat_phong=booking, trang_thai="yeu_cau")
        self.client.post(url, {"ly_do_huy": "Gửi lại yêu cầu."})
        self.assertEqual(YeuCauHuyDatPhong.objects.filter(dat_phong=booking, trang_thai="yeu_cau").count(), 1)
        self.assertEqual(YeuCauHuyDatPhong.objects.get(dat_phong=booking, trang_thai="yeu_cau").pk, first.pk)
        booking.refresh_from_db()
        self.assertEqual(booking.trang_thai, "cho_duyet")

    def test_active_cancellation_request_is_displayed_without_duplicate_cta(self):
        booking, payment = self.new_booking()
        self._pending_payment(payment)
        YeuCauHuyDatPhong.objects.create(dat_phong=booking, nguoi_yeu_cau=self.tenant,
                                         ly_do="Cần đối soát trước khi hủy.")
        response = self.client.get(reverse("chi_tiet_dat_phong_cua_toi", args=[booking.pk]))
        self.assertContains(response, "Yêu cầu hủy đang chờ xử lý")
        self.assertContains(response, "Booking chưa được hủy")
        self.assertNotContains(response, "data-cancel-booking-form")

    def test_rejected_cancellation_request_shows_admin_decision_reason(self):
        booking, payment = self.new_booking()
        self._pending_payment(payment)
        request = YeuCauHuyDatPhong.objects.create(dat_phong=booking, nguoi_yeu_cau=self.tenant, ly_do="Xin hủy.")
        request.trang_thai, request.active_slot = "tu_choi", None
        request.nguoi_xu_ly, request.ly_do_quyet_dinh = self.admin, "Chờ hoàn tất đối soát tiền cọc."
        request.thoi_diem_xu_ly = timezone.now()
        request.save()
        response = self.client.get(reverse("chi_tiet_dat_phong_cua_toi", args=[booking.pk]))
        self.assertContains(response, "Yêu cầu hủy chưa được chấp thuận")
        self.assertContains(response, request.ly_do_quyet_dinh)

    def test_accepted_contract_hides_booking_cancel_cta(self):
        booking, _ = self.new_booking()
        self._create_contract(booking, "cho_hieu_luc")
        self.assertNotContains(self.client.get(reverse("chi_tiet_dat_phong_cua_toi", args=[booking.pk])), "data-cancel-booking-form")

    def test_active_contract_hides_booking_cancel_cta(self):
        booking, _ = self.new_booking()
        self._create_contract(booking, "dang_hieu_luc")
        self.assertNotContains(self.client.get(reverse("chi_tiet_dat_phong_cua_toi", args=[booking.pk])), "data-cancel-booking-form")

    def test_other_tenant_cannot_request_cancellation_for_foreign_booking(self):
        booking, _ = self.new_booking()
        self.client.force_login(self.other_user)
        response = self.client.post(reverse("huy_dat_phong_cua_toi", args=[booking.pk]),
                                    {"ly_do_huy": "Không phải booking của tôi."})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(YeuCauHuyDatPhong.objects.filter(dat_phong=booking).exists())

    def test_stale_cancellation_post_is_rejected_without_changing_booking_or_payment_facts(self):
        booking, payment = self.new_booking()
        self.client.get(reverse("chi_tiet_dat_phong_cua_toi", args=[booking.pk]))
        contract = self._create_contract(booking, "cho_hieu_luc")
        response = self.client.post(reverse("huy_dat_phong_cua_toi", args=[booking.pk]),
                                    {"ly_do_huy": "POST cũ."}, follow=True)
        self.assertEqual(response.status_code, 200)
        booking.refresh_from_db()
        payment.refresh_from_db()
        contract.refresh_from_db()
        self.assertEqual(booking.trang_thai, "cho_duyet")
        self.assertEqual(payment.trang_thai, "chua_thanh_toan")
        self.assertEqual(contract.trang_thai, "cho_hieu_luc")
        self.assertTrue(HopDong.objects.filter(pk=contract.pk, dat_phong=booking).exists())
        self.assertFalse(YeuCauHuyDatPhong.objects.filter(dat_phong=booking).exists())

    def test_quote_tokens_are_always_rendered_and_stale_price_is_rejected(self):
        response = self.client.get(reverse("dat_phong", args=[self.room.pk]))
        self.assertContains(response, 'name="quote_monthly_rent"')
        self.assertContains(response, 'name="quote_deposit"')
        response = self.submit(quote_monthly_rent="1", quote_deposit="1")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Chi phí hoặc thời hạn thuê đã thay đổi")
        self.assertFalse(DatPhong.objects.exists())

    def test_tenant_sidebar_uses_the_approved_booking_group(self):
        base = Path(settings.BASE_DIR, "templates/core/base.html").read_text(encoding="utf-8")
        self.assertIn('ndt-side-label">Thuê phòng', base)
        self.assertIn('<strong>Đặt phòng</strong>', base)
        self.assertIn('<strong>Hợp đồng</strong>', base)
        self.assertNotIn('<strong>Hướng dẫn thuê phòng</strong>', base)

    def test_expired_payment_uses_one_effective_state_and_recovery(self):
        booking, payment = self.new_booking()
        DatPhong.objects.filter(pk=booking.pk).update(han_thanh_toan_coc=timezone.now() - timedelta(seconds=1))
        response = self.client.get(reverse("chi_tiet_dat_phong_cua_toi", args=[booking.pk]))
        self.assertEqual(response.context["effective_payment_code"], "expired")
        self.assertContains(response, reverse("danh_sach_phong"))
        self.assertContains(response, "Bạn đã chuyển tiền cho giao dịch này?")
        self.assertContains(response, "Báo giao dịch đã chuyển")
        self.assertContains(response, "không còn chấp nhận giao dịch thanh toán mới")
        self.assertNotContains(response, "Đã chuyển trước hạn?")
        self.assertNotContains(response, payment.noi_dung_chuyen_khoan)
        self.assertNotContains(response, 'data-copy-target="transfer-content"')
        self.assertContains(response, "booking-stepper__item is-problem")
        self.assertContains(response, "booking-stepper__marker")

    def test_detail_hides_empty_companion_section_but_keeps_contact(self):
        booking, _ = self.new_booking()
        response = self.client.get(reverse("chi_tiet_dat_phong_cua_toi", args=[booking.pk]))
        self.assertContains(response, "booking-contact-primary")
        self.assertNotContains(response, "booking-person")

    def test_booking_terms_are_collapsed_in_detail(self):
        booking, _ = self.new_booking()
        response = self.client.get(reverse("chi_tiet_dat_phong_cua_toi", args=[booking.pk]))
        self.assertContains(response, '<details class="booking-policy">')
        self.assertContains(response, "Xem điều khoản đã lưu")

    def test_booking_detail_breadcrumb_uses_booking_ia(self):
        booking, _ = self.new_booking()
        response = self.client.get(reverse("chi_tiet_dat_phong_cua_toi", args=[booking.pk]))
        labels = [item["label"] for item in response.context["tenant_breadcrumb"]]
        self.assertContains(response, 'class="tenant-breadcrumb ndt-breadcrumb"')
        self.assertNotContains(response, "booking-local-breadcrumb")
        self.assertEqual(labels, ["Trang ch\u1ee7", "\u0110\u1eb7t ph\u00f2ng", "Chi ti\u1ebft y\u00eau c\u1ea7u"])
