"""Database authority for receiver-side deposit-bank-reference uniqueness."""
from django.db import migrations, models


def validate_no_duplicate_normalized_receiver_references(apps, schema_editor):
    """Fail before MySQL DDL if legacy raw facts would violate uniqueness."""
    Deposit = apps.get_model('core', 'ThanhToanCocDatPhong')
    seen = {}
    for deposit in Deposit.objects.all().order_by('pk').iterator():
        raw = deposit.ma_giao_dich_ngan_hang_xac_nhan
        normalized = str(raw).strip().upper() if raw is not None else ''
        normalized = normalized or None
        if normalized:
            prior_pk = seen.get(normalized)
            if prior_pk is not None:
                raise RuntimeError(
                    'Duplicate normalized receiver bank reference for deposits '
                    f'{prior_pk} and {deposit.pk}: {normalized!r}'
                )
            seen[normalized] = deposit.pk


def backfill_normalized_receiver_references(apps, schema_editor):
    Deposit = apps.get_model('core', 'ThanhToanCocDatPhong')
    updates = []
    for deposit in Deposit.objects.all().order_by('pk').iterator():
        raw = deposit.ma_giao_dich_ngan_hang_xac_nhan
        normalized = str(raw).strip().upper() if raw is not None else ''
        normalized = normalized or None
        deposit.ma_giao_dich_ngan_hang_xac_nhan_chuan = normalized
        updates.append(deposit)
    if updates:
        Deposit.objects.bulk_update(updates, ['ma_giao_dich_ngan_hang_xac_nhan_chuan'])


def reverse_backfill_normalized_receiver_references(apps, schema_editor):
    """The reverse migration only removes the new field; raw facts stay intact."""


class Migration(migrations.Migration):

    dependencies = [('core', '0043_booking_business_references_and_reconciliation')]

    operations = [
        migrations.RunPython(
            validate_no_duplicate_normalized_receiver_references,
            migrations.RunPython.noop,
        ),
        migrations.AddField(
            model_name='thanhtoancocdatphong',
            name='ma_giao_dich_ngan_hang_xac_nhan_chuan',
            field=models.CharField(blank=True, editable=False, max_length=100, null=True),
        ),
        migrations.RunPython(
            backfill_normalized_receiver_references,
            reverse_backfill_normalized_receiver_references,
        ),
        migrations.AlterField(
            model_name='thanhtoancocdatphong',
            name='ma_giao_dich_ngan_hang_xac_nhan_chuan',
            field=models.CharField(blank=True, editable=False, max_length=100, null=True, unique=True),
        ),
    ]
