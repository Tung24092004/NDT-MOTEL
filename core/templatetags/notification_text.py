from django import template
from django.utils import timezone


register = template.Library()


@register.filter
def sua_loi_tieng_viet(value):
    """Repair legacy UTF-8 text that was decoded as Latin-1 for display only."""
    value = value or ""
    if not isinstance(value, str):
        return value
    markers = ("Ã", "Ä", "Æ", "Â", "â€", "áº", "á»")
    for _ in range(2):
        if not any(marker in value for marker in markers):
            break
        repaired = None
        for encoding in ("latin-1", "cp1252"):
            try:
                repaired = value.encode(encoding).decode("utf-8")
                break
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
        if repaired is None:
            break
        if repaired == value:
            break
        value = repaired
    return value


@register.filter
def thoi_gian_tuong_doi(value):
    """Return a short Vietnamese relative time suitable for notification rows."""
    if not value:
        return ""
    try:
        delta = max(0, int((timezone.now() - value).total_seconds()))
    except (AttributeError, TypeError, ValueError):
        return ""
    if delta < 60:
        return "Vừa xong"
    units = (
        (31536000, "năm"),
        (2592000, "tháng"),
        (86400, "ngày"),
        (3600, "giờ"),
        (60, "phút"),
    )
    for seconds, label in units:
        if delta >= seconds:
            return f"{delta // seconds} {label} trước"
    return "Vừa xong"
