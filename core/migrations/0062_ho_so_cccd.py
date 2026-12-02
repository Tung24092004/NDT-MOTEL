import core.models
import core.private_storage
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0061_cap_tai_khoan_nguoi_o_cung"),
    ]

    operations = [
        migrations.CreateModel(
            name="HoSoCCCD",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("mat_truoc", models.FileField(blank=True, storage=core.private_storage.PrivateCCCDStorage(), upload_to=core.models.cccd_ciphertext_upload_to)),
                ("mat_truoc_mime", models.CharField(blank=True, max_length=30)),
                ("mat_truoc_kich_thuoc", models.PositiveIntegerField(blank=True, null=True)),
                ("mat_truoc_key_id", models.CharField(blank=True, max_length=64)),
                ("mat_truoc_cap_nhat", models.DateTimeField(blank=True, null=True)),
                ("mat_sau", models.FileField(blank=True, storage=core.private_storage.PrivateCCCDStorage(), upload_to=core.models.cccd_ciphertext_upload_to)),
                ("mat_sau_mime", models.CharField(blank=True, max_length=30)),
                ("mat_sau_kich_thuoc", models.PositiveIntegerField(blank=True, null=True)),
                ("mat_sau_key_id", models.CharField(blank=True, max_length=64)),
                ("mat_sau_cap_nhat", models.DateTimeField(blank=True, null=True)),
                ("ngay_tao", models.DateTimeField(auto_now_add=True)),
                ("ngay_cap_nhat", models.DateTimeField(auto_now=True)),
                ("nguoi_thue", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="ho_so_cccd", to="core.nguoithue")),
            ],
            options={
                "verbose_name": "Ho so CCCD",
                "verbose_name_plural": "Ho so CCCD",
                "default_permissions": (),
                "permissions": [("xem_ho_so_cccd", "Co quyen xem ho so CCCD")],
            },
        ),
    ]
