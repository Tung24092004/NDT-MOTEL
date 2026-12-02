"""Admin-only terminal review for pending resident identity claims."""
from types import SimpleNamespace
import re

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from core.dich_vu.luu_tru import (
    nguoi_o_cung_du_dieu_kien,
    queryset_hop_dong_luu_tru_hien_tai,
)
from core.dich_vu.yeu_cau_nguoi_o_cung import _lock_contract_context
from core.models import (
    DanhTinhNguoiOCung, LienKetDanhTinhDaXacMinh, LoiMoiXacMinhDanhTinh,
    NguoiOCungPhong, NguoiThue, YeuCauXacMinhDanhTinh,
)
from core.tien_ich import ghi_nhat_ky


def _require_admin(actor):
    if not getattr(actor, "is_authenticated", False) or not (actor.is_staff or actor.is_superuser):
        raise PermissionDenied("Khong co quyen xet duyet yeu cau xac minh danh tinh.")


def _reason(value):
    value = (value or "").strip()
    if not value or len(value) > 500:
        raise ValidationError("Can ghi chu quyet dinh ngan gon (toi da 500 ky tu).")
    if re.search(r"(?<!\d)\d{9,12}(?!\d)", value):
        raise ValidationError("Ghi chu quyet dinh khong duoc chua so giay to danh tinh.")
    return value


def _audit_after_commit(*, actor, claim_id, decision):
    def write_audit():
        ghi_nhat_ky(
            SimpleNamespace(user=actor, META={}),
            "identity_claim_" + decision,
            module="xac_minh_danh_tinh", doi_tuong="YeuCauXacMinhDanhTinh",
            doi_tuong_id=claim_id, tieu_de="Identity claim review",
            noi_dung=decision, du_lieu_moi={"claim_id": claim_id, "decision": decision},
        )
    transaction.on_commit(write_audit)


def _lock_claim_context(claim_id):
    """Keep the established residency lock order: room, contract, identity, residency."""
    stub = YeuCauXacMinhDanhTinh.objects.only("residency_id").get(pk=claim_id)
    residency_stub = NguoiOCungPhong.objects.only("hop_dong_id", "identity_id").get(pk=stub.residency_id)
    contract = _lock_contract_context(residency_stub.hop_dong_id)
    identity = DanhTinhNguoiOCung.objects.select_for_update().get(pk=residency_stub.identity_id)
    residency = NguoiOCungPhong.objects.select_for_update().select_related("hop_dong__dat_phong").get(pk=stub.residency_id)
    claim = YeuCauXacMinhDanhTinh.objects.select_for_update().select_related(
        "claimant", "danh_tinh", "residency", "invitation"
    ).get(pk=claim_id)
    invitation = LoiMoiXacMinhDanhTinh.objects.select_for_update().get(pk=claim.invitation_id)
    claimant = get_user_model().objects.select_for_update().get(pk=claim.claimant_id)
    return contract, identity, residency, claim, invitation, claimant


def _current_contracts_locked(tenant_qs):
    tenants = list(tenant_qs.select_for_update())
    current = []
    for tenant in tenants:
        current.extend(queryset_hop_dong_luu_tru_hien_tai(nguoi_thue=tenant).select_for_update())
    return tenants, current


def claim_conflict_reason(claim):
    """Read-only warning used by the queue/detail and rechecked by approval."""
    if claim.status != "pending":
        return "Yeu cau khong con o trang thai cho xu ly."
    if not claim.claimant.is_active:
        return "Tai khoan nguoi yeu cau da ngung hoat dong."
    if claim.residency.identity_id != claim.danh_tinh_id:
        return "Danh tinh cua dot luu tru da thay doi."
    if not nguoi_o_cung_du_dieu_kien(claim.residency):
        return "Dot luu tru khong con du dieu kien hien tai."
    if claim.invitation.residency_id != claim.residency_id or not claim.invitation.consumed_at or claim.invitation.revoked_at:
        return "Loi moi khong con toan ven."
    if LienKetDanhTinhDaXacMinh.objects.filter(revoked_at__isnull=True).filter(
        Q(user_id=claim.claimant_id) | Q(danh_tinh_id=claim.danh_tinh_id)
    ).exists():
        return "Da ton tai lien ket danh tinh dang hoat dong."
    if YeuCauXacMinhDanhTinh.objects.filter(status="pending").exclude(pk=claim.pk).filter(
        Q(claimant_id=claim.claimant_id) | Q(danh_tinh_id=claim.danh_tinh_id)
    ).exists():
        return "Ton tai yeu cau danh tinh dang cho xu ly xung dot."
    claimant_tenants = NguoiThue.objects.filter(tai_khoan_id=claim.claimant_id)
    if queryset_hop_dong_luu_tru_hien_tai(nguoi_thue=claimant_tenants.first()).exists() if claimant_tenants.exists() else False:
        return "Nguoi yeu cau dang co luu tru chinh hien tai."
    if claim.danh_tinh.cccd and queryset_hop_dong_luu_tru_hien_tai().filter(
        dat_phong__nguoi_thue__cccd=claim.danh_tinh.cccd
    ).exists():
        return "Danh tinh ung vien trung voi nguoi thue chinh dang luu tru."
    if NguoiOCungPhong.objects.filter(identity_id=claim.danh_tinh_id, trang_thai="dang_o").exclude(pk=claim.residency_id).exists():
        return "Danh tinh co dot luu tru o cung dang_o khac."
    return ""


def _require_current_approval_state(contract, identity, residency, claim, invitation, claimant):
    if claim.status != "pending":
        raise ValidationError("Yeu cau da duoc xu ly hoac da thay doi.")
    if not claimant.is_active:
        raise ValidationError("Tai khoan nguoi yeu cau da ngung hoat dong.")
    if (claim.danh_tinh_id != identity.pk or claim.residency_id != residency.pk
            or residency.hop_dong_id != contract.pk or residency.identity_id != identity.pk):
        raise ValidationError("Nguon danh tinh hoac luu tru da thay doi.")
    if (invitation.pk != claim.invitation_id or invitation.residency_id != residency.pk
            or not invitation.consumed_at or invitation.revoked_at):
        raise ValidationError("Loi moi khong con toan ven.")
    if not nguoi_o_cung_du_dieu_kien(residency):
        raise ValidationError("Dot luu tru khong con du dieu kien.")
    if LienKetDanhTinhDaXacMinh.objects.select_for_update().filter(revoked_at__isnull=True).filter(
        Q(user_id=claimant.pk) | Q(danh_tinh_id=identity.pk)
    ).exists():
        raise ValidationError("Da ton tai lien ket danh tinh dang hoat dong.")
    if YeuCauXacMinhDanhTinh.objects.select_for_update().filter(status="pending").exclude(pk=claim.pk).filter(
        Q(claimant_id=claimant.pk) | Q(danh_tinh_id=identity.pk)
    ).exists():
        raise ValidationError("Ton tai yeu cau danh tinh dang cho xu ly xung dot.")
    claimant_tenants, claimant_current = _current_contracts_locked(NguoiThue.objects.filter(tai_khoan_id=claimant.pk))
    if claimant_tenants and claimant_current:
        raise ValidationError("Nguoi yeu cau dang co luu tru chinh hien tai.")
    candidate_tenants, candidate_current = _current_contracts_locked(NguoiThue.objects.filter(cccd=identity.cccd)) if identity.cccd else ([], [])
    if candidate_tenants and candidate_current:
        raise ValidationError("Danh tinh ung vien trung voi nguoi thue chinh dang luu tru.")
    other_stays = list(NguoiOCungPhong.objects.select_for_update().filter(
        identity=identity, trang_thai="dang_o"
    ).exclude(pk=residency.pk))
    if other_stays:
        raise ValidationError("Danh tinh co dot luu tru o cung dang_o khac.")


def approve_claim(*, claim_id, actor, confirmed, decision_reason):
    _require_admin(actor)
    if confirmed is not True:
        raise ValidationError("Can xac nhan da doi chieu nguoi yeu cau voi giay to danh tinh.")
    decision_reason = _reason(decision_reason)
    try:
        with transaction.atomic():
            contract, identity, residency, claim, invitation, claimant = _lock_claim_context(claim_id)
            _require_current_approval_state(contract, identity, residency, claim, invitation, claimant)
            now = timezone.now()
            LienKetDanhTinhDaXacMinh.objects.create(
                user=claimant, danh_tinh=identity, verified_at=now, verified_by=actor,
                active_user_key=claimant.pk, active_identity_key=identity.pk,
            )
            claim.status = "approved"
            claim.reviewed_at = now
            claim.reviewed_by = actor
            claim.decision_reason = decision_reason
            claim.pending_user_key = None
            claim.pending_identity_key = None
            claim.save(update_fields=["status", "reviewed_at", "reviewed_by", "decision_reason", "pending_user_key", "pending_identity_key"])
            _audit_after_commit(actor=actor, claim_id=claim.pk, decision="approved")
            return claim
    except IntegrityError as exc:
        raise ValidationError("Yeu cau da thay doi hoac dang xung dot; vui long tai lai.") from exc


def reject_claim(*, claim_id, actor, decision_reason):
    _require_admin(actor)
    decision_reason = _reason(decision_reason)
    with transaction.atomic():
        claim = YeuCauXacMinhDanhTinh.objects.select_for_update().get(pk=claim_id)
        if claim.status != "pending":
            raise ValidationError("Yeu cau da duoc xu ly hoac da thay doi.")
        claim.status = "rejected"
        claim.reviewed_at = timezone.now()
        claim.reviewed_by = actor
        claim.decision_reason = decision_reason
        claim.pending_user_key = None
        claim.pending_identity_key = None
        claim.save(update_fields=["status", "reviewed_at", "reviewed_by", "decision_reason", "pending_user_key", "pending_identity_key"])
        _audit_after_commit(actor=actor, claim_id=claim.pk, decision="rejected")
        return claim
