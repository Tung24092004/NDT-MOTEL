"""Admin UI for R04 identity-claim decisions."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.dich_vu.phan_quyen import la_admin
from core.dich_vu.xet_duyet_xac_minh_danh_tinh import (
    approve_claim, claim_conflict_reason, reject_claim,
)
from core.models import YeuCauXacMinhDanhTinh


def _admin_or_redirect(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")
    if not la_admin(request):
        return redirect("tai_khoan")
    return None


def _claim_or_404(claim_id):
    return get_object_or_404(
        YeuCauXacMinhDanhTinh.objects.select_related(
            "claimant", "danh_tinh", "residency__hop_dong__dat_phong__phong",
            "residency__hop_dong__dat_phong__nguoi_thue", "invitation__created_by", "reviewed_by",
        ).prefetch_related("danh_tinh__chung_tu_danh_tinh"),
        pk=claim_id,
    )


def danh_sach_xac_minh_danh_tinh(request):
    response = _admin_or_redirect(request)
    if response:
        return response
    claims = YeuCauXacMinhDanhTinh.objects.filter(status="pending").select_related(
        "claimant", "danh_tinh", "residency__hop_dong__dat_phong__phong"
    ).order_by("submitted_at", "pk")
    rows = [(claim, claim_conflict_reason(claim)) for claim in claims]
    return render(request, "core/danh_sach_xac_minh_danh_tinh.html", {"rows": rows})


def chi_tiet_xac_minh_danh_tinh(request, claim_id):
    response = _admin_or_redirect(request)
    if response:
        return response
    claim = _claim_or_404(claim_id)
    return render(request, "core/chi_tiet_xac_minh_danh_tinh.html", {
        "claim": claim,
        "conflict": claim_conflict_reason(claim) if claim.status == "pending" else "",
    })


@require_POST
def xu_ly_xac_minh_danh_tinh(request, claim_id, action):
    response = _admin_or_redirect(request)
    if response:
        return response
    if action not in ("approve", "reject"):
        return redirect("danh_sach_xac_minh_danh_tinh")
    claim = _claim_or_404(claim_id)
    try:
        if action == "approve":
            approve_claim(
                claim_id=claim.pk, actor=request.user,
                confirmed=request.POST.get("manual_identity_confirmed") == "yes",
                decision_reason=request.POST.get("decision_reason", ""),
            )
            messages.success(request, "Da duyet lien ket danh tinh.")
        else:
            reject_claim(claim_id=claim.pk, actor=request.user, decision_reason=request.POST.get("decision_reason", ""))
            messages.success(request, "Da tu choi yeu cau xac minh danh tinh.")
    except (PermissionDenied, ValidationError) as exc:
        messages.error(request, str(exc) or "Khong the xu ly yeu cau.")
    return redirect("chi_tiet_xac_minh_danh_tinh", claim_id=claim.pk)
