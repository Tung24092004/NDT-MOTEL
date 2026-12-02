"""Present OCR proposals without treating them as actual bank credit."""
from django.core.exceptions import ValidationError

from core.dich_vu.chung_tu_thanh_toan import active_invoice_attempt


def review_facts(invoice, evidence):
    """Return stored OCR hints only; never re-run OCR while rendering a page."""
    if (
        invoice.trang_thai != "cho_xac_nhan"
        or invoice.phuong_thuc != "chuyen_khoan"
        or evidence is None
        or evidence.hoa_don_id != invoice.pk
        or evidence.trang_thai != "cho_doi_soat"
        or not evidence.hash_anh
        or not evidence.ma_giao_dich_ocr
        or not evidence.thoi_diem_ocr
        or not (
            evidence.ket_qua_ocr == "dat"
            or (
                evidence.ket_qua_ocr == "tu_choi"
                and evidence.ly_do_ocr == "wrong_reference"
            )
        )
    ):
        return None
    return {
        "invoice": invoice.pk,
        "attempt": evidence.pk,
        "proposed_transaction_reference": evidence.ma_giao_dich_ocr,
        "reference_warning": evidence.ly_do_ocr == "wrong_reference",
    }


def prepare_review(invoice, actor):
    """Expose hints to staff, but never mint an OCR settlement token."""
    if not getattr(actor, "is_authenticated", False) or not (
        actor.is_staff or actor.is_superuser
    ):
        return {}
    if invoice.trang_thai != "cho_xac_nhan" or invoice.phuong_thuc != "chuyen_khoan":
        return {}
    try:
        return review_facts(invoice, active_invoice_attempt(invoice)) or {}
    except Exception:
        return {}


def confirm_review(*, invoice_id, actor, token):
    """Reject legacy OCR-only confirmation tokens fail closed.

    Admin must use the normal reconciliation form with an amount and bank
    transaction reference independently verified from the receiving account.
    """
    raise ValidationError(
        "OCR chỉ là dữ liệu đề xuất. Vui lòng đối chiếu tiền thực nhận và "
        "nhập số tiền, mã giao dịch ngân hàng để xác nhận."
    )
