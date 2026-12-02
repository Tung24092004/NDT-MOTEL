"""Separate OCR policy acceptance from receiver-bank manual reconciliation."""
from django.db import migrations, models


def validate_legacy_confirmations(apps, schema_editor):
    Deposit = apps.get_model("core", "ThanhToanCocDatPhong")
    missing_timestamp = Deposit.objects.filter(
        trang_thai="da_xac_nhan", thoi_diem_admin_xac_nhan__isnull=True,
    ).values_list("pk", flat=True).first()
    if missing_timestamp is not None:
        raise RuntimeError(
            "Cannot safely backfill confirmed deposit %s without its existing "
            "admin confirmation timestamp." % missing_timestamp
        )


def backfill_legacy_confirmation_source(apps, schema_editor):
    Deposit = apps.get_model("core", "ThanhToanCocDatPhong")
    for payment in Deposit.objects.filter(trang_thai="da_xac_nhan").iterator():
        payment.nguon_xac_nhan = "admin_manual"
        payment.thoi_diem_xac_nhan = payment.thoi_diem_admin_xac_nhan
        payment.save(update_fields=["nguon_xac_nhan", "thoi_diem_xac_nhan"])


class Migration(migrations.Migration):
    dependencies = [("core", "0056_chung_tu_thanh_toan_ocr_policy")]

    operations = [
        migrations.RunPython(validate_legacy_confirmations, migrations.RunPython.noop),
        migrations.AddField(
            model_name="thanhtoancocdatphong",
            name="nguon_xac_nhan",
            field=models.CharField(
                blank=True,
                choices=[
                    ("admin_manual", "Admin đối soát thủ công"),
                    ("ocr_policy", "Chính sách OCR"),
                ],
                default="",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="thanhtoancocdatphong",
            name="thoi_diem_xac_nhan",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(backfill_legacy_confirmation_source, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="thanhtoancocdatphong",
            name="nguon_xac_nhan",
            field=models.CharField(
                blank=True,
                choices=[
                    ("admin_manual", "Admin đối soát thủ công"),
                    ("ocr_policy", "Chính sách OCR"),
                ],
                max_length=20,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="thanhtoancocdatphong", name="deposit_confirmation_time",
        ),
        migrations.AddConstraint(
            model_name="thanhtoancocdatphong",
            constraint=models.CheckConstraint(
                check=(
                    models.Q(
                        trang_thai__in=("da_xac_nhan", "da_hoan_tien"),
                        thoi_diem_xac_nhan__isnull=False,
                        nguon_xac_nhan="admin_manual",
                        thoi_diem_admin_xac_nhan__isnull=False,
                    )
                    | models.Q(
                        trang_thai__in=("da_xac_nhan", "da_hoan_tien"),
                        thoi_diem_xac_nhan__isnull=False,
                        nguon_xac_nhan="ocr_policy",
                    )
                    | (
                        ~models.Q(trang_thai="da_xac_nhan")
                        & models.Q(nguon_xac_nhan="", thoi_diem_xac_nhan__isnull=True)
                    )
                ),
                name="deposit_confirmation_source_and_time",
            ),
        ),
    ]
