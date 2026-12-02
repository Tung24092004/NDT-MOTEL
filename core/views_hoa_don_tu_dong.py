"""One Admin screen for monthly preparation and reviewed publication."""
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponseNotAllowed
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_protect

from core.dich_vu import dong_bo_hoa_don_thang as monthly
from core.dich_vu.phan_quyen import la_admin
from core.models import CoSo


def _url(period, facility_id=None):
    query = {"review": "auto", "period": period}
    if facility_id is not None:
        query["co_so"] = facility_id
    return f"{reverse('quan_ly_hoa_don')}?{urlencode(query)}"


def _scope(data):
    period = data.get("period") or monthly.current_period()
    monthly.period_from_text(period)
    raw = data.get("co_so", "")
    if not raw:
        return period, None
    try:
        facility_id = int(raw)
    except (TypeError, ValueError) as error:
        raise ValidationError("Cơ sở không hợp lệ.") from error
    if facility_id <= 0 or not CoSo.objects.filter(pk=facility_id).exists():
        raise ValidationError("Cơ sở không tồn tại.")
    return period, facility_id


@csrf_protect
def quan_ly_hoa_don_tu_dong(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")
    if not la_admin(request):
        return redirect("tai_khoan")
    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(["GET", "POST"])
    try:
        period, facility_id = _scope(request.POST if request.method == "POST" else request.GET)
    except ValidationError as error:
        messages.error(request, "; ".join(error.messages))
        return redirect(_url(monthly.current_period()))
    if request.method == "POST":
        action = request.POST.get("auto_action")
        try:
            if action == "prepare":
                rows = monthly.run_month(actor=request.user, period=period, facility_id=facility_id, apply=True)
                counts = {status: sum(r.status == status for r in rows) for status in ("created", "updated", "ready", "issued", "blocked")}
                messages.success(request, (
                    f"Đã chuẩn bị: {counts['created']} nháp mới, {counts['updated']} cập nhật, "
                    f"{counts['ready']} nháp không đổi; {counts['issued']} đã phát hành."
                ))
                if counts["blocked"]:
                    messages.warning(request, f"{counts['blocked']} hợp đồng cần xử lý riêng; không sửa dữ liệu bị chặn.")
            elif action == "publish":
                sent, skipped = monthly.publish_reviewed_month(
                    actor=request.user, period=period, facility_id=facility_id,
                    token=request.POST.get("review_token", ""),
                )
                if sent:
                    messages.success(request, f"Đã phát hành {sent} hóa đơn hợp lệ.")
                if skipped:
                    sample = "; ".join(f"HĐ-{pk}: {reason}" for pk, reason in skipped[:4])
                    messages.warning(request, f"Bỏ qua {len(skipped)} hóa đơn: {sample}. Tải lại để rà soát.")
            else:
                raise ValidationError("Thao tác hóa đơn không hợp lệ.")
        except ValidationError as error:
            messages.error(request, "; ".join(error.messages))
        except PermissionDenied:
            messages.error(request, "Không có quyền xử lý hóa đơn tháng.")
        return redirect(_url(period, facility_id))

    try:
        rows = monthly.run_month(actor=request.user, period=period, facility_id=facility_id, apply=False)
        token = monthly.make_review_token(request.user, period, facility_id, rows)
    except PermissionDenied:
        return redirect("tai_khoan")
    counts = {status: sum(row.status == status for row in rows) for status in ("ready", "missing", "stale", "issued", "blocked")}
    # Put exceptions and unsynchronized rows first, then the reviewed set.
    order = {"blocked": 0, "stale": 1, "missing": 2, "ready": 3, "issued": 4}
    rows = sorted(rows, key=lambda row: (order[row.status], row.facility, row.room, row.contract_id))
    return render(request, "core/hoa_don_thang_tu_dong.html", {
        "rows": rows, "counts": counts, "period": period,
        "current_period": monthly.current_period(), "facility_id": facility_id,
        "facilities": CoSo.objects.order_by("ten_co_so", "pk"),
        "review_token": token,
        "ready_total": sum((row.amount for row in rows if row.status == "ready"), 0),
    })


def redirect_legacy_monthly(request):
    """Old GET/POST URLs never prepare a draft; keep safe review navigation."""
    if not request.user.is_authenticated:
        return redirect("dang_nhap")
    if not la_admin(request):
        return redirect("tai_khoan")
    data = request.POST if request.method == "POST" else request.GET
    period = monthly.current_period()
    try:
        if data.get("thang") or data.get("nam"):
            period = f"{int(data.get('nam', '')):04d}-{int(data.get('thang', '')):02d}"
        period, facility_id = _scope({"period": period, "co_so": data.get("co_so", "")})
    except (ValueError, TypeError, ValidationError):
        period, facility_id = monthly.current_period(), None
    if request.method != "GET":
        messages.warning(request, "Biểu mẫu lập hóa đơn cũ đã ngừng sử dụng. Hãy chuẩn bị và rà soát tại màn hình lập hóa đơn tháng.")
    return redirect(_url(period, facility_id))
