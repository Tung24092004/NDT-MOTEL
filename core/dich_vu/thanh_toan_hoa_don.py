"""Authoritative settlement primitive for already-verified invoice payments."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from core.dich_vu import chung_tu_thanh_toan
from core.dich_vu.claim_giao_dich_ngan_hang import claim_transaction
from core.dich_vu.thong_bao import create_notification
from core.models import DuThuaThanhToanHoaDon, HoaDon, LichSuThanhToan


@dataclass(frozen=True)
class InvoiceSettlement:
    invoice: HoaDon
    receipt: LichSuThanhToan
    settled: bool


def _amount(value):
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Số tiền thực nhận không hợp lệ.")
    if amount <= 0:
        raise ValidationError("Số tiền thực nhận phải lớn hơn 0.")
    return amount


@transaction.atomic
def settle_verified_invoice_payment(*, invoice_id, amount, transaction_reference="",
                                   actor=None, expected_attempt_id="", received_at=None,
                                   confirmation_source="hoa_don_manual"):
    """Apply one trusted payment fact. Call only after source verification.

    The caller must already have independently verified the bank or cash receipt.
    """
    if confirmation_source not in {"hoa_don_manual", "payos"}:
        raise ValidationError("Nguồn xác nhận không được phép ghi nhận tiền thực nhận.")
    invoice = HoaDon.objects.select_for_update().select_related(
        "hop_dong__dat_phong__nguoi_thue"
    ).get(pk=invoice_id)
    if invoice.trang_thai == "huy":
        raise ValidationError("Hóa đơn đã hủy, không thể xác nhận thanh toán.")
    if invoice.trang_thai == "da_thanh_toan":
        raise ValidationError("Hóa đơn này đã được thanh toán trước đó.")
    provider_payment = confirmation_source == "payos"
    allowed = ("chua_thanh_toan", "qua_han", "cho_xac_nhan") if provider_payment else ("cho_xac_nhan",)
    if invoice.trang_thai not in allowed:
        raise ValidationError("Chỉ có thể xác nhận hóa đơn đang chờ đối soát thanh toán.")
    method = "chuyen_khoan" if provider_payment else invoice.phuong_thuc
    if method not in ("tien_mat", "chuyen_khoan"):
        raise ValidationError("Vui lòng chọn phương thức thanh toán hợp lệ.")

    evidence = chung_tu_thanh_toan.active_invoice_attempt(invoice, for_update=True)
    if expected_attempt_id and (not evidence or str(evidence.pk) != str(expected_attempt_id)):
        raise ValidationError("Chứng từ được chọn không còn là attempt đang chờ đối soát.")
    if provider_payment and (evidence or invoice.trang_thai == "cho_xac_nhan"):
        raise ValidationError("Hóa đơn có yêu cầu đối soát đang xử lý.")
    if method == "chuyen_khoan" and not (evidence or provider_payment):
        raise ValidationError("Không tìm thấy chứng từ đang chờ đối soát cho hóa đơn này.")
    reference = (transaction_reference or "").strip()
    if method == "chuyen_khoan" and not reference:
        raise ValidationError("Cần mã giao dịch/ngân hàng thực nhận cho chuyển khoản.")

    amount = _amount(amount)
    received_at = received_at or timezone.now()
    outstanding = invoice.con_no
    if method == "chuyen_khoan":
        claim_transaction(
            reference=reference,
            source=confirmation_source,
            evidence=evidence,
        )
    receipt = LichSuThanhToan.objects.create(
        hoa_don=invoice, so_tien=amount, phuong_thuc=method,
        ma_giao_dich=reference,
        noi_dung=f"Xác nhận thực nhận hóa đơn {invoice.thang}/{invoice.nam}.",
        nguoi_thuc_hien=actor, chung_tu=evidence, thoi_diem_thuc_nhan=received_at,
    )
    if amount > outstanding:
        DuThuaThanhToanHoaDon.objects.create(
            lich_su_thanh_toan=receipt, so_tien=amount - outstanding,
        )
    settled = invoice.con_no == 0
    invoice.trang_thai = "da_thanh_toan" if settled else (
        "qua_han" if invoice.han_thanh_toan < timezone.localdate() else "chua_thanh_toan"
    )
    invoice.ngay_thanh_toan = received_at if settled else None
    invoice.ma_giao_dich = reference if settled else ""
    invoice.nguoi_xac_nhan = actor
    invoice.phuong_thuc = method
    invoice.save(update_fields=["trang_thai", "ngay_thanh_toan", "ma_giao_dich", "nguoi_xac_nhan", "phuong_thuc", "ngay_cap_nhat"])
    if evidence:
        chung_tu_thanh_toan.mark_reviewed(
            evidence, accepted=True, reviewer=actor,
            acceptance_source="admin",
        )
    create_notification(
        recipient=invoice.nguoi_chiu_trach_nhiem,
        reference=f"INVOICE:{invoice.pk}:PAYMENT_CONFIRMED:{receipt.pk}",
        notice_type="thanh_toan",
        title="Thanh toán hóa đơn đã được xác nhận" if settled else "Đã ghi nhận một phần thanh toán hóa đơn",
        text=f"Đã ghi nhận {amount:,} đồng cho hóa đơn {invoice.thang}/{invoice.nam}.",
        url=f"/hoa-don-cua-toi/{invoice.pk}/",
    )
    return InvoiceSettlement(invoice=invoice, receipt=receipt, settled=settled)
