"""Append-only reductions for issued invoices."""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction

from core.models import (
    ChungTuDieuChinhHoaDon,
    ChungTuThanhToan,
    HoaDon,
)


def _whole_positive_amount(value):
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({"so_tien": "So tien dieu chinh khong hop le."})
    if amount <= 0 or amount != amount.to_integral_value():
        raise ValidationError({
            "so_tien": "So tien dieu chinh phai la so nguyen duong.",
        })
    return amount


def _effective_balances(invoices):
    adjustment_credit = Decimal("0")
    balances = {}
    for invoice in invoices:
        adjustment_credit += Decimal(invoice.tong_dieu_chinh_giam)
        base_debt = Decimal(invoice.con_no_goc)
        balances[invoice.pk] = max(base_debt - adjustment_credit, Decimal("0"))
        adjustment_credit = max(adjustment_credit - base_debt, Decimal("0"))
    return balances


def tong_cong_no_hieu_luc(*, contract, tenant):
    invoices = (
        HoaDon.objects.filter(
            hop_dong=contract,
            nguoi_chiu_trach_nhiem=tenant,
            ngay_phat_hanh__isnull=False,
        )
        .exclude(trang_thai__in=("draft", "huy"))
        .order_by("nam", "thang", "pk")
    )
    return sum((invoice.con_no for invoice in invoices), Decimal("0"))


@transaction.atomic
def tao_chung_tu_dieu_chinh_giam(
    *, invoice_id, amount, reason, actor, reference
):
    """Create one idempotent reduction without rewriting invoice history."""
    if not getattr(actor, "is_authenticated", False) or not (
        actor.is_staff or actor.is_superuser
    ):
        raise PermissionDenied("Chi quan tri vien duoc tao chung tu dieu chinh.")

    reference = (reference or "").strip()
    reason = (reason or "").strip()
    amount = _whole_positive_amount(amount)
    if not reference:
        raise ValidationError({"reference": "Ma chung tu la bat buoc."})
    if not reason:
        raise ValidationError({"reason": "Ly do dieu chinh la bat buoc."})

    existing = (
        ChungTuDieuChinhHoaDon.objects.select_for_update()
        .filter(ma_chung_tu=reference)
        .first()
    )
    if existing:
        if (
            existing.hoa_don_goc_id == invoice_id
            and existing.so_tien == amount
            and existing.ly_do == reason
        ):
            return existing, False
        raise ValidationError({
            "reference": "Ma chung tu da duoc dung cho noi dung khac.",
        })

    source = (
        HoaDon.objects.select_for_update()
        .select_related("hop_dong")
        .get(pk=invoice_id)
    )
    if source.ngay_phat_hanh is None or source.trang_thai in ("draft", "huy"):
        raise ValidationError("Chi duoc dieu chinh hoa don da phat hanh, chua huy.")

    invoices = list(
        HoaDon.objects.select_for_update()
        .filter(
            hop_dong_id=source.hop_dong_id,
            nguoi_chiu_trach_nhiem_id=source.nguoi_chiu_trach_nhiem_id,
            ngay_phat_hanh__isnull=False,
        )
        .exclude(trang_thai__in=("draft", "huy"))
        .order_by("nam", "thang", "pk")
    )
    source_index = next(
        (index for index, invoice in enumerate(invoices) if invoice.pk == source.pk),
        None,
    )
    if source_index is None:
        raise ValidationError("Hoa don goc khong nam trong pham vi cong no hop le.")

    affected_ids = [invoice.pk for invoice in invoices[source_index:]]
    if ChungTuThanhToan.objects.select_for_update().filter(
        hoa_don_id__in=affected_ids,
        trang_thai="cho_doi_soat",
    ).exists():
        raise ValidationError(
            "Dang co chung tu thanh toan cho doi soat; phai xu ly truoc khi dieu chinh."
        )

    existing_source_reductions = Decimal(source.tong_dieu_chinh_giam)
    if existing_source_reductions + amount > source.tong_tien:
        raise ValidationError({
            "so_tien": "Tong dieu chinh vuot tong nghia vu tren hoa don goc.",
        })

    balances = _effective_balances(invoices)
    available = sum(
        (balances[invoice.pk] for invoice in invoices[source_index:]),
        Decimal("0"),
    )
    if amount > available:
        raise ValidationError({
            "so_tien": "So tien dieu chinh vuot cong no hieu luc con lai.",
        })

    try:
        with transaction.atomic():
            document = ChungTuDieuChinhHoaDon.objects.create(
                hoa_don_goc=source,
                ma_chung_tu=reference,
                so_tien=amount,
                ly_do=reason,
                nguoi_thuc_hien=actor,
            )
    except IntegrityError:
        concurrent = ChungTuDieuChinhHoaDon.objects.get(ma_chung_tu=reference)
        if (
            concurrent.hoa_don_goc_id == invoice_id
            and concurrent.so_tien == amount
            and concurrent.ly_do == reason
        ):
            return concurrent, False
        raise ValidationError({
            "reference": "Ma chung tu da duoc dung cho noi dung khac.",
        })
    return document, True
