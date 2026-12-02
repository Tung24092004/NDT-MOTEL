"""Narrow ownership operations for a co-tenant active-residence guard."""
import re

from django.core.exceptions import ValidationError
from django.db import transaction

from core.booking_identifiers import normalize_cccd
from core.dich_vu.bao_ve_luu_tru_chinh import _lock_guard
from core.models import BaoVeLuuTruHienTai


def _cotenant_cccd_key(residency):
    key = normalize_cccd(residency.identity.cccd)
    if not re.fullmatch(r"(?:\d{9}|\d{12})", key):
        raise ValidationError("CCCD danh tinh nguoi o cung phai gom dung 9 hoac 12 chu so.")
    return key


@transaction.atomic
def chiem_bao_ve_luu_tru_nguoi_o_cung(residency):
    """Acquire this residency's sole current-owner slot while the row is locked."""
    guard = _lock_guard(_cotenant_cccd_key(residency))
    principal_id = guard.hop_dong_chinh_hien_tai_id
    cotenant_id = guard.residency_o_cung_hien_tai_id
    if cotenant_id == residency.pk and principal_id is None:
        return guard, False
    if principal_id is not None or cotenant_id is not None:
        raise ValidationError("CCCD nay da co luu tru hien tai khac.")
    guard.residency_o_cung_hien_tai = residency
    guard.save(update_fields=["residency_o_cung_hien_tai"])
    return guard, True


@transaction.atomic
def giai_phong_bao_ve_luu_tru_nguoi_o_cung(residency):
    """Release only this co-tenant owner, retaining its durable guard row."""
    if residency.identity.cccd is None:
        has_guard = BaoVeLuuTruHienTai.objects.select_for_update().filter(
            residency_o_cung_hien_tai=residency,
        ).exists()
        if has_guard:
            raise ValidationError("Danh tính thiếu CCCD vẫn có khóa bảo vệ lưu trú.")
        return False

    try:
        guard = BaoVeLuuTruHienTai.objects.select_for_update().get(
            cccd_key=_cotenant_cccd_key(residency)
        )
    except BaoVeLuuTruHienTai.DoesNotExist:
        return False
    if guard.hop_dong_chinh_hien_tai_id is not None:
        raise ValidationError("Bao ve CCCD dang co owner chinh khong nhat quan.")
    if guard.residency_o_cung_hien_tai_id is None:
        return False
    if guard.residency_o_cung_hien_tai_id != residency.pk:
        raise ValidationError("Bao ve CCCD thuoc residency nguoi o cung khac.")
    guard.residency_o_cung_hien_tai = None
    guard.save(update_fields=["residency_o_cung_hien_tai"])
    return True
