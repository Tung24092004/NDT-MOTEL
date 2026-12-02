"""Read-only resolution of verified co-tenant identity and current residency."""
from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.db.models import Q

from core.dich_vu.luu_tru import (
    nguoi_o_cung_du_dieu_kien,
    queryset_hop_dong_luu_tru_hien_tai,
)
from core.models import LienKetDanhTinhDaXacMinh, NguoiThue


@dataclass(frozen=True)
class KetQuaPhanGiaiDanhTinhCuDan:
    ma: str
    danh_tinh: object = None
    lien_ket: object = None
    residency: object = None

    @property
    def thanh_cong(self):
        return self.ma == "ok"


def _input_hop_le(user):
    user_model = get_user_model()
    if user is not None and not isinstance(user, user_model):
        raise ValueError("user phai la User.")


def resolve_verified_resident_identity(user):
    """Resolve only an active R02 link; no claim or tenancy state is consulted."""
    if not user or not getattr(user, "is_authenticated", False):
        return KetQuaPhanGiaiDanhTinhCuDan("inactive_account")
    _input_hop_le(user)
    if not user.is_active:
        return KetQuaPhanGiaiDanhTinhCuDan("inactive_account")

    links = list(LienKetDanhTinhDaXacMinh.objects.select_related("danh_tinh").filter(
        revoked_at__isnull=True,
    ).filter(Q(user_id=user.pk) | Q(active_user_key=user.pk))[:2])
    if not links:
        return KetQuaPhanGiaiDanhTinhCuDan("no_verified_identity")
    if len(links) != 1:
        return KetQuaPhanGiaiDanhTinhCuDan("inconsistent_identity_state")

    link = links[0]
    identity = link.danh_tinh
    if (link.user_id != user.pk or link.active_user_key != user.pk
            or not identity or link.active_identity_key != identity.pk):
        return KetQuaPhanGiaiDanhTinhCuDan("inconsistent_identity_state")
    return KetQuaPhanGiaiDanhTinhCuDan("ok", danh_tinh=identity, lien_ket=link)


def resolve_current_cotenant_residency(user):
    """Resolve one eligible co-tenant stay, without granting any capability."""
    identity_result = resolve_verified_resident_identity(user)
    if not identity_result.thanh_cong:
        return identity_result

    identity = identity_result.danh_tinh
    residencies = list(identity.lich_su_luu_tru.filter(trang_thai="dang_o").select_related(
        "hop_dong__dat_phong__nguoi_thue"
    ))
    if not residencies:
        return KetQuaPhanGiaiDanhTinhCuDan("no_current_cotenant_residency", danh_tinh=identity, lien_ket=identity_result.lien_ket)
    if len(residencies) != 1:
        return KetQuaPhanGiaiDanhTinhCuDan("ambiguous_or_inconsistent_residency", danh_tinh=identity, lien_ket=identity_result.lien_ket)

    residency = residencies[0]
    if residency.identity_id != identity.pk or not nguoi_o_cung_du_dieu_kien(residency):
        return KetQuaPhanGiaiDanhTinhCuDan("ambiguous_or_inconsistent_residency", danh_tinh=identity, lien_ket=identity_result.lien_ket)

    tenant = NguoiThue.objects.filter(tai_khoan_id=user.pk).first()
    if tenant and queryset_hop_dong_luu_tru_hien_tai(nguoi_thue=tenant).exists():
        return KetQuaPhanGiaiDanhTinhCuDan("ambiguous_or_inconsistent_residency", danh_tinh=identity, lien_ket=identity_result.lien_ket)
    return KetQuaPhanGiaiDanhTinhCuDan("ok", danh_tinh=identity, lien_ket=identity_result.lien_ket, residency=residency)
