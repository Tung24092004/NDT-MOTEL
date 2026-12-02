# Generated for RESIDENT-R04.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("core", "0050_resident_identity_claim"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="yeucauxacminhdanhtinh", name="identity_claim_pending_valid",
        ),
        migrations.AddField(
            model_name="yeucauxacminhdanhtinh", name="reviewed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="yeucauxacminhdanhtinh", name="reviewed_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="yeu_cau_xac_minh_danh_tinh_da_xu_ly", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="yeucauxacminhdanhtinh", name="decision_reason",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AlterField(
            model_name="yeucauxacminhdanhtinh", name="status",
            field=models.CharField(choices=[("pending", "Chờ xác minh"), ("approved", "Đã duyệt"), ("rejected", "Từ chối")], default="pending", max_length=16),
        ),
        migrations.AddConstraint(
            model_name="yeucauxacminhdanhtinh",
            constraint=models.CheckConstraint(
                name="identity_claim_valid_state",
                check=(
                    models.Q(
                        status="pending", reviewed_at__isnull=True, reviewed_by__isnull=True,
                        decision_reason="", pending_user_key__isnull=False,
                        pending_user_key=models.F("claimant_id"), pending_identity_key__isnull=False,
                        pending_identity_key=models.F("danh_tinh_id"),
                    )
                    | (models.Q(
                        status__in=("approved", "rejected"), reviewed_at__isnull=False,
                        reviewed_by__isnull=False, pending_user_key__isnull=True,
                        pending_identity_key__isnull=True,
                    ) & ~models.Q(decision_reason=""))
                ),
            ),
        ),
    ]
