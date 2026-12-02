from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0071_payos_active_slot_consistency"),
    ]

    operations = [
        migrations.AlterField(
            model_name="payospaymentrequest",
            name="expires_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
