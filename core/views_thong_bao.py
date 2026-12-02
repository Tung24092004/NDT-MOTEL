from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .models import LichSuThongBao, NguoiThue, ThongBao
from core.dich_vu.thong_bao import create_notification
from core.dich_vu.phan_giai_danh_tinh_cu_dan import resolve_current_cotenant_residency


def _admin_guard(request):
    return request.user.is_authenticated and (request.user.is_staff or request.user.is_superuser)


def _tenant_for(request):
    if not request.user.is_authenticated or request.user.is_staff or request.user.is_superuser:
        return None
    return NguoiThue.objects.filter(tai_khoan=request.user, dang_hoat_dong=True).first()


def _current_resident_for(request):
    """Return only the caller's single R05-resolved current residency."""
    result = resolve_current_cotenant_residency(request.user)
    if not result.thanh_cong:
        raise Http404("Không tìm thấy lưu trú hiện tại.")
    return result.residency


def _repair_legacy_text(value):
    """Repair common UTF-8-as-Latin-1 mojibake without changing stored history."""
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


def _notice_payload(notice, detail_url, open_url):
    return {
        "id": notice.pk,
        "tieu_de": _repair_legacy_text(notice.tieu_de),
        "noi_dung": _repair_legacy_text(notice.noi_dung)[:180],
        "loai": notice.loai,
        "loai_hien_thi": _repair_legacy_text(notice.get_loai_display()),
        "muc_do": notice.muc_do,
        "da_doc": notice.da_doc,
        "thoi_gian": timezone.localtime(notice.ngay_tao).strftime("%d/%m/%Y %H:%M"),
        "thoi_gian_iso": timezone.localtime(notice.ngay_tao).isoformat(),
        "detail_url": detail_url,
        "open_url": open_url,
    }


def _valid_notice_url(request, url):
    """Return a safe notification deep link, or an empty value when absent/invalid."""
    url = (url or "").strip()
    if not url:
        return ""
    if url_has_allowed_host_and_scheme(
        url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return url
    return ""


@login_required(login_url="dang_nhap")
def thong_bao_admin(request):
    if not _admin_guard(request):
        return redirect("tai_khoan")
    notices = ThongBao.objects.filter(nguoi_nhan_user=request.user).order_by("-ngay_tao", "-pk")
    trang_thai_doc = request.GET.get("da_doc", "").strip()
    if trang_thai_doc == "chua_doc":
        notices = notices.filter(da_doc=False)
    all_notices = ThongBao.objects.filter(nguoi_nhan_user=request.user)
    paginator = Paginator(notices, 10)
    page_obj = paginator.get_page(request.GET.get("page"))
    pagination_params = request.GET.copy()
    pagination_params.pop("page", None)
    return render(request, "core/thong_bao_admin.html", {
        "thong_bao": page_obj.object_list,
        "page_obj": page_obj,
        "pagination_query": pagination_params.urlencode(),
        "ket_qua_tu": page_obj.start_index() if paginator.count else 0,
        "ket_qua_den": page_obj.end_index() if paginator.count else 0,
        "tong_ket_qua": paginator.count,
        "trang_thai_doc": trang_thai_doc,
        "tong_thong_bao": all_notices.count(),
        "tong_da_doc": all_notices.filter(da_doc=True).count(),
        "tong_chua_doc": all_notices.filter(da_doc=False).count(),
    })


@login_required(login_url="dang_nhap")
def chi_tiet_thong_bao_admin(request, id):
    if not _admin_guard(request):
        return redirect("tai_khoan")
    notice = get_object_or_404(ThongBao, pk=id, nguoi_nhan_user=request.user)
    return render(request, "core/chi_tiet_thong_bao_admin.html", {
        "thong_bao": notice,
        "url_lien_ket_hop_le": _valid_notice_url(request, notice.url_lien_ket),
    })


@require_POST
@login_required(login_url="dang_nhap")
def doc_thong_bao_admin(request, id):
    if not _admin_guard(request):
        return redirect("tai_khoan")
    notice = get_object_or_404(ThongBao, pk=id, nguoi_nhan_user=request.user)
    if not notice.da_doc:
        notice.da_doc = True
        notice.ngay_doc = timezone.now()
        notice.save(update_fields=["da_doc", "ngay_doc", "ngay_cap_nhat"])
        LichSuThongBao.objects.create(thong_bao=notice, hanh_dong="doc", nguoi_thuc_hien=request.user)
    next_url = _valid_notice_url(request, notice.url_lien_ket) or reverse(
        "chi_tiet_thong_bao_admin", args=[notice.pk]
    )
    return redirect(next_url)


@require_POST
@login_required(login_url="dang_nhap")
def doc_tat_ca_thong_bao_admin(request):
    if not _admin_guard(request):
        return redirect("tai_khoan")
    now = timezone.now()
    ThongBao.objects.filter(nguoi_nhan_user=request.user, da_doc=False).update(da_doc=True, ngay_doc=now)
    messages.success(request, "Đã đánh dấu tất cả thông báo Admin là đã đọc.")
    return redirect("thong_bao_admin")


@require_GET
@login_required(login_url="dang_nhap")
def kiem_tra_thong_bao_admin_moi(request):
    if not _admin_guard(request):
        return JsonResponse({"so_chua_doc": 0, "items": []})
    qs = ThongBao.objects.filter(nguoi_nhan_user=request.user).order_by("-ngay_tao", "-pk")
    items = [
        _notice_payload(
            notice,
            reverse("chi_tiet_thong_bao_admin", args=[notice.pk]),
            reverse("mo_thong_bao", args=[notice.pk]),
        )
        for notice in qs[:12]
    ]
    return JsonResponse({"so_chua_doc": qs.filter(da_doc=False).count(), "items": items})


@require_GET
@login_required(login_url="dang_nhap")
def kiem_tra_thong_bao_cua_toi_moi(request):
    tenant = _tenant_for(request)
    if not tenant:
        return JsonResponse({"so_chua_doc": 0, "items": []})
    qs = ThongBao.objects.filter(nguoi_thue=tenant).order_by("-ngay_tao", "-pk")
    items = [
        _notice_payload(
            notice,
            reverse("chi_tiet_thong_bao_cua_toi", args=[notice.pk]),
            reverse("mo_thong_bao", args=[notice.pk]),
        )
        for notice in qs[:12]
    ]
    return JsonResponse({"so_chua_doc": qs.filter(da_doc=False).count(), "items": items})


@require_GET
@login_required(login_url="dang_nhap")
def resident_thong_bao_cua_toi(request):
    """Read only the notices delivered directly to the R05-resolved resident account."""
    if _admin_guard(request):
        return redirect("dashboard_admin")
    _current_resident_for(request)
    notices = ThongBao.objects.filter(nguoi_nhan_user=request.user).order_by("-ngay_tao")
    trang_thai_doc = request.GET.get("da_doc", "").strip()
    if trang_thai_doc == "chua_doc":
        notices = notices.filter(da_doc=False)
    return render(request, "core/resident_thong_bao_cua_toi.html", {
        "thong_bao": notices,
        "trang_thai_doc": trang_thai_doc,
        "tong_thong_bao": ThongBao.objects.filter(nguoi_nhan_user=request.user).count(),
        "tong_da_doc": ThongBao.objects.filter(nguoi_nhan_user=request.user, da_doc=True).count(),
        "tong_chua_doc": ThongBao.objects.filter(nguoi_nhan_user=request.user, da_doc=False).count(),
    })


@require_GET
@login_required(login_url="dang_nhap")
def resident_chi_tiet_thong_bao_cua_toi(request, id):
    """Display and mark read one directly addressed resident notice only."""
    if _admin_guard(request):
        return redirect("dashboard_admin")
    _current_resident_for(request)
    notice = get_object_or_404(ThongBao, pk=id, nguoi_nhan_user=request.user)
    if not notice.da_doc:
        notice.da_doc = True
        notice.ngay_doc = timezone.now()
        notice.save(update_fields=["da_doc", "ngay_doc", "ngay_cap_nhat"])
    return render(request, "core/resident_chi_tiet_thong_bao_cua_toi.html", {
        "thong_bao": notice,
    })


@require_GET
@login_required(login_url="dang_nhap")
def resident_kiem_tra_thong_bao_moi(request):
    """Return only unread notices delivered directly to the current resident account."""
    if _admin_guard(request):
        return JsonResponse({"so_chua_doc": 0, "items": []})
    _current_resident_for(request)
    qs = ThongBao.objects.filter(nguoi_nhan_user=request.user).order_by("-ngay_tao", "-pk")
    items = [
        _notice_payload(
            notice,
            reverse("resident_chi_tiet_thong_bao_cua_toi", args=[notice.pk]),
            reverse("mo_thong_bao", args=[notice.pk]),
        )
        for notice in qs[:12]
    ]
    return JsonResponse({"so_chua_doc": qs.filter(da_doc=False).count(), "items": items})


@require_POST
@login_required(login_url="dang_nhap")
@transaction.atomic
def mo_thong_bao(request, id):
    """Mark an owned notice read and continue directly to its related object."""
    notices = ThongBao.objects.select_for_update()
    if _admin_guard(request):
        notice = get_object_or_404(notices, pk=id, nguoi_nhan_user=request.user)
        fallback = reverse("chi_tiet_thong_bao_admin", args=[notice.pk])
    else:
        tenant = _tenant_for(request)
        if tenant:
            notice = get_object_or_404(notices, pk=id, nguoi_thue=tenant)
            fallback = reverse("chi_tiet_thong_bao_cua_toi", args=[notice.pk])
        else:
            _current_resident_for(request)
            notice = get_object_or_404(notices, pk=id, nguoi_nhan_user=request.user)
            fallback = reverse("resident_chi_tiet_thong_bao_cua_toi", args=[notice.pk])

    if not notice.da_doc:
        notice.da_doc = True
        notice.ngay_doc = timezone.now()
        notice.save(update_fields=["da_doc", "ngay_doc", "ngay_cap_nhat"])
        LichSuThongBao.objects.create(
            thong_bao=notice,
            hanh_dong="doc",
            nguoi_thuc_hien=request.user,
        )

    return redirect(_valid_notice_url(request, notice.url_lien_ket) or fallback)
from django.db.models import Q, Count, Exists, OuterRef
from django.db import transaction
from core.tien_ich import ghi_nhat_ky
from core.models import (
    CoSo,
    Phong,
    HinhAnhPhong,
    DatPhong,
    HopDong,
    LichSuHopDong,
    YeuCauGiaHanHopDong,
    HoaDon,
    YeuCauSuaChua,
    ChinhSachHoTro,
    YeuCauGhepNguoi,
    LichSuThanhToan,

    # Smart Room — Phase 1
    NguoiOCungPhong,
    FaceProfile,
    QuyenRaVao,
    LichSuRaVao,

    # Nhật ký thao tác
    NhatKyThaoTac,
)
from core.dich_vu.phan_quyen import la_admin


def quan_ly_thong_bao(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    thong_bao_qs = (
        ThongBao.objects
        .filter(nguoi_thue__isnull=False)
        .select_related("nguoi_thue")
        .order_by("-ngay_tao", "-pk")
    )

    tu_khoa = request.GET.get("q", "").strip()
    loai = request.GET.get("loai", "").strip()
    muc_do = request.GET.get("muc_do", "").strip()
    trang_thai_doc = request.GET.get("da_doc", "").strip()

    if tu_khoa:
        thong_bao_qs = thong_bao_qs.filter(
            Q(tieu_de__icontains=tu_khoa)
            | Q(noi_dung__icontains=tu_khoa)
            | Q(nguoi_thue__ho_ten__icontains=tu_khoa)
        )

    if loai:
        thong_bao_qs = thong_bao_qs.filter(loai=loai)

    if muc_do:
        thong_bao_qs = thong_bao_qs.filter(muc_do=muc_do)

    if trang_thai_doc == "da_doc":
        thong_bao_qs = thong_bao_qs.filter(da_doc=True)
    elif trang_thai_doc == "chua_doc":
        thong_bao_qs = thong_bao_qs.filter(da_doc=False)

    paginator = Paginator(thong_bao_qs, 10)
    page_obj = paginator.get_page(request.GET.get("page"))

    pagination_params = request.GET.copy()
    pagination_params.pop("page", None)
    pagination_query = pagination_params.urlencode()

    outbound_notices = ThongBao.objects.filter(nguoi_thue__isnull=False)
    tong_thong_bao = outbound_notices.count()
    tong_da_doc = outbound_notices.filter(da_doc=True).count()
    tong_chua_doc = outbound_notices.filter(da_doc=False).count()

    return render(
        request,
        "core/quan_ly_thong_bao.html",
        {
            "thong_bao": page_obj.object_list,
            "page_obj": page_obj,
            "pagination_query": pagination_query,
            "ket_qua_tu": page_obj.start_index() if paginator.count else 0,
            "ket_qua_den": page_obj.end_index() if paginator.count else 0,
            "tong_ket_qua": paginator.count,
            "tu_khoa": tu_khoa,
            "loai": loai,
            "muc_do": muc_do,
            "trang_thai_doc": trang_thai_doc,
            "tong_thong_bao": tong_thong_bao,
            "tong_da_doc": tong_da_doc,
            "tong_chua_doc": tong_chua_doc,
        }
    )


def chi_tiet_thong_bao(request, id):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    thong_bao = get_object_or_404(
        ThongBao.objects.select_related("nguoi_thue"),
        id=id,
        nguoi_thue__isnull=False,
    )

    return render(
        request,
        "core/chi_tiet_thong_bao.html",
        {
            "thong_bao": thong_bao,
        }
    )


def thong_bao_cua_toi(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if la_admin(request):
        return redirect("dashboard_admin")

    try:
        nguoi_thue = NguoiThue.objects.get(
            tai_khoan=request.user
        )
    except NguoiThue.DoesNotExist:
        messages.error(
            request,
            "Tài khoản chưa được liên kết với thông tin người thuê."
        )
        return redirect("tai_khoan")

    thong_bao_qs = (
        ThongBao.objects
        .filter(nguoi_thue=nguoi_thue)
        .order_by("-ngay_tao", "-pk")
    )

    tu_khoa = request.GET.get("q", "").strip()
    loai = request.GET.get("loai", "").strip()
    muc_do = request.GET.get("muc_do", "").strip()
    trang_thai_doc = request.GET.get("da_doc", "").strip()

    if tu_khoa:
        thong_bao_qs = thong_bao_qs.filter(
            Q(tieu_de__icontains=tu_khoa)
            | Q(noi_dung__icontains=tu_khoa)
        )

    if loai:
        thong_bao_qs = thong_bao_qs.filter(loai=loai)

    if muc_do:
        thong_bao_qs = thong_bao_qs.filter(muc_do=muc_do)

    if trang_thai_doc == "da_doc":
        thong_bao_qs = thong_bao_qs.filter(da_doc=True)
    elif trang_thai_doc == "chua_doc":
        thong_bao_qs = thong_bao_qs.filter(da_doc=False)

    paginator = Paginator(thong_bao_qs, 10)
    page_obj = paginator.get_page(request.GET.get("page"))
    pagination_params = request.GET.copy()
    pagination_params.pop("page", None)
    tab_params = pagination_params.copy()
    tab_params.pop("da_doc", None)

    tong_thong_bao = ThongBao.objects.filter(
        nguoi_thue=nguoi_thue
    ).count()

    tong_da_doc = ThongBao.objects.filter(
        nguoi_thue=nguoi_thue,
        da_doc=True
    ).count()

    tong_chua_doc = ThongBao.objects.filter(
        nguoi_thue=nguoi_thue,
        da_doc=False
    ).count()

    return render(
        request,
        "core/thong_bao_cua_toi.html",
        {
            "thong_bao": page_obj.object_list,
            "page_obj": page_obj,
            "pagination_query": pagination_params.urlencode(),
            "tab_query": tab_params.urlencode(),
            "ket_qua_tu": page_obj.start_index() if paginator.count else 0,
            "ket_qua_den": page_obj.end_index() if paginator.count else 0,
            "tong_ket_qua": paginator.count,
            "nguoi_thue": nguoi_thue,
            "tu_khoa": tu_khoa,
            "loai": loai,
            "muc_do": muc_do,
            "trang_thai_doc": trang_thai_doc,
            "tong_thong_bao": tong_thong_bao,
            "tong_da_doc": tong_da_doc,
            "tong_chua_doc": tong_chua_doc,
        }
    )


def chi_tiet_thong_bao_cua_toi(request, id):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if la_admin(request):
        return redirect("dashboard_admin")

    try:
        nguoi_thue = NguoiThue.objects.get(
            tai_khoan=request.user
        )
    except NguoiThue.DoesNotExist:
        messages.error(
            request,
            "Tài khoản chưa được liên kết với thông tin người thuê."
        )
        return redirect("tai_khoan")

    thong_bao = get_object_or_404(
        ThongBao,
        id=id,
        nguoi_thue=nguoi_thue
    )

    if not thong_bao.da_doc:
        thong_bao.da_doc = True

        # Giữ tương thích với model hiện tại:
        # nếu có field ngay_doc thì lưu thời điểm đọc.
        update_fields = ["da_doc"]

        if hasattr(thong_bao, "ngay_doc"):
            thong_bao.ngay_doc = timezone.now()
            update_fields.append("ngay_doc")

        thong_bao.save(
            update_fields=update_fields
        )

    return render(
        request,
        "core/chi_tiet_thong_bao_cua_toi.html",
        {
            "thong_bao": thong_bao,
            "nguoi_thue": nguoi_thue,
        }
    )


def tao_thong_bao(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    if request.method == "POST":
        nguoi_thue_id = request.POST.get(
            "nguoi_thue",
            ""
        ).strip()

        tieu_de = request.POST.get(
            "tieu_de",
            ""
        ).strip()

        noi_dung = request.POST.get(
            "noi_dung",
            ""
        ).strip()

        loai = request.POST.get(
            "loai",
            "he_thong"
        ).strip()

        muc_do = request.POST.get(
            "muc_do",
            "binh_thuong"
        ).strip()

        if not nguoi_thue_id:
            messages.error(
                request,
                "Vui lòng chọn người nhận thông báo."
            )
        elif not tieu_de:
            messages.error(
                request,
                "Vui lòng nhập tiêu đề thông báo."
            )
        elif not noi_dung:
            messages.error(
                request,
                "Vui lòng nhập nội dung thông báo."
            )
        else:
            nguoi_thue = get_object_or_404(
                NguoiThue,
                id=nguoi_thue_id,
                dang_hoat_dong=True
            )

            loai_hop_le = {
                value
                for value, _ in ThongBao._meta.get_field("loai").choices
            }

            muc_do_hop_le = {
                value
                for value, _ in ThongBao._meta.get_field("muc_do").choices
            }

            if loai not in loai_hop_le:
                messages.error(
                    request,
                    "Loại thông báo không hợp lệ."
                )
            elif muc_do not in muc_do_hop_le:
                messages.error(
                    request,
                    "Mức độ thông báo không hợp lệ."
                )
            else:
                with transaction.atomic():
                    thong_bao_moi, _ = create_notification(
                        recipient=nguoi_thue,
                        title=tieu_de,
                        text=noi_dung,
                        notice_type=loai,
                        priority=muc_do,
                    )

                    ghi_nhat_ky(
                        request=request,
                        hanh_dong="Tạo",
                        module="Thông báo",
                        doi_tuong="ThongBao",
                        doi_tuong_id=thong_bao_moi.id,
                        tieu_de=(
                            f"Tạo thông báo #{thong_bao_moi.id}"
                        ),
                        noi_dung=(
                            f"Admin {request.user.username} tạo thông báo "
                            f"cho người thuê {nguoi_thue.ho_ten}: "
                            f"{tieu_de}."
                        ),
                        du_lieu_cu={},
                        du_lieu_moi={
                            "nguoi_thue": nguoi_thue.ho_ten,
                            "tieu_de": tieu_de,
                            "noi_dung": noi_dung,
                            "loai": loai,
                            "muc_do": muc_do,
                            "da_doc": False,
                        },
                    )

                messages.success(
                    request,
                    "Tạo thông báo thành công."
                )

                return redirect("quan_ly_thong_bao")

    nguoi_thue = (
        NguoiThue.objects
        .filter(dang_hoat_dong=True)
        .order_by("ho_ten")
    )

    return render(
        request,
        "core/tao_thong_bao.html",
        {
            "nguoi_thue": nguoi_thue,
        }
    )


def xu_ly_thong_bao(request, id):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        messages.error(
            request,
            "Bạn không có quyền thực hiện thao tác này."
        )
        return redirect("tai_khoan")

    thong_bao = get_object_or_404(
        ThongBao.objects.select_related("nguoi_thue"),
        id=id,
        nguoi_thue__isnull=False,
    )

    if request.method != "POST":
        return redirect(
            "chi_tiet_thong_bao",
            id=thong_bao.id
        )

    hanh_dong = request.POST.get(
        "hanh_dong",
        ""
    ).strip()

    if hanh_dong == "xoa":
        thong_bao_id = thong_bao.id

        du_lieu_cu = {
            "nguoi_thue": (
                thong_bao.nguoi_thue.ho_ten
                if thong_bao.nguoi_thue
                else ""
            ),
            "tieu_de": thong_bao.tieu_de,
            "noi_dung": thong_bao.noi_dung,
            "loai": thong_bao.loai,
            "muc_do": thong_bao.muc_do,
            "da_doc": thong_bao.da_doc,
        }

        with transaction.atomic():
            ghi_nhat_ky(
                request=request,
                hanh_dong="Xóa",
                module="Thông báo",
                doi_tuong="ThongBao",
                doi_tuong_id=thong_bao_id,
                tieu_de=f"Xóa thông báo #{thong_bao_id}",
                noi_dung=(
                    f"Admin {request.user.username} "
                    f"xóa thông báo: {thong_bao.tieu_de}."
                ),
                du_lieu_cu=du_lieu_cu,
                du_lieu_moi={},
            )

            thong_bao.delete()

        messages.success(
            request,
            "Đã xóa thông báo."
        )
        return redirect("quan_ly_thong_bao")

    if hanh_dong == "da_doc":
        thong_bao.da_doc = True
        update_fields = ["da_doc"]

        if hasattr(thong_bao, "ngay_doc"):
            thong_bao.ngay_doc = timezone.now()
            update_fields.append("ngay_doc")

        thong_bao.save(
            update_fields=update_fields
        )

        messages.success(
            request,
            "Đã đánh dấu thông báo là đã đọc."
        )

    elif hanh_dong == "chua_doc":
        thong_bao.da_doc = False
        update_fields = ["da_doc"]

        if hasattr(thong_bao, "ngay_doc"):
            thong_bao.ngay_doc = None
            update_fields.append("ngay_doc")

        thong_bao.save(
            update_fields=update_fields
        )

        messages.success(
            request,
            "Đã đánh dấu thông báo là chưa đọc."
        )

    elif hanh_dong == "cap_nhat":
        tieu_de = request.POST.get(
            "tieu_de",
            ""
        ).strip()

        noi_dung = request.POST.get(
            "noi_dung",
            ""
        ).strip()

        loai = request.POST.get(
            "loai",
            ""
        ).strip()

        muc_do = request.POST.get(
            "muc_do",
            ""
        ).strip()

        if not tieu_de:
            messages.error(
                request,
                "Tiêu đề thông báo không được để trống."
            )
            return redirect(
                "chi_tiet_thong_bao",
                id=thong_bao.id
            )

        if not noi_dung:
            messages.error(
                request,
                "Nội dung thông báo không được để trống."
            )
            return redirect(
                "chi_tiet_thong_bao",
                id=thong_bao.id
            )

        loai_hop_le = {
            value
            for value, _ in ThongBao._meta.get_field("loai").choices
        }

        muc_do_hop_le = {
            value
            for value, _ in ThongBao._meta.get_field("muc_do").choices
        }

        if loai not in loai_hop_le:
            messages.error(
                request,
                "Loại thông báo không hợp lệ."
            )
            return redirect(
                "chi_tiet_thong_bao",
                id=thong_bao.id
            )

        if muc_do not in muc_do_hop_le:
            messages.error(
                request,
                "Mức độ thông báo không hợp lệ."
            )
            return redirect(
                "chi_tiet_thong_bao",
                id=thong_bao.id
            )

        du_lieu_cu = {
            "tieu_de": thong_bao.tieu_de,
            "noi_dung": thong_bao.noi_dung,
            "loai": thong_bao.loai,
            "muc_do": thong_bao.muc_do,
        }

        thong_bao.tieu_de = tieu_de
        thong_bao.noi_dung = noi_dung
        thong_bao.loai = loai
        thong_bao.muc_do = muc_do
        thong_bao.save(
            update_fields=[
                "tieu_de",
                "noi_dung",
                "loai",
                "muc_do",
            ]
        )

        ghi_nhat_ky(
            request=request,
            hanh_dong="Cập nhật",
            module="Thông báo",
            doi_tuong="ThongBao",
            doi_tuong_id=thong_bao.id,
            tieu_de=f"Cập nhật thông báo #{thong_bao.id}",
            noi_dung=(
                f"Admin {request.user.username} cập nhật "
                f"thông báo #{thong_bao.id}."
            ),
            du_lieu_cu=du_lieu_cu,
            du_lieu_moi={
                "tieu_de": thong_bao.tieu_de,
                "noi_dung": thong_bao.noi_dung,
                "loai": thong_bao.loai,
                "muc_do": thong_bao.muc_do,
            },
        )

        messages.success(
            request,
            "Đã cập nhật thông báo."
        )

    else:
        messages.error(
            request,
            "Thao tác thông báo không hợp lệ."
        )

    return redirect(
        "chi_tiet_thong_bao",
        id=thong_bao.id
    )
