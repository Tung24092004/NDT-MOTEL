"""Admin review UI for resident self-leave requests."""

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from core.dich_vu.phan_quyen import la_admin
from core.dich_vu.yeu_cau_nguoi_o_cung import (
    confirm_self_leave_request, reject_self_leave_request,
)
from core.models import YeuCauRoiLuuTruNguoiOCung


def _admin_or_login(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")
    if not la_admin(request):
        return redirect("tai_khoan")
    return None


@require_GET
def quan_ly_yeu_cau_roi_luu_tru(request):
    denied = _admin_or_login(request)
    if denied:
        return denied
    requests = YeuCauRoiLuuTruNguoiOCung.objects.select_related(
        "residency__hop_dong__dat_phong__phong__co_so", "nguoi_yeu_cau"
    ).order_by("trang_thai", "-ngay_tao")
    return render(request, "core/quan_ly_yeu_cau_roi_luu_tru.html", {
        "leave_requests": requests,
        "pending_count": requests.filter(trang_thai="cho_xac_nhan").count(),
    })


@require_POST
def xu_ly_yeu_cau_roi_luu_tru(request, id):
    denied = _admin_or_login(request)
    if denied:
        return denied
    leave_request = get_object_or_404(YeuCauRoiLuuTruNguoiOCung, pk=id)
    action = request.POST.get("hanh_dong", "").strip()
    try:
        if action == "xac_nhan":
            _, changed = confirm_self_leave_request(
                request_id=leave_request.pk, actor=request.user,
                decision_reason=request.POST.get("ly_do_xu_ly", ""),
            )
            messages.success(request, "Đã xác nhận rời lưu trú." if changed else "Yêu cầu đã được xác nhận trước đó.")
        elif action == "tu_choi":
            _, changed = reject_self_leave_request(
                request_id=leave_request.pk, actor=request.user,
                decision_reason=request.POST.get("ly_do_xu_ly", ""),
            )
            messages.success(request, "Đã từ chối yêu cầu rời lưu trú." if changed else "Yêu cầu đã được từ chối trước đó.")
        else:
            messages.error(request, "Thao tác xử lý không hợp lệ.")
    except ValidationError as exc:
        messages.error(request, str(exc))
    return redirect("quan_ly_yeu_cau_roi_luu_tru")
