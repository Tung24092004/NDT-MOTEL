from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from urllib.parse import urlencode

from core.dich_vu.yeu_cau_xac_minh_danh_tinh import issue_invitation, submit_claim
from core.models import LienKetDanhTinhDaXacMinh, YeuCauXacMinhDanhTinh


@never_cache
@login_required(login_url="dang_nhap")
@require_POST
def tao_ma_xac_minh_danh_tinh(request, residency_id):
    wants_json = "application/json" in request.headers.get("Accept", "")
    try:
        code = issue_invitation(actor=request.user, residency_id=residency_id)
    except ValidationError:
        if wants_json:
            return JsonResponse(
                {"ok": False, "error": "Không thể tạo mã liên kết. Vui lòng thử lại."},
                status=400,
            )
        return render(request, "core/tenant_ma_xac_minh_danh_tinh.html", {"error": "Không thể tạo mã cho người ở cùng này."}, status=400)
    if wants_json:
        registration_url = request.build_absolute_uri(
            f"{reverse('dang_ky')}?{urlencode({'resident_invitation': code})}"
        )
        response = JsonResponse({"ok": True, "registration_url": registration_url})
        response["Referrer-Policy"] = "no-referrer"
        return response
    response = render(request, "core/tenant_ma_xac_minh_danh_tinh.html", {"code": code})
    response["Referrer-Policy"] = "no-referrer"
    return response


@never_cache
@login_required(login_url="dang_nhap")
def yeu_cau_xac_minh_danh_tinh(request):
    if not request.user.is_active:
        return redirect("dang_nhap")
    error = ""
    if request.method == "POST":
        link = submit_claim(actor=request.user, code=request.POST.get("code", "").strip())
        if link:
            messages.success(request, "Tài khoản đã được liên kết với hồ sơ lưu trú của bạn.")
            return redirect("yeu_cau_xac_minh_danh_tinh")
        error = "Không thể liên kết tài khoản bằng mã này. Vui lòng kiểm tra mã hoặc liên hệ người thuê chính."
    elif request.method != "GET":
        from django.http import HttpResponseNotAllowed
        return HttpResponseNotAllowed(["GET", "POST"])
    claims = YeuCauXacMinhDanhTinh.objects.filter(claimant=request.user).select_related("reviewed_by").order_by("-submitted_at")
    pending = claims.filter(status="pending").exists()
    linked = LienKetDanhTinhDaXacMinh.objects.filter(
        user=request.user, revoked_at__isnull=True,
    ).exists()
    return render(request, "core/tenant_yeu_cau_xac_minh_danh_tinh.html", {"pending": pending, "claims": claims, "linked": linked, "error": error})
