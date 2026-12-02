from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0060_monthly_fixed_electricity_snapshots"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CapTaiKhoanNguoiOCung",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("prepared_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("handed_off_at", models.DateTimeField(blank=True, null=True)),
                ("handed_off_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="tai_khoan_nguoi_o_cung_da_ban_giao", to=settings.AUTH_USER_MODEL)),
                ("identity_link", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="cap_tai_khoan", to="core.lienketdanhtinhdaxacminh")),
                ("prepared_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="tai_khoan_nguoi_o_cung_da_chuan_bi", to=settings.AUTH_USER_MODEL)),
                ("residency", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="cap_tai_khoan", to="core.nguoiocungphong")),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="cap_tai_khoan_nguoi_o_cung", to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.AddConstraint(
            model_name="captaikhoannguoiocung",
            constraint=models.CheckConstraint(
                name="cotenant_account_handoff_pair",
                check=(
                    models.Q(handed_off_by__isnull=True, handed_off_at__isnull=True)
                    | models.Q(handed_off_by__isnull=False, handed_off_at__isnull=False)
                ),
            ),
        ),
        migrations.AddConstraint(
            model_name="captaikhoannguoiocung",
            constraint=models.CheckConstraint(
                name="cotenant_account_handoff_after_prepare",
                check=(
                    models.Q(handed_off_at__isnull=True)
                    | models.Q(handed_off_at__gte=models.F("prepared_at"))
                ),
            ),
        ),
    ]
