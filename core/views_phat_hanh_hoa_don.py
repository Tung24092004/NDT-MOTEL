from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect

from core.dich_vu.dong_bo_hoa_don_thang import publish_single_from_web, publish_many_from_web


def phat_hanh_hoa_don(request, id):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")
    if not (request.user.is_staff or request.user.is_superuser):
        return redirect("tai_khoan")
    if request.method != "POST":
        return redirect("chi_tiet_hoa_don", id=id)
    try:
        _, published = publish_single_from_web(actor=request.user, invoice_id=id, review_fingerprint=request.POST.get("review_fingerprint", ""))
        messages.success(request, "Da phat hanh hoa don." if published else "Hoa don da duoc phat hanh truoc do.")
    except (ValidationError, PermissionDenied) as error:
        messages.error(request, str(error))
    return redirect("chi_tiet_hoa_don", id=id)


def phat_hanh_hoa_don_hang_loat(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")
    if not (request.user.is_staff or request.user.is_superuser):
        return redirect("tai_khoan")
    if request.method != "POST":
        return redirect("quan_ly_hoa_don")
    try:
        invoices = publish_many_from_web(actor=request.user, invoice_ids=request.POST.getlist("hoa_don_ids"), review_fingerprints=request.POST)
        messages.success(request, f"Da xac nhan va gui {len(invoices)} hoa don.")
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    except PermissionDenied as error:
        messages.error(request, str(error))
    return redirect("quan_ly_hoa_don")
