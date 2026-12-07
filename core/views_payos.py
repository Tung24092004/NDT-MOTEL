from io import BytesIO

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import DatabaseError, transaction
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from core.dich_vu import payos_payments, tien_coc
from core.dich_vu.payos_gateway import PayOSGateway, PayOSInvalidSignature, PayOSUnavailable
from core.models import (
    DatPhong,
    HoaDon,
    HopDong,
    PayOSBankEvent,
    PayOSPaymentRequest,
    YeuCauHuyDatPhong,
)


@transaction.non_atomic_requests
@csrf_exempt
@require_POST
def webhook(request):
    if not settings.PAYOS_ENABLED:
        raise Http404
    try:
        length = int(request.META.get("CONTENT_LENGTH") or "0")
    except (ValueError, TypeError):
        return HttpResponse(status=400)
    if length <= 0:
        return HttpResponse(status=400)
    if length > 32 * 1024:
        return HttpResponse(status=413)
    body = request.read(length)
    if len(body) != length:
        return HttpResponse(status=400)
    try:
        facts = PayOSGateway().verify(body)
        if not (0 < facts.order_code <= 2**53 - 1 and 0 <= facts.amount <= 2**53 - 1):
            return HttpResponse(status=400)
        if not payos_payments.is_verification_sample(facts):
            payos_payments.receive_event(facts)
    except PayOSInvalidSignature:
        return HttpResponse(status=400)
    except (DatabaseError, ImportError, PayOSUnavailable):
        return HttpResponse(status=503)
    return JsonResponse({"received": True})


def _require_tenant(request):
    if not settings.PAYOS_ENABLED or not request.user.is_authenticated or request.user.is_staff or request.user.is_superuser:
        raise Http404


def _owned_order(request, order_code):
    _require_tenant(request)
    return get_object_or_404(PayOSPaymentRequest.objects.select_related("deposit__dat_phong", "invoice").filter(
        Q(deposit__dat_phong__nguoi_thue__tai_khoan=request.user,
          deposit__dat_phong__nguoi_thue__dang_hoat_dong=True)
        | Q(invoice__nguoi_chiu_trach_nhiem__tai_khoan=request.user,
            invoice__nguoi_chiu_trach_nhiem__dang_hoat_dong=True),
    ), order_code=order_code)


def _snapshot(order):
    due = order.invoice.con_no if order.invoice_id else None
    state = _display_state(order, due=due)
    event = order.bank_events.filter(state=PayOSBankEvent.State.APPLIED).order_by("-pk").first()
    if event and order.invoice_id and due > 0:
        state = "partial"
    if event and order.deposit_id:
        if order.deposit.trang_thai == "da_doi_soat_thieu":
            state = "partial"
        elif order.deposit.trang_thai == "da_doi_soat_mat_quyen":
            state = "late"
        elif order.deposit.trang_thai not in ("da_xac_nhan", "da_hoan_tien"):
            state = "review"
    if state in ("review", "expired", "cancelled") and not event and order.bank_events.filter(
        reason="late_or_inactive", state=PayOSBankEvent.State.REVIEW,
    ).exists():
        state = "late_review"
    return {"state": state, "event": event, "due": due}


@never_cache
def render_checkout(request, *, booking=None, booking_state=None, invoice=None, order=None, support=None):
    if order is None and settings.PAYOS_ENABLED:
        filters = {"deposit__dat_phong": booking} if booking else {"invoice": invoice}
        order = PayOSPaymentRequest.objects.select_related("deposit__dat_phong", "invoice").filter(**filters).order_by("-pk").first()
    state = {"state": "ready", "event": None}
    if order:
        state = _snapshot(order)
    if booking:
        booking_state = booking_state or {}
        deposit = booking_state.get("payment") or (order.deposit if order else None)
        due = deposit.so_tien if deposit else booking.tien_coc_du_kien
        back_url = reverse("chi_tiet_dat_phong_cua_toi", args=[booking.pk])
        submit_url = reverse("thanh_toan_coc_cua_toi", args=[booking.pk])
        kind, item = "deposit", booking
        receipts = ()
        if not order:
            status = getattr(deposit, "trang_thai", "")
            state["state"] = {"da_xac_nhan": "paid", "cho_xac_nhan": "review",
                              "da_doi_soat_thieu": "partial", "da_doi_soat_mat_quyen": "late",
                              "da_huy": "cancelled", "da_hoan_tien": "refunded"}.get(
                status, "expired" if booking_state.get("expired") else "ready",
            )
            if booking.trang_thai in ("da_huy", "tu_choi") and state["state"] == "ready":
                state["state"] = "cancelled"
    else:
        due = state.get("due") if order else invoice.con_no
        back_url = reverse("chi_tiet_hoa_don_cua_toi", args=[invoice.pk])
        submit_url = reverse("thanh_toan_hoa_don_cua_toi", args=[invoice.pk])
        kind, item, deposit = "invoice", invoice, None
        receipts = list(invoice.lich_su_thanh_toan.filter(da_vo_hieu=False).order_by("-pk")[:4])
        if not order:
            state["state"] = {"da_thanh_toan": "paid", "cho_xac_nhan": "review", "huy": "cancelled"}.get(
                invoice.trang_thai, "ready",
            )
    eligible = booking_state.get("can_pay") if booking else invoice.trang_thai in ("chua_thanh_toan", "qua_han")
    creating_recovery = bool(
        order
        and order.state == order.State.CREATING
        and order.active_slot == 1
        and not order.link_id
        and not order.qr_payload
        and state["state"] in ("creating", "expired")
    )

    recovery_delay_ms = 0

    if creating_recovery:
        remaining = (
            order.created_at
            + payos_payments.CREATING_RECOVERY_GRACE
            - timezone.now()
        ).total_seconds()

        if remaining > 0:
            recovery_delay_ms = int(remaining * 1000) + 1000

    recoverable = bool(
        order
        and order.state == order.State.PENDING
        and order.active_slot == 1
        and order.link_id
        and order.expires_at is not None
        and order.expires_at <= timezone.now()
        and state["state"] == "expired"
    )

    can_start = bool(settings.PAYOS_ENABLED and eligible and due > 0 and (
        creating_recovery or recoverable or
        not order or (order.active_slot is None and order.state in (order.State.EXPIRED, order.State.CANCELLED)
                      and state["state"] != "late_review")
    ))
    return render(request, "core/tenant/payos_payment.html", {
        **state, "order": order, "booking": booking, "invoice": invoice, "deposit": deposit,
        "booking_state": booking_state, "due": due, "back_url": back_url, "submit_url": submit_url,
        "start_url": reverse("payos_start", args=[kind, item.pk]), "support": support or {},
        "enabled": settings.PAYOS_ENABLED, "can_start": can_start,
        "recovery_delay_ms": recovery_delay_ms, "bank_name": settings.PAYOS_BANK_NAME,
        "receipts": receipts, "last_receipt": receipts[0] if receipts and state["state"] == "paid" else None,
    })


@transaction.non_atomic_requests
@require_POST
def start(request, kind, pk):
    _require_tenant(request)
    if kind == "deposit":
        booking = get_object_or_404(DatPhong, pk=pk, nguoi_thue__tai_khoan=request.user,
                                    nguoi_thue__dang_hoat_dong=True)
        path = reverse("thanh_toan_coc_cua_toi", args=[pk])
    elif kind == "invoice":
        get_object_or_404(HoaDon, pk=pk, nguoi_chiu_trach_nhiem__tai_khoan=request.user,
                          nguoi_chiu_trach_nhiem__dang_hoat_dong=True)
        path = reverse("thanh_toan_hoa_don_cua_toi", args=[pk])
    else:
        raise Http404
    try:
        if kind == "deposit":
            deposit = tien_coc.get_or_create_deposit(actor=request.user, booking_id=booking.pk)
            payos_payments.recover_creating_checkout(deposit_id=deposit.pk, path=path)
            payos_payments.recover_expired_checkout(deposit_id=deposit.pk)
            order = payos_payments.create_payment(path=path, deposit_id=deposit.pk)
        else:
            payos_payments.recover_creating_checkout(invoice_id=pk, path=path)
            payos_payments.recover_expired_checkout(invoice_id=pk)
            order = payos_payments.create_payment(path=path, invoice_id=pk)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect(path)
    except (ImportError, PayOSUnavailable):
        messages.warning(request, "Chưa nhận được xác nhận tạo QR. Đừng chuyển tiền khi chưa thấy QR hợp lệ.")
        return redirect(path)
    return redirect("payos_payment", order_code=order.order_code)


def _display_state(order, *, due=None):
    if order.state in (order.State.PENDING, order.State.CREATING):
        if order.expires_at is not None and order.expires_at <= timezone.now():
            return order.State.EXPIRED
        if order.deposit_id:
            if (order.deposit.trang_thai != "chua_thanh_toan"
                    or order.deposit.dat_phong.trang_thai
                    not in tien_coc.DEPOSIT_PAYMENT_BOOKING_STATES
                    or HopDong.objects.filter(
                        dat_phong=order.deposit.dat_phong,
                    ).exists()
                    or YeuCauHuyDatPhong.objects.filter(
                        dat_phong=order.deposit.dat_phong,
                        trang_thai="yeu_cau",
                    ).exists()):
                return order.State.REVIEW
        elif (order.invoice.trang_thai not in ("chua_thanh_toan", "qua_han")
              or (order.invoice.con_no if due is None else due) != order.requested_amount):
            return order.State.REVIEW
    return order.state


@never_cache
@require_GET
def payment(request, order_code):
    order = _owned_order(request, order_code)
    if order.deposit_id:
        from core.views_dat_phong import payment_state

        booking = order.deposit.dat_phong
        return render_checkout(request, booking=booking, booking_state=payment_state(booking), order=order)
    return render_checkout(request, invoice=order.invoice, order=order)


@never_cache
@require_GET
def payment_status(request, order_code):
    order = _owned_order(request, order_code)
    snapshot = _snapshot(order)
    event = snapshot.pop("event")
    if order.invoice_id and event:
        snapshot["collected"] = str(order.invoice.da_thu)
    snapshot["receipt"] = ({
        "amount": str(event.amount), "reference": event.bank_reference,
        "received_at": timezone.localtime(event.received_at).strftime("%d/%m/%Y %H:%M") if event.received_at else "",
    } if event else None)
    return JsonResponse(snapshot)


@never_cache
@require_GET
def payment_qr(request, order_code):
    order = _owned_order(request, order_code)
    if _display_state(order) != order.State.PENDING or not order.qr_payload:
        raise Http404
    import qrcode

    output = BytesIO()
    qrcode.make(order.qr_payload).save(output, format="PNG")
    return HttpResponse(output.getvalue(), content_type="image/png", headers={"X-Content-Type-Options": "nosniff"})


def _admin(request, permission):
    if not request.user.is_staff or not request.user.has_perm(f"core.{permission}"):
        raise PermissionDenied


@never_cache
@require_GET
def bank_admin(request, screen="channel"):
    _admin(request, "view_payosbankevent")
    if screen == "channel":
        channel = PayOSPaymentRequest.objects.filter(connected_at__isnull=False).order_by("-connected_at", "-pk").first()
        return render(request, "core/payos_admin.html", {
            "screen": screen, "channel": channel, "enabled": settings.PAYOS_ENABLED,
            "bank_name": settings.PAYOS_BANK_NAME,
            "credentials_configured": settings.PAYOS_CREDENTIALS_CONFIGURED,
        })
    events = PayOSBankEvent.objects.select_related(
        "payment_request__deposit__dat_phong__phong", "payment_request__deposit__dat_phong__nguoi_thue",
        "payment_request__invoice__hop_dong__dat_phong__phong", "payment_request__invoice__nguoi_chiu_trach_nhiem",
    ).filter(state=PayOSBankEvent.State.REVIEW).order_by("-created_at", "-pk")
    query = request.GET.get("q", "").strip()[:100]
    if query:
        terms = Q(bank_reference__icontains=query) | Q(link_id__icontains=query)
        if query.isascii() and query.isdigit() and len(query) <= 16:
            terms |= Q(order_code=int(query))
        events = events.filter(terms)
    for key, lookup in (("from", "created_at__date__gte"), ("to", "created_at__date__lte")):
        try:
            day = parse_date(request.GET.get(key, ""))
        except ValueError:
            day = None
        if day:
            events = events.filter(**{lookup: day})
    return render(request, "core/payos_admin.html", {
        "screen": screen, "page": Paginator(events, 25).get_page(request.GET.get("page")),
        "orders": PayOSPaymentRequest.objects.filter(state__in=("creating", "pending", "review")).order_by("-pk")[:25],
        "q": query,
    })


@never_cache
@require_GET
def bank_event(request, pk):
    _admin(request, "view_payosbankevent")
    event = get_object_or_404(PayOSBankEvent, pk=pk)
    return render(request, "core/payos_admin.html", {
        "screen": "event", "event": event,
        "can_apply": event.payment_request_id and payos_payments.can_apply_review(event),
    })


@require_POST
def bank_review(request, pk):
    _admin(request, "reconcile_payos")
    get_object_or_404(PayOSBankEvent, pk=pk)
    try:
        payos_payments.review_event(event_id=pk, actor=request.user, action=request.POST.get("action", ""),
                                   note=request.POST.get("note", ""))
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        messages.success(request, "Đã lưu kết quả đối soát.")
    return redirect("payos_bank_event", pk=pk)


@transaction.non_atomic_requests
@require_POST
def bank_refresh(request, pk):
    _admin(request, "reconcile_payos")
    order = get_object_or_404(PayOSPaymentRequest, pk=pk)
    try:
        if request.POST.get("action") == "cancel":
            updated = payos_payments.cancel_unpaid_request(order, actor=request.user, note=request.POST.get("note", ""))
        else:
            updated = payos_payments.refresh_provider_status(order)
    except (ImportError, PayOSUnavailable, ValidationError):
        messages.error(request, "Không thể xác minh trạng thái yêu cầu từ payOS.")
    else:
        messages.info(request, f"Trạng thái yêu cầu {updated.order_code}: {updated.get_state_display()}.")
    return redirect("payos_bank_reconciliation")
