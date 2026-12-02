from datetime import timedelta
from io import BytesIO
import json
import os
from pathlib import Path
import threading
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import OperationalError, close_old_connections, connection
from django.test import Client, TransactionTestCase, override_settings, skipUnlessDBFeature
from unittest import skipUnless
from django.urls import reverse
from django.utils import timezone

from core.dich_vu import payos_payments, tien_coc, xac_minh_chung_tu_ocr as ocr
from core.dich_vu.dat_phong import create_booking
from core.dich_vu.ocr_chung_tu_thanh_toan import ReceiptFacts
from core.dich_vu.payos_gateway import PayOSUnavailable
from core.dich_vu.tra_phong import _deposit_available
from core.models import (
    ChungTuThanhToan, ClaimGiaoDichNganHang, CoSo, DatPhong, DuThuaThanhToanHoaDon,
    HoaDon, HopDong, LichSuThanhToan, NguoiThue, PayOSBankEvent, PayOSPaymentRequest, Phong,
)


@override_settings(PAYOS_ENABLED=True, PAYOS_RETURN_ORIGIN="https://testserver",
                   PAYOS_RECEIVING_ACCOUNT="100000001", PAYOS_CLIENT_ID="fake-client",
                   PAYOS_API_KEY="fake-api", PAYOS_CHECKSUM_KEY="fake-checksum")
class PayOSPlan04Tests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        name = str(connection.settings_dict["NAME"])
        if name not in {"test_ndt_motel", "ndt_phase4_acceptance"} and not (
            connection.vendor == "sqlite" and (name == ":memory:" or name.startswith("file:memorydb_"))
        ):
            raise RuntimeError("Run payOS tests only on an isolated test database.")
        super().setUpClass()

    def setUp(self):
        network = patch("httpx.Client.send", side_effect=AssertionError("External network call in payOS test"))
        network.start()
        self.addCleanup(network.stop)
        self.user = get_user_model().objects.create_user("payos-tenant")
        self.tenant = NguoiThue.objects.create(tai_khoan=self.user, ho_ten="Tenant QA", cccd="000000000121",
                                               so_dien_thoai="0900000121")
        facility = CoSo.objects.create(ten_co_so="Facility QA", dia_chi="QA", quan="QA")
        self.room = Phong.objects.create(co_so=facility, so_phong="QA01", gia_thue=20000,
                                         dien_tich=20, so_nguoi_toi_da=2, tien_coc_mac_dinh=10000)
        self.booking = create_booking(actor=self.user, room_id=self.room.pk, checkin=timezone.localdate(),
                                      months=3, people=1, companions=[], accept_terms=True)
        self.deposit = tien_coc.get_or_create_deposit(actor=self.user, booking_id=self.booking.pk)
        self.gateway = Mock()
        self.gateway.create.side_effect = self.provider_link
        self.endpoint = reverse("payos_webhook")

    def provider_link(self, *, order, path):
        self.assertFalse(connection.in_atomic_block)
        return SimpleNamespace(
            order_code=order.order_code, amount=order.requested_amount, currency="VND", status="PENDING",
            payment_link_id=f"link-{order.order_code}", qr_code="FAKE-QR", bin="000001",
            account_number="100000001", account_name="Test recipient", description="TEST-ONLY",
        )

    def order(self, invoice=None):
        target = {"invoice_id": invoice.pk} if invoice else {"deposit_id": self.deposit.pk}
        return payos_payments.create_payment(path="/test/", gateway=self.gateway, **target)

    def invoice(self):
        # The invoice owns a separate contract in these cases. Deposit tests
        # keep the original booking without a contract until settlement.
        contract = HopDong.objects.create(dat_phong=self.booking, so_hop_dong="PAYOS-QA",
            ngay_bat_dau=timezone.localdate(), ngay_ket_thuc=timezone.localdate() + timedelta(days=90),
            tien_thue_thang=20000, tien_coc=10000, trang_thai="dang_hieu_luc")
        return HoaDon.objects.create(hop_dong=contract, thang=1, nam=2030, tien_phong=20000,
            han_thanh_toan=timezone.localdate() + timedelta(days=4), trang_thai="chua_thanh_toan")

    @staticmethod
    def facts(order, **changes):
        values = dict(order_code=order.order_code, payment_link_id=order.link_id,
                      amount=order.requested_amount, account_number=order.account_number,
                      reference="bank-qa-001", code="00", currency="VND", description="TEST-ONLY",
                      transaction_date_time=timezone.now().isoformat())
        return SimpleNamespace(**(values | changes))

    def _qrqa_interrupted(self, invoice=None, age=90):
        self.gateway.create.side_effect = PayOSUnavailable
        with self.assertRaises(PayOSUnavailable):
            self.order(invoice)
        order = PayOSPaymentRequest.objects.get()
        PayOSPaymentRequest.objects.filter(pk=order.pk).update(
            created_at=timezone.now() - timedelta(seconds=age)
        )
        order.refresh_from_db()
        self.assertEqual(order.state, 'creating')
        self.assertEqual(order.active_slot, 1)
        self.gateway.create.side_effect = self.provider_link
        return order

    def _qrqa_snapshot(self, order, **changes):
        values = dict(order_code=order.order_code,
                      id=order.link_id or f'provider-{order.order_code}',
                      amount=order.requested_amount, amount_paid=0,
                      amount_remaining=order.requested_amount,
                      status='PENDING', transactions=[])
        return SimpleNamespace(**(values | changes))

    def _qrqa_recover(self, invoice=None):
        target = {'invoice_id': invoice.pk} if invoice else {'deposit_id': self.deposit.pk}
        return payos_payments.recover_creating_checkout(gateway=self.gateway, **target)

    def _qrqa_assert_reserved(self, order):
        order.refresh_from_db()
        self.assertEqual(order.state, 'creating')
        self.assertEqual(order.active_slot, 1)
        self.assertEqual(PayOSPaymentRequest.objects.count(), 1)
        self.gateway.create.assert_called_once()

    def _qrqa_assert_replaced(self, order, invoice=None):
        order.refresh_from_db()
        self.assertEqual(order.state, 'cancelled')
        self.assertIsNone(order.active_slot)
        self.assertTrue(order.link_id)
        new = self.order(invoice)
        self.assertNotEqual(new.pk, order.pk)
        self.assertEqual(new.requested_amount, order.requested_amount)
        self.assertEqual(new.state, 'pending')
        self.assertTrue(new.qr_payload)
        self.assertEqual(PayOSPaymentRequest.objects.count(), 2)
        self.assertEqual(self.gateway.create.call_count, 2)

    def test_qrqa_creating_grace_period(self):
        order = self._qrqa_interrupted(age=0)
        self._qrqa_recover()
        self._qrqa_assert_reserved(order)
        self.gateway.status.assert_not_called()
        self.gateway.cancel.assert_not_called()

    def test_qrqa_creating_pending_cancel_and_replace(self):
        order = self._qrqa_interrupted()
        self.gateway.status.return_value = self._qrqa_snapshot(order)
        self.gateway.cancel.return_value = self._qrqa_snapshot(order, status='CANCELLED')
        self._qrqa_recover()
        self.gateway.status.assert_called_once_with(order.order_code)
        self.gateway.cancel.assert_called_once_with(order.order_code)
        self._qrqa_assert_replaced(order)

    def test_qrqa_creating_already_cancelled(self):
        order = self._qrqa_interrupted()
        self.gateway.status.return_value = self._qrqa_snapshot(order, status='CANCELLED')
        self._qrqa_recover()
        self.gateway.cancel.assert_not_called()
        self._qrqa_assert_replaced(order)

    def test_qrqa_creating_paid_preserves_reservation(self):
        order = self._qrqa_interrupted()
        self.gateway.status.return_value = self._qrqa_snapshot(
            order, status='PAID', amount_paid=order.requested_amount,
            amount_remaining=0, transactions=[self.facts(order)])
        with self.assertRaises(ValidationError):
            self._qrqa_recover()
        self.gateway.cancel.assert_not_called()
        self._qrqa_assert_reserved(order)

    def test_qrqa_creating_network_failure(self):
        order = self._qrqa_interrupted()
        self.gateway.status.side_effect = PayOSUnavailable
        with self.assertRaises(PayOSUnavailable):
            self._qrqa_recover()
        self.gateway.cancel.assert_not_called()
        self._qrqa_assert_reserved(order)

    def test_qrqa_creating_amount_mismatch(self):
        order = self._qrqa_interrupted()
        self.gateway.status.return_value = self._qrqa_snapshot(order, amount=order.requested_amount + 1)
        with self.assertRaises(ValidationError):
            self._qrqa_recover()
        self.gateway.cancel.assert_not_called()
        self._qrqa_assert_reserved(order)

    def test_qrqa_creating_cancel_response_mismatch(self):
        order = self._qrqa_interrupted()
        self.gateway.status.return_value = self._qrqa_snapshot(order)
        self.gateway.cancel.return_value = self._qrqa_snapshot(order, status='CANCELLED', id='wrong-link')
        with self.assertRaises(ValidationError):
            self._qrqa_recover()
        self.gateway.cancel.assert_called_once_with(order.order_code)
        self._qrqa_assert_reserved(order)

    def test_qrqa_invoice_creating_recovery(self):
        invoice = self.invoice()
        order = self._qrqa_interrupted(invoice)
        self.gateway.status.return_value = self._qrqa_snapshot(order)
        self.gateway.cancel.return_value = self._qrqa_snapshot(order, status='CANCELLED')
        self._qrqa_recover(invoice)
        self._qrqa_assert_replaced(order, invoice)

    def test_qrqa_invoice_has_no_local_expiry(self):
        order = self.order(self.invoice())
        self.assertIsNone(order.expires_at)

    def test_qrqa_deposit_uses_booking_deadline(self):
        order = self.order()
        self.booking.refresh_from_db()
        self.assertIsNotNone(order.expires_at)
        self.assertEqual(order.expires_at, self.booking.han_thanh_toan_coc)

    def test_qrqa_expired_invoice_safe_replacement(self):
        invoice = self.invoice()
        order = self.order(invoice)
        PayOSPaymentRequest.objects.filter(pk=order.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1))
        order.refresh_from_db()
        self.gateway.status.return_value = self._qrqa_snapshot(order, status='EXPIRED')
        payos_payments.recover_expired_checkout(invoice_id=invoice.pk, gateway=self.gateway)
        order.refresh_from_db()
        self.assertEqual(order.state, 'expired')
        self.assertIsNone(order.active_slot)
        self.gateway.cancel.assert_not_called()
        new = self.order(invoice)
        self.assertNotEqual(new.pk, order.pk)
        self.assertIsNone(new.expires_at)
        self.assertEqual(new.state, 'pending')
        self.assertEqual(PayOSPaymentRequest.objects.count(), 2)

    def test_create_uses_snapshot_and_reuses_one_order(self):
        order = self.order()
        self.assertEqual(order.requested_amount, self.deposit.so_tien)
        self.assertEqual(self.order().pk, order.pk)
        self.gateway.create.assert_called_once()
        self.client.force_login(self.user)
        response = self.client.get(reverse("payos_payment", args=[order.order_code]))
        self.assertContains(response, "Test recipient")
        self.assertEqual(self.client.get(reverse("payos_qr", args=[order.order_code])).headers["Content-Type"], "image/png")

    def test_approved_booking_without_contract_can_pay_and_settle_deposit(self):
        from core.views_dat_phong import payment_state

        DatPhong.objects.filter(pk=self.booking.pk).update(trang_thai="da_duyet")
        self.booking.refresh_from_db()

        self.assertTrue(payment_state(self.booking)["can_pay"])
        order = self.order()
        self.assertEqual(order.state, "pending")
        event = payos_payments.receive_event(self.facts(order))

        self.deposit.refresh_from_db()
        self.assertEqual(event.state, "applied")
        self.assertEqual(self.deposit.trang_thai, "da_xac_nhan")
        self.assertEqual(self.deposit.nguon_xac_nhan, "payos")
        self.assertFalse(HopDong.objects.filter(dat_phong=self.booking).exists())

    def test_approved_booking_with_contract_cannot_create_deposit_qr(self):
        from core.views_dat_phong import payment_state

        DatPhong.objects.filter(pk=self.booking.pk).update(trang_thai="da_duyet")
        HopDong.objects.create(
            dat_phong=self.booking,
            so_hop_dong="PAYOS-BLOCK-DEPOSIT",
            ngay_bat_dau=timezone.localdate(),
            ngay_ket_thuc=timezone.localdate() + timedelta(days=90),
            tien_thue_thang=20000,
            tien_coc=10000,
            trang_thai="nhap",
        )
        self.booking.refresh_from_db()

        self.assertFalse(payment_state(self.booking)["can_pay"])
        with self.assertRaises(ValidationError):
            self.order()

    def test_checkout_script_covers_every_backend_state_and_safe_recheck(self):
        script = Path("static/js/tenant/payos_payment.js").read_text(encoding="utf-8")
        for state in (
            "creating", "pending", "paid", "partial", "expired",
            "cancelled", "refunded", "review", "late_review", "late", "ready",
        ):
            self.assertIn(f'{state}: [', script)
        self.assertIn('data-payos-recheck', Path(
            "templates/core/tenant/payos_payment.html"
        ).read_text(encoding="utf-8"))
        self.assertIn('window.location.reload()', script)

    def test_timeout_keeps_reserved_order_and_disables_duplicate_creation(self):
        self.gateway.create.side_effect = PayOSUnavailable
        with self.assertRaises(PayOSUnavailable):
            self.order()
        self.assertEqual(self.order().state, "creating")
        self.gateway.create.assert_called_once()
        self.assertEqual(PayOSPaymentRequest.objects.count(), 1)

    def test_signed_webhook_is_idempotent_and_cannot_activate_contract(self):
        from payos import PayOS

        order = self.order()
        facts = self.facts(order)
        payload = {"orderCode": facts.order_code, "paymentLinkId": facts.payment_link_id,
                   "accountNumber": facts.account_number, "amount": facts.amount,
                   "reference": facts.reference, "transactionDateTime": facts.transaction_date_time,
                   "currency": "VND", "code": "00", "desc": "TEST", "description": "TEST"}
        with PayOS(client_id="fake-client", api_key="fake-api", checksum_key="fake-checksum") as sdk:
            signature = sdk.crypto.create_signature_from_object(payload, "fake-checksum")
        body = {"code": "00", "desc": "TEST", "success": True, "data": payload, "signature": signature}
        client = Client(enforce_csrf_checks=True)
        invalid = client.post(self.endpoint, json.dumps(body | {"signature": "0" * 64}), content_type="application/json")
        self.assertEqual(invalid.status_code, 400)
        for _ in range(2):
            self.assertEqual(client.post(self.endpoint, json.dumps(body), content_type="application/json").status_code, 200)
        self.deposit.refresh_from_db()
        self.assertEqual(self.deposit.nguon_xac_nhan, "payos")
        self.assertEqual(self.deposit.so_tien_thuc_nhan, order.requested_amount)
        self.assertEqual(PayOSBankEvent.objects.filter(state="applied").count(), 1)
        self.assertEqual(ClaimGiaoDichNganHang.objects.count(), 1)
        self.assertFalse(HopDong.objects.filter(dat_phong=self.booking).exists())
        self.assertFalse(LichSuThanhToan.objects.exists())
        available, payment = _deposit_available(SimpleNamespace(dat_phong=self.booking))
        self.assertEqual((available, payment.pk), (self.deposit.so_tien, self.deposit.pk))

    def test_mismatches_create_review_events_without_recording_money(self):
        order = self.order()
        for changes, reason in (
            ({"order_code": 130}, "unknown_order"),
            ({"payment_link_id": "other-link"}, "link_mismatch"),
            ({"account_number": "00000010"}, "account_mismatch"),
        ):
            with self.subTest(reason=reason):
                event = payos_payments.receive_event(self.facts(order, **changes))
                self.assertEqual(event.reason, reason)
        self.deposit.refresh_from_db()
        self.assertIsNone(self.deposit.so_tien_thuc_nhan)

    def test_amount_and_late_exceptions_stay_in_review(self):
        order = self.order()
        for changes, reason in (
            ({"amount": order.requested_amount - 1}, "underpayment"),
            ({"amount": order.requested_amount + 1}, "overpayment"),
            ({"transaction_date_time": (order.expires_at + timedelta(seconds=1)).isoformat()}, "invalid_timestamp"),
        ):
            PayOSPaymentRequest.objects.filter(pk=order.pk).update(state="pending")
            event = payos_payments.receive_event(self.facts(order, **changes))
            self.assertEqual((event.state, event.reason), ("review", reason))
        self.assertFalse(ClaimGiaoDichNganHang.objects.exists())

    def test_invoice_settles_once_through_existing_history(self):
        invoice = self.invoice()
        order = self.order(invoice)
        facts = self.facts(order)
        self.assertEqual(payos_payments.receive_event(facts).state, "applied")
        self.assertEqual(payos_payments.receive_event(facts).state, "applied")
        invoice.refresh_from_db()
        self.assertEqual(invoice.con_no, 0)
        self.assertEqual(invoice.lich_su_thanh_toan.count(), 1)
        self.assertEqual(LichSuThanhToan.objects.get(hoa_don=invoice).so_tien, order.requested_amount)

    def test_manual_partial_and_excess_invoice_use_shared_ledger(self):
        admin = get_user_model().objects.create_superuser("payos-admin")
        invoice = self.invoice()
        first = self.order(invoice)
        transfer = self.facts(first, amount=5000)
        event = payos_payments.receive_event(transfer)
        with self.assertRaises(ValidationError):
            payos_payments.review_event(event_id=event.pk, actor=self.user, action="apply", note="QA")
        payos_payments.review_event(event_id=event.pk, actor=admin, action="apply", note="Đối soát QA")
        invoice.refresh_from_db()
        self.assertEqual(invoice.con_no, 15000)
        with self.assertRaises(ValidationError):
            self.order(invoice)
        self.gateway.status.return_value = SimpleNamespace(order_code=first.order_code, id=first.link_id,
            amount=first.requested_amount, amount_paid=5000, status="EXPIRED", transactions=[transfer])
        self.assertEqual(payos_payments.refresh_provider_status(first, self.gateway).state, "expired")
        self.client.force_login(self.user)
        checkout = self.client.get(reverse("thanh_toan_hoa_don_cua_toi", args=[invoice.pk]))
        self.assertContains(checkout, "data-payos-auto-start")
        self.assertNotContains(checkout, "Tạo QR payOS")
        self.assertEqual(checkout.context["due"], 15000)
        second = self.order(invoice)
        extra = payos_payments.receive_event(self.facts(second, amount=16000, reference="bank-qa-002"))
        payos_payments.review_event(event_id=extra.pk, actor=admin, action="apply", note="Đối soát QA")
        invoice.refresh_from_db()
        self.assertEqual(invoice.con_no, 0)
        self.assertEqual(DuThuaThanhToanHoaDon.objects.get().so_tien, 1000)

    def test_late_deposit_keeps_actual_amount_without_restoring_hold(self):
        admin = get_user_model().objects.create_superuser("payos-admin")
        order = self.order()
        PayOSPaymentRequest.objects.filter(pk=order.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        event = payos_payments.receive_event(self.facts(order))
        self.assertEqual(event.reason, "late_or_inactive")
        payos_payments.review_event(event_id=event.pk, actor=admin, action="apply", note="Đối soát QA")
        self.deposit.refresh_from_db()
        self.assertEqual(self.deposit.trang_thai, "da_doi_soat_mat_quyen")
        self.assertEqual(self.deposit.so_tien_thuc_nhan, order.requested_amount)
        self.assertFalse(HopDong.objects.exists())

    def test_provider_lookup_recovers_verified_event_or_closes_unpaid_order(self):
        order = self.order()
        self.gateway.status.return_value = SimpleNamespace(order_code=order.order_code, id=order.link_id,
            amount=order.requested_amount, amount_paid=0, status="CANCELLED", transactions=[])
        self.assertEqual(payos_payments.refresh_provider_status(order, self.gateway).state, "cancelled")
        new = self.order()
        self.gateway.status.return_value = SimpleNamespace(order_code=new.order_code, id=new.link_id,
            amount=new.requested_amount, amount_paid=new.requested_amount, status="PAID", transactions=[self.facts(new)])
        self.assertEqual(payos_payments.refresh_provider_status(new, self.gateway).state, "paid")

    def test_old_qr_payment_arriving_after_replacement_stays_in_review(self):
        invoice = self.invoice()
        old = self.order(invoice)
        self.gateway.status.return_value = SimpleNamespace(order_code=old.order_code, id=old.link_id,
            amount=old.requested_amount, amount_paid=0, status="EXPIRED", transactions=[])
        self.assertEqual(payos_payments.refresh_provider_status(old, self.gateway).state, "expired")
        replacement = self.order(invoice)
        self.assertNotEqual(replacement.pk, old.pk)
        stale = payos_payments.receive_event(self.facts(old))
        self.assertEqual((stale.state, stale.reason), ("review", "late_or_inactive"))
        self.assertFalse(LichSuThanhToan.objects.filter(hoa_don=invoice).exists())
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("payos_status", args=[old.order_code])).json()["state"], "late_review")
        applied = payos_payments.receive_event(self.facts(replacement, reference="bank-replacement-002"))
        self.assertEqual(applied.state, "applied")
        self.assertEqual(LichSuThanhToan.objects.filter(hoa_don=invoice).count(), 1)

    def test_admin_cancels_unpaid_request_without_issuing_refund(self):
        admin = get_user_model().objects.create_superuser("qa-admin")
        order = self.order()
        facts = dict(order_code=order.order_code, id=order.link_id, amount=order.requested_amount,
                     amount_paid=0, transactions=[])
        self.gateway.status.return_value = SimpleNamespace(**facts, status="PENDING")
        self.gateway.cancel.return_value = SimpleNamespace(**facts, status="CANCELLED")
        updated = payos_payments.cancel_unpaid_request(order, actor=admin, note="QA", gateway=self.gateway)
        self.assertEqual(updated.state, "cancelled")
        self.assertIsNone(updated.active_slot)
        self.gateway.cancel.assert_called_once_with(order.order_code)
        self.assertFalse(ClaimGiaoDichNganHang.objects.exists())
        self.client.force_login(admin)
        self.assertContains(self.client.get(reverse("payos_bank_history")), "Chưa có giao dịch phù hợp")

    def test_review_order_can_be_recovered_only_after_verified_unpaid_provider_cancel(self):
        admin = get_user_model().objects.create_superuser("qa-review-recovery-admin")
        order = self.order()
        PayOSPaymentRequest.objects.filter(pk=order.pk).update(
            state=PayOSPaymentRequest.State.REVIEW,
            link_id=None,
            account_number="",
            bank_bin="",
            qr_payload="",
        )
        order.refresh_from_db()
        provider_id = f"provider-link-{order.order_code}"
        pending = SimpleNamespace(
            order_code=order.order_code,
            id=provider_id,
            amount=order.requested_amount,
            amount_paid=0,
            status="PENDING",
            transactions=[],
        )
        cancelled = SimpleNamespace(**(vars(pending) | {"status": "CANCELLED"}))
        self.gateway.status.return_value = pending
        self.gateway.cancel.return_value = cancelled

        updated = payos_payments.cancel_unpaid_request(
            order,
            actor=admin,
            note="Provider confirms unpaid review order; cancel for safe retry.",
            gateway=self.gateway,
        )

        self.assertEqual(updated.state, PayOSPaymentRequest.State.CANCELLED)
        self.assertIsNone(updated.active_slot)
        self.assertEqual(updated.link_id, provider_id)
        self.assertEqual(PayOSPaymentRequest.objects.count(), 1)
        self.assertEqual(self.deposit.trang_thai, "chua_thanh_toan")
        self.assertIsNone(self.deposit.so_tien_thuc_nhan)
        self.gateway.status.assert_called_once_with(order.order_code)
        self.gateway.cancel.assert_called_once_with(order.order_code)

        replacement = self.order()
        self.assertNotEqual(replacement.pk, order.pk)
        self.assertEqual(replacement.requested_amount, self.deposit.so_tien)
        self.assertEqual(PayOSPaymentRequest.objects.count(), 2)

    def test_review_order_is_not_cancelled_when_provider_reports_paid_amount(self):
        admin = get_user_model().objects.create_superuser("qa-review-paid-admin")
        order = self.order()
        PayOSPaymentRequest.objects.filter(pk=order.pk).update(state=PayOSPaymentRequest.State.REVIEW)
        order.refresh_from_db()
        self.gateway.status.return_value = SimpleNamespace(
            order_code=order.order_code,
            id=order.link_id,
            amount=order.requested_amount,
            amount_paid=100,
            status="PENDING",
            transactions=[],
        )

        result = payos_payments.cancel_unpaid_request(
            order, actor=admin, note="Must not cancel a paid provider order.", gateway=self.gateway,
        )

        self.assertEqual(result.state, PayOSPaymentRequest.State.REVIEW)
        self.assertEqual(result.active_slot, 1)
        self.gateway.cancel.assert_not_called()
        self.assertIsNone(self.deposit.so_tien_thuc_nhan)

    def test_review_order_with_bank_event_cannot_be_cancelled_for_retry(self):
        admin = get_user_model().objects.create_superuser("qa-review-event-admin")
        order = self.order()
        PayOSPaymentRequest.objects.filter(pk=order.pk).update(state=PayOSPaymentRequest.State.REVIEW)
        order.refresh_from_db()
        PayOSBankEvent.objects.create(
            payment_request=order,
            fingerprint="review-recovery-event",
            order_code=order.order_code,
            link_id=order.link_id,
            bank_reference="REVIEW-RECOVERY",
            amount=order.requested_amount,
        )

        with self.assertRaises(ValidationError):
            payos_payments.cancel_unpaid_request(
                order, actor=admin, note="Event needs manual reconciliation.", gateway=self.gateway,
            )

        self.gateway.status.assert_not_called()
        self.gateway.cancel.assert_not_called()

    def test_admin_can_see_review_recovery_for_an_event_free_deposit(self):
        admin = get_user_model().objects.create_superuser("qa-review-ui-admin")
        order = self.order()
        PayOSPaymentRequest.objects.filter(pk=order.pk).update(
            state=PayOSPaymentRequest.State.REVIEW,
            link_id=None,
        )
        self.client.force_login(admin)

        response = self.client.get(reverse("payos_bank_reconciliation"))

        self.assertContains(response, "Đối soát và hủy QR cọc đang review")
        self.assertContains(response, "Chỉ order còn PENDING và chưa nhận tiền")

    def test_provider_verification_sample_creates_no_event(self):
        data = SimpleNamespace(order_code=123, amount=3000, reference="TF230204212323",
                               payment_link_id="124c33293c43417ab7879e14c8d9eb18",
                               account_number="12345678", description="VQRIO123")
        with patch("core.views_payos.PayOSGateway.verify", return_value=data):
            self.assertEqual(self.client.post(self.endpoint, b"{}", content_type="application/json").status_code, 200)
        self.assertFalse(PayOSBankEvent.objects.exists())

    def test_webhook_does_not_acknowledge_failed_database_write(self):
        order = self.order()
        with (patch("core.views_payos.PayOSGateway.verify", return_value=self.facts(order)),
              patch("core.views_payos.payos_payments.receive_event", side_effect=OperationalError)):
            self.assertEqual(self.client.post(self.endpoint, b"{}", content_type="application/json").status_code, 503)
        self.assertFalse(PayOSBankEvent.objects.exists())

    def test_cross_flow_claim_blocks_same_bank_reference_from_second_ledger(self):
        deposit_order = self.order()
        self.assertEqual(payos_payments.receive_event(self.facts(deposit_order)).state, "applied")
        invoice = self.invoice()
        invoice_order = self.order(invoice)
        event = payos_payments.receive_event(self.facts(invoice_order))
        self.assertEqual(event.reason, "business_or_duplicate")
        self.assertEqual(ClaimGiaoDichNganHang.objects.count(), 1)
        self.assertFalse(LichSuThanhToan.objects.exists())

    def test_owner_scope_admin_and_csrf(self):
        order = self.order()
        status = reverse("payos_status", args=[order.order_code])
        other = get_user_model().objects.create_user("qa-other")
        self.client.force_login(other)
        self.assertEqual(self.client.get(status).status_code, 404)
        staff = get_user_model().objects.create_user("qa-staff", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("payos_bank_history")).status_code, 403)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(status).json()["state"], "pending")
        enforced = Client(enforce_csrf_checks=True)
        enforced.force_login(self.user)
        self.assertEqual(enforced.post(reverse("payos_start", args=["deposit", self.booking.pk])).status_code, 403)

    @override_settings(PAYOS_ENABLED=False)
    def test_checkout_disabled_does_not_publish_legacy_bank_instructions(self):
        self.client.force_login(self.user)
        for kind, pk in (("thanh_toan_coc_cua_toi", self.booking.pk),
                         ("thanh_toan_hoa_don_cua_toi", self.invoice().pk)):
            page = self.client.get(reverse(kind, args=[pk]))
            self.assertContains(page, "QR payOS đang tạm tắt")
            self.assertNotContains(page, "img.vietqr.io")
            self.assertNotContains(page, "Techcombank")
            self.assertContains(page, "Gặp sự cố thanh toán?")

    @skipUnless(os.environ.get("NDT_PAYOS_BROWSER_TESTS") == "1", "Opt-in browser check")
    def test_checkout_browser_qr_lifecycle(self):
        from mimetypes import guess_type
        from urllib.parse import urlsplit

        from django.contrib.staticfiles import finders
        from playwright.sync_api import expect, sync_playwright

        self.client.force_login(self.user)
        def scenario(order, reference):
            checkout = reverse("payos_payment", args=[order.order_code])
            status_url = reverse("payos_status", args=[order.order_code])
            qr_url = reverse("payos_qr", args=[order.order_code])
            html = self.client.get(checkout).content
            png = self.client.get(qr_url).content
            event = payos_payments.receive_event(self.facts(order, reference=reference))
            self.assertEqual(event.state, "applied")
            return checkout, status_url, qr_url, html, png, self.client.get(status_url).content, reference

        deposit_case = scenario(self.order(), "bank-deposit-001")
        invoice_case = scenario(self.order(self.invoice()), "bank-invoice-002")
        viewports = ((1366, 768), (1920, 1080), (390, 844))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            runs = [(case, viewport) for case in (deposit_case, invoice_case) for viewport in viewports]
            for (checkout, status_url, qr_url, html, png, paid_status, reference), (width, height) in runs:
                page = browser.new_page(viewport={"width": width, "height": height})
                errors, failures, polls = [], [], []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
                page.on("requestfailed", lambda request: failures.append(request.url))

                def intercept(route):
                    url = urlsplit(route.request.url)
                    path = url.path
                    if url.hostname != "testserver":
                        failures.append(url.hostname)
                        route.abort()
                    elif path == checkout:
                        route.fulfill(status=200, body=html, content_type="text/html; charset=utf-8")
                    elif path == qr_url:
                        route.fulfill(status=200, body=png, content_type="image/png")
                    elif path == status_url:
                        polls.append(path)
                        route.fulfill(status=200, body=paid_status, content_type="application/json")
                    elif path.startswith("/static/") and (asset := finders.find(path.removeprefix("/static/"))):
                        route.fulfill(status=200, body=Path(asset).read_bytes(), content_type=guess_type(asset)[0])
                    else:
                        route.fulfill(status=204)

                page.route("**/*", intercept)
                page.goto(f"https://testserver{checkout}", wait_until="domcontentloaded")
                qr = page.locator("[data-payos-qr] img")
                expect(qr).to_be_visible()
                if width >= 1366:
                    bounds = page.locator(".payos-support").bounding_box()
                    self.assertLessEqual(bounds["y"] + bounds["height"], height)
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth === document.documentElement.clientWidth"))
                expect(page.locator("[data-payos-payment]")).to_have_attribute("data-state", "paid")
                expect(qr).to_be_hidden()
                expect(page.locator("[data-receipt-reference]")).to_have_text(reference)
                if width == 1366:
                    page.wait_for_timeout(2700)
                self.assertEqual(len(polls), 1)
                self.assertFalse(errors or failures, (errors, failures))
                page.close()
            browser.close()

    @override_settings(PAYOS_ENABLED=False)
    def test_disabled_blocks_network_and_intake(self):
        with self.assertRaises(PayOSUnavailable):
            self.order()
        self.gateway.create.assert_not_called()
        self.assertEqual(self.client.post(self.endpoint).status_code, 404)

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    @override_settings(DEBUG=True)
    def test_deposit_ocr_stays_pending_even_when_debug(self, read_receipt):
        tien_coc.report_paid(actor=self.user, payment_id=self.deposit.pk)
        evidence = ChungTuThanhToan.objects.create(giao_dich_coc=self.deposit, nguoi_tai_len=self.user,
            ma_doi_chieu=self.deposit.ma_tham_chieu)
        read_receipt.return_value = ReceiptFacts(int(self.deposit.so_tien), self.deposit.noi_dung_chuyen_khoan,
                                                 "test-ocr-reference", True)
        ocr.assess_and_confirm_deposit(actor=self.user, payment_id=self.deposit.pk, evidence_id=evidence.pk,
                                       uploaded=BytesIO(b"fake-ocr"))
        self.deposit.refresh_from_db()
        self.assertEqual(self.deposit.trang_thai, "cho_xac_nhan")
        self.assertIsNone(self.deposit.so_tien_thuc_nhan)
        self.assertFalse(ClaimGiaoDichNganHang.objects.exists())

    @patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt")
    @override_settings(DEBUG=True)
    def test_invoice_ocr_stays_pending_even_when_debug(self, read_receipt):
        invoice = self.invoice()
        evidence = ChungTuThanhToan.objects.create(hoa_don=invoice, nguoi_tai_len=self.user,
            so_lan=1, ma_doi_chieu=ocr.payment_reference(invoice))
        read_receipt.return_value = ReceiptFacts(int(invoice.con_no), ocr.payment_reference(invoice),
                                                 "test-ocr-invoice", True)
        result = ocr.assess_and_settle(invoice=invoice, evidence=evidence, uploaded=BytesIO(b"fake-ocr"))
        invoice.refresh_from_db()
        self.assertEqual(result, "reference_review_pending")
        self.assertEqual(invoice.trang_thai, "cho_xac_nhan")
        self.assertFalse(LichSuThanhToan.objects.exists())

    @skipUnlessDBFeature("has_select_for_update")
    def test_parallel_webhook_creates_only_one_claim(self):
        order = self.order()
        barrier = threading.Barrier(2, timeout=8)
        results = []

        def worker():
            close_old_connections()
            try:
                barrier.wait()
                results.append(payos_payments.receive_event(facts).state)
            except Exception as exc:
                results.append(type(exc).__name__)
            finally:
                close_old_connections()

        facts = self.facts(order)
        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(12)
        self.assertEqual(results, ["applied", "applied"])
        self.assertEqual(ClaimGiaoDichNganHang.objects.count(), 1)


    def _enable_vietqr_test(self):
        mode = patch.dict(
            os.environ,
            {"PAYOS_VIRTUAL_ACCOUNT_MODE": "true"}
        )
        mode.start()
        self.addCleanup(mode.stop)

        def virtual_link(*, order, path):
            result = self.provider_link(order=order, path=path)
            result.account_number = "VQRTEST123456"
            result.bin = "970422"
            return result

        self.gateway.create.side_effect = virtual_link

    def _post_vietqr_webhook(self, order, **changes):
        from payos import PayOS

        payload = {
            "orderCode": order.order_code,
            "paymentLinkId": order.link_id,
            "accountNumber": "100000001",
            "amount": order.requested_amount,
            "reference": "vietqr-qa-001",
            "transactionDateTime": timezone.now().isoformat(),
            "currency": "VND",
            "code": "00",
            "desc": "TEST",
            "description": "TEST",
        }

        payload.update(changes)

        with PayOS(
            client_id="fake-client",
            api_key="fake-api",
            checksum_key="fake-checksum"
        ) as sdk:
            signature = sdk.crypto.create_signature_from_object(
                payload, "fake-checksum"
            )

        body = {
            "code": "00",
            "desc": "TEST",
            "success": True,
            "data": payload,
            "signature": signature,
        }

        client = Client(enforce_csrf_checks=True)

        response = client.post(
            self.endpoint,
            json.dumps(body),
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)

        return body

    def test_vietqr_deposit_signed_webhook(self):
        self._enable_vietqr_test()

        order = self.order()

        self.assertEqual(order.state, "pending")
        self.assertEqual(order.account_number, "VQRTEST123456")

        body = self._post_vietqr_webhook(order)

        self.client.post(
            self.endpoint,
            json.dumps(body),
            content_type="application/json"
        )

        self.deposit.refresh_from_db()
        order.refresh_from_db()

        self.assertEqual(order.state, "paid")
        self.assertIsNone(order.active_slot)
        self.assertEqual(self.deposit.trang_thai, "da_xac_nhan")
        self.assertEqual(
            self.deposit.so_tien_thuc_nhan,
            order.requested_amount
        )
        self.assertEqual(self.deposit.nguon_xac_nhan, "payos")
        self.assertEqual(
            PayOSBankEvent.objects.filter(state="applied").count(), 1
        )
        self.assertEqual(ClaimGiaoDichNganHang.objects.count(), 1)
        self.assertFalse(HopDong.objects.exists())

    def test_vietqr_invoice_signed_webhook(self):
        self._enable_vietqr_test()

        invoice = self.invoice()
        order = self.order(invoice)

        self.assertEqual(order.state, "pending")

        body = self._post_vietqr_webhook(
            order,
            reference="vietqr-invoice-001"
        )

        self.client.post(
            self.endpoint,
            json.dumps(body),
            content_type="application/json"
        )

        invoice.refresh_from_db()
        order.refresh_from_db()

        self.assertEqual(order.state, "paid")
        self.assertEqual(invoice.con_no, 0)
        self.assertEqual(invoice.lich_su_thanh_toan.count(), 1)
        self.assertEqual(ClaimGiaoDichNganHang.objects.count(), 1)

    def test_vietqr_wrong_base_account(self):
        self._enable_vietqr_test()

        order = self.order()

        self._post_vietqr_webhook(
            order,
            accountNumber="999999999"
        )

        event = PayOSBankEvent.objects.get()

        self.assertEqual(event.reason, "account_mismatch")
        self.assertEqual(event.state, "review")
        self.assertFalse(ClaimGiaoDichNganHang.objects.exists())

        self.deposit.refresh_from_db()
        self.assertIsNone(self.deposit.so_tien_thuc_nhan)

    def test_vietqr_conflicting_virtual_account(self):
        self._enable_vietqr_test()

        order = self.order()

        self._post_vietqr_webhook(
            order,
            accountNumber=order.account_number,
            virtualAccountNumber="VQRWRONG123456"
        )

        event = PayOSBankEvent.objects.get()

        self.assertEqual(event.reason, "account_mismatch")
        self.assertEqual(event.state, "review")
        self.assertFalse(ClaimGiaoDichNganHang.objects.exists())

    def test_vietqr_disabled_rejects_virtual_account(self):
        self._enable_vietqr_test()

        with patch.dict(
            os.environ,
            {"PAYOS_VIRTUAL_ACCOUNT_MODE": "false"}
        ):
            order = self.order()

        self.assertEqual(order.state, "review")
        self.assertFalse(order.qr_payload)
        self.assertFalse(ClaimGiaoDichNganHang.objects.exists())

    def test_vietqr_wrong_bank_bin(self):
        self._enable_vietqr_test()

        def wrong_link(*, order, path):
            result = self.provider_link(order=order, path=path)
            result.account_number = "VQRTEST123456"
            result.bin = "999999"
            return result

        self.gateway.create.side_effect = wrong_link

        order = self.order()

        self.assertEqual(order.state, "review")
        self.assertFalse(order.qr_payload)

    def test_vietqr_provider_lookup_settles_payment(self):
        self._enable_vietqr_test()

        order = self.order()

        facts = self.facts(
            order,
            account_number="100000001",
            virtual_account_number=None
        )

        self.gateway.status.return_value = SimpleNamespace(
            order_code=order.order_code,
            id=order.link_id,
            amount=order.requested_amount,
            amount_paid=order.requested_amount,
            status="PAID",
            transactions=[facts]
        )

        updated = payos_payments.refresh_provider_status(
            order, self.gateway
        )

        self.assertEqual(updated.state, "paid")
        self.assertEqual(ClaimGiaoDichNganHang.objects.count(), 1)

        self.deposit.refresh_from_db()

        self.assertEqual(
            self.deposit.so_tien_thuc_nhan,
            order.requested_amount
        )

    def test_vietqr_provider_lookup_rejects_wrong_virtual(self):
        self._enable_vietqr_test()

        order = self.order()

        facts = self.facts(
            order,
            account_number="100000001",
            virtual_account_number="VQRWRONG123456"
        )

        self.gateway.status.return_value = SimpleNamespace(
            order_code=order.order_code,
            id=order.link_id,
            amount=order.requested_amount,
            amount_paid=order.requested_amount,
            status="PAID",
            transactions=[facts]
        )

        updated = payos_payments.refresh_provider_status(
            order, self.gateway
        )

        self.assertEqual(updated.state, "review")
        self.assertEqual(
            PayOSBankEvent.objects.get().reason,
            "account_mismatch"
        )
        self.assertFalse(ClaimGiaoDichNganHang.objects.exists())


    def test_phase03_missing_link_intake(self):

        order = self.order()

        facts = self.facts(
            order,
            reference="INTEGRATION-MISSING-LINK-001",
        )

        status = _phase03_provider_status(order, [facts])

        order.state = "creating"
        order.link_id = None
        order.active_slot = 1
        order.save(
            update_fields=[
                "state", "link_id", "active_slot"
            ]
        )

        before_claims = ClaimGiaoDichNganHang.objects.count()

        payos_payments._store_provider_status(order, status)

        order.refresh_from_db()

        event = PayOSBankEvent.objects.get(
            payment_request=order,
            bank_reference=facts.reference,
        )

        self.assertEqual(event.state, "review")
        self.assertEqual(event.reason, "link_mismatch")
        self.assertIsNone(event.claim_id)

        self.assertEqual(order.state, "review")
        self.assertEqual(order.active_slot, 1)
        self.assertIsNone(order.link_id)

        self.assertEqual(
            ClaimGiaoDichNganHang.objects.count(),
            before_claims,
        )

        payos_payments._store_provider_status(order, status)

        self.assertEqual(
            order.bank_events.count(), 1
        )

        print("Missing link event persisted: PASS")
        print("Missing link duplicate prevented: PASS")

    def test_phase03_paid_additional_deposit(self):

        order = self.order()

        first = self.facts(
            order,
            reference="INTEGRATION-DEPOSIT-FIRST-001",
        )

        original_event = payos_payments.receive_event(first)

        self.assertEqual(original_event.state, "applied")

        order.refresh_from_db()

        self.assertEqual(order.state, "paid")

        deposit = order.deposit
        deposit.refresh_from_db()

        original_amount = deposit.so_tien_thuc_nhan
        original_state = deposit.trang_thai

        original_reference = (
            deposit.ma_giao_dich_ngan_hang_xac_nhan_chuan
        )

        before_claims = ClaimGiaoDichNganHang.objects.count()

        extra = self.facts(
            order,
            reference="INTEGRATION-DEPOSIT-EXTRA-002",
        )

        extra_values = {
            name: getattr(extra, name)
            for name in (
                "order_code",
                "payment_link_id",
                "reference",
                "account_number",
                "currency",
                "code",
                "transaction_date_time",
            )
        }

        extra_values["amount"] = 1000
        extra_values["virtual_account_number"] = getattr(
            extra, "virtual_account_number", None
        )

        extra = SimpleNamespace(**extra_values)

        status = _phase03_provider_status(
            order,
            [first, extra],
        )

        payos_payments._store_provider_status(order, status)
        payos_payments._store_provider_status(order, status)

        order.refresh_from_db()
        deposit.refresh_from_db()

        event = PayOSBankEvent.objects.get(
            payment_request=order,
            bank_reference=extra.reference,
        )

        self.assertEqual(event.amount, 1000)
        self.assertEqual(event.state, "review")
        self.assertIsNone(event.claim_id)

        self.assertEqual(order.state, "paid")
        self.assertIsNone(order.active_slot)

        self.assertEqual(
            deposit.so_tien_thuc_nhan,
            original_amount,
        )

        self.assertEqual(
            deposit.trang_thai,
            original_state,
        )

        self.assertEqual(
            deposit.ma_giao_dich_ngan_hang_xac_nhan_chuan,
            original_reference,
        )

        self.assertEqual(order.bank_events.count(), 2)

        self.assertEqual(
            ClaimGiaoDichNganHang.objects.count(),
            before_claims,
        )

        print("Additional deposit event persisted: PASS")
        print("Additional duplicate prevented: PASS")
        print("Original deposit amount preserved: PASS")
        print("Original deposit reference preserved: PASS")
        print("Paid state and active slot preserved: PASS")



from types import SimpleNamespace
from core.models import PayOSBankEvent, ClaimGiaoDichNganHang


def _phase03_provider_status(order, facts, status="PAID"):

    transactions = [
        SimpleNamespace(
            amount=item.amount,
            reference=item.reference,
            account_number=item.account_number,
            virtual_account_number=getattr(
                item, "virtual_account_number", None
            ),
            transaction_date_time=item.transaction_date_time,
        )
        for item in facts
    ]

    return SimpleNamespace(
        order_code=order.order_code,
        id=order.link_id or "synthetic-recovery-link",
        amount=order.requested_amount,
        amount_paid=sum(item.amount for item in facts),
        status=status,
        transactions=transactions,
    )
