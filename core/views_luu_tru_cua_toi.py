"""Read-only self-service residency entry for verified co-tenants."""

from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from core.dich_vu.phan_giai_danh_tinh_cu_dan import (
    resolve_current_cotenant_residency,
    resolve_verified_resident_identity,
)
from core.dich_vu.yeu_cau_nguoi_o_cung import (
    cancel_self_leave_request, create_self_leave_request,
)
from core.models import YeuCauRoiLuuTruNguoiOCung


@require_GET
@login_required(login_url="dang_nhap")
def luu_tru_cua_toi(request):
    """Show only the caller's residency, resolved through the R05 read model."""
    if request.user.is_staff or request.user.is_superuser:
        return redirect("dashboard_admin")

    identity_result = resolve_verified_resident_identity(request.user)
    if not identity_result.thanh_cong:
        raise Http404("Không tìm thấy thông tin lưu trú.")

    residency_result = resolve_current_cotenant_residency(request.user)
    residency = residency_result.residency if residency_result.thanh_cong else None
    leave_requests = YeuCauRoiLuuTruNguoiOCung.objects.filter(
        nguoi_yeu_cau=request.user
    ).select_related("residency").order_by("-ngay_tao")
    pending_leave_request = leave_requests.filter(trang_thai="cho_xac_nhan").first()
    return render(request, "core/luu_tru_cua_toi.html", {
        "identity": identity_result.danh_tinh,
        "residency": residency,
        "hop_dong": residency.hop_dong if residency else None,
        "is_current": bool(residency),
        "leave_requests": leave_requests,
        "pending_leave_request": pending_leave_request,
    })


@require_POST
@login_required(login_url="dang_nhap")
def tao_yeu_cau_roi_luu_tru_cua_toi(request):
    if request.user.is_staff or request.user.is_superuser:
        return redirect("dashboard_admin")
    try:
        leave_request, created = create_self_leave_request(
            actor=request.user, idempotency_key=uuid4().hex,
            reason=request.POST.get("ly_do", ""),
        )
    except ValidationError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Yêu cầu rời lưu trú đã được gửi." if created
                         else "Bạn đã có yêu cầu rời lưu trú đang chờ xác nhận.")
    return redirect("luu_tru_cua_toi")


@require_POST
@login_required(login_url="dang_nhap")
def huy_yeu_cau_roi_luu_tru_cua_toi(request, id):
    if request.user.is_staff or request.user.is_superuser:
        return redirect("dashboard_admin")
    try:
        _, changed = cancel_self_leave_request(request_id=id, actor=request.user)
    except (ValidationError, YeuCauRoiLuuTruNguoiOCung.DoesNotExist) as exc:
        messages.error(request, str(exc) or "Không thể hủy yêu cầu này.")
    else:
        messages.success(request, "Đã hủy yêu cầu rời lưu trú." if changed
                         else "Yêu cầu này đã được hủy trước đó.")
    return redirect("luu_tru_cua_toi")
