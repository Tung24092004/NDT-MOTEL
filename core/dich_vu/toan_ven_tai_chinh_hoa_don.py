"""Atomic invoice receipt reversal and excess-refund writers."""

from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from core.dich_vu.chung_tu_thanh_toan import (
    create_for_invoice_excess_refund,
    mark_reviewed,
)
from core.dich_vu.claim_giao_dich_ngan_hang import (
    claim_outbound_transaction,
    normalize_transaction_id,
)
from core.models import DuThuaThanhToanHoaDon, HoaDon, LichSuThanhToan, NhatKyThaoTac


@dataclass(frozen=True)
class ReceiptVoidResult:
    invoice: HoaDon
    receipt: LichSuThanhToan
    invalidated_excess_id: int | None


@transaction.atomic
def void_latest_invoice_receipt(*, invoice_id, actor):
    """Void one receipt while preserving processed-money history and balances."""
    invoice = HoaDon.objects.select_for_update().get(pk=invoice_id)
    receipts = list(
        LichSuThanhToan.objects.select_for_update()
        .filter(hoa_don=invoice, da_vo_hieu=False)
        .order_by("pk")
    )
    if not receipts:
        raise ValidationError("Hóa đơn không có biên nhận còn hiệu lực để hủy.")
    receipt = receipts[-1]
    excesses = list(
        DuThuaThanhToanHoaDon.objects.select_for_update()
        .filter(lich_su_thanh_toan__in=receipts)
        .order_by("pk")
    )
    excess = next(
        (item for item in excesses if item.lich_su_thanh_toan_id == receipt.pk),
        None,
    )
    if excess and excess.trang_thai != "cho_xu_ly":
        raise ValidationError(
            "Khoản dư của biên nhận đã được chuyển hoặc hoàn; không thể hủy trực tiếp."
        )

    receipt.da_vo_hieu = True
    receipt.nguoi_vo_hieu = actor
    receipt.thoi_diem_vo_hieu = timezone.now()
    receipt.save(update_fields=["da_vo_hieu", "nguoi_vo_hieu", "thoi_diem_vo_hieu"])
    if excess:
        excess.trang_thai = "da_vo_hieu"
        excess.nguoi_xu_ly = actor
        excess.thoi_diem_xu_ly = timezone.now()
        excess.save(update_fields=["trang_thai", "nguoi_xu_ly", "thoi_diem_xu_ly"])

    remaining_receipts = receipts[:-1]
    settled = invoice.con_no == 0
    invoice.trang_thai = "da_thanh_toan" if settled else (
        "qua_han"
        if invoice.han_thanh_toan and invoice.han_thanh_toan < timezone.localdate()
        else "chua_thanh_toan"
    )
    if settled and remaining_receipts:
        last_receipt = remaining_receipts[-1]
        invoice.ngay_thanh_toan = last_receipt.thoi_diem_thuc_nhan or last_receipt.thoi_diem
        invoice.phuong_thuc = last_receipt.phuong_thuc
        invoice.ma_giao_dich = last_receipt.ma_giao_dich
        invoice.nguoi_xac_nhan = last_receipt.nguoi_thuc_hien
    else:
        invoice.ngay_thanh_toan = None
        invoice.phuong_thuc = ""
        invoice.ma_giao_dich = ""
        invoice.nguoi_xac_nhan = None
    invoice.save(update_fields=[
        "trang_thai", "ngay_thanh_toan", "phuong_thuc", "ma_giao_dich",
        "nguoi_xac_nhan", "ngay_cap_nhat",
    ])
    return ReceiptVoidResult(invoice, receipt, excess.pk if excess else None)


@transaction.atomic
def record_invoice_excess_refund(*, excess_id, actor, refund_reference, uploaded_evidence):
    """Record a real excess refund only with private evidence and a global claim."""
    stub = DuThuaThanhToanHoaDon.objects.only(
        "lich_su_thanh_toan_id",
    ).get(pk=excess_id)
    receipt_stub = LichSuThanhToan.objects.only("hoa_don_id").get(
        pk=stub.lich_su_thanh_toan_id,
    )
    HoaDon.objects.select_for_update().get(pk=receipt_stub.hoa_don_id)
    LichSuThanhToan.objects.select_for_update().get(pk=stub.lich_su_thanh_toan_id)
    excess = DuThuaThanhToanHoaDon.objects.select_for_update().get(pk=excess_id)
    reference = normalize_transaction_id(refund_reference)
    if excess.trang_thai == "da_hoan_tien":
        if excess.ma_giao_dich_hoan == reference and hasattr(excess, "chung_tu_hoan_tien"):
            return excess, False
        raise ValidationError("Khoản dư đã được xử lý bằng giao dịch khác.")
    if excess.trang_thai != "cho_xu_ly":
        raise ValidationError("Khoản dư không còn chờ hoàn tiền.")
    if uploaded_evidence is None:
        raise ValidationError("Cần tải chứng từ hoàn tiền để đối soát.")

    evidence = None
    try:
        evidence = create_for_invoice_excess_refund(
            actor=actor,
            excess=excess,
            uploaded=uploaded_evidence,
            refund_reference=reference,
        )
        claim_outbound_transaction(
            reference=reference,
            source="hoan_du_hoa_don",
            target=f"invoice_excess:{excess.pk}",
            evidence=evidence,
        )
        mark_reviewed(
            evidence,
            accepted=True,
            reviewer=actor,
            note="Admin xác nhận chứng từ hoàn khoản thanh toán dư.",
            acceptance_source="admin_refund_manual",
        )
        excess.trang_thai = "da_hoan_tien"
        excess.ma_giao_dich_hoan = reference
        excess.nguoi_xu_ly = actor
        excess.thoi_diem_xu_ly = timezone.now()
        excess.save(update_fields=[
            "trang_thai", "ma_giao_dich_hoan", "nguoi_xu_ly", "thoi_diem_xu_ly",
        ])
        NhatKyThaoTac.objects.create(
            nguoi_thuc_hien=actor,
            hanh_dong="cap_nhat",
            module="Hoan du hoa don",
            doi_tuong="DuThuaThanhToanHoaDon",
            doi_tuong_id=excess.pk,
            tieu_de="Xac nhan hoan khoan thanh toan du",
            du_lieu_cu={"trang_thai": "cho_xu_ly"},
            du_lieu_moi={
                "trang_thai": "da_hoan_tien",
                "ma_giao_dich_hoan": reference,
                "chung_tu_id": evidence.pk,
            },
        )
        return excess, True
    except Exception:
        if evidence and evidence.anh and evidence.anh.name:
            evidence.anh.storage.delete(evidence.anh.name)
        raise
