from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("core", "0066_electricity_billing_modes")]

    operations = [
        migrations.CreateModel(
            name="ClaimGiaoDichNganHang",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ma_giao_dich_chuan", models.CharField(max_length=100, unique=True)),
                ("hash_anh", models.CharField(blank=True, max_length=64, null=True, unique=True)),
                ("nguon", models.CharField(choices=[("coc_manual", "Cá»c manual"), ("coc_ocr", "Cá»c OCR"), ("hoa_don_manual", "HÃ³a Ä‘Æ¡n manual"), ("hoa_don_ocr", "HÃ³a Ä‘Æ¡n OCR")], max_length=20)),
                ("ngay_tao", models.DateTimeField(auto_now_add=True)),
                ("chung_tu", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="claim_giao_dich_ngan_hang", to="core.chungtuthanhtoan")),
            ],
            options={"ordering": ["-ngay_tao"]},
        ),
    ]
