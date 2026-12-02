"""Business notifications addressed to Admin accounts."""

from django.contrib.auth.models import User
from django.db.models import Q

from core.dich_vu.thong_bao import create_notification

from core.dich_vu.thong_bao_dat_phong import notify_admins


def notify_booking_event(*, booking, event, title, text, url=""):
    notify_admins(
        booking=booking,
        event=event,
        title=title,
        text=text,
        url=url,
    )


def notify_admin_event(*, reference, notification_type, title, text, url=""):
    """Create one scoped notification per active Admin for a business event."""
    recipients = User.objects.filter(is_active=True).filter(
        Q(is_staff=True) | Q(is_superuser=True)
    )
    notifications = []
    for recipient in recipients:
        notification, _ = create_notification(
            recipient=recipient,
            reference=f"{reference}:{recipient.pk}",
            notice_type=notification_type,
            title=title,
            text=text,
            url=url,
        )
        notifications.append(notification)
    return notifications
