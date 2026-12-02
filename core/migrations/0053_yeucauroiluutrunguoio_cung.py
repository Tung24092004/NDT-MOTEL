from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("core", "0052_bao_ve_luu_tru_hien_tai"),
    ]

    operations = [
        migrations.CreateModel(
            name="YeuCauRoiLuuTruNguoiOCung",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("trang_thai", models.CharField(choices=[("cho_xac_nhan", "Chờ xác nhận"), ("da_xac_nhan", "Đã xác nhận"), ("tu_choi", "Từ chối"), ("da_huy", "Đã hủy")], default="cho_xac_nhan", max_length=20)),
                ("ly_do", models.TextField(blank=True)),
                ("ly_do_xu_ly", models.TextField(blank=True)),
                ("ngay_xu_ly", models.DateTimeField(blank=True, null=True)),
                ("revision", models.PositiveIntegerField(default=1)),
                ("ma_idempotency", models.CharField(max_length=64, unique=True)),
                ("pending_residency_key", models.BigIntegerField(blank=True, editable=False, null=True, unique=True)),
                ("ngay_tao", models.DateTimeField(auto_now_add=True)),
                ("ngay_cap_nhat", models.DateTimeField(auto_now=True)),
                ("nguoi_xu_ly", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="yeu_cau_roi_luu_tru_da_xu_ly", to=settings.AUTH_USER_MODEL)),
                ("nguoi_yeu_cau", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="yeu_cau_roi_luu_tru", to=settings.AUTH_USER_MODEL)),
                ("residency", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="yeu_cau_roi_luu_tru", to="core.nguoiocungphong")),
            ],
            options={"ordering": ["-ngay_tao"]},
        ),
    ]
