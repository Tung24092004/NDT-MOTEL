"""Money-first booking-cancellation service core (Stage 4C.2)."""
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.models import (DatPhong, HopDong, NhatKyThaoTac, Phong,
    QuyetDinhTaiChinhHuyDatPhong, QuyetToanCocDatPhong,
    ThanhToanCocDatPhong, YeuCauHuyDatPhong)
from .dat_phong import require_tenant
from .claim_giao_dich_ngan_hang import claim_outbound_transaction
from .tien_coc import normalize_confirmed_bank_reference


def _admin(actor):
    if not actor or not actor.is_authenticated or not actor.is_active or not (actor.is_staff or actor.is_superuser):
        raise PermissionDenied('Chi Admin duoc xu ly huy dat phong.')


def _admin_not_booking_owner(actor, booking):
    _admin(actor)
    if booking.nguoi_thue.tai_khoan_id == actor.pk:
        raise PermissionDenied('Nguoi yeu cau khong duoc tu xu ly huy dat phong cua minh.')


def _locked_context(booking_id):
    room_id = DatPhong.objects.values_list('phong_id', flat=True).get(pk=booking_id)
    room = Phong.objects.select_for_update().get(pk=room_id)
    booking = DatPhong.objects.select_for_update().select_related('nguoi_thue').get(pk=booking_id)
    contract = HopDong.objects.select_for_update().filter(dat_phong=booking).first()
    payment = ThanhToanCocDatPhong.objects.select_for_update().filter(dat_phong=booking, active_slot=1).first()
    if not payment:
        payment = ThanhToanCocDatPhong.objects.select_for_update().filter(dat_phong=booking).order_by('-ngay_tao', '-pk').first()
    request = YeuCauHuyDatPhong.objects.select_for_update().filter(dat_phong=booking, trang_thai='yeu_cau').first()
    return room, booking, contract, payment, request


def _require_open_booking(booking):
    if booking.trang_thai not in ('cho_duyet', 'da_duyet'):
        raise ValidationError('Yeu cau dat phong da ket thuc.')


def _contract_boundary(contract):
    if not contract:
        return
    if contract.trang_thai in ('nhap', 'cho_nguoi_thue_xac_nhan', 'yeu_cau_chinh_sua'):
        raise ValidationError('Booking da co hop dong truoc kich hoat; hay xu ly qua vong doi hop dong.')
    raise ValidationError('Booking da qua ranh gioi hop dong; khong the huy theo luong dat phong.')


def assert_pre_activation_contract_money_safe(payment):
    """Fail closed before a draft contract can release a booking hold.

    A contract-side close has no cancellation request to attach a financial
    decision to.  It may therefore proceed only after there is no claim or
    confirmed money left to dispose of.
    """
    if not payment or payment.trang_thai in ('chua_thanh_toan', 'tu_choi', 'da_huy', 'da_hoan_tien'):
        return
    raise ValidationError(
        'Giao dich coc chua duoc xu ly tai chinh xong; khong the dong hop dong truoc kich hoat.'
    )


def cancellation_financial_preview(*, booking, payment):
    """Read-only facts for Admin presentation; record_* remains authoritative."""
    if not payment or payment.trang_thai != 'da_xac_nhan': return []
    base, rate = Decimal(payment.so_tien), booking.ty_le_hoan_coc_snapshot
    terms = ((base * Decimal(rate) / Decimal(100)).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
             if rate is not None else None)
    rows = [('hoan_100', 'Hoàn 100%', base, None), ('hoan_theo_dieu_khoan', 'Hoàn theo điều khoản', terms, rate), ('khong_hoan', 'Không hoàn', Decimal(0), None)]
    return [{'code': code, 'label': label, 'base': base, 'refund': refund,
             'retained': base-refund, 'rate': row_rate} for code, label, refund, row_rate in rows if refund is not None]


def _close_companions(booking):
    booking.nguoi_di_cung_khai_bao.filter(trang_thai_xac_minh__in=('cho_xac_minh', 'da_xac_minh')).update(
        trang_thai_xac_minh='da_huy', ngay_cap_nhat=timezone.now())


def _terminalize_locked(*, actor, room, booking, payment, reason, origin, request=None):
    target = 'tu_choi' if origin == 'admin_rejection' else 'da_huy'
    if booking.trang_thai == target:
        return booking
    _require_open_booking(booking)
    if payment and payment.trang_thai == 'cho_xac_nhan':
        raise ValidationError('Giao dich coc dang cho doi soat; chua the ket thuc booking.')
    if payment and payment.trang_thai == 'da_xac_nhan':
        disposition = QuyetDinhTaiChinhHuyDatPhong.objects.select_for_update().filter(giao_dich_coc=payment).first()
        if not disposition:
            raise ValidationError('Tien coc da xac nhan can quyet dinh tai chinh truoc khi huy.')
    if payment and payment.trang_thai in ('da_doi_soat_thieu', 'da_doi_soat_mat_quyen'):
        settlement = QuyetToanCocDatPhong.objects.select_for_update().filter(
            giao_dich_coc=payment, pham_vi='toan_bo', ket_qua='hoan_tien').first()
        if not settlement or (request and settlement.yeu_cau_huy_id != request.pk):
            raise ValidationError('Can hoan toan bo tien thuc nhan truoc khi huy.')
    if payment and payment.trang_thai == 'chua_thanh_toan':
        payment.trang_thai = 'da_huy'; payment.save()
    booking.trang_thai = target
    if target == 'tu_choi': booking.ly_do_tu_choi = reason
    booking.nguoi_xu_ly = actor if getattr(actor, 'is_staff', False) else None
    booking.save(update_fields=['trang_thai', 'ly_do_tu_choi', 'nguoi_xu_ly', 'ngay_cap_nhat'])
    _close_companions(booking)
    NhatKyThaoTac.objects.create(nguoi_thuc_hien=actor, hanh_dong='huy' if target == 'da_huy' else 'tu_choi',
        module='Dat phong', doi_tuong='DatPhong', doi_tuong_id=booking.pk, noi_dung=reason,
        tieu_de='Ket thuc booking theo luong 4C')
    room.dong_bo_trang_thai()
    return booking


@transaction.atomic
def request_or_cancel_booking(*, actor, booking_id, reason):
    reason = (reason or '').strip()
    if not reason or len(reason) > 2000: raise ValidationError('Can ly do huy, toi da 2000 ky tu.')
    room, booking, contract, payment, request = _locked_context(booking_id)
    require_tenant(actor, booking.nguoi_thue)
    _contract_boundary(contract)
    if booking.trang_thai == 'da_huy': return booking
    _require_open_booking(booking)
    if not payment or payment.trang_thai in ('chua_thanh_toan', 'tu_choi', 'da_huy'):
        return _terminalize_locked(actor=actor, room=room, booking=booking, payment=payment, reason=reason, origin='tenant_cancel')
    if request: return request
    try:
        with transaction.atomic():
            return YeuCauHuyDatPhong.objects.create(dat_phong=booking, nguoi_yeu_cau=booking.nguoi_thue, ly_do=reason)
    except IntegrityError:
        return YeuCauHuyDatPhong.objects.get(dat_phong=booking, trang_thai='yeu_cau')


@transaction.atomic
def record_booking_cancellation_disposition(*, actor, request_id, policy, decision_reason, refund_reference=None):
    request_stub = YeuCauHuyDatPhong.objects.only('dat_phong_id').get(pk=request_id)
    room, booking, contract, payment, request = _locked_context(request_stub.dat_phong_id)
    _admin_not_booking_owner(actor, booking)
    # A competing resolver can turn the request inactive while this caller is
    # waiting for the canonical room/booking/payment locks.  Lock its
    # historical row explicitly, then make identical retries idempotent.
    request = YeuCauHuyDatPhong.objects.select_for_update().filter(
        pk=request_id, dat_phong=booking
    ).first()
    if not request:
        raise ValidationError('Yeu cau huy khong hop le.')
    existing = QuyetDinhTaiChinhHuyDatPhong.objects.select_for_update().filter(
        yeu_cau_huy=request
    ).first()
    if existing:
        normalized_reference = normalize_confirmed_bank_reference(refund_reference)
        if (existing.chinh_sach == policy and
                existing.ma_giao_dich_hoan_tien == normalized_reference):
            return existing
        raise ValidationError('Yeu cau da co quyet dinh tai chinh bat bien.')
    if request.trang_thai != 'yeu_cau':
        raise ValidationError('Yeu cau huy khong con cho xu ly.')
    _contract_boundary(contract); _require_open_booking(booking)
    if not payment or payment.trang_thai != 'da_xac_nhan': raise ValidationError('Chi ap dung cho tien coc da xac nhan hop le.')
    actual, expected = payment.so_tien_thuc_nhan, payment.so_tien
    if actual is None or actual < expected: raise ValidationError('Khoan tien nay phai theo luong hoan toan bo 4B.')
    if actual > expected and not QuyetToanCocDatPhong.objects.select_for_update().filter(giao_dich_coc=payment, pham_vi='phan_du', ket_qua='hoan_tien', so_tien=actual-expected).exists():
        raise ValidationError('Can quyet toan phan du truoc khi xu ly huy booking.')
    if policy not in dict(QuyetDinhTaiChinhHuyDatPhong.CHINH_SACH): raise ValidationError('Chinh sach hoan coc khong hop le.')
    reason = (decision_reason or '').strip()
    if not reason: raise ValidationError('Can ly do quyet dinh.')
    base = Decimal(expected)
    if policy == 'hoan_100': refund, retained, rate = base, Decimal(0), None
    elif policy == 'khong_hoan': refund, retained, rate = Decimal(0), base, None
    else:
        rate = booking.ty_le_hoan_coc_snapshot
        if rate is None: raise ValidationError('Booking thieu snapshot ty le hoan coc.')
        refund = (base * Decimal(rate) / Decimal(100)).quantize(Decimal('1'), rounding=ROUND_HALF_UP); retained = base-refund
    reference = normalize_confirmed_bank_reference(refund_reference)
    if refund > 0 and not reference: raise ValidationError('Can ma giao dich hoan tien ben ngoai.')
    if refund == 0 and reference: raise ValidationError('Khong luu ma hoan tien khi khong phat sinh hoan tien.')
    if QuyetDinhTaiChinhHuyDatPhong.objects.select_for_update().filter(giao_dich_coc=payment).exists(): raise ValidationError('Da co quyet dinh tai chinh cho giao dich nay.')
    request.ly_do_quyet_dinh = reason; request.nguoi_xu_ly = actor; request.thoi_diem_xu_ly = timezone.now()
    request.trang_thai = 'da_duyet'; request.active_slot = None
    request.save(update_fields=['ly_do_quyet_dinh','nguoi_xu_ly','thoi_diem_xu_ly','trang_thai','active_slot'])
    decision = QuyetDinhTaiChinhHuyDatPhong.objects.create(yeu_cau_huy=request, giao_dich_coc=payment, so_tien_co_so=base, so_tien_hoan=refund, so_tien_giu_lai=retained, chinh_sach=policy, ty_le_ap_dung=rate, ma_giao_dich_hoan_tien=reference, nguoi_quyet_dinh=actor)
    if reference:
        claim_outbound_transaction(
            reference=reference,
            source="hoan_coc_huy_dat_phong",
            target=f"booking_cancellation:{decision.pk}",
        )
    NhatKyThaoTac.objects.create(
        nguoi_thuc_hien=actor,
        hanh_dong="cap_nhat",
        module="Quyet dinh tai chinh huy dat phong",
        doi_tuong="QuyetDinhTaiChinhHuyDatPhong",
        doi_tuong_id=decision.pk,
        tieu_de=f"Quyet dinh huy dat phong {booking.ma_hien_thi}",
        du_lieu_cu={"trang_thai_yeu_cau": "yeu_cau"},
        du_lieu_moi={
            "trang_thai_yeu_cau": "da_duyet",
            "so_tien_hoan": str(refund),
            "ma_giao_dich_hoan_tien": reference,
        },
    )
    return decision


@transaction.atomic
def resolve_non_money_cancellation_request(*, actor, request_id, approve, decision_reason):
    """Resolve a request only after a pending claim has been rejected or paid out.

    This deliberately cannot reconcile a claim; 4B remains the only writer of
    receipt facts and settlement rows.
    """
    request_stub = YeuCauHuyDatPhong.objects.only('dat_phong_id').get(pk=request_id)
    room, booking, contract, payment, request = _locked_context(request_stub.dat_phong_id)
    _admin_not_booking_owner(actor, booking)
    request = YeuCauHuyDatPhong.objects.select_for_update().filter(
        pk=request_id, dat_phong=booking
    ).first()
    if not request or request.trang_thai != 'yeu_cau':
        raise ValidationError('Yeu cau huy khong con cho xu ly.')
    _contract_boundary(contract)
    _require_open_booking(booking)
    reason = (decision_reason or '').strip()
    if not reason:
        raise ValidationError('Can ly do quyet dinh.')
    safe_states = ('chua_thanh_toan', 'tu_choi', 'da_huy', 'da_hoan_tien')
    if payment and payment.trang_thai not in safe_states:
        raise ValidationError('Can doi soat va quyet toan tien coc truoc khi giai quyet yeu cau.')
    request.nguoi_xu_ly = actor
    request.ly_do_quyet_dinh = reason
    request.thoi_diem_xu_ly = timezone.now()
    request.trang_thai = 'da_duyet' if approve else 'tu_choi'
    request.active_slot = None
    request.save(update_fields=['nguoi_xu_ly', 'ly_do_quyet_dinh', 'thoi_diem_xu_ly', 'trang_thai', 'active_slot'])
    if approve:
        return _terminalize_locked(
            actor=actor, room=room, booking=booking, payment=payment,
            reason=reason, origin='tenant_cancel', request=request,
        )
    return request


@transaction.atomic
def terminalize_booking(*, actor, booking_id, reason, origin, request_id=None):
    if origin not in ('admin_rejection', 'tenant_cancel'):
        raise ValidationError('Nguon ket thuc booking khong hop le.')
    room, booking, contract, payment, request = _locked_context(booking_id)
    if origin == 'admin_rejection': _admin_not_booking_owner(actor, booking)
    elif origin == 'tenant_cancel': require_tenant(actor, booking.nguoi_thue)
    _contract_boundary(contract)
    if origin == 'admin_rejection' and request:
        raise ValidationError('Booking dang co yeu cau huy; hay giai quyet yeu cau theo luong 4C.')
    if request_id:
        # The active-request query above deliberately excludes resolved rows;
        # lock the supplied historical request separately before terminalizing.
        request = YeuCauHuyDatPhong.objects.select_for_update().filter(
            pk=request_id, dat_phong=booking
        ).first()
        if not request or request.trang_thai != 'da_duyet':
            raise ValidationError('Yeu cau huy chua duoc duyet.')
    return _terminalize_locked(actor=actor, room=room, booking=booking, payment=payment, reason=reason, origin=origin, request=request)
