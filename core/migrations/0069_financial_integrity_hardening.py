from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("core", "0068_invoice_adjustment_documents")]

    operations = [
        migrations.AlterField(
            model_name="duthuathanhtoanhoadon",
            name="trang_thai",
            field=models.CharField(
                choices=[
                    ("cho_xu_ly", "Chờ xử lý"),
                    ("da_chuyen_ky_sau", "Đã chuyển sang hóa đơn khác"),
                    ("da_hoan_tien", "Đã hoàn tiền"),
                    ("da_vo_hieu", "Không còn hiệu lực do biên nhận bị hủy"),
                ],
                default="cho_xu_ly",
                max_length=20,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="duthuathanhtoanhoadon",
            name="invoice_excess_disposition_shape",
        ),
        migrations.AddConstraint(
            model_name="duthuathanhtoanhoadon",
            constraint=models.CheckConstraint(
                check=(
                    models.Q(trang_thai="cho_xu_ly", hoa_don_nhan__isnull=True, ma_giao_dich_hoan="")
                    | models.Q(trang_thai="da_chuyen_ky_sau", hoa_don_nhan__isnull=False, ma_giao_dich_hoan="")
                    | (models.Q(trang_thai="da_hoan_tien", hoa_don_nhan__isnull=True) & ~models.Q(ma_giao_dich_hoan=""))
                    | models.Q(trang_thai="da_vo_hieu", hoa_don_nhan__isnull=True, ma_giao_dich_hoan="")
                ),
                name="invoice_excess_disposition_shape",
            ),
        ),
        migrations.AddField(
            model_name="chungtuthanhtoan",
            name="du_thua_hoa_don",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="chung_tu_hoan_tien",
                to="core.duthuathanhtoanhoadon",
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
                    models.Q(giao_dich_coc__isnull=False, hoa_don__isnull=True, quyet_toan_coc_tra_phong__isnull=True, du_thua_hoa_don__isnull=True)
                    | models.Q(giao_dich_coc__isnull=True, hoa_don__isnull=False, quyet_toan_coc_tra_phong__isnull=True, du_thua_hoa_don__isnull=True)
                    | models.Q(giao_dich_coc__isnull=True, hoa_don__isnull=True, quyet_toan_coc_tra_phong__isnull=False, du_thua_hoa_don__isnull=True)
                    | models.Q(giao_dich_coc__isnull=True, hoa_don__isnull=True, quyet_toan_coc_tra_phong__isnull=True, du_thua_hoa_don__isnull=False)
                ),
                name="payment_evidence_exactly_one_target",
            ),
        ),
        migrations.AddConstraint(
            model_name="chungtuthanhtoan",
            constraint=models.CheckConstraint(
                check=(
                    models.Q(giao_dich_coc__isnull=False, hoa_don__isnull=True, quyet_toan_coc_tra_phong__isnull=True, du_thua_hoa_don__isnull=True, so_lan__isnull=True)
                    | models.Q(giao_dich_coc__isnull=True, hoa_don__isnull=False, quyet_toan_coc_tra_phong__isnull=True, du_thua_hoa_don__isnull=True, so_lan__gte=1)
                    | models.Q(giao_dich_coc__isnull=True, hoa_don__isnull=True, quyet_toan_coc_tra_phong__isnull=False, du_thua_hoa_don__isnull=True, so_lan__isnull=True)
                    | models.Q(giao_dich_coc__isnull=True, hoa_don__isnull=True, quyet_toan_coc_tra_phong__isnull=True, du_thua_hoa_don__isnull=False, so_lan__isnull=True)
                ),
                name="payment_evidence_invoice_attempt_number",
            ),
        ),
        migrations.AlterField(
            model_name="claimgiaodichnganhang",
            name="nguon",
            field=models.CharField(
                choices=[
                    ("coc_manual", "Cọc manual"),
                    ("coc_ocr", "Cọc OCR"),
                    ("hoa_don_manual", "Hóa đơn manual"),
                    ("hoa_don_ocr", "Hóa đơn OCR"),
                    ("hoan_du_hoa_don", "Hoàn dư hóa đơn"),
                    ("hoan_coc_dat_phong", "Hoàn cọc đặt phòng"),
                    ("hoan_coc_huy_dat_phong", "Hoàn cọc hủy đặt phòng"),
                    ("hoan_coc_tra_phong", "Hoàn cọc trả phòng"),
                ],
                max_length=30,
            ),
        ),
        migrations.AddField(
            model_name="claimgiaodichnganhang",
            name="huong",
            field=models.CharField(
                blank=True,
                choices=[("inbound", "Tiền vào"), ("outbound", "Tiền ra")],
                max_length=8,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="claimgiaodichnganhang",
            name="dich_outbound",
            field=models.CharField(blank=True, max_length=120, null=True, unique=True),
        ),
    ]
