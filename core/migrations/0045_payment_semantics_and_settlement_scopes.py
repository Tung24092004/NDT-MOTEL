"""Stage 4B payment outcomes and scoped manual-refund settlement history."""
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def validate_legacy_settlements(apps, schema_editor):
    Settlement = apps.get_model('core', 'QuyetToanCocDatPhong')
    for settlement in Settlement.objects.select_related('giao_dich_coc').order_by('pk').iterator():
        actual = settlement.giao_dich_coc.so_tien_thuc_nhan
        if actual is None or settlement.so_tien != actual:
            raise RuntimeError(
                'Ambiguous legacy deposit settlement %s: scope can be backfilled only '
                'when its amount equals the verified full receipt.' % settlement.pk
            )


def backfill_legacy_settlement_scopes(apps, schema_editor):
    Settlement = apps.get_model('core', 'QuyetToanCocDatPhong')
    Settlement.objects.filter(pham_vi__isnull=True).update(pham_vi='toan_bo')


class Migration(migrations.Migration):

    dependencies = [('core', '0044_deposit_confirmed_bank_reference_key')]

    operations = [
        migrations.RunPython(validate_legacy_settlements, migrations.RunPython.noop),
        migrations.AddField(
            model_name='quyettoancocdatphong', name='pham_vi',
            field=models.CharField(blank=True, choices=[('phan_du', 'EXCESS'), ('toan_bo', 'FULL')], max_length=10, null=True),
        ),
        migrations.AddField(
            model_name='quyettoancocdatphong', name='ma_giao_dich_hoan_tien',
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
        migrations.AlterField(
            model_name='quyettoancocdatphong', name='giao_dich_coc',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='quyet_toan_coc', to='core.thanhtoancocdatphong'),
        ),
        migrations.RunPython(backfill_legacy_settlement_scopes, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='quyettoancocdatphong', name='pham_vi',
            field=models.CharField(choices=[('phan_du', 'EXCESS'), ('toan_bo', 'FULL')], max_length=10),
        ),
        migrations.AddConstraint(
            model_name='quyettoancocdatphong',
            constraint=models.UniqueConstraint(fields=('giao_dich_coc', 'pham_vi'), name='deposit_settlement_scope_unique'),
        ),
        migrations.AlterField(
            model_name='thanhtoancocdatphong', name='trang_thai',
            field=models.CharField(choices=[('chua_thanh_toan', 'chua_thanh_toan'), ('cho_xac_nhan', 'cho_xac_nhan'), ('da_xac_nhan', 'da_xac_nhan'), ('tu_choi', 'tu_choi'), ('da_huy', 'da_huy'), ('da_hoan_tien', 'da_hoan_tien'), ('da_doi_soat_thieu', 'da_doi_soat_thieu'), ('da_doi_soat_mat_quyen', 'da_doi_soat_mat_quyen')], default='chua_thanh_toan', max_length=30),
        ),
        migrations.RemoveConstraint(model_name='thanhtoancocdatphong', name='deposit_active_slot_consistent'),
        migrations.AddConstraint(
            model_name='thanhtoancocdatphong',
            constraint=models.CheckConstraint(check=(models.Q(trang_thai__in=('chua_thanh_toan', 'cho_xac_nhan', 'da_xac_nhan'), active_slot=1) & models.Q(active_slot__isnull=False)) | models.Q(trang_thai__in=('tu_choi', 'da_huy', 'da_hoan_tien', 'da_doi_soat_thieu', 'da_doi_soat_mat_quyen'), active_slot__isnull=True), name='deposit_active_slot_consistent'),
        ),
        migrations.AddConstraint(model_name='thanhtoancocdatphong', constraint=models.CheckConstraint(check=~models.Q(trang_thai='da_xac_nhan', so_tien_thuc_nhan__isnull=False, so_tien_thuc_nhan__lt=models.F('so_tien')), name='deposit_confirmed_not_underpaid')),
        migrations.AddConstraint(model_name='thanhtoancocdatphong', constraint=models.CheckConstraint(check=~models.Q(trang_thai='da_doi_soat_thieu') | (models.Q(so_tien_thuc_nhan__isnull=False, thoi_diem_thuc_nhan__isnull=False, ma_giao_dich_ngan_hang_xac_nhan_chuan__isnull=False, nguoi_xac_nhan__isnull=False, thoi_diem_admin_xac_nhan__isnull=False, so_tien_thuc_nhan__lt=models.F('so_tien')) & ~models.Q(ma_giao_dich_ngan_hang_xac_nhan_chuan='')), name='deposit_shortfall_facts')),
        migrations.AddConstraint(model_name='thanhtoancocdatphong', constraint=models.CheckConstraint(check=~models.Q(trang_thai='da_doi_soat_mat_quyen') | (models.Q(so_tien_thuc_nhan__isnull=False, thoi_diem_thuc_nhan__isnull=False, ma_giao_dich_ngan_hang_xac_nhan_chuan__isnull=False, nguoi_xac_nhan__isnull=False, thoi_diem_admin_xac_nhan__isnull=False) & ~models.Q(ma_giao_dich_ngan_hang_xac_nhan_chuan='')), name='deposit_lost_entitlement_facts')),
    ]
