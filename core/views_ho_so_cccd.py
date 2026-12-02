
"""Endpoint CCCD cua nguoi thue chinh; khong cung cap URL file public."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_GET, require_POST

from core.dich_vu.ho_so_cccd import doc_anh_cccd, thay_anh_cccd
from core.dich_vu.phan_quyen import la_admin
from core.models import HoSoCCCD, NguoiThue


SIDES = {"mat_truoc", "mat_sau"}


def cccd_da_kich_hoat():
    """Migration gate: never query HoSoCCCD before its table exists."""
    return HoSoCCCD._meta.db_table in connection.introspection.table_names()


def _side_or_404(side):
    if side not in SIDES:
        raise Http404("Không tìm thấy ảnh CCCD.")
    return side


def _owner_or_404(request):
    if request.user.is_staff or request.user.is_superuser:
        raise Http404("Không tìm thấy hồ sơ CCCD.")
    return get_object_or_404(
        NguoiThue,
        tai_khoan=request.user,
    )


@login_required(login_url="dang_nhap")
@require_POST
def tai_anh_cccd(request, side):
    side = _side_or_404(side)
    owner = _owner_or_404(request)

    if not cccd_da_kich_hoat():
        messages.error(
            request,
            "Chức năng CCCD chưa được kích hoạt trên hệ thống.",
        )
        return redirect("tai_khoan")

    uploaded = request.FILES.get("anh_cccd")

    try:
        thay_anh_cccd(
            nguoi_thue=owner,
            side=side,
            uploaded=uploaded,
        )
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    except ImproperlyConfigured:
        messages.error(
            request,
            "Chức năng CCCD chưa được cấu hình khóa mã hóa.",
        )
    except OSError:
        messages.error(
            request,
            "Không thể lưu ảnh CCCD. Ảnh cũ vẫn được giữ nguyên.",
        )
    else:
        messages.success(
            request,
            "Đã cập nhật ảnh CCCD an toàn.",
        )

    return redirect("tai_khoan")


@login_required(login_url="dang_nhap")
@require_GET
def xem_anh_cccd(request, side):
    side = _side_or_404(side)
    owner = _owner_or_404(request)

    if not cccd_da_kich_hoat():
        return HttpResponse(
            "Chức năng CCCD chưa được kích hoạt.",
            status=503,
        )

    profile = get_object_or_404(
        HoSoCCCD,
        nguoi_thue=owner,
    )

    try:
        payload, mime_type = doc_anh_cccd(
            profile,
            side=side,
        )
    except ImproperlyConfigured:
        return HttpResponse(
            "Chức năng CCCD chưa được cấu hình khóa mã hóa.",
            status=503,
        )
    except (ValidationError, OSError):
        raise Http404("Không tìm thấy ảnh CCCD.")

    response = HttpResponse(
        payload,
        content_type=mime_type,
    )
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    response["X-Content-Type-Options"] = "nosniff"

    return response


@login_required(login_url="dang_nhap")
@require_GET
def admin_xem_anh_cccd(request, id, side):
    """Admin xem anh CCCD cua nguoi thue qua endpoint rieng."""

    if not la_admin(request):
        raise Http404("Không tìm thấy ảnh CCCD.")

    side = _side_or_404(side)

    if not cccd_da_kich_hoat():
        return HttpResponse(
            "Chức năng CCCD chưa được kích hoạt.",
            status=503,
        )

    nguoi_thue = get_object_or_404(
        NguoiThue,
        id=id,
    )

    profile = get_object_or_404(
        HoSoCCCD,
        nguoi_thue=nguoi_thue,
    )

    try:
        payload, mime_type = doc_anh_cccd(
            profile,
            side=side,
        )
    except ImproperlyConfigured:
        return HttpResponse(
            "Chức năng CCCD chưa được cấu hình khóa mã hóa.",
            status=503,
        )
    except (ValidationError, OSError):
        raise Http404("Không tìm thấy ảnh CCCD.")

    response = HttpResponse(
        payload,
        content_type=mime_type,
    )
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Disposition"] = "inline"

    return response
