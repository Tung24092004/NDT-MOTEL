from django.conf import settings
from django.db import models


class PayOSPaymentRequest(models.Model):
    class State(models.TextChoices):
        CREATING = "creating", "Đang tạo QR"
        PENDING = "pending", "Chờ thanh toán"
        PAID = "paid", "Đã ghi nhận thanh toán"
        EXPIRED = "expired", "Đã hết hạn"
        CANCELLED = "cancelled", "Đã hủy"
        REVIEW = "review", "Cần đối soát"

    deposit = models.ForeignKey("core.ThanhToanCocDatPhong", null=True, blank=True, on_delete=models.PROTECT)
    invoice = models.ForeignKey("core.HoaDon", null=True, blank=True, on_delete=models.PROTECT)
    order_code = models.PositiveBigIntegerField(unique=True)
    link_id = models.CharField(max_length=64, null=True, blank=True, unique=True)
    state = models.CharField(max_length=12, choices=State.choices, default=State.CREATING)
    active_slot = models.PositiveSmallIntegerField(null=True, default=1)
    requested_amount = models.PositiveBigIntegerField()
    bank_bin = models.CharField(max_length=12, blank=True)
    account_number = models.CharField(max_length=40, blank=True)
    account_name = models.CharField(max_length=150, blank=True)
    description = models.CharField(max_length=80, blank=True)
    qr_payload = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    connected_at = models.DateTimeField(null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=(
                models.Q(deposit__isnull=False, invoice__isnull=True)
                | models.Q(invoice__isnull=False, deposit__isnull=True)
            ), name="payos_request_one_target"),
            models.CheckConstraint(condition=models.Q(requested_amount__gt=0), name="payos_request_positive"),
            models.UniqueConstraint(fields=("deposit", "active_slot"), name="payos_one_deposit_request"),
            models.UniqueConstraint(fields=("invoice", "active_slot"), name="payos_one_invoice_request"),
            models.CheckConstraint(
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
        ]


class PayOSBankEvent(models.Model):
    class State(models.TextChoices):
        REVIEW = "review", "Cần đối soát"
        APPLIED = "applied", "Đã ghi nhận"
        CLOSED = "closed", "Đã xử lý ngoài payOS"

    payment_request = models.ForeignKey(PayOSPaymentRequest, null=True, on_delete=models.PROTECT, related_name="bank_events")
    fingerprint = models.CharField(max_length=64, unique=True)
    order_code = models.PositiveBigIntegerField(db_index=True)
    link_id = models.CharField(max_length=64)
    bank_reference = models.CharField(max_length=100, db_index=True)
    amount = models.PositiveBigIntegerField()
    received_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.REVIEW, db_index=True)
    reason = models.CharField(max_length=48, blank=True)
    review_note = models.CharField(max_length=500, blank=True)
    reviewed_at = models.DateTimeField(null=True)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    claim = models.OneToOneField("core.ClaimGiaoDichNganHang", null=True, on_delete=models.PROTECT)

    class Meta:
        permissions = [("reconcile_payos", "Can reconcile payOS bank events")]
