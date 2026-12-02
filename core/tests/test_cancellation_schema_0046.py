"""Focused database contracts for Stage 4C.1 cancellation schema."""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture
from core.models import (
    QuyetDinhTaiChinhHuyDatPhong,
    QuyetToanCocDatPhong,
    ThanhToanCocDatPhong,
    YeuCauHuyDatPhong,
)


class CancellationSchema0046Tests(Phase5BookingFixture):
    def request(self, booking, **changes):
        data = {
            'dat_phong': booking,
            'nguoi_yeu_cau': booking.nguoi_thue,
            'ly_do': 'Khong tiep tuc thue phong',
        }
        data.update(changes)
        return YeuCauHuyDatPhong.objects.create(**data)

    def resolved_request(self, booking, **changes):
        data = {
            'trang_thai': 'da_duyet', 'active_slot': None,
            'nguoi_xu_ly': self.admin, 'ly_do_quyet_dinh': 'Da kiem tra',
            'thoi_diem_xu_ly': timezone.now(),
        }
        data.update(changes)
        return self.request(booking, **data)

    def disposition(self, request, payment, **changes):
        data = {
            'yeu_cau_huy': request, 'giao_dich_coc': payment,
            'so_tien_co_so': Decimal('100'), 'so_tien_hoan': Decimal('100'),
            'so_tien_giu_lai': Decimal('0'), 'chinh_sach': 'hoan_100',
            'ma_giao_dich_hoan_tien': 'REF-0046', 'nguoi_quyet_dinh': self.admin,
        }
        data.update(changes)
        return QuyetDinhTaiChinhHuyDatPhong.objects.create(**data)

    def test_active_request_uniqueness_and_resolved_history(self):
        booking, _payment = self.new_booking()
        self.request(booking)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.request(booking)
        self.resolved_request(booking)
        self.resolved_request(booking, ly_do='Lan xu ly truoc')
        self.assertEqual(YeuCauHuyDatPhong.objects.filter(dat_phong=booking).count(), 3)

    def test_request_state_and_resolution_constraints(self):
        booking, _payment = self.new_booking()
        invalid = [
            {'active_slot': None},
            {'nguoi_xu_ly': self.admin},
            {'ly_do': ''},
            {
                'trang_thai': 'da_duyet', 'active_slot': None,
                'nguoi_xu_ly': self.admin, 'ly_do_quyet_dinh': '',
                'thoi_diem_xu_ly': timezone.now(),
            },
            {
                'trang_thai': 'tu_choi', 'active_slot': 1,
                'nguoi_xu_ly': self.admin, 'ly_do_quyet_dinh': 'Khong phu hop',
                'thoi_diem_xu_ly': timezone.now(),
            },
        ]
        for changes in invalid:
            with self.subTest(changes=changes), self.assertRaises(IntegrityError), transaction.atomic():
                self.request(booking, **changes)

    def test_disposition_policy_shapes_and_amount_balance(self):
        booking, payment = self.new_booking()
        approved = self.resolved_request(booking)
        self.disposition(approved, payment)

        for policy, refund, retained, rate, reference in (
            ('hoan_theo_dieu_khoan', 80, 20, Decimal('80.00'), 'REF-RATE'),
            ('khong_hoan', 0, 100, None, None),
        ):
            request = self.resolved_request(booking, ly_do=f'Xu ly {policy}')
            extra_payment = ThanhToanCocDatPhong.objects.create(
                dat_phong=booking, so_tien=booking.tien_coc_du_kien,
                trang_thai='tu_choi', active_slot=None,
            )
            self.disposition(
                request, extra_payment, so_tien_hoan=Decimal(refund),
                so_tien_giu_lai=Decimal(retained), chinh_sach=policy,
                ty_le_ap_dung=rate, ma_giao_dich_hoan_tien=reference,
            )

        invalid = [
            {'so_tien_hoan': Decimal('99')},
            {'so_tien_hoan': Decimal('-1'), 'so_tien_giu_lai': Decimal('101')},
            {'so_tien_giu_lai': Decimal('-1'), 'so_tien_hoan': Decimal('101')},
            {'so_tien_co_so': Decimal('0'), 'so_tien_hoan': Decimal('0')},
            {'ma_giao_dich_hoan_tien': None},
        ]
        for changes in invalid:
            request = self.resolved_request(booking, ly_do=f'Invalid {changes}')
            extra_payment = ThanhToanCocDatPhong.objects.create(
                dat_phong=booking, so_tien=booking.tien_coc_du_kien,
                trang_thai='tu_choi', active_slot=None,
            )
            with self.subTest(changes=changes), self.assertRaises(IntegrityError), transaction.atomic():
                self.disposition(request, extra_payment, **changes)

    def test_one_disposition_per_payment_and_nullable_trace(self):
        booking, payment = self.new_booking()
        request = self.resolved_request(booking)
        self.disposition(request, payment)
        second_request = self.resolved_request(booking, ly_do='Thu lai')
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.disposition(second_request, payment)

        settlement = QuyetToanCocDatPhong.objects.create(
            giao_dich_coc=payment, pham_vi='toan_bo', ket_qua='hoan_tien',
            so_tien=Decimal('1'), nguoi_quyet_toan=self.admin, ly_do='Trace only',
        )
        self.assertIsNone(settlement.yeu_cau_huy_id)
        settlement.yeu_cau_huy = request
        settlement.save(update_fields=['yeu_cau_huy'])
        self.assertEqual(settlement.yeu_cau_huy_id, request.pk)

        trace_payment = ThanhToanCocDatPhong.objects.create(
            dat_phong=booking, so_tien=booking.tien_coc_du_kien,
            trang_thai='tu_choi', active_slot=None,
        )
        another_settlement = QuyetToanCocDatPhong.objects.create(
            giao_dich_coc=trace_payment, pham_vi='toan_bo', ket_qua='hoan_tien',
            so_tien=Decimal('1'), nguoi_quyet_toan=self.admin, ly_do='Second trace',
        )
        with self.assertRaises(ValidationError):
            another_settlement.yeu_cau_huy = request
            another_settlement.save(update_fields=['yeu_cau_huy'])
