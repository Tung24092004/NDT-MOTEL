from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET

from core.dich_vu.luu_tru import queryset_hop_dong_luu_tru_hien_tai
from core.dich_vu.phan_giai_danh_tinh_cu_dan import (
    resolve_current_cotenant_residency,
)
from core.models import (
    CapTaiKhoanNguoiOCung,
    LienKetDanhTinhDaXacMinh,
    YeuCauGhepNguoi,
    YeuCauNguoiOCung,
)
from core.views_tai_khoan import _lay_nguoi_thue_dang_dang_nhap
from core.views_hop_dong import tenant_cotenant_workspace_context


def _decorate_account_handover_state(*, context, contract, tenant):
    """Expose conservative UI hints; the POST service remains authoritative."""
    residents = context["nguoi_o_cung_hien_tai"]
    residency_ids = [resident.pk for resident in residents]
    identity_ids = [resident.identity_id for resident in residents]

    prepared_by_residency = {
        prepared.residency_id: prepared
        for prepared in CapTaiKhoanNguoiOCung.objects.filter(
            residency_id__in=residency_ids,
        ).select_related("user", "identity_link", "prepared_by")
    }
    links_by_identity = {
        link.danh_tinh_id: link
        for link in LienKetDanhTinhDaXacMinh.objects.filter(
            danh_tinh_id__in=identity_ids,
            revoked_at__isnull=True,
        ).select_related("user")
    }
    approved_pairs = set(
        YeuCauNguoiOCung.objects.filter(
            Q(nguoi_xu_ly__is_staff=True)
            | Q(nguoi_xu_ly__is_superuser=True),
            hop_dong=contract,
            nguoi_yeu_cau=tenant,
            residency_id__in=residency_ids,
            trang_thai="da_duyet",
            ngay_xu_ly__isnull=False,
            nguoi_xu_ly__isnull=False,
        ).values_list("residency_id", "identity_id")
    )

    for resident in residents:
        prepared = prepared_by_residency.get(resident.pk)
        link = links_by_identity.get(resident.identity_id)
        resident.co_the_cap_tai_khoan = False
        resident.tai_khoan_da_ban_giao = bool(
            prepared
            and prepared.handed_off_by_id is not None
            and prepared.handed_off_at is not None
        )

        prepared_is_safe = bool(
            prepared
            and link
            and prepared.handed_off_by_id is None
            and prepared.handed_off_at is None
            and (prepared.prepared_by.is_staff or prepared.prepared_by.is_superuser)
            and prepared.identity_link_id == link.pk
            and prepared.user_id == link.user_id
            and link.danh_tinh_id == resident.identity_id
            and link.active_identity_key == resident.identity_id
            and link.active_user_key == link.user_id
            and not prepared.user.is_active
            and not prepared.user.has_usable_password()
        )
        lazy_is_safe = bool(
            prepared is None
            and link is None
            and (resident.pk, resident.identity_id) in approved_pairs
        )
        resident.co_the_cap_tai_khoan = prepared_is_safe or lazy_is_safe
        if resident.co_the_cap_tai_khoan:
            resident.cap_tai_khoan_url = reverse(
                "cap_tai_khoan_nguoi_o_cung",
                args=[contract.pk, resident.pk],
            )


@login_required(login_url="dang_nhap")
@require_GET
def nguoi_o_cung_cua_toi(request):
    if request.user.is_staff or request.user.is_superuser:
        return redirect("dashboard_admin")

    tenant = _lay_nguoi_thue_dang_dang_nhap(request)

    # =========================================================
    # 1. NGƯỜI THUÊ CHÍNH
    # =========================================================
    # Giữ nguyên toàn bộ workspace quản lý người ở cùng hiện tại.
    contracts = []
    if tenant:
        contracts = list(
            queryset_hop_dong_luu_tru_hien_tai(nguoi_thue=tenant)
            .select_related("dat_phong__phong__co_so")[:2]
        )

    if len(contracts) == 1:
        contract = contracts[0]
        context = tenant_cotenant_workspace_context(contract, tenant)
        _decorate_account_handover_state(
            context=context,
            contract=contract,
            tenant=tenant,
        )

        suc_chua_phong = contract.dat_phong.phong.so_nguoi_toi_da
        so_nguoi_dang_luu_tru = context["so_nguoi_o_cung_dang_o"] + 1

        context.update({
            "hop_dong": contract,
            "nguoi_thue": tenant,
            "suc_chua_phong": suc_chua_phong,
            "so_nguoi_dang_luu_tru": so_nguoi_dang_luu_tru,
            "so_cho_con_lai": max(
                suc_chua_phong - so_nguoi_dang_luu_tru,
                0,
            ),
            "tenant_breadcrumb": [
                {"label": "Trang chủ", "url": reverse("home")},
                {"label": "Lưu trú", "url": reverse("luu_tru_cua_toi")},
                {"label": "Người ở cùng", "url": None},
            ],
            "show_cotenant_form": request.GET.get("add") == "1",
            "cotenant_add_draft": request.session.pop(
                "cotenant_add_draft",
                {},
            ),
            "lich_su_o_ghep": YeuCauGhepNguoi.objects.filter(
                hop_dong=contract
            ).order_by("-ngay_tao", "-id")[:5],

            # Người thuê chính có đầy đủ quyền quản lý workspace.
            "che_do_chi_xem": False,
            "nguoi_thue_chinh": contract.dat_phong.nguoi_thue,
        })

        return render(
            request,
            "core/tenant_nguoi_o_cung.html",
            context,
        )

    # Nếu một tài khoản NguoiThue lại có nhiều hơn một hợp đồng lưu trú
    # hiện tại thì đây là trạng thái mơ hồ. Không tự suy đoán hợp đồng.
    if len(contracts) > 1:
        return render(
            request,
            "core/tenant_nguoi_o_cung_unavailable.html",
            {"ambiguous": True},
        )

    # =========================================================
    # 2. NGƯỜI Ở CÙNG ĐANG LƯU TRÚ
    # =========================================================
    # Người ở cùng không sở hữu hợp đồng nhưng vẫn có quyền xem
    # bối cảnh cư trú hiện tại của chính phòng mình.
    ket_qua_luu_tru = resolve_current_cotenant_residency(request.user)

    if ket_qua_luu_tru.thanh_cong and ket_qua_luu_tru.residency:
        residency = ket_qua_luu_tru.residency
        contract = residency.hop_dong
        nguoi_thue_chinh = contract.dat_phong.nguoi_thue

        # Tái sử dụng dữ liệu trình bày hiện có để bảo đảm danh sách
        # người ở cùng và điều kiện "đang lưu trú" thống nhất với
        # workspace của người thuê chính.
        context = tenant_cotenant_workspace_context(
            contract,
            nguoi_thue_chinh,
        )

        suc_chua_phong = contract.dat_phong.phong.so_nguoi_toi_da
        so_nguoi_dang_luu_tru = context["so_nguoi_o_cung_dang_o"] + 1

        context.update({
            "hop_dong": contract,
            "nguoi_thue": tenant,
            "nguoi_thue_chinh": nguoi_thue_chinh,
            "residency_hien_tai": residency,
            "suc_chua_phong": suc_chua_phong,
            "so_nguoi_dang_luu_tru": so_nguoi_dang_luu_tru,
            "so_cho_con_lai": max(
                suc_chua_phong - so_nguoi_dang_luu_tru,
                0,
            ),
            "tenant_breadcrumb": [
                {"label": "Trang chủ", "url": reverse("home")},
                {"label": "Lưu trú", "url": reverse("luu_tru_cua_toi")},
                {"label": "Người ở cùng", "url": None},
            ],

            # Chế độ chỉ xem:
            # không thêm người, không xử lý yêu cầu,
            # không quản lý liên kết tài khoản.
            "che_do_chi_xem": True,
            "show_cotenant_form": False,
            "cotenant_add_draft": {},
            "lich_su_o_ghep": [],
        })

        return render(
            request,
            "core/tenant_nguoi_o_cung.html",
            context,
        )

    # =========================================================
    # 3. KHÔNG CÓ LƯU TRÚ HỢP LỆ
    # =========================================================
    return render(
        request,
        "core/tenant_nguoi_o_cung_unavailable.html",
        {
            "ambiguous": (
                ket_qua_luu_tru.ma
                == "ambiguous_or_inconsistent_residency"
            ),
        },
    )
