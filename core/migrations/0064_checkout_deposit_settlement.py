from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0063_primary_tenant_handover"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="QuyetToanCocTraPhong",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("tien_coc_thuc_nhan", models.DecimalField(decimal_places=0, max_digits=12, validators=[MinValueValidator(0)])),
                ("cong_no_chot", models.DecimalField(decimal_places=0, max_digits=12, validators=[MinValueValidator(0)])),
                ("khau_tru_bo_sung", models.DecimalField(decimal_places=0, max_digits=12, validators=[MinValueValidator(0)])),
                ("ly_do_khau_tru", models.TextField(blank=True)),
                ("tong_khau_tru", models.DecimalField(decimal_places=0, max_digits=12, validators=[MinValueValidator(0)])),
                ("tien_bu_tru_cong_no", models.DecimalField(decimal_places=0, max_digits=12, validators=[MinValueValidator(0)])),
                ("tien_hoan", models.DecimalField(decimal_places=0, max_digits=12, validators=[MinValueValidator(0)])),
                ("so_con_thieu", models.DecimalField(decimal_places=0, max_digits=12, validators=[MinValueValidator(0)])),
                ("trang_thai_hoan", models.CharField(choices=[("khong_phat_sinh", "Không phát sinh hoàn tiền"), ("cho_hoan_tien", "Chờ hoàn tiền"), ("da_hoan_tien", "Đã hoàn tiền")], max_length=24)),
                ("ma_giao_dich_hoan_tien", models.CharField(blank=True, max_length=100, null=True, unique=True)),
                ("thoi_diem_hoan_tien", models.DateTimeField(blank=True, null=True)),
                ("ngay_tao", models.DateTimeField(auto_now_add=True)),
                ("giao_dich_coc", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="quyet_toan_tra_phong", to="core.thanhtoancocdatphong")),
                ("nguoi_nhan", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="quyet_toan_coc_tra_phong_nhan", to="core.nguoithue")),
                ("nguoi_xac_nhan", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="quyet_toan_coc_tra_phong_da_xac_nhan", to=settings.AUTH_USER_MODEL)),
                ("yeu_cau_tra_phong", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="quyet_toan_coc_tra_phong", to="core.yeucautraphong")),
            ],
        ),
        migrations.CreateModel(
            name="BuTruCongNoBangCoc",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("so_tien", models.DecimalField(decimal_places=0, max_digits=12, validators=[MinValueValidator(1)])),
                ("ngay_tao", models.DateTimeField(auto_now_add=True)),
                ("hoa_don", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="bu_tru_bang_coc", to="core.hoadon")),
                ("quyet_toan", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="phan_bo_cong_no", to="core.quyettoancoctraphong")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("quyet_toan", "hoa_don"), name="checkout_deposit_offset_unique_invoice"),
                    models.CheckConstraint(check=models.Q(so_tien__gt=0), name="checkout_deposit_offset_positive"),
                ],
            },
        ),
    ]
