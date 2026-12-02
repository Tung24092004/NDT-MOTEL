from decimal import Decimal

import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0065_checkout_refund_evidence")]

    operations = [
        migrations.AddField(
            model_name="phong",
            name="che_do_dien",
            field=models.CharField(
                choices=[
                    ("chua_phan_loai", "Chưa phân loại (dữ liệu lịch sử)"),
                    ("phi_co_dinh", "Phí điện cố định"),
                    ("cong_to_that", "Công tơ thực tế"),
                    ("mo_phong_demo", "Mô phỏng demo"),
                ],
                default="chua_phan_loai",
                help_text="Phòng lịch sử phải được phân loại có chủ đích trước khi lập hóa đơn mới.",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="hoadon",
            name="nguon_dien",
            field=models.CharField(
                choices=[
                    ("legacy", "Dữ liệu lịch sử"),
                    ("phi_co_dinh", "Phí điện cố định"),
                    ("cong_to_that", "Công tơ thực tế"),
                    ("mo_phong_demo", "Mô phỏng demo"),
                ],
                default="legacy",
                editable=False,
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="hoadon",
            name="kwh_tinh_tien",
            field=models.DecimalField(
                blank=True,
                decimal_places=6,
                editable=False,
                help_text="Snapshot kWh dùng tính tiền; không phải chỉ số công tơ.",
                max_digits=18,
                null=True,
                validators=[django.core.validators.MinValueValidator(Decimal("0"))],
            ),
        ),
    ]
