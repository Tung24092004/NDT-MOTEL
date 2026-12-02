from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("core", "0064_checkout_deposit_settlement")]

    operations = [
        migrations.AddField(
            model_name="chungtuthanhtoan",
            name="quyet_toan_coc_tra_phong",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="chung_tu_hoan_tien",
                to="core.quyettoancoctraphong",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="chungtuthanhtoan",
            name="payment_evidence_exactly_one_target",
        ),
        migrations.RemoveConstraint(
            model_name="chungtuthanhtoan",
            name="payment_evidence_invoice_attempt_number",
        ),
        migrations.AddConstraint(
            model_name="chungtuthanhtoan",
            constraint=models.CheckConstraint(
                check=(
                    models.Q(
                        giao_dich_coc__isnull=False,
                        hoa_don__isnull=True,
                        quyet_toan_coc_tra_phong__isnull=True,
                    )
                    | models.Q(
                        giao_dich_coc__isnull=True,
                        hoa_don__isnull=False,
                        quyet_toan_coc_tra_phong__isnull=True,
                    )
                    | models.Q(
                        giao_dich_coc__isnull=True,
                        hoa_don__isnull=True,
                        quyet_toan_coc_tra_phong__isnull=False,
                    )
                ),
                name="payment_evidence_exactly_one_target",
            ),
        ),
        migrations.AddConstraint(
            model_name="chungtuthanhtoan",
            constraint=models.CheckConstraint(
                check=(
                    models.Q(
                        giao_dich_coc__isnull=False, hoa_don__isnull=True,
                        quyet_toan_coc_tra_phong__isnull=True, so_lan__isnull=True,
                    )
                    | models.Q(
                        giao_dich_coc__isnull=True, hoa_don__isnull=False,
                        quyet_toan_coc_tra_phong__isnull=True, so_lan__gte=1,
                    )
                    | models.Q(
                        giao_dich_coc__isnull=True, hoa_don__isnull=True,
                        quyet_toan_coc_tra_phong__isnull=False, so_lan__isnull=True,
                    )
                ),
                name="payment_evidence_invoice_attempt_number",
            ),
        ),
    ]
