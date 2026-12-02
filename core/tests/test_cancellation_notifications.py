"""Focused Stage 4C.3D notifications for committed cancellation transitions."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from unittest.mock import patch

from core.dich_vu.dat_phong import cancel_booking
from core.dich_vu.tien_coc import confirm_deposit, report_paid
from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture
from core.models import ChungTuThanhToan, ThongBao


class CancellationNotificationTests(Phase5BookingFixture):
    def pending_request(self):
        booking, payment = self.new_booking()
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction=f"NOTICE-PENDING-{payment.pk}")
        request = cancel_booking(actor=self.user, booking_id=booking.pk, reason="Cần hủy do thay đổi kế hoạch.")
        return booking, payment, request

    def confirmed_request(self, *, actual=None):
        booking, payment, request = self.pending_request()
        ChungTuThanhToan.objects.create(
            giao_dich_coc=payment, nguoi_tai_len=self.user,
            anh="payment_evidence/cancellation-notice.png", mime_type="image/png",
            ma_doi_chieu=payment.ma_tham_chieu,
        )
        confirm_deposit(
            actor=self.admin, payment_id=payment.pk,
            actual_amount=payment.so_tien if actual is None else actual,
            actual_received_at=timezone.now(),
            confirmed_bank_reference=f"NOTICE-CONFIRMED-{payment.pk}",
        )
        payment.refresh_from_db()
        return booking, payment, request

    def _callbacks(self):
        return self.captureOnCommitCallbacks(execute=True)

    def test_n1_request_notifies_admins_once_after_commit(self):
        booking, payment = self.new_booking()
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction=f"NOTICE-REQUEST-{payment.pk}")
        url = reverse("huy_dat_phong_cua_toi", args=[booking.pk])
        with self._callbacks():
            self.client.post(url, {"ly_do_huy": "Cần quản lý xem xét."})
        request = booking.yeu_cau_huy.get(trang_thai="yeu_cau")
        marker = f"BOOKING:{booking.pk}:CANCELLATION_REQUEST:{request.pk}:"
        notices = ThongBao.objects.filter(ma_tham_chieu__startswith=marker)
        self.assertGreater(notices.count(), 0)
        self.assertTrue(all(booking.ma_hien_thi in notice.noi_dung for notice in notices))
        self.assertTrue(all("đã được hủy" not in notice.noi_dung for notice in notices))
        with self._callbacks():
            self.client.post(url, {"ly_do_huy": "Gửi lại."})
        self.assertEqual(ThongBao.objects.filter(ma_tham_chieu__startswith=marker).count(), notices.count())

    def test_n2_unpaid_cancellation_notifies_requesting_tenant_once(self):
        booking, _ = self.new_booking()
        with self._callbacks():
            self.client.post(reverse("huy_dat_phong_cua_toi", args=[booking.pk]), {"ly_do_huy": "Không tiếp tục thuê."})
        marker = f"BOOKING:{booking.pk}:CANCELLED_UNPAID:TENANT"
        notice = ThongBao.objects.get(ma_tham_chieu=marker)
        self.assertEqual(notice.nguoi_thue_id, self.tenant.pk)
        self.assertIn(booking.ma_hien_thi, notice.noi_dung)
        self.assertIn("đã được hủy", notice.noi_dung)
        with self._callbacks():
            self.client.post(reverse("huy_dat_phong_cua_toi", args=[booking.pk]), {"ly_do_huy": "Gửi lại."})
        self.assertEqual(ThongBao.objects.filter(ma_tham_chieu=marker).count(), 1)

    def test_n3_approved_cancellation_notifies_tenant_without_refund_claim(self):
        booking, _, request = self.confirmed_request()
        self.client.force_login(self.admin)
        with self._callbacks():
            self.client.post(reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk]), {
                "cancellation_request_id": request.pk, "decision": "approve", "policy": "khong_hoan",
                "decision_reason": "Không hoàn theo quyết định.",
            })
        marker = f"BOOKING:{booking.pk}:CANCELLATION_APPROVED:{request.pk}:TENANT"
        notice = ThongBao.objects.get(ma_tham_chieu=marker)
        self.assertIn("đã được chấp thuận", notice.noi_dung)
        self.assertIn("đặt phòng đã được hủy", notice.noi_dung)
        self.assertNotIn("hoàn tiền", notice.noi_dung.lower())
        with self._callbacks():
            self.client.post(reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk]), {
                "cancellation_request_id": request.pk, "decision": "approve", "policy": "khong_hoan",
                "decision_reason": "Không hoàn theo quyết định.",
            })
        self.assertEqual(ThongBao.objects.filter(ma_tham_chieu=marker).count(), 1)

    def test_n4_rejected_cancellation_notifies_tenant_with_reason(self):
        booking, payment, request = self.pending_request()
        from core.dich_vu.tien_coc import reject_deposit
        reject_deposit(actor=self.admin, payment_id=payment.pk, reason="Không xác minh được giao dịch.")
        self.client.force_login(self.admin)
        reason = "Không chấp thuận theo hồ sơ hiện có."
        with self._callbacks():
            self.client.post(reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk]), {
                "cancellation_request_id": request.pk, "decision": "reject", "decision_reason": reason,
            })
        notice = ThongBao.objects.get(
            ma_tham_chieu=f"BOOKING:{booking.pk}:CANCELLATION_REJECTED:{request.pk}:TENANT"
        )
        self.assertIn("không được chấp thuận", notice.noi_dung)
        self.assertIn(reason, notice.noi_dung)
        self.assertNotIn("đặt phòng đã được hủy", notice.noi_dung)

    def test_n5_excess_and_whole_refunds_notify_once_from_committed_settlement(self):
        booking, payment, request = self.confirmed_request(actual=Decimal("512345"))
        self.client.force_login(self.admin)
        refund_url = reverse("hoan_tien_coc_huy_dat_phong", args=[booking.pk])
        with self._callbacks():
            self.client.post(refund_url, {
                "cancellation_request_id": request.pk, "payment_id": payment.pk, "scope": "phan_du",
                "reason": "Hoàn khoản nhận dư.", "refund_reference": "NOTICE-EXCESS-1",
            })
        excess = ThongBao.objects.get(ma_tham_chieu__startswith=f"BOOKING:{booking.pk}:CANCELLATION_EXCESS_REFUND:{request.pk}:")
        self.assertIn("yêu cầu hủy vẫn đang chờ", excess.noi_dung)
        with self._callbacks():
            self.client.post(refund_url, {
                "cancellation_request_id": request.pk, "payment_id": payment.pk, "scope": "phan_du",
                "reason": "Gửi lại.", "refund_reference": "NOTICE-EXCESS-2",
            })
        self.assertEqual(ThongBao.objects.filter(ma_tham_chieu__startswith=f"BOOKING:{booking.pk}:CANCELLATION_EXCESS_REFUND:{request.pk}:").count(), 1)

    def test_n5_whole_refund_notifies_only_after_cancellation_completes(self):
        booking, payment, request = self.confirmed_request(actual=Decimal("488889"))
        self.client.force_login(self.admin)
        with self._callbacks():
            self.client.post(reverse("hoan_tien_coc_huy_dat_phong", args=[booking.pk]), {
                "cancellation_request_id": request.pk, "payment_id": payment.pk, "scope": "toan_bo",
                "reason": "Hoàn toàn bộ tiền thực nhận.", "refund_reference": "NOTICE-WHOLE-1",
            })
        notice = ThongBao.objects.get(
            ma_tham_chieu__startswith=f"BOOKING:{booking.pk}:CANCELLATION_FULL_REFUND:{request.pk}:"
        )
        booking.refresh_from_db(); request.refresh_from_db()
        self.assertEqual((booking.trang_thai, request.trang_thai), ("da_huy", "da_duyet"))
        self.assertIn("đã được ghi nhận", notice.noi_dung)
        self.assertIn("đặt phòng đã được hủy", notice.noi_dung)

    def test_notification_failure_does_not_rollback_approved_cancellation(self):
        booking, _, request = self.confirmed_request()
        self.client.force_login(self.admin)
        with patch("core.views_quan_tri_dat_phong.notify_tenant_booking_event", side_effect=RuntimeError("notification unavailable")):
            with self._callbacks():
                response = self.client.post(reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk]), {
                    "cancellation_request_id": request.pk, "decision": "approve", "policy": "khong_hoan",
                    "decision_reason": "Quyết định hợp lệ.",
                }, follow=True)
        booking.refresh_from_db(); request.refresh_from_db()
        self.assertEqual((booking.trang_thai, request.trang_thai), ("da_huy", "da_duyet"))
        self.assertContains(response, "Đã hoàn tất hủy booking")

