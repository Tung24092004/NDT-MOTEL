"""Fail-closed, local OCR checks for invoice-payment demonstrations only."""
from hashlib import sha256
from io import BytesIO
import re
import secrets
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from PIL import Image

from core.dich_vu.chung_tu_thanh_toan import validate_image
from core.models import HoaDon, ThanhToanHoaDonDemo


DEMO_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
DEMO_CODE_LENGTH = 8


def demo_enabled():
    return bool(getattr(settings, "PAYMENT_DEMO_MODE", False) and settings.DEBUG)


def require_demo_enabled():
    if not demo_enabled():
        raise ValidationError("Chế độ thanh toán mô phỏng hiện không khả dụng.")


def demo_amount(invoice):
    """Return the clearly-labelled, non-financial demo amount in whole VND."""
    return max(Decimal("1"), (invoice.con_no / Decimal("1000")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _next_code(invoice):
    prefix = f"HD{invoice.pk}"
    suffix_length = DEMO_CODE_LENGTH - len(prefix)
    if suffix_length < 2:
        raise ValidationError("Khong the tao ma tham chieu demo cho hoa don nay.")
    for _ in range(20):
        code = prefix + "".join(secrets.choice(DEMO_ALPHABET) for _ in range(suffix_length))
        if not ThanhToanHoaDonDemo.objects.filter(ma_tham_chieu=code).exists():
            return code
    raise ValidationError("Không thể tạo mã thanh toán mô phỏng an toàn. Vui lòng thử lại.")


def _eligible(invoice):
    return invoice.trang_thai in ("chua_thanh_toan", "qua_han") and invoice.con_no > 0


def _new_attempt(invoice, tenant):
    next_attempt = (
        ThanhToanHoaDonDemo.objects.filter(hoa_don=invoice)
        .order_by("-so_lan").values_list("so_lan", flat=True).first() or 0
    ) + 1
    return ThanhToanHoaDonDemo.objects.create(
        hoa_don=invoice,
        nguoi_thue=tenant,
        so_lan=next_attempt,
        so_tien_ky_vong=demo_amount(invoice),
        ma_tham_chieu=_next_code(invoice),
    )


@transaction.atomic
def current_attempt(*, invoice_id, tenant):
    """Return the persisted success or one locked pending demo attempt."""
    require_demo_enabled()
    invoice = HoaDon.objects.select_for_update().get(pk=invoice_id)
    if invoice.nguoi_chiu_trach_nhiem_id != tenant.pk:
        raise ValidationError("Hóa đơn không thuộc tài khoản hiện tại.")
    success = ThanhToanHoaDonDemo.objects.select_for_update().filter(
        hoa_don=invoice, trang_thai="thanh_cong"
    ).first()
    if success:
        return invoice, success
    if not _eligible(invoice):
        raise ValidationError("Hóa đơn hiện không thể thực hiện thanh toán mô phỏng.")
    pending = ThanhToanHoaDonDemo.objects.select_for_update().filter(
        hoa_don=invoice, trang_thai="cho_thuc_hien"
    ).first()
    return invoice, pending or _new_attempt(invoice, tenant)


def _amount_from_ocr(text):
    # Only accept a labelled amount, so dates or other arbitrary numbers cannot match.
    pattern = r"(?:SO\s*TIEN|AMOUNT)\s*[:\-]?\s*(\d{1,3}(?:[.,\s]\d{3})+|\d{4,})"
    values = []
    for raw in re.findall(pattern, text.upper()):
        compact = re.sub(r"[.,\s]", "", raw)
        if compact.isdigit():
            values.append(int(compact))
    return values[0] if len(values) == 1 else None


def _reference_from_ocr(text):
    # No character correction or substitution is permitted for the demo code.
    matches = re.findall(r"MA\s+DEMO\s*[:\-]?\s*([A-Z0-9]{8})(?![A-Z0-9])", text.upper())
    return matches[0] if len(matches) == 1 else None


def _shows_completed_transfer(text):
    normalized = re.sub(r"\s+", " ", text.upper())
    return bool(re.search(
        r"(?:GIAO\s*DICH|TRANSACTION).{0,40}(?:THANH\s*CONG|SUCCESS)"
        r"|(?:THANH\s*CONG|SUCCESS).{0,40}(?:GIAO\s*DICH|TRANSACTION)",
        normalized,
    ))


def _ocr(uploaded):
    try:
        import pytesseract

        command = getattr(settings, "PAYMENT_DEMO_TESSERACT_CMD", "")
        if not command:
            raise RuntimeError("Tesseract chưa được cấu hình")
        pytesseract.pytesseract.tesseract_cmd = command
        payload = uploaded.read()
        uploaded.seek(0)
        with Image.open(BytesIO(payload)) as image:
            text = pytesseract.image_to_string(image.convert("RGB"), config="--psm 6")
    except Exception:
        return None, None
    if not _shows_completed_transfer(text):
        return None, None
    return _amount_from_ocr(text), _reference_from_ocr(text)


def _reject(attempt, *, result, uploaded=None, mime_type="", digest=""):
    if uploaded:
        attempt.anh = uploaded
        attempt.mime_type = mime_type
        attempt.hash_anh = digest
    attempt.trang_thai = "tu_choi"
    attempt.ket_qua_kiem_tra = result
    attempt.thoi_diem_thuc_hien = timezone.now()
    attempt.save()


@transaction.atomic
def submit_attempt(*, invoice_id, tenant, uploaded):
    """Persist an OCR demo result without ever writing a real receipt."""
    invoice, attempt = current_attempt(invoice_id=invoice_id, tenant=tenant)
    if attempt.trang_thai == "thanh_cong":
        return attempt, "success"
    try:
        mime_type = validate_image(uploaded)
    except ValidationError:
        _reject(attempt, result="anh_khong_hop_le")
        return _new_attempt(invoice, tenant), "invalid_image"

    payload = uploaded.read()
    uploaded.seek(0)
    digest = sha256(payload).hexdigest()
    if ThanhToanHoaDonDemo.objects.select_for_update().filter(hash_anh=digest).exclude(pk=attempt.pk).exists():
        _reject(attempt, result="anh_da_su_dung")
        return _new_attempt(invoice, tenant), "duplicate_image"
    amount, reference = _ocr(uploaded)
    if amount is None or reference is None:
        _reject(attempt, result="khong_doc_duoc", uploaded=uploaded, mime_type=mime_type, digest=digest)
        return _new_attempt(invoice, tenant), "unreadable"
    if amount != int(attempt.so_tien_ky_vong):
        _reject(attempt, result="sai_so_tien", uploaded=uploaded, mime_type=mime_type, digest=digest)
        return _new_attempt(invoice, tenant), "wrong_amount"
    if reference != attempt.ma_tham_chieu:
        _reject(attempt, result="sai_ma_tham_chieu", uploaded=uploaded, mime_type=mime_type, digest=digest)
        return _new_attempt(invoice, tenant), "wrong_reference"

    attempt.anh = uploaded
    attempt.mime_type = mime_type
    attempt.hash_anh = digest
    attempt.trang_thai = "thanh_cong"
    attempt.ket_qua_kiem_tra = "khop_quy_tac_demo"
    attempt.thoi_diem_thuc_hien = timezone.now()
    attempt.save()
    return attempt, "success"
