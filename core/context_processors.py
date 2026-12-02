"""Small, presentation-only context shared by templates."""

from django.urls import reverse


def auth_modal_state(request):
    """Expose one failed modal submission to the page it originated from."""
    state = request.session.pop("auth_modal_state", None)
    if not isinstance(state, dict) or state.get("mode") not in {"login", "register"}:
        state = None
    return {"auth_modal_state": state}


_TENANT_BREADCRUMB = {
    "luu_tru_cua_toi": (("Lưu trú của tôi", None),),
    "resident_smart_room_face_id": (("Lưu trú của tôi", "luu_tru_cua_toi"), ("Face ID", None)),
    "resident_smart_room_permissions": (("Lưu trú của tôi", "luu_tru_cua_toi"), ("Quyền ra vào", None)),
    "resident_smart_room_history": (("Lưu trú của tôi", "luu_tru_cua_toi"), ("Lịch sử ra vào", None)),
    "tenant_smart_room_history": (("Smart Room", None), ("Lịch sử ra vào", None)),
    "tai_khoan": (("Tài khoản", None),),
    "cap_nhat_thong_tin": (("Tài khoản", "tai_khoan"), ("Hồ sơ", None)),
    "cap_nhat_thong_tin_legacy": (("Tài khoản", "tai_khoan"), ("Hồ sơ", None)),
    "doi_mat_khau_user": (("Tài khoản", "tai_khoan"), ("Bảo mật", None)),
    "dat_phong_cua_toi": (("Hành trình thuê phòng", None),),
    "dat_phong": (
        ("Hành trình thuê phòng", "dat_phong_cua_toi"),
        ("Yêu cầu đặt phòng", None),
    ),
    "dat_phong_thanh_cong": (
        ("Hành trình thuê phòng", "dat_phong_cua_toi"),
        ("Yêu cầu đã gửi", None),
    ),
    "chi_tiet_dat_phong_cua_toi": (
        ("Hành trình thuê phòng", "dat_phong_cua_toi"),
        ("Chi tiết yêu cầu", None),
    ),
    "thanh_toan_coc_cua_toi": (
        ("Hành trình thuê phòng", "dat_phong_cua_toi"),
        ("Đặt cọc giữ phòng", None),
    ),
    "hop_dong_cua_toi": (("Hành trình thuê phòng", None),),
    "chi_tiet_hop_dong_cua_toi": (
        ("Hành trình thuê phòng", "hop_dong_cua_toi"),
        ("Chi tiết hợp đồng", None),
    ),
    "hoa_don_cua_toi": (
        ("Tài chính", None),
        ("Hóa đơn & thanh toán", None),
    ),
    "chi_tiet_hoa_don_cua_toi": (
        ("Tài chính", "hoa_don_cua_toi"),
        ("Hóa đơn", None),
    ),
    "thanh_toan_hoa_don_cua_toi": (
        ("Tài chính", "hoa_don_cua_toi"),
        ("Thanh toán hóa đơn", None),
    ),

    "yeu_cau_sua_chua_cua_toi": (
        ("Lưu trú", None),
        ("Phản ánh & hỗ trợ", None),
    ),
    "tao_yeu_cau_sua_chua": (
        ("Lưu trú", "yeu_cau_sua_chua_cua_toi"),
        ("Gửi phản ánh", None),
    ),
    "chi_tiet_yeu_cau_sua_chua_cua_toi": (
        ("Lưu trú", "yeu_cau_sua_chua_cua_toi"),
        ("Chi tiết phản ánh", None),
    ),

    "yeu_cau_ghep_cua_toi": (
        ("Lưu trú", None),
        ("Người ở cùng", None),
    ),
    "dang_ky_ghep_phong": (
        ("Lưu trú", "yeu_cau_ghep_cua_toi"),
        ("Đăng ký ở ghép", None),
    ),
    "chi_tiet_yeu_cau_ghep": (
        ("Lưu trú", "yeu_cau_ghep_cua_toi"),
        ("Chi tiết yêu cầu", None),
    ),
    "quyen_va_lich_su_ra_vao_cua_toi": (
        ("Smart Room", None),
        ("Ra vào & Face ID", None),
    ),
    "nhan_dien_su_dung_phong": (
        ("Smart Room", "quyen_va_lich_su_ra_vao_cua_toi"),
        ("Face ID của tôi", None),
    ),
    "face_id_unavailable": (
        ("Smart Room", "quyen_va_lich_su_ra_vao_cua_toi"),
        ("Face ID", None),
    ),
    "chi_tiet_face_profile": (
        ("Smart Room", None),
        ("Ra vào & Face ID", "quyen_va_lich_su_ra_vao_cua_toi"),
        ("Face ID", None),
    ),
    "thong_bao_cua_toi": (("Thông báo", None),),
    "chi_tiet_thong_bao_cua_toi": (
        ("Thông báo", "thong_bao_cua_toi"),
        ("Chi tiết thông báo", None),
    ),
    "chinh_sach_ho_tro": (
        ("Trung tâm trợ giúp", "trung_tam_tro_giup"),
        ("Ưu đãi", None),
    ),
}


def tenant_breadcrumb(request):
    """Build Tenant information hierarchy from route semantics, not URL depth."""
    user = request.user
    match = getattr(request, "resolver_match", None)

    booking_trails = {
        "dat_phong_cua_toi": (("Đặt phòng", None),),
        "dat_phong": (("Đặt phòng", "dat_phong_cua_toi"), ("Yêu cầu đặt phòng", None)),
        "dat_phong_thanh_cong": (("Đặt phòng", "dat_phong_cua_toi"), ("Yêu cầu đã gửi", None)),
        "chi_tiet_dat_phong_cua_toi": (("Đặt phòng", "dat_phong_cua_toi"), ("Chi tiết yêu cầu", None)),
        "thanh_toan_coc_cua_toi": (("Đặt phòng", "dat_phong_cua_toi"), ("Đặt cọc giữ phòng", None)),
        "hop_dong_cua_toi": (("Hợp đồng", None),),
        "chi_tiet_hop_dong_cua_toi": (("Hợp đồng", "hop_dong_cua_toi"), ("Chi tiết hợp đồng", None)),
    }

    if (
        not user.is_authenticated
        or user.is_staff
        or user.is_superuser
        or not match
    ):
        return {"tenant_breadcrumb": None}

    trail = [("Trang chủ", reverse("home"))]

    for label, route_name in booking_trails.get(match.url_name, _TENANT_BREADCRUMB.get(match.url_name, ())):
        trail.append(
            (
                label,
                reverse(route_name) if route_name else None,
            )
        )

    return {
        "tenant_breadcrumb": [
            {"label": label, "url": url}
            for label, url in trail
        ]
    }


_ADMIN_BREADCRUMB = {
    "dashboard_admin": (("Tổng quan vận hành", None),),
    "quan_ly_co_so": (("Vận hành", None), ("Cơ sở", None)),
    "tao_co_so": (("Vận hành", None), ("Cơ sở", "quan_ly_co_so"), ("Tạo mới", None)),
    "chi_tiet_co_so": (("Vận hành", None), ("Cơ sở", "quan_ly_co_so"), ("Chi tiết", None)),
    "quan_ly_phong": (("Vận hành", None), ("Phòng", None)),
    "tao_phong": (("Vận hành", None), ("Phòng", "quan_ly_phong"), ("Tạo mới", None)),
    "sua_phong": (("Vận hành", None), ("Phòng", "quan_ly_phong"), ("Chỉnh sửa", None)),
    "chi_tiet_phong": (("Vận hành", None), ("Phòng", "quan_ly_phong"), ("Chi tiết", None)),
    "quan_ly_dat_phong": (("Vận hành", None), ("Đặt phòng & cọc", None)),
    "chi_tiet_dat_phong": (("Vận hành", None), ("Đặt phòng & cọc", "quan_ly_dat_phong"), ("Chi tiết", None)),
    "quan_ly_hop_dong": (("Vận hành", None), ("Hợp đồng", None)),
    "chi_tiet_hop_dong": (("Vận hành", None), ("Hợp đồng", "quan_ly_hop_dong"), ("Chi tiết", None)),
    "sua_hop_dong": (("Vận hành", None), ("Hợp đồng", "quan_ly_hop_dong"), ("Chỉnh sửa", None)),
    "tao_hop_dong": (("Vận hành", None), ("Hợp đồng", "quan_ly_hop_dong"), ("Tạo mới", None)),
    "quan_ly_nguoi_thue": (("Vận hành", None), ("Người thuê", None)),
    "chi_tiet_nguoi_thue": (("Vận hành", None), ("Người thuê", "quan_ly_nguoi_thue"), ("Chi tiết", None)),
    "quan_ly_hoa_don": (("Tài chính", None), ("Hóa đơn", None)),
    "tao_hoa_don": (("Tài chính", None), ("Tạo hóa đơn", None)),
    "chi_tiet_hoa_don": (("Tài chính", None), ("Hóa đơn", "quan_ly_hoa_don"), ("Chi tiết", None)),
    "chot_chi_so_dien_hang_loat": (("Tài chính", None), ("Lập hóa đơn hàng tháng", None)),
    "bao_cao_cong_no": (("Tài chính", None), ("Công nợ thanh toán", None)),
    "bao_cao_doanh_thu": (("Tài chính", None), ("Thống kê doanh thu", None)),
    "doi_soat_ngoai_le_thanh_toan": (("Tài chính", None), ("Hóa đơn", "quan_ly_hoa_don"), ("Thanh toán cần xử lý", None)),
}

_ADMIN_BREADCRUMB.update({
    name: (("Dịch vụ", None), ("Yêu cầu sửa chữa", route), (label, None))
    for name, route, label in (
        ("quan_ly_sua_chua", None, "Yêu cầu sửa chữa"), ("chi_tiet_sua_chua", "quan_ly_sua_chua", "Chi tiết"), ("tao_sua_chua", "quan_ly_sua_chua", "Tạo mới"),
        ("quan_ly_yeu_cau_ghep", None, "Yêu cầu ở ghép"), ("chi_tiet_yeu_cau_ghep", "quan_ly_yeu_cau_ghep", "Chi tiết"),
        ("quan_ly_yeu_cau_nguoi_o_cung", None, "Duyệt người ở cùng"), ("chi_tiet_yeu_cau_nguoi_o_cung", "quan_ly_yeu_cau_nguoi_o_cung", "Chi tiết"),
    )
})
_ADMIN_BREADCRUMB.update({
    name: (("Ra vào & Face ID", None), (section, route), (label, None))
    for name, section, route, label in (
        ("smart_room_dashboard", "Tổng quan", None, "Ra vào & Face ID"), ("smart_access_control", "Kiểm soát truy cập", None, "Kiểm soát truy cập"),
        ("quan_ly_face_profile", "Face ID", None, "Face ID"), ("tao_face_profile", "Face ID", "quan_ly_face_profile", "Tạo mới"), ("chi_tiet_face_profile", "Face ID", "quan_ly_face_profile", "Chi tiết"),
        ("quan_ly_quyen_ra_vao", "Quyền ra vào", None, "Quyền ra vào"), ("tao_quyen_ra_vao", "Quyền ra vào", "quan_ly_quyen_ra_vao", "Tạo mới"), ("chi_tiet_quyen_ra_vao", "Quyền ra vào", "quan_ly_quyen_ra_vao", "Chi tiết"),
        ("quan_ly_lich_su_ra_vao", "Lịch sử ra vào", None, "Lịch sử ra vào"), ("tao_lich_su_ra_vao", "Lịch sử ra vào", "quan_ly_lich_su_ra_vao", "Tạo mới"), ("chi_tiet_lich_su_ra_vao", "Lịch sử ra vào", "quan_ly_lich_su_ra_vao", "Chi tiết"),
        ("quan_ly_nguoi_o_cung", "Người ở cùng", None, "Người ở cùng"), ("tao_nguoi_o_cung", "Người ở cùng", "quan_ly_nguoi_o_cung", "Tạo mới"), ("chi_tiet_nguoi_o_cung", "Người ở cùng", "quan_ly_nguoi_o_cung", "Chi tiết"),
    )
})
_ADMIN_BREADCRUMB.update({
    name: (("Hệ thống", None), (section, route), (label, None))
    for name, section, route, label in (
        ("quan_ly_chinh_sach", "Ưu đãi", None, "Ưu đãi"), ("tao_chinh_sach", "Ưu đãi", "quan_ly_chinh_sach", "Tạo mới"), ("chi_tiet_chinh_sach", "Ưu đãi", "quan_ly_chinh_sach", "Chi tiết"),
        ("quan_ly_thong_bao", "Thông báo", None, "Thông báo"), ("tao_thong_bao", "Thông báo", "quan_ly_thong_bao", "Tạo mới"), ("chi_tiet_thong_bao", "Thông báo", "quan_ly_thong_bao", "Chi tiết"),
        ("nhat_ky_thao_tac", "Nhật ký thao tác", None, "Nhật ký thao tác"), ("chi_tiet_nhat_ky_thao_tac", "Nhật ký thao tác", "nhat_ky_thao_tac", "Chi tiết"),
        ("doi_mat_khau", "Tài khoản", None, "Bảo mật"),
    )
})

# List screens end at their section; keep the shared navigation from repeating
# the current label as both a parent and current item.
_ADMIN_BREADCRUMB.update({
    "quan_ly_sua_chua": (("Dịch vụ", None), ("Yêu cầu sửa chữa", None)),
    "quan_ly_yeu_cau_ghep": (("Dịch vụ", None), ("Yêu cầu ở ghép", None)),
    "quan_ly_yeu_cau_nguoi_o_cung": (("Dịch vụ", None), ("Duyệt người ở cùng", None)),
    "smart_room_dashboard": (("Smart Room", "smart_room_dashboard"), ("Tổng quan", None)),
    "smart_access_control": (("Ra vào & Face ID", None), ("Kiểm soát truy cập", None)),
    "quan_ly_face_profile": (("Smart Room", "smart_room_dashboard"), ("Hồ sơ Face ID", None)),
    "tao_face_profile": (("Smart Room", "smart_room_dashboard"), ("Hồ sơ Face ID", "quan_ly_face_profile"), ("Tạo mới", None)),
    "quan_ly_quyen_ra_vao": (("Ra vào & Face ID", None), ("Quyền ra vào", None)),
    "quan_ly_lich_su_ra_vao": (("Smart Room", "smart_room_dashboard"), ("Lịch sử ra vào", None)),
    "chi_tiet_lich_su_ra_vao": (("Smart Room", "smart_room_dashboard"), ("Lịch sử ra vào", "quan_ly_lich_su_ra_vao"), ("Chi tiết", None)),
    "chi_tiet_face_profile": (("Smart Room", "smart_room_dashboard"), ("Hồ sơ Face ID", "quan_ly_face_profile"), ("Chi tiết", None)),
    "quan_ly_nguoi_o_cung": (("Ra vào & Face ID", None), ("Người ở cùng", None)),
    "quan_ly_chinh_sach": (("Hệ thống", None), ("Ưu đãi", None)),
    "quan_ly_thong_bao": (("Hệ thống", None), ("Thông báo", None)),
    "nhat_ky_thao_tac": (("Hệ thống", None), ("Nhật ký thao tác", None)),
    "thong_bao_admin": (("Hệ thống", None), ("Thông báo quản trị", None)),
    "chi_tiet_thong_bao_admin": (("Hệ thống", None), ("Thông báo quản trị", "thong_bao_admin"), ("Chi tiết", None)),
    "face_id_dang_ky": (("Smart Room", "smart_room_dashboard"), ("Hồ sơ Face ID", "quan_ly_face_profile"), ("Đăng ký", None)),
    "trang_xac_thuc_face_id": (("Smart Room", "smart_room_dashboard"), ("Điểm kiểm soát Face ID", None)),
})


def admin_breadcrumb(request):
    """Presentation-only admin navigation for normal routed screens."""
    match = getattr(request, "resolver_match", None)
    user = request.user
    if not match or not user.is_authenticated or not (user.is_staff or user.is_superuser):
        return {"admin_breadcrumb": None}
    trail = _ADMIN_BREADCRUMB.get(match.url_name)
    if not trail:
        return {"admin_breadcrumb": None}
    items = [("Trang quản trị", reverse("dashboard_admin"))]
    items.extend((label, reverse(route) if route else None) for label, route in trail)
    return {"admin_breadcrumb": [{"label": label, "url": url} for label, url in items]}
