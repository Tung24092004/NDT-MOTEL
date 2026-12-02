"""Narrow ownership operations for a principal active-residence guard."""
import re

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from core.booking_identifiers import normalize_cccd
from core.models import BaoVeLuuTruHienTai


def _principal_cccd_key(hop_dong):
    key = normalize_cccd(hop_dong.dat_phong.nguoi_thue.cccd)
    if not re.fullmatch(r"\d{12}", key):
        raise ValidationError("CCCD nguoi thue chinh phai gom dung 12 chu so.")
    return key


def kiem_tra_lien_ket_danh_tinh_khi_kich_hoat_chinh(hop_dong):
    """Fail closed when an active verified identity still occupies a co-stay.

    The caller already holds the principal room and tenant locks.  R04 takes
    that tenant lock before it can create a verified link, so its final
    recheck and this check serialize approval versus principal activation.
    """
    from core.dich_vu.luu_tru import nguoi_o_cung_du_dieu_kien
    from core.models import DanhTinhNguoiOCung, LienKetDanhTinhDaXacMinh, NguoiOCungPhong

    user_id = hop_dong.dat_phong.nguoi_thue.tai_khoan_id
    if not user_id:
        return
    links = list(LienKetDanhTinhDaXacMinh.objects.select_for_update().filter(
        user_id=user_id, revoked_at__isnull=True,
        active_user_key=user_id, active_identity_key__isnull=False,
    ).order_by("pk")[:2])
    if not links:
        return
    if len(links) != 1:
        raise ValidationError("Lien ket danh tinh dang hoat dong khong nhat quan.")
    link = links[0]
    identity = DanhTinhNguoiOCung.objects.select_for_update().get(pk=link.danh_tinh_id)
    if link.active_identity_key != identity.pk:
        raise ValidationError("Lien ket danh tinh dang hoat dong khong nhat quan.")
    stays = list(NguoiOCungPhong.objects.select_for_update().select_related(
        "hop_dong__dat_phong__nguoi_thue"
    ).filter(identity=identity, trang_thai="dang_o").order_by("pk"))
    if any(nguoi_o_cung_du_dieu_kien(stay) for stay in stays):
        raise ValidationError("Danh tinh da xac minh dang co luu tru o cung hien tai.")


def _lock_guard(key):
    """Return the durable row locked for update, recovering a first-create race."""
    try:
        return BaoVeLuuTruHienTai.objects.select_for_update().get(cccd_key=key)
    except BaoVeLuuTruHienTai.DoesNotExist:
        try:
            # The savepoint keeps a duplicate-key race recoverable for callers
            # that already have a larger lifecycle transaction open.
            with transaction.atomic():
                BaoVeLuuTruHienTai.objects.create(cccd_key=key)
        except IntegrityError:
            pass
        return BaoVeLuuTruHienTai.objects.select_for_update().get(cccd_key=key)


@transaction.atomic
def chiem_bao_ve_luu_tru_chinh(hop_dong):
    """Acquire principal ownership, or fail without choosing a competing owner.

    The caller holds its lifecycle transaction and role resources before this
    function takes the final guard-row lock.
    """
    key = _principal_cccd_key(hop_dong)
    guard = _lock_guard(key)
    principal_id = guard.hop_dong_chinh_hien_tai_id
    cotenant_id = guard.residency_o_cung_hien_tai_id
    if principal_id == hop_dong.pk and cotenant_id is None:
        return guard, False
    if principal_id is not None or cotenant_id is not None:
        raise ValidationError("CCCD nay da co luu tru hien tai khac.")
    guard.hop_dong_chinh_hien_tai = hop_dong
    guard.save(update_fields=["hop_dong_chinh_hien_tai"])
    return guard, True


@transaction.atomic
def giai_phong_bao_ve_luu_tru_chinh(hop_dong):
    """Release only this contract's principal ownership; retain the row."""
    key = _principal_cccd_key(hop_dong)
    try:
        guard = BaoVeLuuTruHienTai.objects.select_for_update().get(cccd_key=key)
    except BaoVeLuuTruHienTai.DoesNotExist:
        return False
    if guard.residency_o_cung_hien_tai_id is not None:
        raise ValidationError("Bao ve CCCD dang co owner o cung khong nhat quan.")
    if guard.hop_dong_chinh_hien_tai_id is None:
        return False
    if guard.hop_dong_chinh_hien_tai_id != hop_dong.pk:
        raise ValidationError("Bao ve CCCD thuoc hop dong chinh khac.")
    guard.hop_dong_chinh_hien_tai = None
    guard.save(update_fields=["hop_dong_chinh_hien_tai"])
    return True
