"""RESIDENT-R06-02 active-residence guard foundation.

The data step intentionally evaluates current canonical residency at migration
execution time.  It aborts before writing any guard owner when an owner is not
safe and deterministic.
"""
import re

from django.db import migrations, models
import django.db.models.deletion
from django.utils import timezone


def _canonical_cccd(value, allowed_lengths):
    # Same canonicalization as core.booking_identifiers.normalize_cccd().
    value = "".join(str(value or "").split()).replace(".", "").replace("-", "")
    if not value or not value.isascii() or not value.isdigit() or len(value) not in allowed_lengths:
        return None
    return value


def initialise_active_residence_guards(apps, schema_editor):
    HopDong = apps.get_model("core", "HopDong")
    NguoiOCungPhong = apps.get_model("core", "NguoiOCungPhong")
    BaoVeLuuTruHienTai = apps.get_model("core", "BaoVeLuuTruHienTai")
    today = timezone.localdate()

    principals = list(HopDong.objects.filter(
        dat_phong__trang_thai="da_duyet",
        dat_phong__nguoi_thue__dang_hoat_dong=True,
        dat_phong__nguoi_thue__trang_thai_luu_tru__in=("dang_o", "tam_vang"),
        trang_thai__in=("dang_hieu_luc", "sap_het_han"),
        ngay_bat_dau__lte=today,
        ngay_ket_thuc__gte=today,
    ).select_related("dat_phong__nguoi_thue").order_by("pk"))

    cotenants = list(NguoiOCungPhong.objects.filter(
        trang_thai="dang_o",
    ).select_related("identity", "hop_dong__dat_phong__nguoi_thue").order_by("pk"))

    owners = []
    failures = []
    for contract in principals:
        key = _canonical_cccd(contract.dat_phong.nguoi_thue.cccd, (12,))
        if not key:
            failures.append("principal contract %s has missing/invalid canonical CCCD" % contract.pk)
        else:
            owners.append((key, "principal", contract.pk))

    for residency in cotenants:
        contract = residency.hop_dong
        eligible = (
            residency.da_xac_minh_boi_admin
            and residency.ngay_vao <= today
            and (residency.ngay_ra is None or residency.ngay_ra >= today)
            and contract.dat_phong.trang_thai == "da_duyet"
            and contract.dat_phong.nguoi_thue.dang_hoat_dong
            and contract.dat_phong.nguoi_thue.trang_thai_luu_tru in ("dang_o", "tam_vang")
            and contract.trang_thai in ("dang_hieu_luc", "sap_het_han")
            and contract.ngay_bat_dau <= today <= contract.ngay_ket_thuc
        )
        if not eligible:
            failures.append("active cotenant residency %s is ineligible or stale" % residency.pk)
            continue
        key = _canonical_cccd(residency.identity.cccd, (9, 12))
        if not key:
            failures.append("cotenant residency %s has missing/invalid canonical CCCD" % residency.pk)
        else:
            owners.append((key, "cotenant", residency.pk))

    by_key = {}
    for owner in owners:
        by_key.setdefault(owner[0], []).append(owner)
    for key, candidates in sorted(by_key.items()):
        if len(candidates) > 1:
            failures.append("canonical CCCD %s has ambiguous active owners %s" % (key, candidates))
    if failures:
        raise RuntimeError("Cannot initialize active-residence guards: " + "; ".join(failures))

    for key, role, owner_id in owners:
        fields = {"cccd_key": key}
        fields["hop_dong_chinh_hien_tai_id" if role == "principal" else "residency_o_cung_hien_tai_id"] = owner_id
        BaoVeLuuTruHienTai.objects.create(**fields)


class Migration(migrations.Migration):
    dependencies = [("core", "0051_identity_claim_review")]

    operations = [
        migrations.CreateModel(
            name="BaoVeLuuTruHienTai",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("cccd_key", models.CharField(max_length=12, unique=True)),
                ("hop_dong_chinh_hien_tai", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="bao_ve_luu_tru_chinh_hien_tai", to="core.hopdong")),
                ("residency_o_cung_hien_tai", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="bao_ve_luu_tru_o_cung_hien_tai", to="core.nguoiocungphong")),
            ],
        ),
        migrations.AddConstraint(
            model_name="baoveluutruhientai",
            constraint=models.UniqueConstraint(fields=("hop_dong_chinh_hien_tai",), name="active_residence_guard_principal_owner_unique"),
        ),
        migrations.AddConstraint(
            model_name="baoveluutruhientai",
            constraint=models.UniqueConstraint(fields=("residency_o_cung_hien_tai",), name="active_residence_guard_cotenant_owner_unique"),
        ),
        migrations.AddConstraint(
            model_name="baoveluutruhientai",
            constraint=models.CheckConstraint(
                name="active_residence_guard_at_most_one_owner",
                check=(models.Q(hop_dong_chinh_hien_tai__isnull=True) | models.Q(residency_o_cung_hien_tai__isnull=True)),
            ),
        ),
        migrations.RunPython(initialise_active_residence_guards, migrations.RunPython.noop),
    ]
