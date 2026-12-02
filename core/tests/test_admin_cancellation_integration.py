"""Focused Admin-detail integration coverage for Stage 4C.3C."""
from django.urls import reverse
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.test import Client
from unittest.mock import patch
from datetime import timedelta
from decimal import Decimal

from core.dich_vu.dat_phong import cancel_booking
from core.dich_vu.huy_dat_phong import resolve_non_money_cancellation_request, terminalize_booking
from core.dich_vu.tien_coc import confirm_deposit, report_paid, reject_deposit
from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture
from core.models import (ChungTuThanhToan, HopDong, Phong, QuyetDinhTaiChinhHuyDatPhong,
    QuyetToanCocDatPhong, YeuCauHuyDatPhong)


class AdminCancellationIntegrationTests(Phase5BookingFixture):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def pending_request(self):
        self.client.force_login(self.user)
        booking, payment = self.new_booking()
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction=f"CANCEL-PENDING-{payment.pk}")
        request = cancel_booking(actor=self.user, booking_id=booking.pk, reason="Cần hủy vì thay đổi kế hoạch.")
        self.client.force_login(self.admin)
        return booking, payment, request

    def confirmed_request(self):
        booking, payment, request = self.pending_request()
        ChungTuThanhToan.objects.create(giao_dich_coc=payment, nguoi_tai_len=self.user,
            anh="payment_evidence/admin-cancel.png", mime_type="image/png", ma_doi_chieu=payment.ma_tham_chieu)
        confirm_deposit(actor=self.admin, payment_id=payment.pk, actual_amount=payment.so_tien,
                        actual_received_at=timezone.now(), confirmed_bank_reference=f"ADMIN-CANCEL-REF-{payment.pk}")
        return booking, payment, request

    def overpaid_request(self):
        booking, payment, request = self.pending_request()
        ChungTuThanhToan.objects.create(giao_dich_coc=payment, nguoi_tai_len=self.user,
            anh="payment_evidence/admin-overpaid.png", mime_type="image/png", ma_doi_chieu=payment.ma_tham_chieu)
        confirm_deposit(actor=self.admin, payment_id=payment.pk, actual_amount=payment.so_tien + 12345,
                        actual_received_at=timezone.now(), confirmed_bank_reference="ADMIN-OVERPAID-REF")
        payment.refresh_from_db()
        return booking, payment, request

    def whole_refund_request(self, *, lost=False):
        booking, payment, request = self.pending_request()
        ChungTuThanhToan.objects.create(giao_dich_coc=payment, nguoi_tai_len=self.user,
            anh="payment_evidence/admin-whole-refund.png", mime_type="image/png", ma_doi_chieu=payment.ma_tham_chieu)
        actual = payment.so_tien if lost else payment.so_tien - 11111
        received_at = booking.han_thanh_toan_coc + timedelta(seconds=1) if lost else timezone.now()
        confirm_deposit(actor=self.admin, payment_id=payment.pk, actual_amount=actual,
                        actual_received_at=received_at, confirmed_bank_reference=f"ADMIN-WHOLE-REF-{payment.pk}")
        payment.refresh_from_db()
        return booking, payment, request

    def test_a1_active_request_is_readable_on_admin_detail(self):
        booking, _, request = self.pending_request()
        response = self.client.get(reverse("chi_tiet_dat_phong", args=[booking.pk]))
        self.assertContains(response, booking.ma_hien_thi)
        self.assertContains(response, self.tenant.ho_ten)
        self.assertContains(response, request.ly_do)
        self.assertContains(response, "Yêu cầu hủy đang chờ xử lý")
        self.assertNotContains(response, "YeuCauHuyDatPhong")

    def test_a2_pending_claim_blocks_cancellation_decision_but_keeps_reconciliation(self):
        booking, payment, request = self.pending_request()
        response = self.client.get(reverse("chi_tiet_dat_phong", args=[booking.pk]))
        self.assertContains(response, "Cần đối soát khoản cọc trước khi xử lý yêu cầu hủy.")
        self.assertContains(response, reverse("xac_nhan_dat_phong_va_tao_hop_dong", args=[booking.pk]))
        self.assertContains(response, reverse("tu_choi_thanh_toan_coc", args=[booking.pk]))
        self.assertNotContains(response, 'value="approve"')
        response = self.client.post(reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk]), {
            "cancellation_request_id": request.pk, "decision": "approve", "policy": "hoan_100", "decision_reason": "Không được phép khi chờ đối soát.", "refund_reference": "REF-1",
        })
        self.assertEqual(response.status_code, 302)
        booking.refresh_from_db(); payment.refresh_from_db(); request.refresh_from_db()
        self.assertEqual((booking.trang_thai, payment.trang_thai, request.trang_thai), ("cho_duyet", "cho_xac_nhan", "yeu_cau"))

    def test_a13_reject_active_request_requires_reason_and_preserves_booking(self):
        booking, payment, request = self.pending_request()
        reject_deposit(actor=self.admin, payment_id=payment.pk, reason="Không xác minh được giao dịch.")
        url = reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk])
        self.client.post(url, {"cancellation_request_id": request.pk, "decision": "reject", "decision_reason": "   "})
        request.refresh_from_db()
        self.assertEqual(request.trang_thai, "yeu_cau")
        self.client.post(url, {"cancellation_request_id": request.pk, "decision": "reject", "decision_reason": "Không chấp thuận theo hồ sơ hiện có."})
        booking.refresh_from_db(); payment.refresh_from_db(); request.refresh_from_db()
        self.assertEqual(request.trang_thai, "tu_choi")
        self.assertEqual((booking.trang_thai, payment.trang_thai), ("cho_duyet", "tu_choi"))

    def test_a17_non_admin_cannot_mutate_cancellation(self):
        booking, _, request = self.pending_request()
        self.client.force_login(self.user)
        response = self.client.post(reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk]), {
            "cancellation_request_id": request.pk, "decision": "reject", "decision_reason": "Tamper",
        })
        self.assertEqual(response.status_code, 302)
        request.refresh_from_db()
        self.assertEqual(request.trang_thai, "yeu_cau")

    def test_mutation_endpoints_are_post_only(self):
        booking, _, _ = self.pending_request()
        for name in ("xu_ly_yeu_cau_huy_dat_phong", "hoan_tien_coc_huy_dat_phong"):
            self.assertEqual(self.client.get(reverse(name, args=[booking.pk])).status_code, 405)

    def test_a4_a5_tampered_amounts_are_ignored_and_positive_refund_needs_reference(self):
        booking, payment, request = self.confirmed_request()
        url = reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk])
        payload = {"cancellation_request_id": request.pk, "decision": "approve", "policy": "hoan_100",
                   "decision_reason": "Hoàn theo quyết định.", "refund_amount": "1", "retained_amount": "999",
                   "refund_percentage": "1", "cancellation_base": "1"}
        self.client.post(url, payload)
        request.refresh_from_db()
        self.assertEqual(request.trang_thai, "yeu_cau")
        self.assertFalse(QuyetDinhTaiChinhHuyDatPhong.objects.exists())
        payload["refund_reference"] = "REAL-REFUND-001"
        self.client.post(url, payload)
        decision = QuyetDinhTaiChinhHuyDatPhong.objects.get(yeu_cau_huy=request)
        self.assertEqual((decision.so_tien_co_so, decision.so_tien_hoan, decision.so_tien_giu_lai),
                         (payment.so_tien, payment.so_tien, 0))

    def test_a6_zero_refund_needs_no_reference_and_creates_no_refund_settlement(self):
        booking, payment, request = self.confirmed_request()
        self.client.post(reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk]), {
            "cancellation_request_id": request.pk, "decision": "approve", "policy": "khong_hoan",
            "decision_reason": "Không hoàn theo quyết định.",
        })
        decision = QuyetDinhTaiChinhHuyDatPhong.objects.get(yeu_cau_huy=request)
        booking.refresh_from_db()
        self.assertEqual((decision.so_tien_hoan, decision.so_tien_giu_lai, decision.ma_giao_dich_hoan_tien), (0, payment.so_tien, None))
        self.assertEqual(booking.trang_thai, "da_huy")
        self.assertFalse(payment.quyet_toan_coc.exists())

    def test_a3_exact_policy_previews_are_read_only_and_server_derived(self):
        booking, payment, _ = self.confirmed_request()
        response = self.client.get(reverse("chi_tiet_dat_phong", args=[booking.pk]))
        for label in ("Hoàn 100%", "Hoàn theo điều khoản", "Không hoàn", "Cơ sở:", "Giữ lại:"):
            self.assertContains(response, label)
        self.assertContains(response, str(booking.ty_le_hoan_coc_snapshot))
        self.assertNotContains(response, 'name="refund_amount"')
        self.assertNotContains(response, 'name="refund_percentage"')
        self.assertNotContains(response, 'name="cancellation_base"')

    def test_admin_approval_rolls_back_disposition_when_terminalization_fails(self):
        booking, _, request = self.confirmed_request()
        with patch("core.views_quan_tri_dat_phong.huy_dat_phong.terminalize_booking", side_effect=ValidationError("Terminal failure")):
            self.client.post(reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk]), {
                "cancellation_request_id": request.pk, "decision": "approve", "policy": "khong_hoan", "decision_reason": "Atomic test",
            })
        booking.refresh_from_db(); request.refresh_from_db()
        self.assertEqual((booking.trang_thai, request.trang_thai), ("cho_duyet", "yeu_cau"))
        self.assertFalse(QuyetDinhTaiChinhHuyDatPhong.objects.filter(yeu_cau_huy=request).exists())

    def test_a7_unresolved_overpayment_blocks_cancellation_without_partial_mutation(self):
        booking, payment, request = self.overpaid_request()
        excess = payment.so_tien_thuc_nhan - payment.so_tien
        response = self.client.get(reverse("chi_tiet_dat_phong", args=[booking.pk]))
        self.assertContains(response, "Cần xử lý khoản tiền nhận dư trước.")
        self.assertContains(response, f"{excess:,}".replace(",", "."))
        self.assertContains(response, 'name="scope" value="phan_du"')
        self.assertNotContains(response, 'value="approve"')
        self.assertNotContains(response, 'name="amount"')
        response = self.client.post(reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk]), {
            "cancellation_request_id": request.pk, "decision": "approve", "policy": "hoan_100",
            "decision_reason": "Bypass excess", "refund_reference": "REF", "cancellation_base": "1",
        }, follow=True)
        self.assertContains(response, "Can quyet toan phan du")
        booking.refresh_from_db(); request.refresh_from_db()
        self.assertEqual((booking.trang_thai, request.trang_thai), ("cho_duyet", "yeu_cau"))
        self.assertFalse(QuyetDinhTaiChinhHuyDatPhong.objects.filter(yeu_cau_huy=request).exists())
        self.assertFalse(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment).exists())
        self.assertFalse(HopDong.objects.filter(dat_phong=booking).exists())

    def test_a8_excess_refund_is_server_derived_then_expected_base_only_is_cancelled(self):
        booking, payment, request = self.overpaid_request()
        excess = payment.so_tien_thuc_nhan - payment.so_tien
        refund_url = reverse("hoan_tien_coc_huy_dat_phong", args=[booking.pk])
        invalid = self.client.post(refund_url, {"cancellation_request_id": request.pk, "payment_id": payment.pk,
                                                "scope": "phan_du", "reason": "Hoàn phần dư", "refund_reference": " "}, follow=True)
        self.assertContains(invalid, "Can ma giao dich hoan tien")
        self.assertFalse(QuyetToanCocDatPhong.objects.exists())
        response = self.client.post(refund_url, {"cancellation_request_id": request.pk, "payment_id": payment.pk,
                                                  "scope": "phan_du", "reason": "Hoàn phần dư", "refund_reference": "EXCESS-REF-1"}, follow=True)
        self.assertContains(response, "Đã ghi nhận hoàn tiền; yêu cầu hủy vẫn chờ bước tiếp theo.")
        settlement = QuyetToanCocDatPhong.objects.get(giao_dich_coc=payment, pham_vi="phan_du")
        self.assertEqual((settlement.so_tien, settlement.yeu_cau_huy_id), (excess, request.pk))
        payment.refresh_from_db(); booking.refresh_from_db()
        self.assertEqual((payment.trang_thai, booking.trang_thai), ("da_xac_nhan", "cho_duyet"))
        response = self.client.get(reverse("chi_tiet_dat_phong", args=[booking.pk]))
        self.assertContains(response, 'value="approve"')
        self.assertNotContains(response, 'name="scope" value="phan_du"')
        decision_url = reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk])
        self.client.post(decision_url, {"cancellation_request_id": request.pk, "decision": "approve", "policy": "hoan_100",
                                        "decision_reason": "Hoàn cọc dự kiến", "refund_reference": "DEPOSIT-REF-1"})
        decision = QuyetDinhTaiChinhHuyDatPhong.objects.get(yeu_cau_huy=request)
        booking.refresh_from_db(); request.refresh_from_db()
        self.assertEqual((decision.so_tien_co_so, decision.so_tien_hoan, decision.so_tien_giu_lai), (payment.so_tien, payment.so_tien, 0))
        self.assertEqual((booking.trang_thai, request.trang_thai), ("da_huy", "da_duyet"))
        self.assertEqual(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment, pham_vi="phan_du").count(), 1)
        self.client.post(refund_url, {"cancellation_request_id": request.pk, "payment_id": payment.pk,
                                      "scope": "phan_du", "reason": "Retry", "refund_reference": "EXCESS-REF-2"})
        self.client.post(decision_url, {"cancellation_request_id": request.pk, "decision": "approve", "policy": "hoan_100",
                                        "decision_reason": "Retry", "refund_reference": "DEPOSIT-REF-2"})
        self.assertEqual(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment, pham_vi="phan_du").count(), 1)
        self.assertEqual(QuyetDinhTaiChinhHuyDatPhong.objects.filter(yeu_cau_huy=request).count(), 1)

    def test_a9_underpayment_whole_actual_refund_requires_reference_and_terminalizes(self):
        booking, payment, request = self.whole_refund_request()
        self.assertEqual(payment.trang_thai, "da_doi_soat_thieu")
        response = self.client.get(reverse("chi_tiet_dat_phong", args=[booking.pk]))
        self.assertContains(response, "Cần hoàn lại khoản tiền thực nhận.")
        self.assertNotContains(response, 'name="policy"')
        url = reverse("hoan_tien_coc_huy_dat_phong", args=[booking.pk])
        self.client.post(url, {"cancellation_request_id": request.pk, "payment_id": payment.pk, "scope": "toan_bo", "reason": "Hoàn thiếu cọc", "refund_reference": " "})
        self.assertFalse(QuyetToanCocDatPhong.objects.exists())
        self.client.post(url, {"cancellation_request_id": request.pk, "payment_id": payment.pk, "scope": "toan_bo", "reason": "Hoàn thiếu cọc", "refund_reference": "WHOLE-UNDER-1"})
        settlement = QuyetToanCocDatPhong.objects.get(giao_dich_coc=payment, pham_vi="toan_bo")
        booking.refresh_from_db(); request.refresh_from_db()
        self.assertEqual((settlement.so_tien, settlement.yeu_cau_huy_id), (payment.so_tien_thuc_nhan, request.pk))
        self.assertEqual((booking.trang_thai, request.trang_thai), ("da_huy", "da_duyet"))
        self.assertFalse(HopDong.objects.filter(dat_phong=booking).exists())
        self.client.post(url, {"cancellation_request_id": request.pk, "payment_id": payment.pk, "scope": "toan_bo", "reason": "Retry", "refund_reference": "WHOLE-UNDER-2"})
        self.assertEqual(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment, pham_vi="toan_bo").count(), 1)

    def test_a10_lost_entitlement_whole_refund_keeps_room_unrevived(self):
        booking, payment, request = self.whole_refund_request(lost=True)
        self.assertEqual(payment.trang_thai, "da_doi_soat_mat_quyen")
        response = self.client.get(reverse("chi_tiet_dat_phong", args=[booking.pk]))
        self.assertContains(response, "Cần hoàn lại khoản tiền thực nhận.")
        url = reverse("hoan_tien_coc_huy_dat_phong", args=[booking.pk])
        self.client.post(url, {"cancellation_request_id": request.pk, "payment_id": payment.pk, "scope": "toan_bo", "reason": "Hoàn tiền mất quyền", "refund_reference": "WHOLE-LOST-1"}, follow=True)
        settlement = QuyetToanCocDatPhong.objects.get(giao_dich_coc=payment, pham_vi="toan_bo")
        booking.refresh_from_db(); request.refresh_from_db()
        self.assertEqual((settlement.so_tien, settlement.yeu_cau_huy_id, booking.trang_thai, request.trang_thai), (payment.so_tien_thuc_nhan, request.pk, "da_huy", "da_duyet"))
        self.assertFalse(HopDong.objects.filter(dat_phong=booking).exists())

    def test_a11_cross_booking_request_cannot_be_linked(self):
        booking_a, payment_a, request_a = self.whole_refund_request()
        original_room = self.room
        self.room = Phong.objects.create(co_so=self.facility, so_phong="CROSS-4C", gia_thue=Decimal("2500000"),
                                         tien_coc_mac_dinh=Decimal("500000"), dien_tich=25, so_nguoi_toi_da=3)
        booking_b, payment_b, request_b = self.whole_refund_request()
        self.room = original_room
        response = self.client.post(reverse("hoan_tien_coc_huy_dat_phong", args=[booking_a.pk]), {
            "cancellation_request_id": request_b.pk, "payment_id": payment_b.pk, "scope": "toan_bo", "reason": "Cross booking", "refund_reference": "CROSS-1",
        })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(QuyetToanCocDatPhong.objects.exists())
        request_a.refresh_from_db(); request_b.refresh_from_db()
        self.assertEqual((request_a.trang_thai, request_b.trang_thai), ("yeu_cau", "yeu_cau"))

    def test_f5_unknown_policy_blank_and_whitespace_fail_closed_without_mutation(self):
        booking, payment, request = self.confirmed_request()
        url = reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk])
        for policy in ("hoan_tuy_y", "", "   "):
            with self.subTest(policy=policy):
                response = self.client.post(url, {
                    "cancellation_request_id": request.pk, "decision": "approve", "policy": policy,
                    "decision_reason": "Quyết định hợp lệ khác.", "refund_reference": "REF-UNUSED",
                }, follow=True)
                self.assertNotContains(response, "Đã hoàn tất hủy booking")
                self.assertContains(response, "Chinh sach hoan coc khong hop le")
                booking.refresh_from_db(); payment.refresh_from_db(); request.refresh_from_db()
                self.assertEqual((booking.trang_thai, payment.trang_thai, request.trang_thai), ("cho_duyet", "da_xac_nhan", "yeu_cau"))
                self.assertFalse(QuyetDinhTaiChinhHuyDatPhong.objects.filter(yeu_cau_huy=request).exists())
                self.assertFalse(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment).exists())
                self.assertFalse(HopDong.objects.filter(dat_phong=booking).exists())

    def test_f5_whole_refund_rolls_back_after_real_settlement_attempt_when_terminalization_fails(self):
        booking, payment, request = self.whole_refund_request()
        facts = (payment.so_tien_thuc_nhan, payment.thoi_diem_thuc_nhan, payment.ma_giao_dich_ngan_hang_xac_nhan)
        url = reverse("hoan_tien_coc_huy_dat_phong", args=[booking.pk])
        with patch("core.views_quan_tri_dat_phong.huy_dat_phong.resolve_non_money_cancellation_request", side_effect=ValidationError("Terminal controlled failure")):
            response = self.client.post(url, {
                "cancellation_request_id": request.pk, "payment_id": payment.pk, "scope": "toan_bo",
                "reason": "Hoàn toàn bộ theo đối soát", "refund_reference": "WHOLE-ROLLBACK-1",
            }, follow=True)
        self.assertNotContains(response, "Đã ghi nhận hoàn tiền và hoàn tất hủy booking.")
        self.assertContains(response, "Terminal controlled failure")
        booking.refresh_from_db(); payment.refresh_from_db(); request.refresh_from_db()
        self.assertFalse(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment, pham_vi="toan_bo").exists())
        self.assertFalse(QuyetDinhTaiChinhHuyDatPhong.objects.filter(yeu_cau_huy=request).exists())
        self.assertEqual((booking.trang_thai, payment.trang_thai, request.trang_thai), ("cho_duyet", "da_doi_soat_thieu", "yeu_cau"))
        self.assertEqual((payment.so_tien_thuc_nhan, payment.thoi_diem_thuc_nhan, payment.ma_giao_dich_ngan_hang_xac_nhan), facts)
        self.assertFalse(HopDong.objects.filter(dat_phong=booking).exists())

    def test_contract_lifecycle_blocks_admin_cancellation_ui_and_post(self):
        for status in ("cho_hieu_luc", "dang_hieu_luc"):
            with self.subTest(status=status):
                original_room = self.room
                if status == "dang_hieu_luc":
                    self.room = Phong.objects.create(co_so=self.facility, so_phong="CONTRACT-SAFETY", gia_thue=Decimal("2500000"),
                        tien_coc_mac_dinh=Decimal("500000"), dien_tich=25, so_nguoi_toi_da=3)
                booking, payment, request = self.confirmed_request()
                contract = HopDong.objects.create(dat_phong=booking, so_hop_dong=f"SAFETY-{status}-{booking.pk}",
                    ngay_bat_dau=self.today, ngay_ket_thuc=self.today + timedelta(days=90),
                    tien_thue_thang=payment.so_tien, trang_thai=status)
                detail = self.client.get(reverse("chi_tiet_dat_phong", args=[booking.pk]))
                self.assertContains(detail, "Không thể hủy tại bước đặt phòng")
                self.assertNotContains(detail, 'value="approve"')
                self.client.post(reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk]), {
                    "cancellation_request_id": request.pk, "decision": "approve", "policy": "khong_hoan", "decision_reason": "Forge",
                })
                booking.refresh_from_db(); payment.refresh_from_db(); request.refresh_from_db(); contract.refresh_from_db()
                self.assertEqual((booking.trang_thai, payment.trang_thai, request.trang_thai, contract.trang_thai),
                                 ("cho_duyet", "da_xac_nhan", "yeu_cau", status))
                self.assertFalse(QuyetDinhTaiChinhHuyDatPhong.objects.filter(yeu_cau_huy=request).exists())
                self.room = original_room

    def test_stale_completed_cancellation_post_cannot_create_second_disposition(self):
        booking, payment, request = self.confirmed_request()
        url = reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk])
        data = {"cancellation_request_id": request.pk, "decision": "approve", "policy": "khong_hoan", "decision_reason": "Complete"}
        self.client.post(url, data, follow=True)
        first = QuyetDinhTaiChinhHuyDatPhong.objects.get(yeu_cau_huy=request)
        response = self.client.post(url, data, follow=True)
        self.assertEqual(QuyetDinhTaiChinhHuyDatPhong.objects.filter(yeu_cau_huy=request).count(), 1)
        self.assertEqual(QuyetDinhTaiChinhHuyDatPhong.objects.get(yeu_cau_huy=request).pk, first.pk)

    def test_s1_stale_request_and_payment_forms_cannot_mutate_completed_facts(self):
        booking, payment, request = self.whole_refund_request()
        url = reverse("hoan_tien_coc_huy_dat_phong", args=[booking.pk])
        self.client.post(url, {"cancellation_request_id": request.pk, "payment_id": payment.pk, "scope": "toan_bo", "reason": "First", "refund_reference": "STALE-WHOLE-1"})
        booking.refresh_from_db(); payment.refresh_from_db(); request.refresh_from_db()
        before = (booking.trang_thai, payment.trang_thai, request.trang_thai)
        self.client.post(url, {"cancellation_request_id": request.pk, "payment_id": payment.pk, "scope": "toan_bo", "reason": "Old form", "refund_reference": "STALE-WHOLE-2"})
        booking.refresh_from_db(); payment.refresh_from_db(); request.refresh_from_db()
        self.assertEqual((booking.trang_thai, payment.trang_thai, request.trang_thai), before)
        self.assertEqual(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment, pham_vi="toan_bo").count(), 1)

    def test_s1_csrf_blocks_decision_and_refund_endpoints_but_valid_form_token_reaches_view(self):
        booking, payment, request = self.confirmed_request()
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.admin)
        decision = reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk])
        refund = reverse("hoan_tien_coc_huy_dat_phong", args=[booking.pk])
        self.assertEqual(csrf_client.post(decision, {"cancellation_request_id": request.pk}).status_code, 403)
        self.assertEqual(csrf_client.post(refund, {"cancellation_request_id": request.pk}).status_code, 403)
        detail = csrf_client.get(reverse("chi_tiet_dat_phong", args=[booking.pk]))
        self.assertContains(detail, "csrfmiddlewaretoken")
        token = csrf_client.cookies["csrftoken"].value
        response = csrf_client.post(decision, {"cancellation_request_id": request.pk, "decision": "approve", "policy": "bad", "decision_reason": "Valid CSRF"}, HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(QuyetDinhTaiChinhHuyDatPhong.objects.exists())

    def test_s1b_stale_rejected_request_post_preserves_rejection_and_financial_facts(self):
        booking, payment, request = self.pending_request()
        reject_deposit(actor=self.admin, payment_id=payment.pk, reason="Không xác minh được tiền cọc.")
        resolve_non_money_cancellation_request(actor=self.admin, request_id=request.pk, approve=False,
                                               decision_reason="Không chấp thuận yêu cầu hủy.")
        request.refresh_from_db(); payment.refresh_from_db(); booking.refresh_from_db()
        facts = (request.trang_thai, request.nguoi_xu_ly_id, request.ly_do_quyet_dinh,
                 request.thoi_diem_xu_ly, booking.trang_thai, payment.trang_thai)
        response = self.client.post(reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk]), {
            "cancellation_request_id": request.pk, "decision": "approve", "policy": "khong_hoan", "decision_reason": "Stale approval",
        }, follow=True)
        self.assertNotContains(response, "Đã hoàn tất hủy booking")
        self.assertContains(response, "Yeu cau huy khong con cho xu ly")
        request.refresh_from_db(); payment.refresh_from_db(); booking.refresh_from_db()
        self.assertEqual((request.trang_thai, request.nguoi_xu_ly_id, request.ly_do_quyet_dinh,
                          request.thoi_diem_xu_ly, booking.trang_thai, payment.trang_thai), facts)
        self.assertFalse(QuyetDinhTaiChinhHuyDatPhong.objects.filter(yeu_cau_huy=request).exists())
        self.assertFalse(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment).exists())
        self.assertFalse(HopDong.objects.filter(dat_phong=booking).exists())

    def test_s1b_stale_terminal_booking_post_preserves_canonical_terminal_state(self):
        booking, payment, request = self.pending_request()
        reject_deposit(actor=self.admin, payment_id=payment.pk, reason="Không xác minh được tiền cọc.")
        resolve_non_money_cancellation_request(actor=self.admin, request_id=request.pk, approve=False,
                                               decision_reason="Đóng yêu cầu hủy trước.")
        terminalize_booking(actor=self.admin, booking_id=booking.pk, reason="Từ chối booking độc lập.", origin="admin_rejection")
        booking.refresh_from_db(); payment.refresh_from_db(); request.refresh_from_db()
        facts = (booking.trang_thai, payment.trang_thai, request.trang_thai, request.ly_do_quyet_dinh)
        response = self.client.post(reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk]), {
            "cancellation_request_id": request.pk, "decision": "approve", "policy": "khong_hoan", "decision_reason": "Old terminal form",
        }, follow=True)
        self.assertNotContains(response, "Đã hoàn tất hủy booking")
        self.assertContains(response, "Yeu cau huy khong con cho xu ly")
        booking.refresh_from_db(); payment.refresh_from_db(); request.refresh_from_db()
        self.assertEqual((booking.trang_thai, payment.trang_thai, request.trang_thai, request.ly_do_quyet_dinh), facts)
        self.assertFalse(QuyetDinhTaiChinhHuyDatPhong.objects.filter(yeu_cau_huy=request).exists())
        self.assertFalse(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment).exists())
        self.assertFalse(HopDong.objects.filter(dat_phong=booking).exists())

    def test_a16_anonymous_and_tenant_cannot_invoke_admin_decision_or_refund_endpoints(self):
        booking, payment, request = self.confirmed_request()
        decision = reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk])
        refund = reverse("hoan_tien_coc_huy_dat_phong", args=[booking.pk])
        payloads = (
            (decision, {"cancellation_request_id": request.pk, "decision": "approve", "policy": "khong_hoan", "decision_reason": "Unauthorized"}),
            (refund, {"cancellation_request_id": request.pk, "payment_id": payment.pk, "scope": "phan_du", "reason": "Unauthorized", "refund_reference": "NOPE"}),
        )
        anonymous = Client()
        for client in (anonymous, self.client):
            if client is self.client:
                self.client.force_login(self.user)
            for url, data in payloads:
                response = client.post(url, data)
                self.assertIn(response.status_code, (302, 403))
        booking.refresh_from_db(); payment.refresh_from_db(); request.refresh_from_db()
        self.assertEqual((booking.trang_thai, payment.trang_thai, request.trang_thai), ("cho_duyet", "da_xac_nhan", "yeu_cau"))
        self.assertFalse(QuyetDinhTaiChinhHuyDatPhong.objects.filter(yeu_cau_huy=request).exists())
        self.assertFalse(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment).exists())

    def test_a16_admin_reaches_both_authorized_endpoints_without_guard_denial(self):
        booking, payment, request = self.confirmed_request()
        self.client.force_login(self.admin)
        decision = self.client.post(reverse("xu_ly_yeu_cau_huy_dat_phong", args=[booking.pk]), {
            "cancellation_request_id": request.pk, "decision": "approve", "policy": "unsupported", "decision_reason": "Guard access",
        }, follow=True)
        self.assertContains(decision, "Chinh sach hoan coc khong hop le")
        refund = self.client.post(reverse("hoan_tien_coc_huy_dat_phong", args=[booking.pk]), {
            "cancellation_request_id": request.pk, "payment_id": payment.pk, "scope": "phan_du", "reason": "Guard access", "refund_reference": "REF",
        }, follow=True)
        self.assertContains(refund, "Chi hoan phan du")
