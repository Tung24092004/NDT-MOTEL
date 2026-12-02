from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("core", "0053_yeucauroiluutrunguoio_cung"),
    ]

    operations = [
        migrations.CreateModel(
            name="YeuCauOChung",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("trang_thai", models.CharField(choices=[("cho_chu_phong", "Chờ người thuê chính quyết định"), ("tu_choi", "Người thuê chính từ chối"), ("da_chuyen_admin", "Đã chuyển Admin xử lý")], default="cho_chu_phong", max_length=24)),
                ("ly_do_tu_choi", models.TextField(blank=True)),
                ("ngay_quyet_dinh", models.DateTimeField(blank=True, null=True)),
                ("revision", models.PositiveIntegerField(default=1)),
                ("ma_idempotency", models.CharField(max_length=64, unique=True)),
                ("pending_applicant_key", models.BigIntegerField(blank=True, editable=False, null=True)),
                ("pending_contract_key", models.BigIntegerField(blank=True, editable=False, null=True)),
                ("ngay_tao", models.DateTimeField(auto_now_add=True)),
                ("ngay_cap_nhat", models.DateTimeField(auto_now=True)),
                ("hop_dong_muc_tieu", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="yeu_cau_o_chung_nhan", to="core.hopdong")),
                ("nguoi_nop", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="yeu_cau_o_chung_da_nop", to=settings.AUTH_USER_MODEL)),
                ("nguoi_quyet_dinh", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="yeu_cau_o_chung_da_quyet_dinh", to=settings.AUTH_USER_MODEL)),
                ("nguoi_thue_chinh", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="yeu_cau_o_chung_nhan", to="core.nguoithue")),
                ("yeu_cau_chuan", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="nguon_yeu_cau_o_chung", to="core.yeucaunguoiocung")),
            ],
        ),
        migrations.AddConstraint(model_name="yeucauochung", constraint=models.UniqueConstraint(fields=("pending_applicant_key", "pending_contract_key"), name="unique_active_roommate_applicant_target")),
        migrations.AddConstraint(model_name="yeucauochung", constraint=models.CheckConstraint(name="roommate_request_state_shape", check=models.Q(
            models.Q(("ngay_quyet_dinh__isnull", True), ("nguoi_quyet_dinh__isnull", True), ("pending_applicant_key__isnull", False), ("pending_contract_key__isnull", False), ("trang_thai", "cho_chu_phong"), ("yeu_cau_chuan__isnull", True)),
            models.Q(("ngay_quyet_dinh__isnull", False), ("nguoi_quyet_dinh__isnull", False), ("pending_applicant_key__isnull", True), ("pending_contract_key__isnull", True), ("trang_thai", "tu_choi"), ("yeu_cau_chuan__isnull", True)),
            models.Q(("ngay_quyet_dinh__isnull", False), ("nguoi_quyet_dinh__isnull", False), ("pending_applicant_key__isnull", False), ("pending_contract_key__isnull", False), ("trang_thai", "da_chuyen_admin"), ("yeu_cau_chuan__isnull", False)),
            _connector="OR",
        ))),
    ]
