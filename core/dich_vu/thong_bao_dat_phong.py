"""Explicit per-account notification recipients."""

from django.contrib.auth.models import User
from django.db.models import Q

from core.dich_vu.thong_bao import create_notification


def notify_user(*, user, reference, title, text, notice_type="he_thong", priority="binh_thuong"):
    """Create one idempotent notification addressed to exactly one account."""
    return create_notification(
        recipient=user, reference=reference, notice_type=notice_type,
        priority=priority, title=title, text=text,
    )


def notify_tenant(*, tenant, reference, title, text, notice_type="he_thong",
                  priority="binh_thuong", url=""):
    """Create one idempotent notification for a primary-tenant inbox."""
    return create_notification(
        recipient=tenant, reference=reference, notice_type=notice_type,
        priority=priority, title=title, text=text, url=url,
    )


def notify_admins(*, booking, event, title, text, url=""):
    recipients = User.objects.filter(is_active=True).filter(Q(is_staff=True) | Q(is_superuser=True))
    for recipient in recipients:
        create_notification(
            recipient=recipient,
            reference=f'BOOKING:{booking.pk}:{event}:{recipient.pk}',
            notice_type='dat_phong', title=title, text=text, url=url,
        )


def notify_tenant_booking_event(*, booking, event, title, text, url=""):
    """Create one idempotent booking notification for the booking tenant."""
    return create_notification(
        recipient=booking.nguoi_thue,
        reference=f'BOOKING:{booking.pk}:{event}:TENANT',
        notice_type='dat_phong', priority='quan_trong', title=title, text=text,
        url=url,
    )
