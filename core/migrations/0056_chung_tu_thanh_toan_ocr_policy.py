from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0055_thanh_toan_hoa_don_demo")]

    operations = [
        migrations.AddField(model_name="chungtuthanhtoan", name="ket_qua_ocr", field=models.CharField(choices=[("chua_kiem_tra", "Chưa kiểm tra"), ("dat", "Đạt chính sách chứng từ"), ("tu_choi", "Không đạt chính sách chứng từ")], default="chua_kiem_tra", max_length=20)),
        migrations.AddField(model_name="chungtuthanhtoan", name="ly_do_ocr", field=models.CharField(blank=True, max_length=120)),
        migrations.AddField(model_name="chungtuthanhtoan", name="hash_anh", field=models.CharField(blank=True, max_length=64, null=True, unique=True)),
        migrations.AddField(model_name="chungtuthanhtoan", name="ma_giao_dich_ocr", field=models.CharField(blank=True, max_length=100, null=True, unique=True)),
        migrations.AddField(model_name="chungtuthanhtoan", name="nguon_chap_nhan", field=models.CharField(blank=True, max_length=20)),
        migrations.AddField(model_name="chungtuthanhtoan", name="thoi_diem_ocr", field=models.DateTimeField(blank=True, null=True)),
    ]
