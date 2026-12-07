"""Receive trusted provider facts and apply them through the existing ledger."""
from datetime import timedelta, timezone as utc_timezone
from hashlib import sha256
import json
import os
import re
import secrets
from types import SimpleNamespace

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core.dich_vu import tien_coc
from core.dich_vu.claim_giao_dich_ngan_hang import claim_transaction, normalize_transaction_id
from core.dich_vu.payos_gateway import (
    PayOSGateway,
    PayOSUnavailable,
    PayOSOrderNotFound,
    return_origin,
)
from core.dich_vu.thanh_toan_hoa_don import settle_verified_invoice_payment
from core.dich_vu.thong_bao import create_notification
from core.models import (
    ClaimGiaoDichNganHang, HoaDon, HopDong, NhatKyThaoTac, PayOSBankEvent,
    PayOSPaymentRequest, ThanhToanCocDatPhong, YeuCauHuyDatPhong,
)


def _deposit_eligible(booking, deposit):
    tien_coc.require_open(booking, allow_expired_report=True)
    return (
        booking.trang_thai in tien_coc.DEPOSIT_PAYMENT_BOOKING_STATES
        and deposit.trang_thai == "chua_thanh_toan"
        and deposit.active_slot == 1 and deposit.phuong_thuc == "chuyen_khoan"
        and not tien_coc.room_has_rental_period_conflict(
            booking.phong, booking.ngay_nhan_phong, booking.ngay_tra_du_kien,
            exclude_booking_id=booking.pk, lock=True,
        )
        and not HopDong.objects.filter(dat_phong=booking).exists()
        and not YeuCauHuyDatPhong.objects.filter(dat_phong=booking, trang_thai="yeu_cau").exists()
    )


@transaction.atomic
def _reserve(*, deposit_id=None, invoice_id=None):
    now = timezone.now()
    expires = None
    if deposit_id is not None:
        initial = ThanhToanCocDatPhong.objects.only("dat_phong").get(pk=deposit_id)
        booking = tien_coc.locked_booking(initial.dat_phong_id)
        target = ThanhToanCocDatPhong.objects.select_for_update().get(pk=deposit_id)
        if not _deposit_eligible(booking, target) or not booking.han_thanh_toan_coc:
            raise ValidationError("Khoản cọc hiện không thể tạo QR.")
        expires = booking.han_thanh_toan_coc
        amount = target.so_tien
        scope = {"deposit_id": deposit_id}
        active_scope = {"deposit__dat_phong_id": booking.pk}
    else:
        invoice = HoaDon.objects.select_for_update().get(pk=invoice_id)
        if invoice.trang_thai not in ("chua_thanh_toan", "qua_han"):
            raise ValidationError("Hóa đơn hiện không thể tạo QR.")
        amount = invoice.con_no
        scope = {"invoice_id": invoice_id}
        active_scope = scope

    if amount <= 0 or amount != int(amount) or (expires is not None and expires <= now):
        raise ValidationError("Số tiền hoặc thời hạn thanh toán không hợp lệ.")
    active = PayOSPaymentRequest.objects.select_for_update().filter(**active_scope, active_slot=1).first()
    if active:
        if deposit_id is not None and active.deposit_id != deposit_id:
            raise ValidationError("Yêu cầu đặt phòng còn QR của lần thanh toán trước cần đối soát.")
        if active.state == active.State.REVIEW:
            raise ValidationError("Đang có giao dịch cần đối soát.")
        if active.expires_at is None or active.expires_at > now:
            if active.requested_amount != amount:
                raise ValidationError("Số tiền đã thay đổi. Cần đối soát QR cũ trước khi tạo QR khác.")
            return active, False
        raise ValidationError("QR đã hết thời hạn hiển thị. Quản lý cần kiểm tra mã cũ trước khi tạo lại.")
    return PayOSPaymentRequest.objects.create(
        **scope, requested_amount=int(amount), expires_at=expires,
        order_code=10**14 + secrets.randbelow(9 * 10**14),
    ), True


def create_payment(*, path, deposit_id=None, invoice_id=None, gateway=None):
    if not settings.PAYOS_ENABLED or bool(deposit_id) == bool(invoice_id):
        raise PayOSUnavailable
    return_origin()
    account = settings.PAYOS_RECEIVING_ACCOUNT
    if not account.isascii() or not account.isdigit() or len(account) > 40:
        raise ValidationError("Chưa cấu hình tài khoản nhận payOS đã được duyệt.")
    order, created = _reserve(deposit_id=deposit_id, invoice_id=invoice_id)
    if not created:
        return order

    return _connect_reserved_order(
        order=order, path=path, account=account, gateway=gateway
    )


def _connect_reserved_order(*, order, path, account, gateway=None):
    # An ambiguous timeout leaves this order reserved. Never generate a second
    # provider order while an operator cannot determine whether the first exists.
    result = (gateway or PayOSGateway()).create(order=order, path=path)
    link_id = result.payment_link_id
    provider_account = result.account_number
    normalized_account = (
        "".join(provider_account.split())
        if isinstance(provider_account, str)
        else ""
    )
    provider_currency = result.currency
    provider_status = result.status

    normalized_currency = (
        provider_currency.strip().upper()
        if isinstance(provider_currency, str)
        else ""
    )
    normalized_status = (
        provider_status.strip().upper()
        if isinstance(provider_status, str)
        else ""
    )

    checks = {
        "order_code": result.order_code == order.order_code,
        "amount": result.amount == order.requested_amount,
        "account_number": (
            normalized_account.isascii()
            and 0 < len(normalized_account) <= 40
            and (
                (
                    normalized_account.isdigit()
                    and normalized_account == account
                )
                or (
                    os.environ.get("PAYOS_VIRTUAL_ACCOUNT_MODE") == "true"
                    and str(result.bin).strip() == "970422"
                    and re.fullmatch(
                        r"VQR[A-Z0-9]{1,37}",
                        normalized_account
                    ) is not None
                )
            )
        ),
        "currency": normalized_currency == "VND",
        "status": normalized_status == "PENDING",
        "link_id": isinstance(link_id, str) and 0 < len(link_id) <= 64,
        "qr_payload": isinstance(result.qr_code, str) and 0 < len(result.qr_code) <= 2048,
    }
    valid = all(checks.values())

    import logging
    logger = logging.getLogger(__name__)

    logger.log(
        logging.DEBUG if valid else logging.WARNING,
        "PAYOS_RESPONSE_TRACE order=%s checks=%s "
        "currency=%r status=%r account_length=%s "
        "link_length=%s qr_length=%s",
        order.order_code,
        checks,
        result.currency,
        result.status,
        len(normalized_account),
        len(link_id) if isinstance(link_id, str) else 0,
        len(result.qr_code) if isinstance(result.qr_code, str) else 0,
    )


    if not valid:
        import logging
        logging.getLogger(__name__).warning(
            "PAYOS_CREATE_VALIDATION order=%s failed=%s",
            order.order_code,
            ",".join(name for name, passed in checks.items() if not passed),
        )
    with transaction.atomic():
        order = PayOSPaymentRequest.objects.select_for_update().get(pk=order.pk)
        if not valid or order.state != order.State.CREATING:
            if order.state == order.State.CREATING:
                order.state = order.State.REVIEW
                order.save(update_fields=["state", "updated_at"])
            return order
        order.link_id = link_id
        order.bank_bin = result.bin
        order.account_number = normalized_account
        order.account_name = result.account_name
        order.description = result.description
        order.qr_payload = result.qr_code
        order.connected_at = timezone.now()
        order.state = order.State.PENDING
        order.save()
    return order


def _received_at(value):
    try:
        stamp = parse_datetime(value)
    except (TypeError, ValueError):
        return None
    if stamp and timezone.is_naive(stamp):
        stamp = timezone.make_aware(stamp)
    return stamp


def is_verification_sample(data):
    return (data.order_code, data.amount, data.reference, data.payment_link_id,
            data.account_number, data.description) == (
        123, 3000, "TF230204212323", "124c33293c43417ab7879e14c8d9eb18",
        "12345678", "VQRIO123",
    )


def _matches_receiving_account(order, data):
    stored = order.account_number
    incoming = getattr(data, "account_number", None)

    if not stored or not isinstance(incoming, str):
        return False

    if incoming == stored:
        virtual = getattr(data, "virtual_account_number", None)
        if stored.startswith("VQR"):
            if order.bank_bin != "970422":
                return False
            if re.fullmatch(r"VQR[A-Z0-9]{1,37}", stored) is None:
                return False
            if virtual and virtual != stored:
                return False
        return True

    base = settings.PAYOS_RECEIVING_ACCOUNT
    virtual = getattr(data, "virtual_account_number", None)

    return (
        os.environ.get("PAYOS_VIRTUAL_ACCOUNT_MODE") == "true"
        and order.bank_bin == "970422"
        and re.fullmatch(r"VQR[A-Z0-9]{1,37}", stored) is not None
        and isinstance(base, str)
        and base.isascii()
        and base.isdigit()
        and incoming == base
        and (not virtual or virtual == stored)
    )


@transaction.atomic
def receive_event(data, *, auto_apply=True):
    if not settings.PAYOS_ENABLED:
        raise PayOSUnavailable
    stamp = _received_at(data.transaction_date_time)
    facts = [data.order_code, data.payment_link_id, data.amount, data.reference.strip().upper(),
             data.account_number, data.currency,
             stamp.astimezone(utc_timezone.utc).isoformat() if stamp else data.transaction_date_time, data.code]
    fingerprint = sha256(json.dumps(facts, separators=(",", ":")).encode()).hexdigest()
    order = _lock_order(PayOSPaymentRequest.objects.filter(order_code=data.order_code).first())
    event, created = PayOSBankEvent.objects.get_or_create(fingerprint=fingerprint, defaults={
        "payment_request": order, "order_code": data.order_code, "link_id": data.payment_link_id[:64],
        "bank_reference": data.reference[:100], "amount": data.amount, "received_at": stamp,
    })
    if not created:
        return event

    if not order:
        reason = "unknown_order"
    elif not order.link_id or data.payment_link_id != order.link_id:
        reason = "link_mismatch"
    elif not _matches_receiving_account(order, data):
        reason = "account_mismatch"
    elif data.code != "00" or data.currency != "VND" or not stamp or not data.reference \
            or len(data.reference) > 100 or data.amount <= 0:
        reason = "invalid_facts"
    elif stamp < order.created_at - timedelta(minutes=2) or stamp > timezone.now() + timedelta(minutes=2):
        reason = "invalid_timestamp"
    elif (order.expires_at is not None and stamp > order.expires_at) or order.state != order.State.PENDING:
        reason = "late_or_inactive"
    elif data.amount != order.requested_amount:
        reason = "underpayment" if data.amount < order.requested_amount else "overpayment"
    elif not auto_apply:
        reason = "provider_status_review"
    else:
        try:
            with transaction.atomic():
                _apply(order, event)
        except ValidationError:
            reason = "business_or_duplicate"
        else:
            return event
    event.reason = reason
    event.save(update_fields=["reason"])
    if order and order.state in (order.State.CREATING, order.State.PENDING):
        order.state = order.State.REVIEW
        order.save(update_fields=["state", "updated_at"])
    return event


def _lock_order(order):
    if order is None:
        return None
    if order.invoice_id:
        HoaDon.objects.select_for_update().get(pk=order.invoice_id)
    else:
        tien_coc.locked_booking(order.deposit.dat_phong_id)
        ThanhToanCocDatPhong.objects.select_for_update().get(pk=order.deposit_id)
    return PayOSPaymentRequest.objects.select_for_update().get(pk=order.pk)


CREATING_RECOVERY_GRACE = timedelta(seconds=60)


def recover_creating_checkout(
    *, deposit_id=None, invoice_id=None, gateway=None, path=None
):
    if not settings.PAYOS_ENABLED:
        raise PayOSUnavailable

    if bool(deposit_id) == bool(invoice_id):
        raise ValidationError("Invalid payment target.")

    scope = {"deposit_id": deposit_id} if deposit_id else {"invoice_id": invoice_id}

    order = PayOSPaymentRequest.objects.filter(
        **scope,
        active_slot=1,
        state=PayOSPaymentRequest.State.CREATING,
    ).first()

    if order is None:
        return

    if timezone.now() - order.created_at < CREATING_RECOVERY_GRACE:
        return

    provider = gateway or PayOSGateway()

    with transaction.atomic():
        locked = _lock_order(order)

        if locked.state != locked.State.CREATING:
            return

        if timezone.now() - locked.created_at < CREATING_RECOVERY_GRACE:
            return

        if (
            locked.active_slot != 1
            or locked.link_id
            or locked.qr_payload
            or locked.bank_events.exists()
        ):
            raise ValidationError("Existing payment requires reconciliation.")

        if locked.deposit_id:
            deposit = locked.deposit
            booking = deposit.dat_phong

            if (
                not _deposit_eligible(booking, deposit)
                or not booking.han_thanh_toan_coc
                or booking.han_thanh_toan_coc <= timezone.now()
                or deposit.so_tien != locked.requested_amount
            ):
                raise ValidationError("Deposit is no longer eligible.")

        else:
            invoice = locked.invoice

            if (
                invoice.trang_thai not in ("chua_thanh_toan", "qua_han")
                or invoice.con_no != locked.requested_amount
            ):
                raise ValidationError("Invoice is no longer eligible.")

        return_origin()

        try:
            current = provider.status(locked.order_code)
        except PayOSOrderNotFound:
            if not path:
                raise

            account = settings.PAYOS_RECEIVING_ACCOUNT

            if (
                not account.isascii()
                or not account.isdigit()
                or len(account) > 40
            ):
                raise ValidationError("Invalid receiving account.")

            # Reuse the same reserved order code.
            # Keep the existing active slot.
            _connect_reserved_order(
                order=locked,
                path=path,
                account=account,
                gateway=provider,
            )
            return

        _validate_status(locked, current)

        if (
            not isinstance(current.id, str)
            or not current.id
            or len(current.id) > 64
            or current.amount_paid != 0
            or current.transactions != []
        ):
            raise ValidationError("Provider payment requires reconciliation.")

        if current.status == "PENDING":
            if current.amount_remaining != locked.requested_amount:
                raise ValidationError("Unexpected remaining amount.")

            result = provider.cancel(locked.order_code)

            _validate_status(locked, result)

            if (
                result.id != current.id
                or result.status != "CANCELLED"
                or result.amount_paid != 0
                or result.transactions != []
            ):
                raise ValidationError("Unable to verify safe cancellation.")

        elif current.status in ("EXPIRED", "CANCELLED"):
            result = current

        else:
            raise ValidationError("Provider status is not safe for replacement.")

        locked.link_id = current.id
        locked.save(update_fields=["link_id", "updated_at"])

        updated = _store_provider_status(locked, result)

        if (
            updated.active_slot is not None
            or updated.state not in (
                updated.State.EXPIRED,
                updated.State.CANCELLED,
            )
        ):
            raise ValidationError("Previous payment is not safely closed.")


def recover_expired_checkout(*, deposit_id=None, invoice_id=None, gateway=None):
    if bool(deposit_id) == bool(invoice_id):
        raise ValidationError("Invalid payment target.")

    scope = {"deposit_id": deposit_id} if deposit_id else {"invoice_id": invoice_id}

    order = PayOSPaymentRequest.objects.filter(
        **scope,
        active_slot=1,
        state=PayOSPaymentRequest.State.PENDING,
        expires_at__lte=timezone.now(),
    ).first()

    if order is None or not order.link_id:
        return

    status = (gateway or PayOSGateway()).status(order.order_code)
    _validate_status(order, status)

    if (
        status.status not in {"EXPIRED", "CANCELLED"}
        or status.amount_paid != 0
        or status.transactions != []
    ):
        raise ValidationError(
            "QR c\u0169 ch\u01b0a \u0111\u01b0\u1ee3c x\u00e1c minh an to\u00e0n. "
            "Vui l\u00f2ng ki\u1ec3m tra l\u1ea1i."
        )

    with transaction.atomic():
        locked = _lock_order(order)
        _validate_status(locked, status)

        if locked.bank_events.exists():
            raise ValidationError("Payment requires reconciliation.")

        if locked.active_slot is None and locked.state in (
            locked.State.EXPIRED, locked.State.CANCELLED
        ):
            return

        if (
            locked.state != locked.State.PENDING
            or locked.active_slot != 1
            or locked.expires_at is None
            or locked.expires_at > timezone.now()
        ):
            raise ValidationError("Payment state changed.")

        _store_provider_status(locked, status)


def refresh_provider_status(order, gateway=None):
    status = (gateway or PayOSGateway()).status(order.order_code)
    return _store_provider_status(order, status)


def cancel_unpaid_request(order, *, actor, note, gateway=None):
    note = note.strip()
    if not actor.is_active or not actor.is_staff or not actor.has_perm("core.reconcile_payos"):
        raise ValidationError("Không có quyền hủy yêu cầu payOS.")
    review_recovery = order.state == order.State.REVIEW
    if not note or len(note) > 500 or (
        order.state not in (order.State.PENDING, order.State.CREATING)
        and not review_recovery
    ):
        raise ValidationError("Cần yêu cầu đang chờ thanh toán và lý do hủy hợp lệ.")
    if review_recovery:
        if not order.deposit_id or order.bank_events.exists():
            raise ValidationError("Yêu cầu review có giao dịch hoặc không phải cọc; cần đối soát thủ công.")
        deposit = order.deposit
        if deposit.trang_thai != "chua_thanh_toan" or deposit.so_tien_thuc_nhan is not None:
            raise ValidationError("Khoản cọc đã có trạng thái tài chính; không thể hủy QR review.")

    provider = gateway or PayOSGateway()
    current = provider.status(order.order_code)
    _validate_status(order, current)
    if current.amount_paid or current.status != "PENDING":
        return _store_provider_status(order, current)
    if review_recovery and (
        not isinstance(current.id, str)
        or not current.id
        or len(current.id) > 64
        or current.transactions
    ):
        raise ValidationError("Trạng thái provider thiếu định danh link hoặc có giao dịch cần đối soát.")

    result = provider.cancel(order.order_code)
    if (
        current.id != result.id
        or result.order_code != order.order_code
        or result.amount != order.requested_amount
        or result.status != "CANCELLED"
        or result.amount_paid
        or result.transactions
    ):
        raise ValidationError("Mã liên kết payOS thay đổi trong lúc hủy yêu cầu.")
    with transaction.atomic():
        if review_recovery:
            order = _lock_order(order)
            if (
                order.state != order.State.REVIEW
                or order.bank_events.exists()
                or not order.deposit_id
                or order.deposit.trang_thai != "chua_thanh_toan"
                or order.deposit.so_tien_thuc_nhan is not None
                or order.link_id not in (None, current.id)
            ):
                raise ValidationError("Yêu cầu đã thay đổi hoặc phát sinh giao dịch; cần đối soát thủ công.")
            order.link_id = current.id
            order.connected_at = order.connected_at or timezone.now()
            order.save(update_fields=["link_id", "connected_at", "updated_at"])
        order = _store_provider_status(order, result)
        NhatKyThaoTac.objects.create(nguoi_thuc_hien=actor, hanh_dong="huy", module="payOS",
                                     doi_tuong="PayOSPaymentRequest", doi_tuong_id=order.pk,
                                     tieu_de="Yêu cầu hủy QR payOS", noi_dung=note,
                                     du_lieu_moi={"state": order.state})
    return order


def _validate_status(order, status):
    if (status.order_code != order.order_code or status.amount != order.requested_amount
            or (order.link_id and status.id != order.link_id)):
        raise ValidationError("Trạng thái payOS không khớp yêu cầu đã lưu.")


def _store_provider_status(order, status):
    _validate_status(order, status)
    terminal = status.status in {"CANCELLED", "EXPIRED"}
    payments = status.transactions if (
        status.amount_paid > 0
        and (terminal or status.status in {"PAID", "UNDERPAID"})
    ) else []
    payments_match = (payments and all(0 < item.amount <= 2**53 - 1 for item in payments)
                      and sum(item.amount for item in payments) == status.amount_paid)
    with transaction.atomic():
        order = _lock_order(order)
        was_paid = order.state == order.State.PAID
        if payments_match:
            reviewed = []
            for item in payments:
                reviewed.append(receive_event(SimpleNamespace(
                    order_code=order.order_code, payment_link_id=status.id,
                    amount=item.amount, reference=item.reference, account_number=item.account_number,
                    virtual_account_number=getattr(item, "virtual_account_number", None),
                    currency="VND", code="00", transaction_date_time=item.transaction_date_time,
                ), auto_apply=(
                    not was_paid
                    and bool(order.link_id)
                    and status.status == "PAID"
                    and len(payments) == 1
                    and status.amount_paid == order.requested_amount
                )))
            order.refresh_from_db()
            if was_paid:
                return order
            if not terminal or any(event.state == event.State.REVIEW for event in reviewed):
                return order
        elif status.amount_paid:
            # Preserve settled orders when provider data is incomplete.
            if order.state in (
                order.State.PAID,
                order.State.EXPIRED,
                order.State.CANCELLED,
            ):
                import logging
                logging.getLogger(__name__).warning(
                    "PAYOS_INCOMPLETE_TERMINAL_SNAPSHOT order=%s state=%s",
                    order.order_code,
                    order.state,
                )
                return order
            # Keep amount-only or inconsistent snapshots in the review queue.
            order.state = order.State.REVIEW
        if was_paid:
            return order
        if terminal and (not status.amount_paid or payments_match) and not order.bank_events.filter(state="review").exists():
            order.state = order.State.CANCELLED if status.status == "CANCELLED" else order.State.EXPIRED
            order.active_slot = None
        order.save(update_fields=["state", "active_slot", "updated_at"])
    return order


def can_apply_review(event):
    return event.reason in {"underpayment", "overpayment", "late_or_inactive", "provider_status_review"}


@transaction.atomic
def review_event(*, event_id, actor, action, note):
    if not actor.is_active or not actor.is_staff or not actor.has_perm("core.reconcile_payos"):
        raise ValidationError("Không có quyền đối soát payOS.")
    note = note.strip()
    if not note or len(note) > 500:
        raise ValidationError("Nhập lý do đối soát, tối đa 500 ký tự.")
    initial = PayOSBankEvent.objects.select_related("payment_request").get(pk=event_id)
    order = _lock_order(initial.payment_request)
    event = PayOSBankEvent.objects.select_for_update().get(pk=event_id)
    if event.state != event.State.REVIEW:
        raise ValidationError("Giao dịch này đã được xử lý.")
    if action == "apply" and order and can_apply_review(event):
        _apply(order, event, actor=actor)
    elif action == "close":
        event.state = event.State.CLOSED
    else:
        raise ValidationError("Giao dịch cần xử lý qua nghiệp vụ đối soát hiện có.")
    event.review_note = note
    event.reviewer = actor
    event.reviewed_at = timezone.now()
    event.save(update_fields=["state", "review_note", "reviewer", "reviewed_at"])
    NhatKyThaoTac.objects.create(nguoi_thuc_hien=actor, hanh_dong="thanh_toan", module="payOS",
                                 doi_tuong="PayOSBankEvent", doi_tuong_id=event.pk,
                                 tieu_de="Xử lý đối soát payOS", noi_dung=note)
    return event


def _apply(order, event, actor=None):
    reference = normalize_transaction_id(event.bank_reference)
    if order.invoice_id:
        invoice = HoaDon.objects.select_for_update().get(pk=order.invoice_id)
        if actor is None and invoice.con_no != order.requested_amount:
            raise ValidationError("Số dư hóa đơn đã thay đổi.")
        settle_verified_invoice_payment(invoice_id=invoice.pk, amount=event.amount,
                                        transaction_reference=reference, received_at=event.received_at,
                                        confirmation_source="payos", actor=actor)
        claim = ClaimGiaoDichNganHang.objects.get(ma_giao_dich_chuan=reference)
    else:
        initial = ThanhToanCocDatPhong.objects.only("dat_phong").get(pk=order.deposit_id)
        booking = tien_coc.locked_booking(initial.dat_phong_id)
        deposit = ThanhToanCocDatPhong.objects.select_for_update().get(pk=order.deposit_id)
        on_time = (booking.han_thanh_toan_coc and event.received_at <= booking.han_thanh_toan_coc
                   and (order.expires_at is None or event.received_at <= order.expires_at))
        eligible = (
            on_time
            and order.state not in (order.State.CANCELLED, order.State.EXPIRED)
            and _deposit_eligible(booking, deposit)
        )
        if actor is None and (not eligible or event.amount != deposit.so_tien):
            raise ValidationError("Yêu cầu giữ phòng không còn đủ điều kiện.")
        if deposit.so_tien_thuc_nhan or deposit.trang_thai not in ("chua_thanh_toan", "da_huy", "tu_choi"):
            raise ValidationError("Khoản cọc đang đối soát hoặc đã có số tiền thực nhận.")
        claim = claim_transaction(reference=reference, source="payos")
        previous = deposit.trang_thai
        if not eligible:
            deposit.trang_thai = "da_doi_soat_mat_quyen"
        elif event.amount < deposit.so_tien:
            deposit.trang_thai = "da_doi_soat_thieu"
        else:
            deposit.trang_thai = "da_xac_nhan"
            deposit.nguon_xac_nhan = "payos"
            deposit.thoi_diem_xac_nhan = timezone.now()
        if actor is not None:
            deposit.nguoi_xac_nhan = actor
            deposit.thoi_diem_admin_xac_nhan = timezone.now()
        deposit.so_tien_thuc_nhan = event.amount
        deposit.thoi_diem_thuc_nhan = event.received_at
        deposit.ma_giao_dich_ngan_hang_xac_nhan = event.bank_reference
        deposit.ma_giao_dich_ngan_hang_xac_nhan_chuan = reference
        deposit.save()
        tien_coc.audit(actor, deposit, previous, deposit.trang_thai)
        create_notification(recipient=booking.nguoi_thue, notice_type="dat_phong",
                            title="Giao dịch tiền cọc payOS đã được đối soát",
                            text="Xem kết quả và trạng thái giữ phòng trong chi tiết đặt phòng.",
                            reference=f"PAYOS:DEPOSIT:{order.pk}", url=f"/dat-phong-cua-toi/{booking.pk}/")
    event.claim = claim
    event.state = event.State.APPLIED
    event.reviewed_at = timezone.now()
    event.save(update_fields=["claim", "state", "reviewed_at"])
    if event.amount < order.requested_amount and order.active_slot:
        # The provider can still accept transfers for an UNDERPAID link.
        order.state = order.State.REVIEW
    else:
        order.state = order.State.PAID
        order.active_slot = None
    order.save(update_fields=["state", "active_slot", "updated_at"])
