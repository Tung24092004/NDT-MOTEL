# Generated manually for INVOICE-MONTHLY-SIMPLIFY-01.
import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0059_yeucautraphong"),
    ]

    operations = [
        migrations.AddField(
            model_name="phong",
            name="phi_dien_co_dinh",
            field=models.DecimalField(
                blank=True, decimal_places=0, max_digits=12, null=True,
                validators=[django.core.validators.MinValueValidator(0)],
            ),
        ),
        migrations.AddField(
            model_name="hoadon",
            name="don_gia_nuoc",
            field=models.DecimalField(
                blank=True, decimal_places=0, max_digits=12, null=True,
                validators=[django.core.validators.MinValueValidator(0)],
            ),
        ),
        migrations.AddField(
            model_name="hoadon",
            name="so_nguoi_tinh_nuoc",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
