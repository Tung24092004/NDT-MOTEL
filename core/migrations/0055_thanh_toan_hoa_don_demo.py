import core.models
import core.private_storage
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("core", "0054_roommate_request_foundation")]

    operations = [
        migrations.CreateModel(
            name="ThanhToanHoaDonDemo",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("so_lan", models.PositiveSmallIntegerField()),
                ("so_tien_ky_vong", models.DecimalField(decimal_places=0, max_digits=12)),
                ("ma_tham_chieu", models.CharField(editable=False, max_length=8, unique=True)),
                ("anh", models.ImageField(blank=True, null=True, storage=core.private_storage.PrivatePaymentDemoEvidenceStorage(), upload_to=core.models.payment_demo_evidence_upload_to)),
                ("mime_type", models.CharField(blank=True, max_length=30)),
                ("hash_anh", models.CharField(blank=True, max_length=64)),
                ("trang_thai", models.CharField(choices=[("cho_thuc_hien", "Chờ thực hiện"), ("thanh_cong", "Mô phỏng thành công"), ("tu_choi", "Không đạt quy tắc demo")], default="cho_thuc_hien", max_length=20)),
                ("ket_qua_kiem_tra", models.CharField(blank=True, max_length=40)),
                ("thoi_diem_thuc_hien", models.DateTimeField(blank=True, null=True)),
                ("active_slot", models.PositiveSmallIntegerField(blank=True, editable=False, null=True)),
                ("success_slot", models.PositiveSmallIntegerField(blank=True, editable=False, null=True)),
                ("ngay_tao", models.DateTimeField(auto_now_add=True)),
                ("hoa_don", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="thanh_toan_demo", to="core.hoadon")),
                ("nguoi_thue", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="thanh_toan_hoa_don_demo", to="core.nguoithue")),
            ],
            options={"ordering": ["-ngay_tao", "-pk"]},
        ),
        migrations.AddConstraint(
            model_name="thanhtoanhoadondemo",
            constraint=models.UniqueConstraint(fields=("hoa_don", "so_lan"), name="demo_invoice_attempt_number"),
        ),
        migrations.AddConstraint(
            model_name="thanhtoanhoadondemo",
            constraint=models.UniqueConstraint(fields=("hoa_don", "active_slot"), name="demo_invoice_one_active_attempt"),
        ),
        migrations.AddConstraint(
            model_name="thanhtoanhoadondemo",
            constraint=models.UniqueConstraint(fields=("hoa_don", "success_slot"), name="demo_invoice_one_success"),
        ),
    ]
