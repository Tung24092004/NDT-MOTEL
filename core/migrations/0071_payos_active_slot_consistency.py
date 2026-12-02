from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0070_payos_payment_integrity"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="payospaymentrequest",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(
                        state__in=("creating", "pending", "review"),
                        active_slot=1,
                        active_slot__isnull=False,
                    )
                    | models.Q(
                        state__in=("paid", "expired", "cancelled"),
                        active_slot__isnull=True,
                    )
                ),
                name="payos_active_slot_consistent",
            ),
        ),
    ]
