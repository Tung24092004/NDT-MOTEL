"""OCR verification policy for demo payments; not a live banking verifier."""
from hashlib import sha256
from decimal import Decimal, ROUND_CEILING

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.ocr_chung_tu_thanh_toan import (
    matches_expected_payment_reference,
    normalize_payment_reference,
    read_receipt,
)
from core.models import ChungTuThanhToan, HoaDon, HopDong, ThanhToanCocDatPhong, YeuCauHuyDatPhong


FAILURE_MESSAGES = {
    "unreadable": "Không thể đọc đủ thông tin trên ảnh chứng từ.",
    "wrong_amount": "Số tiền trên ảnh không khớp chính xác với hóa đơn.",
    "wrong_reference": "Mã thanh toán trên ảnh không khớp với hóa đơn.",
    "not_completed": "Ảnh chưa thể hiện giao dịch đã thành công.",
    "missing_transaction": "Ảnh thiếu mã giao dịch để chống ghi nhận trùng.",
    "duplicate": "Chứng từ hoặc mã giao dịch này đã được sử dụng.",
}


DEPOSIT_FAILURE_MESSAGES = {
    **FAILURE_MESSAGES,
    "wrong_amount": "Số tiền trên ảnh không khớp chính xác với khoản cọc.",
    "wrong_reference": "Nội dung chuyển khoản trên ảnh không khớp với khoản cọc.",
    "booking_unavailable": "Dat phong khong con du dieu kien de tu dong xac nhan tien coc.",
}

REASSESSABLE_DEPOSIT_OCR_FAILURES = {"wrong_reference", "wrong_amount"}
REASSESSABLE_INVOICE_OCR_FAILURES = {
    "wrong_reference", "wrong_amount", "missing_transaction",
}


def thousand_mode_enabled():
    """Reduced-value OCR checks are only available in an explicit DEBUG setup."""
    return bool(settings.DEBUG and getattr(settings, "PAYMENT_THOUSAND_MODE", False))


def expected_transfer_amount(invoice, *, thousand_mode=False):
    """Return the OCR/QR amount without changing the invoice's VND balance.

    Thousand mode rounds a positive VND balance *up* to a whole transferred
    đồng, so a valid invoice can never yield a zero-value transfer.
    """
    amount = Decimal(invoice.con_no)
    if amount <= 0:
        raise ValidationError("Hóa đơn không còn số tiền hợp lệ để thanh toán.")
    if not thousand_mode:
        return amount
    scaled = (amount / Decimal("1000")).to_integral_value(rounding=ROUND_CEILING)
    if scaled <= 0:
        raise ValidationError("Số tiền kiểm thử phải lớn hơn 0 đồng.")
    return scaled


def payment_reference(invoice, *, thousand_mode=False):
    """Use the existing compact, invoice-specific reference in VietQR."""
    return legacy_payment_reference(invoice, thousand_mode=thousand_mode)


def long_payment_reference(invoice, *, thousand_mode=False):
    """Preserve the previous full reference for existing receipts."""
    room_code = invoice.hop_dong.dat_phong.phong.so_phong.strip().upper()
    return (
        f"THANH TOAN HOA DON NDT MOTEL PHONG {room_code} "
        f"{invoice.thang:02d} {invoice.nam:04d} HD{invoice.pk}"
    )


def legacy_payment_reference(invoice, *, thousand_mode=False):
    """Return the pre-change reference accepted for already-created receipts."""
    prefix = "NDTMOTEL-T-HD" if thousand_mode else "NDTMOTEL-HD"
    return f"{prefix}{invoice.pk}-{invoice.thang:02d}{invoice.nam % 100:02d}"


def accepted_payment_references(invoice, *, thousand_mode=False):
    """Exact normalized references accepted during the compatibility window."""
    return {
        normalize_payment_reference(payment_reference(invoice, thousand_mode=thousand_mode)),
        normalize_payment_reference(long_payment_reference(invoice, thousand_mode=thousand_mode)),
    }


def _reject(evidence, code):
    evidence.ket_qua_ocr = "tu_choi"
    evidence.ly_do_ocr = code
    evidence.thoi_diem_ocr = timezone.now()
    evidence.trang_thai = "tu_choi"
    evidence.save(update_fields=["ket_qua_ocr", "ly_do_ocr", "thoi_diem_ocr", "trang_thai", "ngay_cap_nhat"])
    return code


def _send_invoice_for_review(invoice, evidence):
    from core.dich_vu.thong_bao_quan_tri import notify_admin_event

    invoice.trang_thai = "cho_xac_nhan"
    invoice.phuong_thuc = "chuyen_khoan"
    invoice.save(update_fields=["trang_thai", "phuong_thuc", "ngay_cap_nhat"])
    notify_admin_event(
        reference=f"INVOICE:{invoice.pk}:OCR_REVIEW:{evidence.pk}",
        notification_type="thanh_toan", title="Chứng từ hóa đơn cần đối soát",
        text="Kiểm tra giao dịch thực nhận trước khi xác nhận hóa đơn.",
        url=reverse("chi_tiet_hoa_don", args=[invoice.pk]),
    )
    return "reference_review_pending"


def _mark_unreadable_for_review(evidence):
    evidence.ket_qua_ocr = "tu_choi"
    evidence.ly_do_ocr = "unreadable"
    evidence.thoi_diem_ocr = timezone.now()
    evidence.save(update_fields=["ket_qua_ocr", "ly_do_ocr", "thoi_diem_ocr", "ngay_cap_nhat"])


@transaction.atomic
def assess_and_settle(*, invoice, evidence, uploaded, thousand_mode=False):
    """Extract receipt facts, then submit them for independent reconciliation."""
    if thousand_mode and not thousand_mode_enabled():
        raise ValidationError("Chế độ kiểm thử theo đơn vị nghìn chỉ được bật trong môi trường phát triển.")
    uploaded.seek(0)
    payload = uploaded.read()
    uploaded.seek(0)
    digest = sha256(payload).hexdigest()
    facts = read_receipt(uploaded)
    if not facts:
        if thousand_mode:
            return _reject(evidence, "unreadable")
        _mark_unreadable_for_review(evidence)
        return _send_invoice_for_review(invoice, evidence)
    if not facts.completed:
        return _reject(evidence, "not_completed")
    expected_amount = expected_transfer_amount(invoice, thousand_mode=thousand_mode)
    if facts.amount != int(expected_amount):
        return _reject(evidence, "wrong_amount")
    reference_matches = any(
        matches_expected_payment_reference(facts.payment_reference, expected)
        for expected in accepted_payment_references(
            invoice, thousand_mode=thousand_mode,
        )
    )
    if not reference_matches and thousand_mode:
        return _reject(evidence, "wrong_reference")
    if not facts.transaction_reference:
        return _reject(evidence, "missing_transaction")
    # A missing or mismatched reference can NEVER auto-settle a different bill.
    # Keep the previous explicit Admin exception path for legacy transfers.
    manual_reference_review = not reference_matches
    try:
        with transaction.atomic():
            evidence.hash_anh = digest
            evidence.ma_giao_dich_ocr = facts.transaction_reference
            evidence.ket_qua_ocr = "tu_choi" if manual_reference_review else "dat"
            evidence.ly_do_ocr = "wrong_reference" if manual_reference_review else ""
            evidence.thoi_diem_ocr = timezone.now()
            evidence.save(update_fields=["hash_anh", "ma_giao_dich_ocr", "ket_qua_ocr", "ly_do_ocr", "thoi_diem_ocr", "ngay_cap_nhat"])
    except IntegrityError:
        return _reject(evidence, "duplicate")
    if thousand_mode:
        # This is deliberately evidence-only: never turn a reduced transfer
        # into a real invoice receipt, notification, or ledger entry.
        evidence.trang_thai = "da_chap_nhan"
        evidence.nguon_chap_nhan = "ocr_thousand_test"
        evidence.save(update_fields=["trang_thai", "nguon_chap_nhan", "ngay_cap_nhat"])
        return "thousand_test_complete"
    if manual_reference_review:
        invoice.trang_thai = "cho_xac_nhan"
        invoice.phuong_thuc = "chuyen_khoan"
        invoice.save(update_fields=["trang_thai", "phuong_thuc", "ngay_cap_nhat"])
        # Input evidence is already pending and the invoice is locked by caller.
        # Keep the original reference and image, and reserve the OCR identifiers.
        # The existing Admin settlement service must verify receipt facts.
        from core.dich_vu.thong_bao_quan_tri import notify_admin_event
        notify_admin_event(
            reference=f"INVOICE:{invoice.pk}:REFERENCE_REVIEW:{evidence.pk}",
            notification_type="thanh_toan",
            title="Chứng từ hóa đơn cần đối soát mã thanh toán",
            text=f"Hóa đơn HD{invoice.pk}: OCR đọc đúng số tiền nhưng mã không khớp; kiểm tra giao dịch thực nhận trước khi xác nhận.",
            url=reverse("chi_tiet_hoa_don", args=[invoice.pk]),
        )
        return "reference_review_pending"
    return _send_invoice_for_review(invoice, evidence)



@transaction.atomic
def reassess_rejected_invoice_evidence(
    *, actor, invoice_id, evidence_id, thousand_mode=False,
):
    """Run the canonical OCR policy again against one immutable upload."""
    invoice = (
        HoaDon.objects.select_for_update()
        .select_related(
            "nguoi_chiu_trach_nhiem",
            "hop_dong__dat_phong__phong",
        )
        .get(pk=invoice_id)
    )
    evidence = ChungTuThanhToan.objects.select_for_update().get(
        pk=evidence_id, hoa_don=invoice,
    )
    if (
        invoice.nguoi_chiu_trach_nhiem.tai_khoan_id
        != getattr(actor, "pk", None)
        or invoice.trang_thai not in ("chua_thanh_toan", "qua_han")
        or invoice.con_no <= 0
        or evidence.trang_thai != "tu_choi"
        or evidence.ly_do_ocr not in REASSESSABLE_INVOICE_OCR_FAILURES
        or evidence.nguoi_tai_len_id != getattr(actor, "pk", None)
    ):
        raise ValidationError(
            "Chứng từ hóa đơn này không đủ điều kiện đánh giá lại OCR."
        )
    if ChungTuThanhToan.objects.select_for_update().filter(
        hoa_don=invoice, trang_thai="cho_doi_soat",
    ).exists():
        raise ValidationError(
            "Hóa đơn đã có chứng từ khác đang chờ đối soát."
        )

    evidence.trang_thai = "cho_doi_soat"
    evidence.save(update_fields=["trang_thai", "ngay_cap_nhat"])
    evidence.anh.open("rb")
    try:
        return assess_and_settle(
            invoice=invoice,
            evidence=evidence,
            uploaded=evidence.anh,
            thousand_mode=thousand_mode,
        )
    finally:
        evidence.anh.close()


def _reject_deposit(*, actor, payment, evidence, code):
    """Reject an OCR deposit attempt without writing manual/bank fields."""
    from core.dich_vu.tien_coc import audit as audit_deposit

    _reject(evidence, code)
    old_status = payment.trang_thai
    payment.trang_thai = "tu_choi"
    payment.ly_do_tu_choi = DEPOSIT_FAILURE_MESSAGES[code]
    payment.save(update_fields=["trang_thai", "ly_do_tu_choi", "active_slot", "ngay_cap_nhat"])
    audit_deposit(actor, payment, old_status, payment.trang_thai)
    return code


@transaction.atomic
def assess_and_confirm_deposit(*, actor, payment_id, evidence_id, uploaded):
    """Apply the OCR evidence policy to one locked deposit payment.

    A matching receipt stays pending until an independent bank reconciliation.
    """
    from core.dich_vu.thong_bao_dat_phong import notify_admins
    from core.dich_vu.tien_coc import locked_booking, reconciliation_entitlement

    payment_stub = ThanhToanCocDatPhong.objects.only("dat_phong_id").get(pk=payment_id)
    booking = locked_booking(payment_stub.dat_phong_id)
    payment = ThanhToanCocDatPhong.objects.select_for_update().get(pk=payment_id, dat_phong=booking)
    evidence = ChungTuThanhToan.objects.select_for_update().get(pk=evidence_id, giao_dich_coc=payment)
    if payment.trang_thai != "cho_xac_nhan" or evidence.trang_thai != "cho_doi_soat":
        raise ValidationError("Chung tu coc nay da duoc xu ly.")

    uploaded.seek(0)
    payload = uploaded.read()
    uploaded.seek(0)
    digest = sha256(payload).hexdigest()
    facts = read_receipt(uploaded)
    if not facts:
        _mark_unreadable_for_review(evidence)
        notify_admins(booking=booking, event=f"DEPOSIT_OCR_REVIEW:{evidence.pk}",
                      title="Chứng từ cọc cần đối soát thủ công", text="OCR không đọc được chứng từ.",
                      url=reverse("chi_tiet_dat_phong", args=[booking.pk]))
        return payment
    if not facts.completed:
        return _reject_deposit(actor=actor, payment=payment, evidence=evidence, code="not_completed")
    if facts.amount != int(payment.so_tien):
        return _reject_deposit(actor=actor, payment=payment, evidence=evidence, code="wrong_amount")
    if not matches_expected_payment_reference(
        facts.payment_reference, payment.noi_dung_chuyen_khoan,
    ):
        return _reject_deposit(actor=actor, payment=payment, evidence=evidence, code="wrong_reference")
    if not facts.transaction_reference:
        return _reject_deposit(actor=actor, payment=payment, evidence=evidence, code="missing_transaction")
    try:
        with transaction.atomic():
            evidence.hash_anh = digest
            evidence.ma_giao_dich_ocr = facts.transaction_reference
            evidence.ket_qua_ocr = "dat"
            evidence.ly_do_ocr = ""
            evidence.thoi_diem_ocr = timezone.now()
            evidence.save(update_fields=["hash_anh", "ma_giao_dich_ocr", "ket_qua_ocr", "ly_do_ocr", "thoi_diem_ocr", "ngay_cap_nhat"])
    except IntegrityError:
        return _reject_deposit(actor=actor, payment=payment, evidence=evidence, code="duplicate")

    cancellation_pending = YeuCauHuyDatPhong.objects.select_for_update().filter(
        dat_phong=booking, trang_thai="yeu_cau"
    ).exists()
    contract_exists = HopDong.objects.select_for_update().filter(dat_phong=booking).exists()
    if cancellation_pending or contract_exists or not reconciliation_entitlement(booking, payment):
        return _reject_deposit(actor=actor, payment=payment, evidence=evidence, code="booking_unavailable")

    notify_admins(
        booking=booking,
        event=f"DEPOSIT_OCR_REVIEW:{evidence.pk}",
        title="Chứng từ cọc cần đối soát",
        text="OCR đọc được chứng từ. Kiểm tra giao dịch thực nhận trước khi xác nhận.",
        url=reverse("chi_tiet_dat_phong", args=[booking.pk]),
    )
    return payment


@transaction.atomic
def reassess_rejected_deposit_evidence(*, actor, payment_id, evidence_id):
    """Re-evaluate one parser-related rejection using its immutable upload.

    This is deliberately narrow: it can reopen only the same tenant's
    rejected evidence whose sole OCR failure is known to be reassessable. The
    normal deposit OCR service still performs every verification and all final
    state transitions.
    """
    payment_stub = ThanhToanCocDatPhong.objects.only("dat_phong_id").get(pk=payment_id)
    from core.dich_vu.tien_coc import locked_booking

    booking = locked_booking(payment_stub.dat_phong_id)
    payment = ThanhToanCocDatPhong.objects.select_for_update().get(pk=payment_id, dat_phong=booking)
    evidence = ChungTuThanhToan.objects.select_for_update().get(pk=evidence_id, giao_dich_coc=payment)
    if (
        payment.trang_thai != "tu_choi"
        or evidence.trang_thai != "tu_choi"
        or evidence.ly_do_ocr not in REASSESSABLE_DEPOSIT_OCR_FAILURES
        or evidence.nguoi_tai_len_id != getattr(actor, "pk", None)
    ):
        raise ValidationError("Chung tu nay khong du dieu kien danh gia lai OCR.")

    # Reopen only the canonical service's input states.  The evidence file and
    # binding remain immutable, and assess_and_confirm_deposit owns acceptance.
    payment.trang_thai = "cho_xac_nhan"
    payment.ly_do_tu_choi = ""
    payment.save(update_fields=["trang_thai", "ly_do_tu_choi", "active_slot", "ngay_cap_nhat"])
    evidence.trang_thai = "cho_doi_soat"
    evidence.save(update_fields=["trang_thai", "ngay_cap_nhat"])
    evidence.anh.open("rb")
    try:
        return assess_and_confirm_deposit(
            actor=actor, payment_id=payment.pk, evidence_id=evidence.pk, uploaded=evidence.anh,
        )
    finally:
        evidence.anh.close()
