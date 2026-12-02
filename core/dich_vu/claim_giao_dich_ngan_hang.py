"""Database-backed claims for accepted inbound and outbound bank events."""

from hashlib import sha256
import unicodedata

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.functions import Trim, Upper

from core.models import (
    ClaimGiaoDichNganHang,
    ChungTuThanhToan,
    DuThuaThanhToanHoaDon,
    LichSuThanhToan,
    QuyetDinhTaiChinhHuyDatPhong,
    QuyetToanCocDatPhong,
    QuyetToanCocTraPhong,
    ThanhToanCocDatPhong,
)


DUPLICATE_MESSAGE = "Mã giao dịch ngân hàng hoặc chứng từ này đã được ghi nhận thanh toán."
OUTBOUND_DUPLICATE_MESSAGE = "Mã giao dịch hoàn tiền đã được dùng cho nghiệp vụ khác."


def normalize_transaction_id(value):
    normalized = unicodedata.normalize("NFKC", str(value or "")).strip().upper()
    if not normalized:
        raise ValidationError("Cần mã giao dịch ngân hàng thực nhận.")
    if len(normalized) > 100:
        raise ValidationError("Mã giao dịch ngân hàng quá dài.")
    return normalized


def evidence_digest(evidence):
    if evidence.hash_anh:
        return evidence.hash_anh
    try:
        digest = sha256()
        with evidence.anh.open("rb") as uploaded:
            for chunk in iter(lambda: uploaded.read(64 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except (OSError, ValueError):
        raise ValidationError("Không thể đọc chứng từ để kiểm tra trùng lặp.") from None


def _legacy_transaction_exists(canonical, evidence):
    if ThanhToanCocDatPhong.objects.filter(
        ma_giao_dich_ngan_hang_xac_nhan_chuan=canonical,
    ).exists():
        return True
    # OCR evidence alone does not prove receipt of real funds.
    # Preserve accepted historical evidence, excluding test-only acceptance.
    ocr = ChungTuThanhToan.objects.filter(
        ma_giao_dich_ocr__iexact=canonical,
        trang_thai="da_chap_nhan",
    ).exclude(
        nguon_chap_nhan="ocr_thousand_test",
    )
    if evidence:
        ocr = ocr.exclude(pk=evidence.pk)
    if ocr.exists():
        return True
    return LichSuThanhToan.objects.filter(
        phuong_thuc="chuyen_khoan", da_vo_hieu=False,
    ).annotate(_canonical=Upper(Trim("ma_giao_dich"))).filter(
        _canonical=canonical,
    ).exists()


def claim_transaction(*, reference, source, evidence=None, image_hash=None):
    canonical = normalize_transaction_id(reference)
    digest = image_hash or (evidence_digest(evidence) if evidence else None)
    if _legacy_transaction_exists(canonical, evidence):
        raise ValidationError(DUPLICATE_MESSAGE)
    historical_image = ChungTuThanhToan.objects.filter(hash_anh=digest) if digest else None
    if historical_image is not None:
        if evidence:
            historical_image = historical_image.exclude(pk=evidence.pk)
        if historical_image.exists():
            raise ValidationError(DUPLICATE_MESSAGE)
    try:
        with transaction.atomic():
            return ClaimGiaoDichNganHang.objects.create(
                ma_giao_dich_chuan=canonical,
                hash_anh=digest,
                nguon=source,
                huong="inbound",
                chung_tu=evidence,
            )
    except IntegrityError:
        raise ValidationError(DUPLICATE_MESSAGE) from None


def _canonical_ref(queryset, field, canonical):
    return queryset.annotate(_canonical=Upper(Trim(field))).filter(_canonical=canonical)


def _legacy_outbound_exists(canonical, target):
    checks = [
        ("invoice_excess:", DuThuaThanhToanHoaDon, "ma_giao_dich_hoan"),
        ("booking_deposit:", QuyetToanCocDatPhong, "ma_giao_dich_hoan_tien"),
        ("booking_cancellation:", QuyetDinhTaiChinhHuyDatPhong, "ma_giao_dich_hoan_tien"),
        ("checkout_deposit:", QuyetToanCocTraPhong, "ma_giao_dich_hoan_tien"),
    ]
    for prefix, model, field in checks:
        queryset = model.objects.exclude(**{field: None}).exclude(**{field: ""})
        if target.startswith(prefix):
            target_id = target[len(prefix):].split(":", 1)[0]
            if target_id.isdigit():
                queryset = queryset.exclude(pk=int(target_id))
        if _canonical_ref(queryset, field, canonical).exists():
            return True
    return False


def claim_outbound_transaction(*, reference, source, target, evidence=None, image_hash=None):
    """Claim one refund reference, idempotently for exactly one stable target."""
    canonical = normalize_transaction_id(reference)
    target = str(target or "").strip()
    if not target or len(target) > 120:
        raise ValidationError("Đích giao dịch hoàn tiền không hợp lệ.")
    digest = image_hash or (evidence_digest(evidence) if evidence else None)
    with transaction.atomic():
        existing = ClaimGiaoDichNganHang.objects.select_for_update().filter(
            dich_outbound=target,
        ).first()
        if existing:
            if existing.ma_giao_dich_chuan == canonical:
                return existing
            raise ValidationError("Nghiệp vụ này đã được ghi nhận bằng mã hoàn tiền khác.")
        if _legacy_outbound_exists(canonical, target):
            raise ValidationError(OUTBOUND_DUPLICATE_MESSAGE)
        if digest:
            historical = ChungTuThanhToan.objects.filter(hash_anh=digest)
            if evidence:
                historical = historical.exclude(pk=evidence.pk)
            if historical.exists():
                raise ValidationError("Chứng từ hoàn tiền này đã được sử dụng.")
        try:
            with transaction.atomic():
                return ClaimGiaoDichNganHang.objects.create(
                    ma_giao_dich_chuan=canonical,
                    hash_anh=digest,
                    nguon=source,
                    huong="outbound",
                    dich_outbound=target,
                    chung_tu=evidence,
                )
        except IntegrityError:
            exact = ClaimGiaoDichNganHang.objects.filter(
                ma_giao_dich_chuan=canonical,
                dich_outbound=target,
            ).first()
            if exact:
                return exact
            raise ValidationError(OUTBOUND_DUPLICATE_MESSAGE) from None
