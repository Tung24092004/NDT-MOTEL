"""Read-only candidate inspection. A shared identifier is not proof of identity."""
from collections import defaultdict
import re

from core.booking_identifiers import normalize_cccd
from core.dich_vu.luu_tru import (
    nguoi_o_cung_du_dieu_kien, queryset_hop_dong_luu_tru_hien_tai,
)
from core.models import DanhTinhNguoiOCung, FaceProfile, NguoiOCungPhong, NguoiThue


def inspect_person_collisions():
    groups = {"tenant": defaultdict(list), "identity": defaultdict(list)}
    invalid = []
    for kind, rows in (
        ("tenant", NguoiThue.objects.values_list("pk", "cccd")),
        ("identity", DanhTinhNguoiOCung.objects.values_list("pk", "cccd")),
    ):
        for pk, raw in rows.iterator():
            value = normalize_cccd(raw)
            if not value:
                invalid.append((kind, pk, "missing"))
                continue
            # Registration requires 12 digits for a tenant; companion identity
            # accepts 9 or 12. Compare both valid formats as candidates.
            if not re.fullmatch(r"\d{12}" if kind == "tenant" else r"(?:\d{9}|\d{12})", value):
                invalid.append((kind, pk, "invalid"))
            if re.fullmatch(r"(?:\d{9}|\d{12})", value):
                groups[kind][value].append(pk)

    tenant_faces = set(FaceProfile.objects.exclude(nguoi_thue_id=None).values_list("nguoi_thue_id", flat=True))
    identity_faces = set(FaceProfile.objects.exclude(danh_tinh_nguoi_o_cung_id=None).values_list("danh_tinh_nguoi_o_cung_id", flat=True))
    principal = defaultdict(list)
    for tenant_id, contract_id, room_id in queryset_hop_dong_luu_tru_hien_tai().values_list(
        "dat_phong__nguoi_thue_id", "pk", "dat_phong__phong_id"
    ):
        principal[tenant_id].append((contract_id, room_id))
    stays = defaultdict(list)
    stale = []
    for resident in NguoiOCungPhong.objects.filter(trang_thai="dang_o").select_related(
        "hop_dong__dat_phong"
    ).iterator():
        if nguoi_o_cung_du_dieu_kien(resident):
            stays[resident.identity_id].append((resident.pk, resident.hop_dong_id, resident.hop_dong.dat_phong.phong_id))
        else:
            stale.append((resident.identity_id, resident.pk))

    candidates = []
    for value in sorted(groups["tenant"].keys() & groups["identity"].keys()):
        tenants, identities = groups["tenant"][value], groups["identity"][value]
        candidates.append({
            "masked": "*" * (len(value) - 4) + value[-4:],
            "tenant_ids": sorted(tenants), "identity_ids": sorted(identities),
            "dual_face": bool(tenant_faces.intersection(tenants) and identity_faces.intersection(identities)),
            "principal": [(pk, *stay) for pk in tenants for stay in principal[pk]],
            "cotenant": [(pk, *stay) for pk in identities for stay in stays[pk]],
        })
    ambiguous = []
    for kind, by_value in groups.items():
        for value, ids in by_value.items():
            if len(ids) > 1:
                ambiguous.append(("normalized_duplicate_" + kind, sorted(ids)))
    for pk, contracts in principal.items():
        if len(contracts) > 1:
            ambiguous.append(("multiple_current_principal_contracts", [pk]))
    for pk, rows in stays.items():
        if len(rows) > 1:
            ambiguous.append(("multiple_current_cotenant_stays", [pk]))
    ambiguous.extend(("ineligible_dang_o_residency", [identity, residency]) for identity, residency in stale)
    return {"candidates": candidates, "identifiers": sorted(invalid), "ambiguous": ambiguous}
