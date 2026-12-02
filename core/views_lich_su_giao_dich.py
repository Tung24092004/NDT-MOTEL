"""Read-only payment history projected from the existing settlement records."""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import connection
from django.db.models import BigIntegerField, Case, CharField, DecimalField, F, Func, Q, Sum, Value, When
from django.db.models.functions import Cast, Coalesce, Collate, Concat, NullIf
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from core.models import (
    ChungTuThanhToan, DuThuaThanhToanHoaDon, LichSuThanhToan, PayOSBankEvent,
    QuyetDinhTaiChinhHuyDatPhong, QuyetToanCocDatPhong, QuyetToanCocTraPhong,
    ThanhToanCocDatPhong,
)


INVOICE, DEPOSIT, REFUND, BANK = "invoice", "deposit", "refund", "bank"
RECEIVED, REFUNDED, PENDING, REJECTED, CLOSED = "received", "refunded", "pending", "rejected", "closed"
TYPES = {INVOICE: "Hóa đơn", DEPOSIT: "Tiền cọc", REFUND: "Hoàn tiền", BANK: "Chưa ghép khoản thu"}
STATES = {
    RECEIVED: "Đã ghi nhận", REFUNDED: "Đã hoàn tiền", PENDING: "Chờ đối soát",
    REJECTED: "Đã từ chối / vô hiệu", CLOSED: "Đã đóng đối soát",
}
SOURCE_LABELS = {
    "receipt": "Biên nhận nội bộ", "deposit": "Hồ sơ tiền cọc",
    "invoice-report": "Ảnh chứng từ người thuê", "bank": "Sự kiện payOS",
    "deposit-refund": "Quyết toán cọc", "cancellation-refund": "Quyết định hủy đặt phòng",
    "checkout-refund": "Quyết toán trả phòng", "invoice-refund": "Hoàn dư hóa đơn",
}
METHODS = {"chuyen_khoan": "Chuyển khoản", "tien_mat": "Tiền mặt"}


def _text(value):
    return Value(value, output_field=CharField())


def _union_text(expression):
    """Give every textual UNION column one MariaDB charset and collation."""
    expression = Cast(expression, CharField())
    if connection.vendor == "mysql":
        expression = Func(
            expression,
            function="CONVERT",
            template="CONVERT(%(expressions)s USING utf8mb4)",
            output_field=CharField(),
        )
        expression = Collate(expression, "utf8mb4_unicode_ci")
    return expression


def _state(when, then, default):
    return Case(When(when, then=_text(then)), default=_text(default))


def _scope(model, owner, user):
    if user.is_staff:
        permission = f"core.view_{model._meta.model_name}"
        return model.objects.all() if user.has_perm(permission) else model.objects.none()
    return model.objects.filter(**{f"{owner}__tai_khoan": user, f"{owner}__dang_hoat_dong": True})


def _rows(query, key, kind, status, date, amount, reference, subject, *,
          invoice=None, booking=None, method=None):
    return query.order_by().annotate(
        txn_source=_union_text(_text(key)),
        txn_kind=_union_text(_text(kind) if isinstance(kind, str) else kind),
        txn_state=_union_text(_text(status) if isinstance(status, str) else status),
        txn_when=date,
        txn_amount=Cast(amount, DecimalField(max_digits=22, decimal_places=0)),
        txn_reference=_union_text(reference),
        txn_subject=_union_text(subject),
        txn_invoice=F(invoice) if invoice else Value(None, output_field=BigIntegerField()),
        txn_booking=F(booking) if booking else Value(None, output_field=BigIntegerField()),
        txn_method=_union_text(method if method is not None else _text("")),
    )


def _invoice_label(path):
    return Concat(_text("HĐ-"), Cast(path, CharField()))


def _sources(user):
    invoice_owner = "hoa_don__nguoi_chiu_trach_nhiem"
    deposit_owner = "dat_phong__nguoi_thue"
    deposit_received = Q(
        trang_thai__in=("da_xac_nhan", "da_hoan_tien", "da_doi_soat_thieu", "da_doi_soat_mat_quyen"),
        so_tien_thuc_nhan__gt=0,
        thoi_diem_thuc_nhan__isnull=False,
        nguon_xac_nhan__in=("admin_manual", "payos"),
    )
    deposits = _scope(ThanhToanCocDatPhong, deposit_owner, user).filter(
        deposit_received | Q(trang_thai__in=("cho_xac_nhan", "tu_choi")),
    )
    invoice_reports = _scope(ChungTuThanhToan, invoice_owner, user).filter(
        hoa_don_id__isnull=False, trang_thai__in=("cho_doi_soat", "tu_choi"),
    )
    bank = PayOSBankEvent.objects.exclude(state=PayOSBankEvent.State.APPLIED)
    if not user.is_staff:
        bank = bank.filter(
            Q(payment_request__deposit__dat_phong__nguoi_thue__tai_khoan=user,
              payment_request__deposit__dat_phong__nguoi_thue__dang_hoat_dong=True)
            | Q(payment_request__invoice__nguoi_chiu_trach_nhiem__tai_khoan=user,
                payment_request__invoice__nguoi_chiu_trach_nhiem__dang_hoat_dong=True),
        )
    return {
        "receipt": _rows(
            _scope(LichSuThanhToan, invoice_owner, user).exclude(hoa_don__trang_thai="draft"),
            "receipt", INVOICE, _state(Q(da_vo_hieu=True), REJECTED, RECEIVED),
            Coalesce("thoi_diem_thuc_nhan", "thoi_diem"), F("so_tien"), F("ma_giao_dich"),
            _invoice_label("hoa_don_id"), invoice="hoa_don_id", method=F("phuong_thuc"),
        ),
        "deposit": _rows(
            deposits, "deposit", DEPOSIT,
            Case(When(deposit_received, then=_text(RECEIVED)),
                 When(trang_thai="tu_choi", then=_text(REJECTED)), default=_text(PENDING)),
            Coalesce("thoi_diem_thuc_nhan", "thoi_diem_user_bao_da_thanh_toan", "ngay_tao"),
            Case(When(deposit_received, then=F("so_tien_thuc_nhan")), default=F("so_tien")),
            Coalesce(NullIf("ma_giao_dich_ngan_hang_xac_nhan", _text("")), NullIf("ma_giao_dich", _text("")), "ma_tham_chieu"),
            F("dat_phong__ma_hien_thi"), booking="dat_phong_id", method=F("phuong_thuc"),
        ),
        "invoice-report": _rows(
            invoice_reports, "invoice-report", INVOICE, _state(Q(trang_thai="tu_choi"), REJECTED, PENDING),
            F("ngay_tao"), Value(None, output_field=DecimalField()), F("ma_doi_chieu"),
            _invoice_label("hoa_don_id"), invoice="hoa_don_id", method=_text("chuyen_khoan"),
        ),
        "bank": _rows(
            bank, "bank", Case(When(payment_request__deposit_id__isnull=False, then=_text(DEPOSIT)),
                               When(payment_request__invoice_id__isnull=False, then=_text(INVOICE)),
                               default=_text(BANK)),
            _state(Q(state=PayOSBankEvent.State.CLOSED), CLOSED, PENDING),
            Coalesce("received_at", "created_at"), F("amount"), F("bank_reference"),
            Coalesce("payment_request__deposit__dat_phong__ma_hien_thi",
                     Case(When(payment_request__invoice_id__isnull=False, then=_invoice_label("payment_request__invoice_id")),
                          default=_text("Chưa ghép hồ sơ"))),
            booking="payment_request__deposit__dat_phong_id", invoice="payment_request__invoice_id",
            method=_text("chuyen_khoan"),
        ),
        "deposit-refund": _rows(
            _scope(QuyetToanCocDatPhong, f"giao_dich_coc__{deposit_owner}", user).filter(ket_qua="hoan_tien"),
            "deposit-refund", REFUND, REFUNDED, F("thoi_diem"), F("so_tien"), F("ma_giao_dich_hoan_tien"),
            F("giao_dich_coc__dat_phong__ma_hien_thi"), booking="giao_dich_coc__dat_phong_id",
        ),
        "cancellation-refund": _rows(
            _scope(QuyetDinhTaiChinhHuyDatPhong, f"giao_dich_coc__{deposit_owner}", user).filter(so_tien_hoan__gt=0),
            "cancellation-refund", REFUND, REFUNDED, F("thoi_diem"), F("so_tien_hoan"), F("ma_giao_dich_hoan_tien"),
            F("giao_dich_coc__dat_phong__ma_hien_thi"), booking="giao_dich_coc__dat_phong_id",
        ),
        "checkout-refund": _rows(
            _scope(QuyetToanCocTraPhong, "nguoi_nhan", user).filter(trang_thai_hoan="da_hoan_tien"),
            "checkout-refund", REFUND, REFUNDED, F("thoi_diem_hoan_tien"), F("tien_hoan"), F("ma_giao_dich_hoan_tien"),
            F("giao_dich_coc__dat_phong__ma_hien_thi"), booking="giao_dich_coc__dat_phong_id",
        ),
        "invoice-refund": _rows(
            _scope(DuThuaThanhToanHoaDon, f"lich_su_thanh_toan__{invoice_owner}", user).filter(trang_thai="da_hoan_tien"),
            "invoice-refund", REFUND, REFUNDED, F("thoi_diem_xu_ly"), F("so_tien"), F("ma_giao_dich_hoan"),
            _invoice_label("lich_su_thanh_toan__hoa_don_id"), invoice="lich_su_thanh_toan__hoa_don_id",
        ),
    }


FIELDS = (
    "pk", "txn_source", "txn_kind", "txn_state", "txn_when", "txn_amount", "txn_reference",
    "txn_subject", "txn_invoice", "txn_booking", "txn_method",
)


def _require_viewer(request):
    if not request.user.is_authenticated:
        raise Http404
    if request.user.is_staff and not request.user.has_perm("core.view_payosbankevent"):
        raise PermissionDenied


def _date_filter(query, key, value):
    try:
        day = parse_date(value)
        if day:
            if key == "to":
                day += timedelta(days=1)
            boundary = timezone.make_aware(datetime.combine(day, time.min))
            return query.filter(**{"txn_when__lt" if key == "to" else "txn_when__gte": boundary})
    except (ValueError, OverflowError):
        pass
    return query


def _filtered(query, filters):
    if filters["q"]:
        query = query.filter(Q(txn_reference__icontains=filters["q"]) | Q(txn_subject__icontains=filters["q"]))
    if filters["kind"] in TYPES:
        query = query.filter(txn_kind=filters["kind"])
    if filters["state"] in STATES:
        query = query.filter(txn_state=filters["state"])
    for key in ("from", "to"):
        query = _date_filter(query, key, filters[key])
    return query


def _totals(sources):
    totals = {"invoice": Decimal(0), "deposit": Decimal(0), "refund": Decimal(0)}
    for key, kind in (
        ("receipt", INVOICE), ("deposit", DEPOSIT), ("deposit-refund", REFUND),
        ("cancellation-refund", REFUND), ("checkout-refund", REFUND), ("invoice-refund", REFUND),
    ):
        state = REFUNDED if kind == REFUND else RECEIVED
        totals[kind] += sources[key].filter(txn_state=state).aggregate(total=Sum("txn_amount"))["total"] or 0
    totals["paid"] = totals["invoice"] + totals["deposit"]
    return totals


@never_cache
@require_GET
def transaction_history(request, admin_only=False):
    _require_viewer(request)
    if admin_only and not request.user.is_staff:
        raise PermissionDenied
    filters = {key: request.GET.get(key, "").strip()[:100] for key in ("q", "kind", "state", "from", "to")}
    sources = {key: _filtered(query, filters) for key, query in _sources(request.user).items()}
    queries = [query.values(*FIELDS) for query in sources.values()]
    history = queries[0].union(*queries[1:], all=True).order_by("-txn_when", "txn_source", "-pk")
    page = Paginator(history, 20).get_page(request.GET.get("page"))
    for item in page:
        item["type_label"] = TYPES[item["txn_kind"]]
        item["state_label"] = STATES[item["txn_state"]]
    return render(request, "core/giao_dich_list.html", {
        "page": page, "filters": filters, "types": TYPES, "states": STATES,
        "totals": _totals(sources) if request.GET.get("lookup") == "1" else None,
        "window_mode": "drawer" if request.user.is_staff else "detail",
    })


@never_cache
@require_GET
def transaction_detail(request, source, pk):
    _require_viewer(request)
    query = _sources(request.user).get(source)
    if query is None:
        raise Http404
    item = get_object_or_404(query.values(*FIELDS), pk=pk)
    item["type_label"] = TYPES[item["txn_kind"]]
    item["state_label"] = STATES[item["txn_state"]]
    evidence = None
    confirmation = ""
    if source == "receipt":
        evidence = query.values_list("chung_tu_id", flat=True).get(pk=pk)
        confirmation = "Biên nhận đã ghi sổ" if item["txn_state"] == RECEIVED else ""
    elif source == "deposit":
        facts = query.values("chung_tu__pk", "nguon_xac_nhan").get(pk=pk)
        evidence = facts["chung_tu__pk"]
        confirmation = dict(ThanhToanCocDatPhong.NGUON_XAC_NHAN).get(facts["nguon_xac_nhan"], "")
    elif source == "invoice-report":
        evidence = pk
    elif request.user.is_staff and source in ("checkout-refund", "invoice-refund"):
        evidence = query.values_list("chung_tu_hoan_tien__pk", flat=True).get(pk=pk)
    return render(request, "core/giao_dich_detail.html", {
        "item": item, "source_label": SOURCE_LABELS[source], "confirmation": confirmation,
        "method": METHODS.get(item["txn_method"]), "evidence": evidence,
    })
