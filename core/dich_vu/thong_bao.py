"""Canonical notification delivery and creation contract.

``ThongBao`` has two deliberately distinct recipient columns.  A primary
tenant is delivered through ``nguoi_thue``; an account-addressed resident or
admin is delivered through ``nguoi_nhan_user``.  Callers must pass one of
those model instances, never both paths.
"""

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction

from core.models import NguoiThue, ThongBao


def _choice_values(field_name):
    return {value for value, _label in ThongBao._meta.get_field(field_name).choices}


def _validate_notification(*, notice_type, priority, title, text, reference, url):
    if notice_type not in _choice_values("loai"):
        raise ValidationError({"notice_type": "Loại thông báo không hợp lệ."})
    if priority not in _choice_values("muc_do"):
        raise ValidationError({"priority": "Mức độ thông báo không hợp lệ."})
    if not isinstance(title, str) or not title.strip() or len(title) > 200:
        raise ValidationError({"title": "Tiêu đề thông báo không hợp lệ."})
    if not isinstance(text, str) or not text.strip():
        raise ValidationError({"text": "Nội dung thông báo không hợp lệ."})
    if not isinstance(reference, str) or len(reference) > 100:
        raise ValidationError({"reference": "Mã tham chiếu không hợp lệ."})
    if not isinstance(url, str) or len(url) > 500:
        raise ValidationError({"url": "Đường dẫn liên kết không hợp lệ."})


def create_notification(*, recipient, notice_type="he_thong", title, text,
                        priority="binh_thuong", reference="", url=""):
    """Create a notification on its canonical recipient path.

    A non-empty ``reference`` is idempotent within that recipient path.  The
    recipient row is locked while looking up/creating, so concurrent canonical
    creator calls for the same recipient cannot duplicate a referenced event.
    The return value follows Django's ``get_or_create`` convention.
    """
    _validate_notification(
        notice_type=notice_type, priority=priority, title=title, text=text,
        reference=reference, url=url,
    )

    if isinstance(recipient, NguoiThue):
        recipient_field = "nguoi_thue"
        recipient_model = NguoiThue
    elif isinstance(recipient, User):
        recipient_field = "nguoi_nhan_user"
        recipient_model = User
    else:
        raise ValidationError({"recipient": "Người nhận phải là Người thuê hoặc tài khoản người dùng."})

    with transaction.atomic():
        recipient = recipient_model.objects.select_for_update().get(pk=recipient.pk)
        payload = {
            recipient_field: recipient,
            "loai": notice_type,
            "muc_do": priority,
            "tieu_de": title,
            "noi_dung": text,
            "url_lien_ket": url,
        }
        if reference:
            return ThongBao.objects.get_or_create(
                **{recipient_field: recipient, "ma_tham_chieu": reference},
                defaults=payload,
            )
        return ThongBao.objects.create(ma_tham_chieu="", **payload), True
