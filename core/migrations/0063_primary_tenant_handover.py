from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import migrations, models
import django.db.models.deletion


def backfill_invoice_responsibility(apps, schema_editor):
    Invoice = apps.get_model("core", "HoaDon")
    database = schema_editor.connection.alias
    invoices = Invoice.objects.using(database).filter(
        nguoi_chiu_trach_nhiem__isnull=True,
    ).select_related("hop_dong__dat_phong")
    for invoice in invoices.iterator():
        invoice.nguoi_chiu_trach_nhiem_id = invoice.hop_dong.dat_phong.nguoi_thue_id
        invoice.save(update_fields=["nguoi_chiu_trach_nhiem"])


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0062_ho_so_cccd"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="hoadon",
            name="nguoi_chiu_trach_nhiem",
            field=models.ForeignKey(
                help_text="Snapshot nguoi chiu trach nhiem; khong doi khi chuyen chu phong.",
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="hoa_don_chiu_trach_nhiem",
                to="core.nguoithue",
            ),
        ),
        migrations.RunPython(
            backfill_invoice_responsibility,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.AlterField(
            model_name="hoadon",
            name="nguoi_chiu_trach_nhiem",
            field=models.ForeignKey(
                help_text="Snapshot nguoi chiu trach nhiem; khong doi khi chuyen chu phong.",
                editable=False,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="hoa_don_chiu_trach_nhiem",
                to="core.nguoithue",
            ),
        ),
        migrations.CreateModel(
            name="ChuyenGiaoNguoiThueChinh",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("tien_coc_chuyen_quyen", models.DecimalField(decimal_places=0, max_digits=12, validators=[MinValueValidator(0)])),
                ("thoi_diem_chuyen_giao", models.DateTimeField()),
                ("ngay_hieu_luc_tai_chinh", models.DateField(help_text="Ngay dau thang ke tiep; thang chuyen giao van thuoc nguoi cu.")),
                ("ngay_tao", models.DateTimeField(auto_now_add=True)),
                ("giao_dich_coc", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="chuyen_giao_quyen_coc", to="core.thanhtoancocdatphong")),
                ("hop_dong", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="chuyen_giao_nguoi_thue_chinh", to="core.hopdong")),
                ("luu_tru_ke_nhiem", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="lan_chuyen_thanh_nguoi_thue_chinh", to="core.nguoiocungphong")),
                ("nguoi_thue_cu", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="chuyen_giao_di", to="core.nguoithue")),
                ("nguoi_thue_moi", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="chuyen_giao_den", to="core.nguoithue")),
                ("nguoi_xac_nhan", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="chuyen_giao_nguoi_thue_chinh_da_xac_nhan", to=settings.AUTH_USER_MODEL)),
                ("yeu_cau_tra_phong", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="chuyen_giao_nguoi_thue_chinh", to="core.yeucautraphong")),
            ],
            options={
                "ordering": ["thoi_diem_chuyen_giao", "pk"],
                "constraints": [
                    models.CheckConstraint(
                        check=~models.Q(nguoi_thue_cu=models.F("nguoi_thue_moi")),
                        name="primary_tenant_handover_distinct_people",
                    ),
                ],
            },
        ),
    ]
