"""Read-only preflight for the future active-residence guard."""
from collections import defaultdict
import re

from core.booking_identifiers import normalize_cccd
from core.dich_vu.luu_tru import (
    ly_do_nguoi_o_cung_chua_du_dieu_kien,
    nguoi_o_cung_du_dieu_kien,
    queryset_hop_dong_luu_tru_hien_tai,
)
from core.models import LienKetDanhTinhDaXacMinh, NguoiOCungPhong


def _principal_key(value):
    value = normalize_cccd(value)
    return value if re.fullmatch(r"\d{12}", value) else None


def _identity_key(value):
    value = normalize_cccd(value)
    return value if re.fullmatch(r"(?:\d{9}|\d{12})", value) else None


def inspect_active_residence_guard_preflight():
    """Return deterministic, SELECT-only input for guard initialization."""
    principals = []
    cotenants = []
    invalid = []
    blockers = []
    owners = []

    for contract in queryset_hop_dong_luu_tru_hien_tai().select_related(
        "dat_phong__nguoi_thue", "dat_phong__phong"
    ).order_by("pk"):
        tenant = contract.dat_phong.nguoi_thue
        key = _principal_key(tenant.cccd)
        row = {"contract_id": contract.pk, "tenant_id": tenant.pk, "room_id": contract.dat_phong.phong_id, "cccd_key": key}
        principals.append(row)
        if not key:
            invalid.append({"role": "principal", "contract_id": contract.pk, "tenant_id": tenant.pk, "reason": "missing_or_invalid_cccd"})
        else:
            owners.append({"cccd_key": key, "source_role": "principal", "principal_contract_id": contract.pk, "cotenant_residency_id": None})

    for resident in NguoiOCungPhong.objects.filter(trang_thai="dang_o").select_related(
        "identity", "hop_dong__dat_phong__phong"
    ).order_by("pk"):
        key = _identity_key(resident.identity.cccd)
        eligible = nguoi_o_cung_du_dieu_kien(resident)
        row = {"residency_id": resident.pk, "identity_id": resident.identity_id, "contract_id": resident.hop_dong_id, "room_id": resident.hop_dong.dat_phong.phong_id, "cccd_key": key, "eligible": eligible}
        cotenants.append(row)
        if not eligible:
            blockers.append({"reason": "stale_or_ineligible_dang_o", "residency_id": resident.pk, "identity_id": resident.identity_id, "detail": ly_do_nguoi_o_cung_chua_du_dieu_kien(resident) or "dang_o is not eligible"})
        if not key:
            invalid.append({"role": "cotenant", "residency_id": resident.pk, "identity_id": resident.identity_id, "reason": "missing_or_invalid_cccd"})
        else:
            owners.append({"cccd_key": key, "source_role": "cotenant", "principal_contract_id": None, "cotenant_residency_id": resident.pk})

    by_key = defaultdict(list)
    for owner in owners:
        by_key[owner["cccd_key"]].append(owner)
    collisions = []
    for key in sorted(by_key):
        rows = sorted(by_key[key], key=lambda r: (r["source_role"], r["principal_contract_id"] or r["cotenant_residency_id"]))
        if len(rows) > 1:
            collisions.append({"cccd_key": key, "owners": rows})
            blockers.append({"reason": "duplicate_guard_owner", "cccd_key": key, "owners": rows})

    mappings = []
    for collision in collisions:
        principals_for_key = [r for r in collision["owners"] if r["source_role"] == "principal"]
        cotenants_for_key = [r for r in collision["owners"] if r["source_role"] == "cotenant"]
        if not principals_for_key or not cotenants_for_key:
            continue
        for principal in principals_for_key:
            tenant_id = next(row["tenant_id"] for row in principals if row["contract_id"] == principal["principal_contract_id"])
            for cotenant in cotenants_for_key:
                identity_id = next(row["identity_id"] for row in cotenants if row["residency_id"] == cotenant["cotenant_residency_id"])
                link = LienKetDanhTinhDaXacMinh.objects.filter(
                    user__nguoi_thue__pk=tenant_id, danh_tinh_id=identity_id,
                    revoked_at__isnull=True, active_user_key__isnull=False,
                    active_identity_key__isnull=False,
                ).first()
                mappings.append({"cccd_key": collision["cccd_key"], "tenant_id": tenant_id, "identity_id": identity_id, "active_link_id": link.pk if link else None, "verified_same_person": bool(link)})

    for item in invalid:
        blockers.append(item)
    owners = sorted(owners, key=lambda r: (r["cccd_key"], r["source_role"], r["principal_contract_id"] or r["cotenant_residency_id"]))
    blockers = sorted(blockers, key=lambda r: (r["reason"], r.get("cccd_key", ""), r.get("contract_id", 0), r.get("residency_id", 0)))
    return {
        "status": "BLOCKED" if blockers else "CLEAN",
        "principal_current": principals,
        "cotenant_dang_o": cotenants,
        "eligible_cotenant_count": sum(row["eligible"] for row in cotenants),
        "invalid_candidates": invalid,
        "collisions": collisions,
        "r02_mappings": mappings,
        "simulated_guard_owners": owners,
        "blockers": blockers,
    }
