"""Focused safety coverage for the final booking-deposit settlement record."""
import threading
from io import BytesIO

from PIL import Image
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections
from django.test import TransactionTestCase, skipUnlessDBFeature

from core.dich_vu.tien_coc import confirm_deposit, report_paid, record_deposit_refund
from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import ChungTuThanhToan, QuyetToanCocDatPhong


def evidence_upload(name):
    payload = BytesIO()
    Image.new("RGB", (2, 2), "white").save(payload, format="PNG")
    return SimpleUploadedFile(name, payload.getvalue(), content_type="image/png")


class DepositSettlementTests(Phase5BookingFixture):
    def refundable_payment(self):
        booking, payment = self.new_booking()
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction='SETTLEMENT-TEST')
        payment.refresh_from_db()
        evidence = ChungTuThanhToan.objects.create(
            giao_dich_coc=payment, nguoi_tai_len=self.user,
            anh=evidence_upload('settlement.png'), mime_type='image/png',
            ma_doi_chieu=payment.ma_tham_chieu,
        )
        confirm_deposit(actor=self.admin, payment_id=payment.pk, actual_amount=payment.so_tien - 1,
                        actual_received_at=payment.thoi_diem_user_bao_da_thanh_toan,
                        confirmed_bank_reference='SETTLEMENT-RECEIVER')
        payment.refresh_from_db()
        return booking, payment, evidence

    def settle(self, payment):
        return record_deposit_refund(actor=self.admin, payment_id=payment.pk, scope='toan_bo',
                                     refund_reference='REFUND-TEST', reason='Da xu ly ben ngoai')

    def test_non_admin_unconfirmed_and_live_lifecycle_are_denied(self):
        unconfirmed_booking, unconfirmed_payment = self.new_booking()
        unconfirmed_booking.trang_thai = 'da_huy'; unconfirmed_booking.save(update_fields=['trang_thai'])
        with self.assertRaises(ValidationError):
            self.settle(unconfirmed_payment)
        booking, payment, _evidence = self.refundable_payment()
        with self.assertRaises(PermissionDenied):
            record_deposit_refund(actor=self.user, payment_id=payment.pk, scope='toan_bo', refund_reference='NO', reason='No')

    def test_refund_is_final_and_preserves_receipt_and_evidence(self):
        _booking, payment, evidence = self.refundable_payment()
        before = (payment.so_tien, payment.so_tien_thuc_nhan, payment.nguoi_xac_nhan_id, payment.thoi_diem_admin_xac_nhan)
        settlement = self.settle(payment)
        payment.refresh_from_db(); evidence.refresh_from_db()
        self.assertEqual(settlement.ket_qua, 'hoan_tien')
        self.assertEqual(payment.trang_thai, 'da_hoan_tien')
        self.assertEqual((payment.so_tien, payment.so_tien_thuc_nhan, payment.nguoi_xac_nhan_id, payment.thoi_diem_admin_xac_nhan), before)
        self.assertEqual(evidence.giao_dich_coc_id, payment.pk)
        self.assertEqual(self.settle(payment).pk, settlement.pk)

    def test_retained_never_marks_the_receipt_refunded(self):
        _booking, payment, _evidence = self.refundable_payment()
        with self.assertRaises(ValidationError):
            record_deposit_refund(actor=self.admin, payment_id=payment.pk, scope='phan_du', refund_reference='BAD', reason='No')
        payment.refresh_from_db()
        self.assertEqual(payment.trang_thai, 'da_doi_soat_thieu')

    def test_settlement_amount_must_be_positive_and_within_received_amount(self):
        _booking, payment, _evidence = self.refundable_payment()
        for ref, reason in (('', 'reason'), ('REF', '')):
            with self.subTest(ref=ref), self.assertRaises(ValidationError):
                record_deposit_refund(actor=self.admin, payment_id=payment.pk, scope='toan_bo', refund_reference=ref, reason=reason)
        self.assertFalse(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment).exists())


@skipUnlessDBFeature('has_select_for_update')
class DepositSettlementConcurrencyTests(TransactionTestCase):
    def setUp(self):
        BusinessFixture.setUpTestData.__func__(type(self))
        from core.dich_vu.dat_phong import create_booking
        from core.dich_vu.tien_coc import get_or_create_deposit
        booking = create_booking(actor=self.user, room_id=self.room.pk, checkin=self.today, months=3, accept_terms=True)
        payment = get_or_create_deposit(actor=self.user, booking_id=booking.pk)
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction='SETTLEMENT-RACE')
        payment.refresh_from_db()
        ChungTuThanhToan.objects.create(giao_dich_coc=payment, nguoi_tai_len=self.user,
            anh=evidence_upload('settlement-race.png'), mime_type='image/png', ma_doi_chieu=payment.ma_tham_chieu)
        confirm_deposit(actor=self.admin, payment_id=payment.pk, actual_amount=payment.so_tien - 1,
                        actual_received_at=payment.thoi_diem_user_bao_da_thanh_toan,
                        confirmed_bank_reference='RACE-RECEIVER')
        self.payment_id = payment.pk

    def test_concurrent_settlement_creates_at_most_one_record(self):
        barrier, outcomes, outcome_lock = threading.Barrier(2, timeout=10), [], threading.Lock()

        def worker(outcome):
            close_old_connections()
            try:
                barrier.wait()
                actor = type(self.admin).objects.get(pk=self.admin.pk)
                record_deposit_refund(actor=actor, payment_id=self.payment_id, scope='toan_bo', refund_reference='RACE-REF', reason='Race')
                result = 'ok'
            except ValidationError:
                result = 'blocked'
            finally:
                close_old_connections()
            with outcome_lock:
                outcomes.append(result)

        threads = [threading.Thread(target=worker, args=(outcome,)) for outcome in ('one', 'two')]
        for thread in threads: thread.start()
        for thread in threads: thread.join(timeout=15)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        # The same stable refund target/reference is deliberately idempotent.
        self.assertEqual(sorted(outcomes), ['ok', 'ok'])
        self.assertEqual(QuyetToanCocDatPhong.objects.filter(giao_dich_coc_id=self.payment_id).count(), 1)
