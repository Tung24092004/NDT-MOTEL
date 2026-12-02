"""Issue one-time resident-link invitations and consume them safely."""
import hashlib
import re
import secrets
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from core.dich_vu.luu_tru import nguoi_o_cung_du_dieu_kien, queryset_hop_dong_luu_tru_hien_tai
from core.dich_vu.yeu_cau_nguoi_o_cung import _lock_contract_context
from core.models import (DanhTinhNguoiOCung, LienKetDanhTinhDaXacMinh,
                         LoiMoiXacMinhDanhTinh, NguoiOCungPhong, NguoiThue,
                         YeuCauXacMinhDanhTinh)


def _hash_code(code):
    return hashlib.sha256(code.encode("ascii")).hexdigest()


def _lock_residency(residency_id):
    stub = NguoiOCungPhong.objects.only("hop_dong_id", "identity_id").get(pk=residency_id)
    contract = _lock_contract_context(stub.hop_dong_id)
    identity = DanhTinhNguoiOCung.objects.select_for_update().get(pk=stub.identity_id)
    resident = NguoiOCungPhong.objects.select_for_update().select_related("hop_dong__dat_phong").get(pk=residency_id)
    if resident.hop_dong_id != contract.pk or resident.identity_id != identity.pk:
        raise ValidationError("Residency changed")
    return contract, identity, resident


def resident_registration_context(*, code):
    """Return the non-sensitive resident context for a still-usable invitation."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", code or ""):
        return None
    invitation = LoiMoiXacMinhDanhTinh.objects.select_related("residency__identity").filter(
        token_hash=_hash_code(code),
    ).first()
    if not invitation or invitation.consumed_at or invitation.revoked_at:
        return None
    if not nguoi_o_cung_du_dieu_kien(invitation.residency):
        return None
    return invitation.residency


@transaction.atomic
def issue_invitation(*, actor, residency_id):
    if not actor.is_authenticated or not actor.is_active or actor.is_staff or actor.is_superuser:
        raise ValidationError("Không thể tạo mã cho người ở cùng này.")
    try:
        contract, identity, resident = _lock_residency(residency_id)
        get_user_model().objects.select_for_update().get(pk=actor.pk, is_active=True)
        tenant = NguoiThue.objects.filter(tai_khoan=actor).first()
        current = list(queryset_hop_dong_luu_tru_hien_tai(nguoi_thue=tenant).values_list("pk", flat=True)[:2]) if tenant else []
        if current != [contract.pk] or contract.dat_phong.nguoi_thue_id != tenant.pk or not nguoi_o_cung_du_dieu_kien(resident):
            raise ValidationError("Không thể tạo mã cho người ở cùng này.")
        if LienKetDanhTinhDaXacMinh.objects.filter(
            danh_tinh=identity, revoked_at__isnull=True,
        ).exists():
            raise ValidationError("Tài khoản của người ở cùng này đã được liên kết.")
        now = timezone.now()
        LoiMoiXacMinhDanhTinh.objects.select_for_update().filter(
            residency=resident, consumed_at__isnull=True, revoked_at__isnull=True,
        ).update(revoked_at=now)
        code = secrets.token_urlsafe(32)
        LoiMoiXacMinhDanhTinh.objects.create(
            residency=resident, created_by=actor, expires_at=now + timedelta(hours=24), token_hash=_hash_code(code),
        )
        return code
    except (NguoiOCungPhong.DoesNotExist, DanhTinhNguoiOCung.DoesNotExist, get_user_model().DoesNotExist):
        raise ValidationError("Không thể tạo mã cho người ở cùng này.")


def submit_claim(*, actor, code):
    """Consume a valid resident invitation and create its canonical account link."""
    if not actor.is_authenticated or not actor.is_active or not re.fullmatch(r"[A-Za-z0-9_-]{43}", code or ""):
        return None
    digest = _hash_code(code)
    try:
        with transaction.atomic():
            stub = LoiMoiXacMinhDanhTinh.objects.select_for_update().only("pk", "residency_id").filter(token_hash=digest).first()
            if not stub:
                return None
            contract, identity, resident = _lock_residency(stub.residency_id)
            user = get_user_model().objects.select_for_update().get(pk=actor.pk, is_active=True)
            invitation = LoiMoiXacMinhDanhTinh.objects.select_for_update().get(pk=stub.pk, token_hash=digest)
            now = timezone.now()
            if (invitation.residency_id != resident.pk or invitation.consumed_at or invitation.revoked_at
                    or not nguoi_o_cung_du_dieu_kien(resident)):
                return None
            if LienKetDanhTinhDaXacMinh.objects.select_for_update().filter(
                revoked_at__isnull=True,
            ).filter(Q(user=user) | Q(danh_tinh=identity)).exists():
                return None
            if YeuCauXacMinhDanhTinh.objects.select_for_update().filter(
                status="pending",
            ).filter(Q(claimant=user) | Q(danh_tinh=identity)).exists():
                return None
            claimant_tenant = NguoiThue.objects.select_for_update().filter(tai_khoan=user).first()
            if claimant_tenant and queryset_hop_dong_luu_tru_hien_tai(
                nguoi_thue=claimant_tenant,
            ).select_for_update().exists():
                return None
            if identity.cccd and queryset_hop_dong_luu_tru_hien_tai().filter(
                dat_phong__nguoi_thue__cccd=identity.cccd,
            ).select_for_update().exists():
                return None
            if NguoiOCungPhong.objects.select_for_update().filter(
                identity=identity, trang_thai="dang_o",
            ).exclude(pk=resident.pk).exists():
                return None
            link = LienKetDanhTinhDaXacMinh.objects.create(
                user=user, danh_tinh=identity, verified_at=now,
                verified_by=invitation.created_by,
                active_user_key=user.pk, active_identity_key=identity.pk,
            )
            invitation.consumed_at = now
            invitation.save(update_fields=["consumed_at"])
            return link
    except (IntegrityError, ValidationError, NguoiOCungPhong.DoesNotExist,
            DanhTinhNguoiOCung.DoesNotExist, LoiMoiXacMinhDanhTinh.DoesNotExist,
            get_user_model().DoesNotExist):
        return None
