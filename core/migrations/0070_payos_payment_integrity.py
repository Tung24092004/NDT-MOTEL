import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0069_financial_integrity_hardening'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name='claimgiaodichnganhang',
            name='nguon',
            field=models.CharField(max_length=30, choices=[
                ('coc_manual', 'Cọc manual'), ('coc_ocr', 'Cọc OCR'),
                ('hoa_don_manual', 'Hóa đơn manual'), ('hoa_don_ocr', 'Hóa đơn OCR'),
                ('payos', 'Tiền vào qua payOS'), ('hoan_du_hoa_don', 'Hoàn dư hóa đơn'),
                ('hoan_coc_dat_phong', 'Hoàn cọc đặt phòng'),
                ('hoan_coc_huy_dat_phong', 'Hoàn cọc hủy đặt phòng'),
                ('hoan_coc_tra_phong', 'Hoàn cọc trả phòng'),
            ]),
        ),
        migrations.CreateModel(
            name='PayOSBankEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('fingerprint', models.CharField(max_length=64, unique=True)),
                ('order_code', models.PositiveBigIntegerField(db_index=True)),
                ('link_id', models.CharField(max_length=64)),
                ('bank_reference', models.CharField(db_index=True, max_length=100)),
                ('amount', models.PositiveBigIntegerField()),
                ('received_at', models.DateTimeField(null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('state', models.CharField(choices=[('review', 'Cần đối soát'), ('applied', 'Đã ghi nhận'), ('closed', 'Đã xử lý ngoài payOS')], db_index=True, default='review', max_length=10)),
                ('reason', models.CharField(blank=True, max_length=48)),
                ('review_note', models.CharField(blank=True, max_length=500)),
                ('reviewed_at', models.DateTimeField(null=True)),
            ],
            options={
                'permissions': [('reconcile_payos', 'Can reconcile payOS bank events')],
            },
        ),
        migrations.CreateModel(
            name='PayOSPaymentRequest',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('order_code', models.PositiveBigIntegerField(unique=True)),
                ('link_id', models.CharField(blank=True, max_length=64, null=True, unique=True)),
                ('state', models.CharField(choices=[('creating', 'Đang tạo QR'), ('pending', 'Chờ thanh toán'), ('paid', 'Đã ghi nhận thanh toán'), ('expired', 'Đã hết hạn'), ('cancelled', 'Đã hủy'), ('review', 'Cần đối soát')], default='creating', max_length=12)),
                ('active_slot', models.PositiveSmallIntegerField(default=1, null=True)),
                ('requested_amount', models.PositiveBigIntegerField()),
                ('bank_bin', models.CharField(blank=True, max_length=12)),
                ('account_number', models.CharField(blank=True, max_length=40)),
                ('account_name', models.CharField(blank=True, max_length=150)),
                ('description', models.CharField(blank=True, max_length=80)),
                ('qr_payload', models.TextField(blank=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('expires_at', models.DateTimeField()),
                ('connected_at', models.DateTimeField(null=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.RemoveConstraint(
            model_name='thanhtoancocdatphong',
            name='deposit_confirmation_source_and_time',
        ),
        migrations.AlterField(
            model_name='thanhtoancocdatphong',
            name='nguon_xac_nhan',
            field=models.CharField(blank=True, choices=[('admin_manual', 'Admin đối soát thủ công'), ('ocr_policy', 'Chính sách OCR'), ('payos', 'Giao dịch payOS đã xác minh')], max_length=20),
        ),
        migrations.AddConstraint(
            model_name='thanhtoancocdatphong',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('nguon_xac_nhan', 'admin_manual'), ('thoi_diem_admin_xac_nhan__isnull', False), ('thoi_diem_xac_nhan__isnull', False), ('trang_thai__in', ('da_xac_nhan', 'da_hoan_tien'))), models.Q(('nguon_xac_nhan__in', ('ocr_policy', 'payos')), ('thoi_diem_xac_nhan__isnull', False), ('trang_thai__in', ('da_xac_nhan', 'da_hoan_tien'))), models.Q(models.Q(('trang_thai', 'da_xac_nhan'), _negated=True), ('nguon_xac_nhan', ''), ('thoi_diem_xac_nhan__isnull', True)), _connector='OR'), name='deposit_confirmation_source_and_time'),
        ),
        migrations.AddField(
            model_name='payosbankevent',
            name='claim',
            field=models.OneToOneField(null=True, on_delete=django.db.models.deletion.PROTECT, to='core.claimgiaodichnganhang'),
        ),
        migrations.AddField(
            model_name='payosbankevent',
            name='reviewer',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='payospaymentrequest',
            name='deposit',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='core.thanhtoancocdatphong'),
        ),
        migrations.AddField(
            model_name='payospaymentrequest',
            name='invoice',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='core.hoadon'),
        ),
        migrations.AddField(
            model_name='payosbankevent',
            name='payment_request',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='bank_events', to='core.payospaymentrequest'),
        ),
        migrations.AddConstraint(
            model_name='payospaymentrequest',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('deposit__isnull', False), ('invoice__isnull', True)), models.Q(('deposit__isnull', True), ('invoice__isnull', False)), _connector='OR'), name='payos_request_one_target'),
        ),
        migrations.AddConstraint(
            model_name='payospaymentrequest',
            constraint=models.CheckConstraint(condition=models.Q(('requested_amount__gt', 0)), name='payos_request_positive'),
        ),
        migrations.AddConstraint(
            model_name='payospaymentrequest',
            constraint=models.UniqueConstraint(fields=('deposit', 'active_slot'), name='payos_one_deposit_request'),
        ),
        migrations.AddConstraint(
            model_name='payospaymentrequest',
            constraint=models.UniqueConstraint(fields=('invoice', 'active_slot'), name='payos_one_invoice_request'),
        ),
    ]
