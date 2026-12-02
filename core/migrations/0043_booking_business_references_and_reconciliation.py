# Generated manually for the booking/deposit business-reference rollout.
from django.db import migrations, models


def backfill_business_references(apps, schema_editor):
    DatPhong = apps.get_model('core', 'DatPhong')
    ThanhToanCocDatPhong = apps.get_model('core', 'ThanhToanCocDatPhong')

    alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'

    def legacy_token(number):
        """Stable, collision-free base-32 token for pre-existing integer PKs."""
        chars = []
        value = number
        for _ in range(8):
            chars.append(alphabet[value % len(alphabet)])
            value //= len(alphabet)
        return ''.join(reversed(chars))

    assigned_tokens = set()
    max_tokens = len(alphabet) ** 8
    for booking in DatPhong.objects.all().order_by('pk').iterator():
        # The normal PK encoding is stable.  If a legacy PK is outside the
        # eight-character range, resolve the finite-space wrap deterministically
        # instead of allowing the unique constraint to fail ambiguously.
        offset = 0
        token = legacy_token(booking.pk)
        while token in assigned_tokens:
            offset += 1
            if offset >= max_tokens:
                raise RuntimeError('Khong con ma hien thi DP de backfill an toan.')
            token = legacy_token(booking.pk + offset)
        assigned_tokens.add(token)
        booking.ma_hien_thi = f'DP-{token}'
        booking.save(update_fields=['ma_hien_thi'])

    for booking in DatPhong.objects.all().order_by('pk').iterator():
        for attempt, payment in enumerate(
            ThanhToanCocDatPhong.objects.filter(dat_phong_id=booking.pk).order_by('ngay_tao', 'pk'),
            start=1,
        ):
            payment.so_lan = attempt
            payment.save(update_fields=['so_lan'])


def reverse_backfill_business_references(apps, schema_editor):
    """No data rewrite: reverse only removes fields added by this migration."""


class Migration(migrations.Migration):

    dependencies = [('core', '0042_rasoatthanhtoanhoadoncu')]

    operations = [
        migrations.AddField(
            model_name='datphong', name='ma_hien_thi',
            field=models.CharField(blank=True, editable=False, max_length=11, null=True),
        ),
        migrations.AddField(
            model_name='thanhtoancocdatphong', name='so_lan',
            field=models.PositiveSmallIntegerField(default=0, editable=False), preserve_default=False,
        ),
        migrations.AddField(
            model_name='thanhtoancocdatphong', name='thoi_diem_thuc_nhan',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='thanhtoancocdatphong', name='ma_giao_dich_ngan_hang_xac_nhan',
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.RunPython(backfill_business_references, reverse_backfill_business_references),
        migrations.AlterField(
            model_name='datphong', name='ma_hien_thi',
            field=models.CharField(editable=False, max_length=11, unique=True),
        ),
        migrations.AddConstraint(
            model_name='thanhtoancocdatphong',
            constraint=models.UniqueConstraint(fields=('dat_phong', 'so_lan'), name='booking_deposit_attempt_number'),
        ),
    ]
