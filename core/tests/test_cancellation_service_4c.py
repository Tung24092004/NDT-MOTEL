"""Focused Stage 4C.2 service-core coverage (isolated test database only)."""
import threading
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import close_old_connections
from django.test import TransactionTestCase, skipUnlessDBFeature
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.utils import timezone

from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture
from core.models import (ChungTuThanhToan, Phong, QuyetDinhTaiChinhHuyDatPhong,
    QuyetToanCocDatPhong, YeuCauHuyDatPhong)
from core.dich_vu.huy_dat_phong import (
    record_booking_cancellation_disposition,
    request_or_cancel_booking,
    resolve_non_money_cancellation_request,
    terminalize_booking,
)
from core.dich_vu.tien_coc import confirm_deposit, report_paid, reject_deposit
from core.dich_vu.tien_coc import record_deposit_refund
from core.dich_vu.hop_dong import create_draft_contract, reject_booking
from core.dich_vu.hop_dong import send_contract_for_tenant_confirmation, respond_to_contract_review
from core.dich_vu.dat_phong import room_has_hold
from core.dich_vu.dat_phong import create_booking
from core.dich_vu.tien_coc import get_or_create_deposit
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture


class CancellationServiceTests(Phase5BookingFixture):
    def confirmed_request(self, *, actual=None, rate=None):
        booking, payment = self.new_booking()
        if rate is not None:
            booking.ty_le_hoan_coc_snapshot = rate
            booking.save(update_fields=['ty_le_hoan_coc_snapshot'])
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction=f'CONF-{payment.pk}')
        ChungTuThanhToan.objects.create(giao_dich_coc=payment, nguoi_tai_len=self.user,
            anh='payment_evidence/4c-edge.png', mime_type='image/png', ma_doi_chieu=payment.ma_tham_chieu)
        confirm_deposit(actor=self.admin, payment_id=payment.pk,
            actual_amount=actual or payment.so_tien, actual_received_at=timezone.now(),
            confirmed_bank_reference=f'CONF-EDGE-{payment.pk}')
        return booking, payment, request_or_cancel_booking(actor=self.user, booking_id=booking.pk, reason='Can huy')

    def test_unpaid_cancellation_is_immediate_and_creates_no_request(self):
        booking, payment = self.new_booking()
        result = request_or_cancel_booking(actor=self.user, booking_id=booking.pk, reason='Khong con nhu cau')
        self.assertEqual(result.pk, booking.pk)
        booking.refresh_from_db(); payment.refresh_from_db()
        self.assertEqual(booking.trang_thai, 'da_huy')
        self.assertEqual(payment.trang_thai, 'da_huy')
        self.assertFalse(YeuCauHuyDatPhong.objects.filter(dat_phong=booking).exists())

    def test_pending_claim_creates_one_idempotent_request_then_admin_can_close_after_rejection(self):
        booking, payment = self.new_booking()
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction='PENDING-4C')
        first = request_or_cancel_booking(actor=self.user, booking_id=booking.pk, reason='Xin huy')
        second = request_or_cancel_booking(actor=self.user, booking_id=booking.pk, reason='Xin huy lai')
        self.assertEqual(first.pk, second.pk)
        payment.trang_thai = 'tu_choi'; payment.ly_do_tu_choi = 'Khong co giao dich'
        payment.save()
        result = resolve_non_money_cancellation_request(
            actor=self.admin, request_id=first.pk, approve=True, decision_reason='Da bac bo claim tien coc.'
        )
        self.assertEqual(result.trang_thai, 'da_huy')
        first.refresh_from_db()
        self.assertEqual(first.trang_thai, 'da_duyet')

    def test_confirmed_money_requires_disposition_before_terminalization(self):
        booking, payment = self.new_booking()
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction='CONFIRMED-4C')
        ChungTuThanhToan.objects.create(
            giao_dich_coc=payment, nguoi_tai_len=self.user, anh='payment_evidence/4c.png',
            mime_type='image/png', ma_doi_chieu=payment.ma_tham_chieu,
        )
        confirm_deposit(actor=self.admin, payment_id=payment.pk, actual_amount=payment.so_tien,
            actual_received_at=timezone.now(), confirmed_bank_reference='CONFIRMED-4C-REF')
        request = request_or_cancel_booking(actor=self.user, booking_id=booking.pk, reason='Can huy sau doi soat')
        with self.assertRaises(ValidationError):
            terminalize_booking(actor=self.user, booking_id=booking.pk, reason='Can huy',
                origin='tenant_cancel', request_id=request.pk)
        decision = record_booking_cancellation_disposition(actor=self.admin, request_id=request.pk,
            policy='hoan_100', decision_reason='Hoan theo quyet dinh Admin.', refund_reference='REFUND-4C-001')
        self.assertEqual(decision.so_tien_hoan, payment.so_tien)
        result = terminalize_booking(actor=self.user, booking_id=booking.pk, reason='Can huy',
            origin='tenant_cancel', request_id=request.pk)
        self.assertEqual(result.trang_thai, 'da_huy')

    def test_snapshot_policy_rounds_half_up_and_ignores_current_configuration(self):
        booking, payment = self.new_booking()
        # Make the authoritative booking snapshot non-integral at 33.33%;
        # payment validation intentionally follows that snapshot.
        type(booking).objects.filter(pk=booking.pk).update(tien_coc_du_kien=Decimal('101'))
        booking.refresh_from_db()
        payment.refresh_from_db()
        payment.so_tien = Decimal('101'); payment.save()
        booking.ty_le_hoan_coc_snapshot = Decimal('33.33'); booking.save(update_fields=['ty_le_hoan_coc_snapshot'])
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction='ROUNDING-4C')
        ChungTuThanhToan.objects.create(giao_dich_coc=payment, nguoi_tai_len=self.user,
            anh='payment_evidence/round.png', mime_type='image/png', ma_doi_chieu=payment.ma_tham_chieu)
        confirm_deposit(actor=self.admin, payment_id=payment.pk, actual_amount=101,
            actual_received_at=timezone.now(), confirmed_bank_reference='ROUNDING-4C-REF')
        request = request_or_cancel_booking(actor=self.user, booking_id=booking.pk, reason='Snapshot')
        decision = record_booking_cancellation_disposition(actor=self.admin, request_id=request.pk,
            policy='hoan_theo_dieu_khoan', decision_reason='Snapshot', refund_reference=' refund-round ')
        self.assertEqual(decision.ty_le_ap_dung, Decimal('33.33'))
        self.assertEqual(decision.so_tien_hoan, Decimal('34'))
        self.assertEqual(decision.so_tien_giu_lai, Decimal('67'))
        self.assertEqual(decision.ma_giao_dich_hoan_tien, 'REFUND-ROUND')

    def test_zero_refund_and_reference_rules(self):
        _, payment, request = self.confirmed_request()
        with self.assertRaises(ValidationError):
            record_booking_cancellation_disposition(actor=self.admin, request_id=request.pk,
                policy='hoan_100', decision_reason='Missing reference')
        decision = record_booking_cancellation_disposition(actor=self.admin, request_id=request.pk,
            policy='khong_hoan', decision_reason='No refund')
        self.assertEqual(decision.so_tien_hoan, 0)
        self.assertEqual(decision.so_tien_giu_lai, payment.so_tien)
        self.assertIsNone(decision.ma_giao_dich_hoan_tien)

    def test_overpayment_requires_exact_excess_settlement_and_keeps_expected_base(self):
        booking, payment, request = self.confirmed_request(actual=Decimal('500123'))
        with self.assertRaises(ValidationError):
            record_booking_cancellation_disposition(actor=self.admin, request_id=request.pk,
                policy='hoan_100', decision_reason='Need excess', refund_reference='CANCEL-OVER')
        excess = record_deposit_refund(actor=self.admin, payment_id=payment.pk, scope='phan_du',
            refund_reference='EXCESS-4C', reason='Excess')
        decision = record_booking_cancellation_disposition(actor=self.admin, request_id=request.pk,
            policy='hoan_100', decision_reason='Excess settled', refund_reference='CANCEL-OVER')
        self.assertEqual(excess.so_tien, Decimal('123'))
        self.assertEqual(decision.so_tien_co_so, payment.so_tien)
        self.assertEqual(decision.so_tien_hoan, payment.so_tien)
        self.assertEqual(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment, pham_vi='phan_du').count(), 1)

    def test_permissions_and_contract_handoff_are_fail_closed(self):
        booking, _, request = self.confirmed_request()
        with self.assertRaises(PermissionDenied):
            record_booking_cancellation_disposition(actor=self.user, request_id=request.pk,
                policy='khong_hoan', decision_reason='No')
        self.user.is_staff = True; self.user.save(update_fields=['is_staff'])
        with self.assertRaises(PermissionDenied):
            record_booking_cancellation_disposition(actor=self.user, request_id=request.pk,
                policy='khong_hoan', decision_reason='Self')
        with self.assertRaises(ValidationError):
            create_draft_contract(actor=self.admin, booking_id=booking.pk)
        with self.assertRaises(ValidationError):
            reject_booking(actor=self.admin, booking_id=booking.pk, reason='Legacy blocked')

    def _reconciled_request(self, *, lost=False):
        booking, payment = self.new_booking()
        if lost:
            type(booking).objects.filter(pk=booking.pk).update(han_thanh_toan_coc=timezone.now()-timedelta(minutes=1))
            report_paid(actor=self.user, payment_id=payment.pk, bank_transaction='LOST-4C', allow_late_report=True)
        else:
            report_paid(actor=self.user, payment_id=payment.pk, bank_transaction='SHORT-4C')
        payment.refresh_from_db(); booking.refresh_from_db()
        ChungTuThanhToan.objects.create(giao_dich_coc=payment, nguoi_tai_len=self.user,
            anh='payment_evidence/reconcile-4c.png', mime_type='image/png', ma_doi_chieu=payment.ma_tham_chieu)
        confirm_deposit(actor=self.admin, payment_id=payment.pk,
            actual_amount=payment.so_tien-Decimal('1'), actual_received_at=timezone.now(),
            confirmed_bank_reference=f'RECON-4C-{payment.pk}')
        payment.refresh_from_db()
        return booking, payment, request_or_cancel_booking(actor=self.user, booking_id=booking.pk, reason='Recover money first')

    def test_underpayment_full_refund_is_linked_before_cancellation(self):
        booking, payment, request = self._reconciled_request()
        self.assertEqual(payment.trang_thai, 'da_doi_soat_thieu')
        with self.assertRaises(ValidationError): record_booking_cancellation_disposition(actor=self.admin, request_id=request.pk, policy='khong_hoan', decision_reason='No')
        with self.assertRaises(ValidationError): terminalize_booking(actor=self.user, booking_id=booking.pk, reason='No', origin='tenant_cancel', request_id=request.pk)
        settlement = record_deposit_refund(actor=self.admin, payment_id=payment.pk, scope='toan_bo', refund_reference='SHORT-REFUND', reason='Short', cancellation_request_id=request.pk)
        self.assertEqual((settlement.so_tien, settlement.yeu_cau_huy_id), (payment.so_tien_thuc_nhan, request.pk))
        result = resolve_non_money_cancellation_request(actor=self.admin, request_id=request.pk, approve=True, decision_reason='Refunded')
        self.assertEqual(result.trang_thai, 'da_huy')
        self.assertFalse(QuyetDinhTaiChinhHuyDatPhong.objects.filter(yeu_cau_huy=request).exists())
        with self.assertRaises(ValidationError): record_deposit_refund(actor=self.admin, payment_id=payment.pk, scope='toan_bo', refund_reference='AGAIN', reason='Again', cancellation_request_id=request.pk)

    def test_lost_entitlement_refund_does_not_restore_hold(self):
        booking, payment, request = self._reconciled_request(lost=True)
        booking.refresh_from_db(); self.room.refresh_from_db()
        self.assertEqual(payment.trang_thai, 'da_doi_soat_mat_quyen')
        self.assertFalse(room_has_hold(self.room))
        deadline = booking.han_thanh_toan_coc
        with self.assertRaises(ValidationError): record_booking_cancellation_disposition(actor=self.admin, request_id=request.pk, policy='khong_hoan', decision_reason='No')
        settlement = record_deposit_refund(actor=self.admin, payment_id=payment.pk, scope='toan_bo', refund_reference='LOST-REFUND', reason='Lost', cancellation_request_id=request.pk)
        self.assertEqual(settlement.yeu_cau_huy_id, request.pk)
        resolve_non_money_cancellation_request(actor=self.admin, request_id=request.pk, approve=True, decision_reason='Refunded')
        booking.refresh_from_db(); self.room.refresh_from_db()
        self.assertEqual(booking.han_thanh_toan_coc, deadline)
        self.assertEqual(booking.trang_thai, 'da_huy'); self.assertFalse(room_has_hold(self.room))

    def test_conflicting_disposition_cannot_replace_history(self):
        _, _, request = self.confirmed_request()
        first = record_booking_cancellation_disposition(actor=self.admin, request_id=request.pk, policy='hoan_100', decision_reason='First', refund_reference='FIRST-REF')
        before = (first.chinh_sach, first.so_tien_hoan, first.so_tien_giu_lai, first.ma_giao_dich_hoan_tien)
        with self.assertRaises(ValidationError): record_booking_cancellation_disposition(actor=self.admin, request_id=request.pk, policy='khong_hoan', decision_reason='Conflict')
        first.refresh_from_db(); self.assertEqual((first.chinh_sach, first.so_tien_hoan, first.so_tien_giu_lai, first.ma_giao_dich_hoan_tien), before)
        self.assertEqual(QuyetDinhTaiChinhHuyDatPhong.objects.filter(yeu_cau_huy=request).count(), 1)

    def test_accepted_contract_blocks_booking_cancellation(self):
        for active in (False,):
            with self.subTest(active=active):
                booking, payment = self.new_booking()
                report_paid(actor=self.user, payment_id=payment.pk, bank_transaction=f'CONTRACT-{active}')
                ChungTuThanhToan.objects.create(giao_dich_coc=payment, nguoi_tai_len=self.user,
                    anh='payment_evidence/contract-boundary.png', mime_type='image/png', ma_doi_chieu=payment.ma_tham_chieu)
                confirm_deposit(actor=self.admin, payment_id=payment.pk, actual_amount=payment.so_tien,
                    actual_received_at=timezone.now(), confirmed_bank_reference=f'CONTRACT-B-{payment.pk}')
                contract, _ = create_draft_contract(actor=self.admin, booking_id=booking.pk)
                if active:
                    contract.trang_thai = 'dang_hieu_luc'; contract.save(update_fields=['trang_thai'])
                else:
                    version, _ = send_contract_for_tenant_confirmation(actor=self.admin, contract_id=contract.pk)
                    self.user.set_password('contract-boundary'); self.user.save(update_fields=['password'])
                    respond_to_contract_review(actor=self.user, contract_id=contract.pk, version_id=version.pk,
                        version_hash=version.ma_bam_sha256, action='chap_thuan', password='contract-boundary')
                payment.refresh_from_db(); contract.refresh_from_db()
                before = (payment.trang_thai, contract.trang_thai)
                with self.assertRaises(ValidationError): request_or_cancel_booking(actor=self.user, booking_id=booking.pk, reason='Blocked')
                booking.refresh_from_db(); payment.refresh_from_db(); contract.refresh_from_db()
                self.assertNotEqual(booking.trang_thai, 'da_huy')
                self.assertEqual((payment.trang_thai, contract.trang_thai), before)

    def test_active_contract_blocks_booking_cancellation_without_side_effects(self):
        """Use a separate room so accepted-contract state cannot affect this proof."""
        room = Phong.objects.create(co_so=self.facility, so_phong='ACTIVE-4C',
            gia_thue=self.room.gia_thue, tien_coc_mac_dinh=self.room.tien_coc_mac_dinh,
            dien_tich=self.room.dien_tich, so_nguoi_toi_da=self.room.so_nguoi_toi_da)
        booking = create_booking(actor=self.user, room_id=room.pk, checkin=self.today,
            months=3, people=1, companions=[], accept_terms=True)
        payment = get_or_create_deposit(actor=self.user, booking_id=booking.pk)
        report_paid(actor=self.user, payment_id=payment.pk, bank_transaction='ACTIVE-CONTRACT')
        ChungTuThanhToan.objects.create(giao_dich_coc=payment, nguoi_tai_len=self.user,
            anh='payment_evidence/active-contract.png', mime_type='image/png', ma_doi_chieu=payment.ma_tham_chieu)
        confirm_deposit(actor=self.admin, payment_id=payment.pk, actual_amount=payment.so_tien,
            actual_received_at=timezone.now(), confirmed_bank_reference='ACTIVE-CONTRACT-REF')
        contract, _ = create_draft_contract(actor=self.admin, booking_id=booking.pk)
        contract.trang_thai = 'dang_hieu_luc'; contract.save(update_fields=['trang_thai'])
        room.dong_bo_trang_thai(); room.refresh_from_db()
        payment.refresh_from_db()
        before = (payment.trang_thai, payment.so_tien_thuc_nhan, contract.trang_thai, room.trang_thai)
        with self.assertRaises(ValidationError):
            request_or_cancel_booking(actor=self.user, booking_id=booking.pk, reason='Cannot bypass contract')
        booking.refresh_from_db(); payment.refresh_from_db(); contract.refresh_from_db(); room.refresh_from_db()
        self.assertNotIn(booking.trang_thai, ('da_huy', 'tu_choi'))
        self.assertEqual((payment.trang_thai, payment.so_tien_thuc_nhan, contract.trang_thai, room.trang_thai), before)
        self.assertFalse(YeuCauHuyDatPhong.objects.filter(dat_phong=booking).exists())
        self.assertFalse(QuyetDinhTaiChinhHuyDatPhong.objects.filter(giao_dich_coc=payment).exists())
        self.assertFalse(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment).exists())


@skipUnlessDBFeature('has_select_for_update')
class CancellationServiceConcurrencyTests(TransactionTestCase):
    """Separate MariaDB connections; intentionally not a sequential simulation."""
    def setUp(self):
        BusinessFixture.setUpTestData.__func__(type(self))
        from core.dich_vu.dat_phong import create_booking
        from core.dich_vu.tien_coc import get_or_create_deposit
        self.booking = create_booking(actor=self.user, room_id=self.room.pk,
            checkin=self.today, months=3, accept_terms=True)
        self.payment = get_or_create_deposit(actor=self.user, booking_id=self.booking.pk)
        report_paid(actor=self.user, payment_id=self.payment.pk, bank_transaction='CANCEL-RACE')

    def _run_two(self, operation):
        barrier, outcomes, guard = threading.Barrier(2, timeout=10), [], threading.Lock()
        def worker():
            close_old_connections()
            try:
                barrier.wait(); operation(); outcome = 'ok'
            except ValidationError:
                outcome = 'blocked'
            finally:
                close_old_connections()
            with guard: outcomes.append(outcome)
        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads: thread.start()
        for thread in threads: thread.join(timeout=15)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        return outcomes

    def test_two_tenant_requests_reuse_one_active_request(self):
        def operation():
            from django.contrib.auth.models import User
            request_or_cancel_booking(actor=User.objects.get(pk=self.user.pk),
                booking_id=self.booking.pk, reason='Concurrent cancel')
        self.assertEqual(sorted(self._run_two(operation)), ['ok', 'ok'])
        self.assertEqual(YeuCauHuyDatPhong.objects.filter(dat_phong_id=self.booking.pk,
            trang_thai='yeu_cau').count(), 1)

    def test_two_identical_admin_dispositions_create_one_authoritative_record(self):
        from django.contrib.auth.models import User
        ChungTuThanhToan.objects.create(giao_dich_coc=self.payment, nguoi_tai_len=self.user,
            anh='payment_evidence/cancel-race.png', mime_type='image/png', ma_doi_chieu=self.payment.ma_tham_chieu)
        self.payment.refresh_from_db()
        confirm_deposit(actor=self.admin, payment_id=self.payment.pk, actual_amount=self.payment.so_tien,
            actual_received_at=timezone.now(), confirmed_bank_reference='CANCEL-RACE-REF')
        request = request_or_cancel_booking(actor=self.user, booking_id=self.booking.pk, reason='Concurrent disposition')
        def operation():
            record_booking_cancellation_disposition(actor=User.objects.get(pk=self.admin.pk), request_id=request.pk,
                policy='hoan_100', decision_reason='Same decision', refund_reference='CANCEL-RACE-REFUND')
        self.assertEqual(sorted(self._run_two(operation)), ['ok', 'ok'])
        self.assertEqual(QuyetDinhTaiChinhHuyDatPhong.objects.filter(yeu_cau_huy_id=request.pk).count(), 1)

    def test_race_terminalize_vs_reconciliation_preserves_money_gate(self):
        from django.contrib.auth.models import User
        request = request_or_cancel_booking(actor=self.user, booking_id=self.booking.pk, reason='Race reconcile')
        def terminalize():
            terminalize_booking(actor=User.objects.get(pk=self.user.pk), booking_id=self.booking.pk,
                reason='Race', origin='tenant_cancel', request_id=request.pk)
        def reconcile():
            reject_deposit(actor=User.objects.get(pk=self.admin.pk), payment_id=self.payment.pk, reason='No receipt')
        outcomes = self._run_two(terminalize) if False else None
        # The two distinct production actions must share the same barrier.
        barrier, outcomes, guard = threading.Barrier(2, timeout=10), [], threading.Lock()
        def worker(action):
            close_old_connections()
            try: barrier.wait(); action(); result = 'ok'
            except ValidationError: result = 'blocked'
            finally: close_old_connections()
            with guard: outcomes.append(result)
        threads=[threading.Thread(target=worker,args=(a,)) for a in (terminalize,reconcile)]
        [t.start() for t in threads]; [t.join(timeout=15) for t in threads]
        self.assertFalse(any(t.is_alive() for t in threads)); self.assertIn('ok', outcomes)
        self.booking.refresh_from_db(); self.payment.refresh_from_db(); request.refresh_from_db()
        self.assertNotIn(self.booking.trang_thai, ('da_huy','tu_choi'))
        self.assertEqual(self.payment.trang_thai, 'tu_choi')
        self.assertEqual(QuyetDinhTaiChinhHuyDatPhong.objects.count(), 0)

    def test_race_excess_settlement_vs_disposition(self):
        from django.contrib.auth.models import User
        ChungTuThanhToan.objects.create(giao_dich_coc=self.payment, nguoi_tai_len=self.user,
            anh='payment_evidence/excess-race.png', mime_type='image/png', ma_doi_chieu=self.payment.ma_tham_chieu)
        self.payment.refresh_from_db()
        confirm_deposit(actor=self.admin, payment_id=self.payment.pk, actual_amount=self.payment.so_tien+Decimal('7'), actual_received_at=timezone.now(), confirmed_bank_reference='EXCESS-RACE')
        request = request_or_cancel_booking(actor=self.user, booking_id=self.booking.pk, reason='Excess race')
        barrier, outcomes, guard = threading.Barrier(2, timeout=10), [], threading.Lock()
        def worker(action):
            close_old_connections()
            try: barrier.wait(); action(); result='ok'
            except ValidationError: result='blocked'
            finally: close_old_connections()
            with guard: outcomes.append(result)
        def decide(): record_booking_cancellation_disposition(actor=User.objects.get(pk=self.admin.pk), request_id=request.pk, policy='hoan_100', decision_reason='Race', refund_reference='CANCEL-RACE')
        def excess(): record_deposit_refund(actor=User.objects.get(pk=self.admin.pk), payment_id=self.payment.pk, scope='phan_du', refund_reference='EXCESS-RACE-REF', reason='Excess')
        threads=[threading.Thread(target=worker,args=(a,)) for a in (decide,excess)]
        [t.start() for t in threads]; [t.join(timeout=15) for t in threads]
        self.assertFalse(any(t.is_alive() for t in threads)); self.assertIn('ok', outcomes)
        self.payment.refresh_from_db()
        self.assertEqual(QuyetToanCocDatPhong.objects.filter(giao_dich_coc=self.payment, pham_vi='phan_du').count(),1)
        self.assertEqual(QuyetToanCocDatPhong.objects.get(giao_dich_coc=self.payment, pham_vi='phan_du').so_tien, Decimal('7'))
        self.assertLessEqual(QuyetDinhTaiChinhHuyDatPhong.objects.filter(giao_dich_coc=self.payment).count(),1)

    def test_race_cancellation_request_vs_contract_handoff(self):
        from django.contrib.auth.models import User
        ChungTuThanhToan.objects.create(giao_dich_coc=self.payment, nguoi_tai_len=self.user,
            anh='payment_evidence/handoff-race.png', mime_type='image/png', ma_doi_chieu=self.payment.ma_tham_chieu)
        self.payment.refresh_from_db()
        confirm_deposit(actor=self.admin, payment_id=self.payment.pk, actual_amount=self.payment.so_tien, actual_received_at=timezone.now(), confirmed_bank_reference='HANDOFF-RACE')
        barrier, outcomes, guard = threading.Barrier(2, timeout=10), [], threading.Lock()
        def worker(action):
            close_old_connections()
            try: barrier.wait(); action(); result='ok'
            except ValidationError: result='blocked'
            finally: close_old_connections()
            with guard: outcomes.append(result)
        def cancel(): request_or_cancel_booking(actor=User.objects.get(pk=self.user.pk), booking_id=self.booking.pk, reason='Handoff race')
        def handoff(): create_draft_contract(actor=User.objects.get(pk=self.admin.pk), booking_id=self.booking.pk)
        threads=[threading.Thread(target=worker,args=(a,)) for a in (cancel,handoff)]
        [t.start() for t in threads]; [t.join(timeout=15) for t in threads]
        self.assertFalse(any(t.is_alive() for t in threads)); self.assertEqual(sorted(outcomes), ['blocked','ok'])
        from core.models import HopDong
        self.assertFalse(YeuCauHuyDatPhong.objects.filter(dat_phong_id=self.booking.pk,trang_thai='yeu_cau').exists() and HopDong.objects.filter(dat_phong_id=self.booking.pk).exists())

