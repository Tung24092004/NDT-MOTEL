from .models import NguoiThue, ThongBao


from .dich_vu.phan_giai_danh_tinh_cu_dan import (
    resolve_current_cotenant_residency,
    resolve_verified_resident_identity,
)


def thong_bao_header(request):
    """
    Cung cấp badge chưa đọc theo đúng người nhận User hoặc Admin.
    """

    so_thong_bao_chua_doc = 0

    if not request.user.is_authenticated:
        return {
            "so_thong_bao_chua_doc": 0,
            "so_thong_bao_admin_chua_doc": 0,
            "hien_thi_lien_ket_face_id": False,
            "la_cu_dan_o_cung_da_xac_minh": False,
            "la_cu_dan_o_cung_dang_luu_tru": False,
            "so_thong_bao_cu_dan_chua_doc": 0,
        }

    if request.user.is_staff or request.user.is_superuser:
        return {
            "so_thong_bao_chua_doc": 0,
            "so_thong_bao_admin_chua_doc": ThongBao.objects.filter(
                nguoi_nhan_user=request.user,
                da_doc=False,
            ).count(),
            "hien_thi_lien_ket_face_id": False,
            "la_cu_dan_o_cung_da_xac_minh": False,
            "la_cu_dan_o_cung_dang_luu_tru": False,
            "so_thong_bao_cu_dan_chua_doc": 0,
        }

    nguoi_thue = (
        NguoiThue.objects
        .filter(
            tai_khoan=request.user,
            dang_hoat_dong=True,
        )
        .first()
    )

    if nguoi_thue:
        so_thong_bao_chua_doc = (
            ThongBao.objects
            .filter(
                nguoi_thue=nguoi_thue,
                da_doc=False,
            )
            .count()
        )

    # Một người gửi yêu cầu ở ghép đã có sẵn hồ sơ NguoiThue, nhưng sau khi
    # Admin duyệt thì vai trò hiện tại của họ là cư dân ở cùng. Không được dùng
    # sự tồn tại của hồ sơ NguoiThue để che khuất lưu trú ở cùng đã xác minh.
    identity_result = resolve_verified_resident_identity(request.user)
    la_cu_dan_o_cung_da_xac_minh = identity_result.thanh_cong
    current_resident = (
        resolve_current_cotenant_residency(request.user)
        if la_cu_dan_o_cung_da_xac_minh else None
    )
    la_cu_dan_o_cung_dang_luu_tru = bool(current_resident and current_resident.thanh_cong)

    return {
        "so_thong_bao_chua_doc": so_thong_bao_chua_doc,
        "so_thong_bao_admin_chua_doc": 0,
        "hien_thi_lien_ket_face_id": bool(
            nguoi_thue and nguoi_thue.trang_thai_luu_tru != "da_tra_phong"
        ),
        "la_cu_dan_o_cung_da_xac_minh": la_cu_dan_o_cung_da_xac_minh,
        "la_cu_dan_o_cung_dang_luu_tru": la_cu_dan_o_cung_dang_luu_tru,
        "so_thong_bao_cu_dan_chua_doc": (
            ThongBao.objects.filter(nguoi_nhan_user=request.user, da_doc=False).count()
            if la_cu_dan_o_cung_dang_luu_tru else 0
        ),
    }
