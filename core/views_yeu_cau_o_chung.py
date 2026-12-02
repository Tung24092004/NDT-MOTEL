"""HTTP wiring for the R08 applicant → principal → canonical Admin flow."""

from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.dich_vu.luu_tru import danh_gia_hop_dong
from core.dich_vu.phan_quyen import la_admin
from core.dich_vu.yeu_cau_o_chung import (
    accept_roommate_request,
    decline_roommate_request,
    submit_roommate_request,
)
from core.models import HopDong, NguoiOCungPhong, YeuCauOChung


def _eligible_contracts(user):
    candidates = (
        HopDong.objects
        .select_related(
            "dat_phong__phong__co_so",
            "dat_phong__nguoi_thue",
        )
        .filter(
            dat_phong__trang_thai="da_duyet",
            trang_thai__in=("dang_hieu_luc", "sap_het_han"),
            ngay_bat_dau__lte=timezone.localdate(),
            ngay_ket_thuc__gte=timezone.localdate(),
            dat_phong__phong__trang_thai="dang_thue",
        )
        .order_by(
            "dat_phong__phong__co_so__ten_co_so",
            "dat_phong__phong__so_phong",
        )
    )

    result = []

    for contract in candidates:
        principal = contract.dat_phong.nguoi_thue

        # Người thuê chính không thể gửi yêu cầu ở ghép
        # vào chính phòng mình đang thuê.
        if principal.tai_khoan_id == user.id:
            continue

        used = (
            1
            + NguoiOCungPhong.objects.filter(
                hop_dong=contract,
                trang_thai="dang_o",
            ).count()
        )

        if (
            danh_gia_hop_dong(contract).du_dieu_kien
            and principal.tai_khoan_id
            and principal.dang_hoat_dong
            and principal.trang_thai_luu_tru in ("dang_o", "tam_vang")
            and used < contract.dat_phong.phong.so_nguoi_toi_da
        ):
            contract.so_nguoi_hien_tai = used
            result.append(contract)

    return result


@login_required(login_url="dang_nhap")
def yeu_cau_o_chung_cua_toi(request):
    if request.user.is_staff or request.user.is_superuser:
        return redirect("quan_ly_yeu_cau_nguoi_o_cung")

    mine = (
        YeuCauOChung.objects
        .filter(nguoi_nop=request.user)
        .select_related(
            "hop_dong_muc_tieu__dat_phong__phong__co_so",
            "nguoi_thue_chinh",
            "yeu_cau_chuan",
        )
        .order_by("-ngay_tao")
    )

    incoming = (
        YeuCauOChung.objects
        .filter(
            nguoi_thue_chinh__tai_khoan=request.user,
        )
        .select_related(
            "nguoi_nop__nguoi_thue",
            "hop_dong_muc_tieu__dat_phong__phong__co_so",
            "yeu_cau_chuan",
        )
        .order_by("-ngay_tao")
    )

    return render(
        request,
        "core/yeu_cau_o_chung_cua_toi.html",
        {
            "eligible_contracts": _eligible_contracts(request.user),
            "requests": mine,
            "incoming_requests": incoming,
        },
    )


@require_POST
@login_required(login_url="dang_nhap")
def gui_yeu_cau_o_chung(request, contract_id):
    if la_admin(request):
        return redirect("dashboard_admin")

    try:
        item, created = submit_roommate_request(
            actor=request.user,
            target_contract_id=contract_id,
            idempotency_key=uuid4().hex,
        )
    except (ValidationError, HopDong.DoesNotExist) as exc:
        messages.error(
            request,
            str(exc) or "Không thể gửi yêu cầu ở ghép.",
        )
    else:
        messages.success(
            request,
            "Yêu cầu ở ghép đã được gửi."
            if created
            else "Yêu cầu đang được xử lý.",
        )

    return redirect("yeu_cau_o_chung_cua_toi")


@login_required(login_url="dang_nhap")
def yeu_cau_o_chung_nhan(request):
    if la_admin(request):
        return redirect("dashboard_admin")

    items = (
        YeuCauOChung.objects
        .filter(
            nguoi_thue_chinh__tai_khoan=request.user,
        )
        .select_related(
            "nguoi_nop__nguoi_thue",
            "hop_dong_muc_tieu__dat_phong__phong__co_so",
            "yeu_cau_chuan",
        )
        .order_by("-ngay_tao")
    )

    return render(
        request,
        "core/yeu_cau_o_chung_nhan.html",
        {
            "requests": items,
        },
    )


@require_POST
@login_required(login_url="dang_nhap")
def xu_ly_yeu_cau_o_chung(request, request_id):
    if la_admin(request):
        return redirect("dashboard_admin")

    item = get_object_or_404(
        YeuCauOChung,
        pk=request_id,
    )

    try:
        revision = int(
            request.POST.get("expected_revision", "")
        )

        if request.POST.get("action") == "accept":
            _, changed = accept_roommate_request(
                request_id=item.pk,
                actor=request.user,
                expected_revision=revision,
            )

            text = (
                "Đã đồng ý và chuyển hồ sơ "
                "sang quản trị viên xét duyệt."
            )
        else:
            _, changed = decline_roommate_request(
                request_id=item.pk,
                actor=request.user,
                expected_revision=revision,
                reason=request.POST.get("reason", ""),
            )

            text = "Đã từ chối yêu cầu ở ghép."

    except (TypeError, ValueError, ValidationError) as exc:
        messages.error(
            request,
            str(exc) or "Không thể xử lý yêu cầu.",
        )
    else:
        messages.success(
            request,
            text
            if changed
            else "Yêu cầu đã được xử lý trước đó.",
        )

    return redirect("yeu_cau_o_chung_nhan")


@login_required(login_url="dang_nhap")
def legacy_roommate_entry(request, id=None):
    """Retired paths remain safe entry redirects; no legacy processing runs."""
    if la_admin(request):
        return redirect("dashboard_admin")

    return redirect("yeu_cau_o_chung_cua_toi")
