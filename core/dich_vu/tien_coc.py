"""Deposit attempts and guarded state transitions, separate from monthly invoices."""
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from decimal import Decimal, InvalidOperation

from core.models import ChungTuThanhToan, DatPhong, HopDong, NhatKyThaoTac, Phong, QuyetToanCocDatPhong, ThanhToanCocDatPhong, ThongBao, YeuCauHuyDatPhong
from .chung_tu_thanh_toan import mark_reviewed
from .claim_giao_dich_ngan_hang import claim_outbound_transaction, claim_transaction
from .dat_phong import require_tenant, room_has_rental_period_conflict
from .thong_bao import create_notification


DEPOSIT_PAYMENT_BOOKING_STATES = ('cho_duyet', 'da_duyet')


def normalize_confirmed_bank_reference(value):
    """Return the deterministic database key for a receiver-bank reference."""
    if value is None:
        return None
    normalized = str(value).strip().upper()
    return normalized or None


def locked_booking(booking_id):
    room_id = DatPhong.objects.values_list('phong_id', flat=True).get(pk=booking_id)
    Phong.objects.select_for_update().get(pk=room_id)
    return DatPhong.objects.select_for_update().select_related('nguoi_thue').get(pk=booking_id)


def require_open(booking, allow_expired_report=False):
    if booking.trang_thai not in DEPOSIT_PAYMENT_BOOKING_STATES:
        raise ValidationError('Don da huy/tu choi khong duoc giao dich coc.')
    if not booking.da_dong_y_dieu_khoan or not booking.noi_dung_dieu_khoan_snapshot.strip() or not booking.thoi_diem_dong_y_dieu_khoan or booking.ty_le_hoan_coc_snapshot is None or booking.gia_thue_thang_tai_thoi_diem_dat is None:
        raise ValidationError('Don chua hoan tat snapshot/dong y dieu khoan.')
    if not allow_expired_report and booking.han_thanh_toan_coc and booking.han_thanh_toan_coc <= timezone.now():
        raise ValidationError('Da het han thanh toan coc.')


def require_admin(actor):
    if not actor or not actor.is_authenticated or not actor.is_active or not (actor.is_staff or actor.is_superuser):
        raise PermissionDenied('Chi Admin duoc doi soat coc.')


def reconciliation_entitlement(booking, payment, now=None):
    """Current room entitlement for a submitted claim, never inferred from money."""
    now = now or timezone.now()
    reported_at = payment.thoi_diem_user_bao_da_thanh_toan
    if (booking.trang_thai not in DEPOSIT_PAYMENT_BOOKING_STATES
            or not reported_at or not booking.han_thanh_toan_coc
            or reported_at > booking.han_thanh_toan_coc
            or now >= reported_at + timedelta(hours=24)):
        return False
    return not room_has_rental_period_conflict(
        booking.phong, booking.ngay_nhan_phong, booking.ngay_tra_du_kien,
        now=now, exclude_booking_id=booking.pk, lock=True,
    )


def audit(actor, payment, old, new):
    NhatKyThaoTac.objects.create(nguoi_thuc_hien=actor, hanh_dong='cap_nhat',
        module='Coc dat phong', doi_tuong='ThanhToanCocDatPhong', doi_tuong_id=payment.pk,
        tieu_de=f'{payment.ma_tham_chieu}: {old} -> {new}',
        du_lieu_cu={'trang_thai': old}, du_lieu_moi={
            'trang_thai': new,
            'so_tien': str(payment.so_tien),
            'so_tien_thuc_nhan': str(payment.so_tien_thuc_nhan) if payment.so_tien_thuc_nhan is not None else None,
            'thoi_diem_thuc_nhan': payment.thoi_diem_thuc_nhan.isoformat() if payment.thoi_diem_thuc_nhan else None,
            'ma_giao_dich_ngan_hang_xac_nhan': payment.ma_giao_dich_ngan_hang_xac_nhan or None,
            'nguon_xac_nhan': payment.nguon_xac_nhan or None,
            'thoi_diem_xac_nhan': payment.thoi_diem_xac_nhan.isoformat() if payment.thoi_diem_xac_nhan else None,
        })


@transaction.atomic
def get_or_create_deposit(*, actor, booking_id):
    booking = locked_booking(booking_id)
    require_tenant(actor, booking.nguoi_thue)
    payment = ThanhToanCocDatPhong.objects.select_for_update().filter(dat_phong=booking, active_slot=1).first()
    require_open(booking, allow_expired_report=bool(payment and payment.trang_thai in ('cho_xac_nhan', 'da_xac_nhan')))
    if payment:
        return payment
    # No client amount parameter: the persisted snapshot is the sole amount source.
    next_attempt = (ThanhToanCocDatPhong.objects.filter(dat_phong=booking).aggregate(max_attempt=Max('so_lan'))['max_attempt'] or 0) + 1
    return ThanhToanCocDatPhong.objects.create(
        dat_phong=booking, so_tien=booking.tien_coc_du_kien, so_lan=next_attempt,
    )


@transaction.atomic
def report_paid(*, actor, payment_id, bank_transaction='', allow_late_report=False):
    try:
        initial = ThanhToanCocDatPhong.objects.get(pk=payment_id)
    except ThanhToanCocDatPhong.DoesNotExist:
        raise ValidationError('Giao dich coc khong hop le.')
    booking = locked_booking(initial.dat_phong_id)
    require_tenant(actor, booking.nguoi_thue)
    payment = ThanhToanCocDatPhong.objects.select_for_update().get(pk=payment_id)
    require_open(booking, allow_expired_report=(
        payment.trang_thai == 'cho_xac_nhan'
        or (allow_late_report and payment.trang_thai == 'chua_thanh_toan')
    ))
    if payment.trang_thai == 'cho_xac_nhan':
        return payment
    if payment.trang_thai != 'chua_thanh_toan':
        raise ValidationError('Giao dich khong cho phep bao thanh toan.')
    bank_transaction = (bank_transaction or '').strip().upper()
    if len(bank_transaction) > 100:
        raise ValidationError('Ma giao dich qua dai.')
    if bank_transaction and ThanhToanCocDatPhong.objects.filter(
        ma_giao_dich=bank_transaction,
        trang_thai='da_xac_nhan',
    ).exclude(pk=payment.pk).exists():
        raise ValidationError('Ma giao dich da duoc xac nhan cho khoan coc khac.')
    payment.trang_thai = 'cho_xac_nhan'
    payment.thoi_diem_user_bao_da_thanh_toan = timezone.now()
    payment.ma_giao_dich = bank_transaction
    payment.save()
    audit(actor, payment, 'chua_thanh_toan', 'cho_xac_nhan')
    return payment


@transaction.atomic
def confirm_deposit(*, actor, payment_id, actual_amount, actual_received_at=None,
                    confirmed_bank_reference='', booking_id=None):
    require_admin(actor)
    try:
        payment_id = int(payment_id)
    except (TypeError, ValueError):
        raise ValidationError('Giao dich coc khong hop le.')
    try:
        initial = ThanhToanCocDatPhong.objects.get(pk=payment_id)
    except ThanhToanCocDatPhong.DoesNotExist:
        raise ValidationError('Giao dich coc khong hop le.')
    if booking_id is not None and initial.dat_phong_id != booking_id:
        raise ValidationError('Giao dich coc khong thuoc yeu cau dat phong nay.')
    booking = locked_booking(initial.dat_phong_id)
    require_open(booking, allow_expired_report=True)
    payment = ThanhToanCocDatPhong.objects.select_for_update().get(pk=payment_id)
    if payment.trang_thai != 'cho_xac_nhan':
        raise ValidationError('Chi xac nhan giao dich cho doi soat, khong xac nhan hai lan.')
    try:
        actual_amount = int(str(actual_amount).strip())
    except (TypeError, ValueError):
        raise ValidationError({'so_tien_thuc_nhan': 'Nhap so tien thuc nhan hop le.'})
    if actual_amount <= 0:
        raise ValidationError({'so_tien_thuc_nhan': 'So tien thuc nhan phai lon hon 0.'})
    if not actual_received_at:
        raise ValidationError({'thoi_diem_thuc_nhan': 'Can thoi diem tien thuc nhan da doi soat.'})
    raw_bank_reference = (confirmed_bank_reference or '').strip().upper()
    normalized_bank_reference = normalize_confirmed_bank_reference(raw_bank_reference)
    if not normalized_bank_reference:
        raise ValidationError({'ma_giao_dich_ngan_hang_xac_nhan': 'Can ma giao dich tai tai khoan nhan de xac nhan chuyen khoan.'})
    if len(raw_bank_reference) > 100:
        raise ValidationError({'ma_giao_dich_ngan_hang_xac_nhan': 'Ma giao dich ngan hang qua dai.'})
    if ThanhToanCocDatPhong.objects.select_for_update().filter(
        ma_giao_dich_ngan_hang_xac_nhan_chuan=normalized_bank_reference,
    ).exclude(pk=payment.pk).exists():
        raise ValidationError({'ma_giao_dich_ngan_hang_xac_nhan': 'Ma giao dich tai tai khoan nhan da duoc xac nhan cho khoan coc khac.'})
    evidence = ChungTuThanhToan.objects.select_for_update().filter(
        giao_dich_coc=payment,
        trang_thai='cho_doi_soat',
        ma_doi_chieu=payment.ma_tham_chieu,
    ).first()
    if not evidence:
        raise ValidationError('Can chung tu hop le dang cho doi soat truoc khi xac nhan.')
    on_time = actual_received_at <= booking.han_thanh_toan_coc if booking.han_thanh_toan_coc else True
    entitled = reconciliation_entitlement(booking, payment)
    if actual_amount < payment.so_tien and on_time and entitled:
        result_state = 'da_doi_soat_thieu'
    elif actual_amount >= payment.so_tien and on_time and entitled:
        result_state = 'da_xac_nhan'
    else:
        result_state = 'da_doi_soat_mat_quyen'
    try:
        with transaction.atomic():
            claim_transaction(
                reference=normalized_bank_reference,
                source="coc_manual",
                evidence=evidence,
            )
            payment.trang_thai = result_state
            payment.thoi_diem_admin_xac_nhan = timezone.now()
            if result_state == 'da_xac_nhan':
                payment.nguon_xac_nhan = 'admin_manual'
                payment.thoi_diem_xac_nhan = payment.thoi_diem_admin_xac_nhan
            payment.nguoi_xac_nhan = actor
            payment.so_tien_thuc_nhan = actual_amount
            payment.thoi_diem_thuc_nhan = actual_received_at
            payment.ma_giao_dich_ngan_hang_xac_nhan = raw_bank_reference
            payment.ma_giao_dich_ngan_hang_xac_nhan_chuan = normalized_bank_reference
            payment.save()
    except IntegrityError as exc:
        # Only translate the expected unique-key race; unrelated integrity
        # failures retain their original error and roll back the transaction.
        if 'ma_giao_dich_ngan_hang_xac_nhan_chuan' not in str(exc):
            raise
        if ThanhToanCocDatPhong.objects.filter(
            ma_giao_dich_ngan_hang_xac_nhan_chuan=normalized_bank_reference,
        ).exclude(pk=payment.pk).exists():
            raise ValidationError({'ma_giao_dich_ngan_hang_xac_nhan': 'Ma giao dich tai tai khoan nhan da duoc xac nhan cho khoan coc khac.'}) from exc
        raise
    mark_reviewed(evidence, accepted=True, reviewer=actor)
    audit(actor, payment, 'cho_xac_nhan', result_state)
    create_notification(
        recipient=booking.nguoi_thue,
        reference=f'BOOKING:{booking.pk}:DEPOSIT_CONFIRMED:{payment.pk}',
        notice_type='dat_phong', priority='quan_trong',
        title='Tiền cọc đã được đối soát',
        text=f'{booking.ma_hien_thi}: Admin đã đối soát tiền cọc.',
        url=f'/dat-phong-cua-toi/{booking.pk}/thanh-toan-coc/',
    )
    return payment


@transaction.atomic
def reject_deposit(*, actor, payment_id, reason, booking_id=None):
    require_admin(actor)
    try:
        payment_id = int(payment_id)
    except (TypeError, ValueError):
        raise ValidationError('Giao dich coc khong hop le.')
    try:
        initial = ThanhToanCocDatPhong.objects.get(pk=payment_id)
    except ThanhToanCocDatPhong.DoesNotExist:
        raise ValidationError('Giao dich coc khong hop le.')
    if booking_id is not None and initial.dat_phong_id != booking_id:
        raise ValidationError('Giao dich coc khong thuoc yeu cau dat phong nay.')
    booking = locked_booking(initial.dat_phong_id)
    require_open(booking, allow_expired_report=True)
    payment = ThanhToanCocDatPhong.objects.select_for_update().get(pk=payment_id)
    reason = (reason or '').strip()
    if payment.trang_thai != 'cho_xac_nhan' or not reason:
        raise ValidationError('Can giao dich cho doi soat va ly do tu choi.')
    payment.trang_thai = 'tu_choi'
    payment.ly_do_tu_choi = reason
    payment.save()
    evidence = ChungTuThanhToan.objects.select_for_update().filter(giao_dich_coc=payment).first()
    if evidence:
        mark_reviewed(evidence, accepted=False, reviewer=actor, note=reason)
    audit(actor, payment, 'cho_xac_nhan', 'tu_choi')
    create_notification(
        recipient=booking.nguoi_thue,
        reference=f'BOOKING:{booking.pk}:DEPOSIT_REJECTED:{payment.pk}',
        notice_type='dat_phong', priority='quan_trong',
        title='Giao dịch cọc bị từ chối',
        text=f'{booking.ma_hien_thi}: {reason}',
        url=f'/dat-phong-cua-toi/{booking.pk}/thanh-toan-coc/',
    )
    return payment


@transaction.atomic
def record_deposit_refund(*, actor, payment_id, scope, refund_reference, reason, cancellation_request_id=None):
    """Record the approved manual refund; amount and scope are server-derived."""
    require_admin(actor)
    try:
        initial = ThanhToanCocDatPhong.objects.get(pk=int(payment_id))
    except (TypeError, ValueError, ThanhToanCocDatPhong.DoesNotExist):
        raise ValidationError('Giao dich coc khong hop le.')

    # Match contract closure order: room, booking, contract, then deposit.
    booking = locked_booking(initial.dat_phong_id)
    payment = ThanhToanCocDatPhong.objects.select_for_update().get(pk=initial.pk)
    scope = (scope or '').strip()
    if scope not in dict(QuyetToanCocDatPhong.PHAM_VI):
        raise ValidationError({'pham_vi': 'Pham vi hoan tien khong hop le.'})
    refund_reference = normalize_confirmed_bank_reference(refund_reference)
    if not refund_reference:
        raise ValidationError({'ma_giao_dich_hoan_tien': 'Can ma giao dich hoan tien.'})
    if len(refund_reference) > 100:
        raise ValidationError({'ma_giao_dich_hoan_tien': 'Ma giao dich hoan tien qua dai.'})
    existing = QuyetToanCocDatPhong.objects.select_for_update().filter(
        giao_dich_coc=payment, pham_vi=scope,
    ).first()
    if existing:
        if existing.ma_giao_dich_hoan_tien == refund_reference:
            return existing
        raise ValidationError('Pham vi hoan tien nay da duoc ghi nhan.')
    cancellation_request = None
    if cancellation_request_id is not None:
        cancellation_request = YeuCauHuyDatPhong.objects.select_for_update().filter(
            pk=cancellation_request_id, dat_phong=booking, trang_thai='yeu_cau'
        ).first()
        if not cancellation_request:
            raise ValidationError('Yeu cau huy khong hop le de gan quyet toan coc.')
    if not payment.so_tien_thuc_nhan or payment.so_tien_thuc_nhan <= 0:
        raise ValidationError('Can so tien thuc nhan da doi soat truoc khi hoan tien.')
    if scope == 'phan_du':
        if payment.trang_thai != 'da_xac_nhan' or payment.so_tien_thuc_nhan <= payment.so_tien:
            raise ValidationError('Chi hoan phan du cho giao dich hop le co so tien thuc nhan vuot tien coc.')
        amount = payment.so_tien_thuc_nhan - payment.so_tien
    else:
        if payment.trang_thai not in ('da_doi_soat_thieu', 'da_doi_soat_mat_quyen'):
            raise ValidationError('Chi hoan toan bo cho giao dich thieu coc hoac mat quyen giu phong.')
        amount = payment.so_tien_thuc_nhan
    reason = (reason or '').strip()
    if not reason:
        raise ValidationError({'ly_do': 'Can ghi ro ly do quyet toan.'})
    try:
        with transaction.atomic():
            settlement = QuyetToanCocDatPhong.objects.create(
                giao_dich_coc=payment, pham_vi=scope, ket_qua='hoan_tien', so_tien=amount,
                nguoi_quyet_toan=actor, ly_do=reason, ma_giao_dich_hoan_tien=refund_reference,
                yeu_cau_huy=cancellation_request,
            )
            claim_outbound_transaction(
                reference=refund_reference,
                source="hoan_coc_dat_phong",
                target=f"booking_deposit:{settlement.pk}",
            )
    except IntegrityError as exc:
        # The one-to-one database constraint is the final concurrent-submission guard.
        if QuyetToanCocDatPhong.objects.filter(giao_dich_coc=payment, pham_vi=scope).exists():
            raise ValidationError('Pham vi hoan tien nay da duoc ghi nhan.') from exc
        raise
    old_status = payment.trang_thai
    if scope == 'toan_bo':
        payment.trang_thai = 'da_hoan_tien'
        payment.save()
    NhatKyThaoTac.objects.create(
        nguoi_thuc_hien=actor, hanh_dong='cap_nhat', module='Quyet toan coc dat phong',
        doi_tuong='QuyetToanCocDatPhong', doi_tuong_id=settlement.pk,
        tieu_de=f'{payment.ma_tham_chieu}: {scope}',
        du_lieu_cu={'trang_thai': old_status},
        du_lieu_moi={'ket_qua': 'hoan_tien', 'pham_vi': scope, 'so_tien': str(amount), 'giao_dich_coc_id': payment.pk},
    )
    return settlement


def settle_confirmed_deposit(*, actor, payment_id, **_legacy):
    """Legacy callers cannot bypass the scoped, server-derived refund path."""
    raise ValidationError('Dung dich vu hoan tien coc co pham vi xac dinh.')


def vietqr_data(payment):
    bank = getattr(settings, 'BOOKING_DEPOSIT_BANK_CODE', '')
    account = getattr(settings, 'BOOKING_DEPOSIT_BANK_ACCOUNT', '')
    name = getattr(settings, 'BOOKING_DEPOSIT_ACCOUNT_NAME', '')
    if not bank or not account or not name:
        raise ValidationError('Chua cau hinh tai khoan nhan coc tai backend.')
    return {'bank_code': bank, 'account_number': account, 'account_name': name,
            'bank_name': getattr(settings, 'BOOKING_DEPOSIT_BANK_NAME', bank),
            'amount': int(payment.so_tien), 'add_info': payment.noi_dung_chuyen_khoan,
            'reference': payment.ma_tham_chieu}
