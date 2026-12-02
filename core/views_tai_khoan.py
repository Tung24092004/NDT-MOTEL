"""Nghiep vu tai khoan."""

from django.shortcuts import render, get_object_or_404, redirect

from django.http import Http404, JsonResponse

from django.contrib.auth import (
    authenticate,
    login,
    logout,
    update_session_auth_hash,
)

from django.contrib import messages

from django.contrib.auth.password_validation import validate_password

from django.core.validators import validate_email

from django.core.exceptions import ValidationError

from django.utils import timezone

from core.dich_vu.buoc_tiep_theo import lay_viec_tiep_theo

from core.dich_vu.luu_tru import lay_hop_dong_luu_tru_hien_tai

from core.dich_vu.phan_giai_danh_tinh_cu_dan import (
    resolve_verified_resident_identity,
    resolve_current_cotenant_residency,
)

from core.tien_ich import ghi_nhat_ky

from core.models import (
    CoSo,
    Phong,
    HinhAnhPhong,
    HoSoCCCD,
    NguoiThue,
    DatPhong,
    HopDong,
    LichSuHopDong,
    YeuCauGiaHanHopDong,
    HoaDon,
    YeuCauSuaChua,
    ChinhSachHoTro,
    ThongBao,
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
from core.views_ho_so_cccd import cccd_da_kich_hoat


def _render_change_password(request, password_errors=None):
    return render(
        request,
        "core/doi_mat_khau.html",
        {"password_errors": password_errors or {}},
    )


def doi_mat_khau(request):
    """
    Cho phép người dùng đổi mật khẩu tài khoản.
    """

    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if (
        request.user.is_staff or request.user.is_superuser
    ) and request.resolver_match.url_name == "doi_mat_khau_user":
        return redirect("dashboard_admin")

    if request.method == "POST":
        mat_khau_hien_tai = request.POST.get("mat_khau_hien_tai", "")
        mat_khau_moi = request.POST.get("mat_khau_moi", "")
        xac_nhan_mat_khau = request.POST.get("xac_nhan_mat_khau", "")
        password_errors = {}

        if not request.user.check_password(mat_khau_hien_tai):
            password_errors["mat_khau_hien_tai"] = "Mật khẩu hiện tại không chính xác."

        if not mat_khau_moi:
            password_errors["mat_khau_moi"] = "Vui lòng nhập mật khẩu mới."
        elif request.user.check_password(mat_khau_moi):
            password_errors["mat_khau_moi"] = "Mật khẩu mới phải khác mật khẩu hiện tại."
        else:
            try:
                validate_password(mat_khau_moi, user=request.user)
            except ValidationError as exc:
                password_errors["mat_khau_moi"] = " ".join(exc.messages)

        if not xac_nhan_mat_khau:
            password_errors["xac_nhan_mat_khau"] = "Vui lòng xác nhận mật khẩu mới."
        elif mat_khau_moi != xac_nhan_mat_khau:
            password_errors["xac_nhan_mat_khau"] = "Xác nhận mật khẩu không khớp."

        if password_errors:
            return _render_change_password(request, password_errors)

        request.user.set_password(mat_khau_moi)
        request.user.save()
        update_session_auth_hash(request, request.user)

        ghi_nhat_ky(
            request,
            hanh_dong="cap_nhat",
            module="Tai khoan",
            doi_tuong="User",
            doi_tuong_id=request.user.pk,
            tieu_de="Đổi mật khẩu tài khoản",
            noi_dung="Người dùng đã đổi mật khẩu thành công.",
        )

        messages.success(request, "Đổi mật khẩu thành công.")
        if request.headers.get("X-Account-Panel") == "security":
            return JsonResponse({"saved": True})
        return redirect("tai_khoan")

    return _render_change_password(request)


def cap_nhat_thong_tin(request):

    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if request.user.is_staff or request.user.is_superuser:
        return redirect("dashboard_admin")

    nguoi_thue = get_object_or_404(
        NguoiThue,
        tai_khoan=request.user
    )

    profile_values = {
        "ho_ten": nguoi_thue.ho_ten,
        "so_dien_thoai": nguoi_thue.so_dien_thoai,
        "email": nguoi_thue.email,
        "que_quan": nguoi_thue.que_quan,
        "dia_chi_thuong_tru": nguoi_thue.dia_chi_thuong_tru,
        "nghe_nghiep": nguoi_thue.nghe_nghiep,
        "nguoi_lien_he": nguoi_thue.nguoi_lien_he,
        "sdt_nguoi_lien_he": nguoi_thue.sdt_nguoi_lien_he,
    }

    if request.method == "POST":

        ho_ten = request.POST.get("ho_ten", "").strip()
        so_dien_thoai = request.POST.get(
            "so_dien_thoai",
            ""
        ).strip()
        email = request.POST.get(
            "email",
            ""
        ).strip()
        que_quan = request.POST.get(
            "que_quan",
            ""
        ).strip()
        dia_chi_thuong_tru = request.POST.get(
            "dia_chi_thuong_tru",
            ""
        ).strip()
        nghe_nghiep = request.POST.get(
            "nghe_nghiep",
            ""
        ).strip()
        nguoi_lien_he = request.POST.get(
            "nguoi_lien_he",
            ""
        ).strip()
        sdt_nguoi_lien_he = request.POST.get(
            "sdt_nguoi_lien_he",
            ""
        ).strip()

        profile_values = {
            "ho_ten": ho_ten,
            "so_dien_thoai": so_dien_thoai,
            "email": email,
            "que_quan": que_quan,
            "dia_chi_thuong_tru": dia_chi_thuong_tru,
            "nghe_nghiep": nghe_nghiep,
            "nguoi_lien_he": nguoi_lien_he,
            "sdt_nguoi_lien_he": sdt_nguoi_lien_he,
        }

        if not ho_ten:
            messages.error(
                request,
                "Họ tên không được để trống."
            )
            return render(
                request,
                "core/cap_nhat_thong_tin.html",
                {
                    "nguoi_thue": nguoi_thue,
                    "profile_values": profile_values,
                    "profile_errors": {
                        "ho_ten": "Họ tên không được để trống."
                    },
                }
            )

        if email:
            try:
                validate_email(email)
            except ValidationError:
                messages.error(
                    request,
                    "Email không đúng định dạng."
                )
                return render(
                    request,
                    "core/cap_nhat_thong_tin.html",
                    {
                        "nguoi_thue": nguoi_thue,
                        "profile_values": profile_values,
                        "profile_errors": {
                            "email": "Email không đúng định dạng."
                        },
                    }
                )

        nguoi_thue.ho_ten = ho_ten
        nguoi_thue.so_dien_thoai = so_dien_thoai
        nguoi_thue.email = email
        nguoi_thue.que_quan = que_quan
        nguoi_thue.dia_chi_thuong_tru = dia_chi_thuong_tru
        nguoi_thue.nghe_nghiep = nghe_nghiep
        nguoi_thue.nguoi_lien_he = nguoi_lien_he
        nguoi_thue.sdt_nguoi_lien_he = sdt_nguoi_lien_he

        nguoi_thue.save()

        messages.success(
            request,
            "Cập nhật thông tin cá nhân thành công."
        )

        if request.headers.get("X-Account-Panel") == "profile":
            return JsonResponse({"saved": True})
        return redirect("tai_khoan")

    return render(
        request,
        "core/cap_nhat_thong_tin.html",
        {
            "nguoi_thue": nguoi_thue,
            "profile_values": profile_values,
            "profile_errors": {},
        }
    )


def tai_khoan(request):

    if not request.user.is_authenticated:

        return redirect(
            "dang_nhap"
        )

    if (
        request.user.is_staff
        or request.user.is_superuser
    ):

        return redirect(
            "dashboard_admin"
        )

    nguoi_thue = NguoiThue.objects.filter(tai_khoan=request.user).first()

    if not nguoi_thue:
        if resolve_verified_resident_identity(request.user).thanh_cong:
            return redirect("luu_tru_cua_toi")

        raise Http404("Không tìm thấy thông tin tài khoản người thuê.")

    # =====================================================
    # ĐẶT PHÒNG
    # =====================================================

    danh_sach_dat_phong = (
        DatPhong.objects
        .filter(
            nguoi_thue=nguoi_thue
        )
        .select_related(
            "phong",
            "phong__co_so",
            "nguoi_xu_ly",
        )
        .order_by(
            "-ngay_dat",
            "-id",
        )
    )

    dat_phong_gan_nhat = (
        danh_sach_dat_phong
        .first()
    )

    so_dat_phong_cho_duyet = (
        danh_sach_dat_phong
        .filter(
            trang_thai="cho_duyet"
        )
        .count()
    )

    # =====================================================
    # HỢP ĐỒNG
    # =====================================================

    danh_sach_hop_dong = (
        HopDong.objects
        .filter(
            dat_phong__nguoi_thue=nguoi_thue
        )
        .select_related(
            "dat_phong",
            "dat_phong__phong",
            "dat_phong__phong__co_so",
        )
        .order_by(
            "-ngay_tao",
            "-id",
        )
    )

    hop_dong_hien_tai = lay_hop_dong_luu_tru_hien_tai(
        nguoi_thue=nguoi_thue
    )

    so_hop_dong = (
        danh_sach_hop_dong
        .count()
    )

    # =====================================================
    # HÓA ĐƠN
    # =====================================================

    danh_sach_hoa_don = (
        HoaDon.objects
        .filter(
            hop_dong__dat_phong__nguoi_thue=nguoi_thue
        )
        .select_related(
            "hop_dong",
            "hop_dong__dat_phong",
            "hop_dong__dat_phong__phong",
        )
        .order_by(
            "-nam",
            "-thang",
            "-id",
        )
    )

    hoa_don_gan_nhat = (
        danh_sach_hoa_don
        .first()
    )

    so_hoa_don_chua_thanh_toan = (
        danh_sach_hoa_don
        .filter(
            trang_thai__in=[
                "chua_thanh_toan",
                "qua_han",
            ]
        )
        .count()
    )

    # =====================================================
    # THÔNG BÁO
    # =====================================================

    danh_sach_thong_bao = (
        ThongBao.objects
        .filter(
            nguoi_thue=nguoi_thue
        )
        .order_by(
            "-ngay_tao",
            "-id",
        )
    )

    thong_bao_gan_day = (
        danh_sach_thong_bao[:5]
    )

    so_thong_bao_chua_doc = (
        danh_sach_thong_bao
        .filter(
            da_doc=False
        )
        .count()
    )

    # =====================================================
    # SỬA CHỮA
    # =====================================================
    # Model YeuCauSuaChua hiện tại liên kết trực tiếp:
    #
    # YeuCauSuaChua
    #     -> nguoi_thue
    #     -> phong
    #
    # Không đi qua HopDong.

    danh_sach_sua_chua = (
        YeuCauSuaChua.objects
        .filter(
            nguoi_thue=nguoi_thue
        )
        .select_related(
            "nguoi_thue",
            "phong",
            "phong__co_so",
            "nguoi_xu_ly_user",
        )
        .order_by(
            "-ngay_tao",
            "-id",
        )
    )

    so_sua_chua_dang_xu_ly = (
        danh_sach_sua_chua
        .filter(
            trang_thai__in=[
                "da_gui",
                "tiep_nhan",
                "dang_xu_ly",
            ]
        )
        .count()
    )

    # =====================================================
    # LƯU TRÚ HIỆN TẠI
    # =====================================================

    phong_hien_tai = None
    luu_tru_hien_tai = None
    vai_tro_luu_tru = None
    ngay_bat_dau_luu_tru = None
    ngay_ket_thuc_luu_tru = None

    # Người thuê chính: ưu tiên hợp đồng lưu trú hiện tại.
    if hop_dong_hien_tai:
        phong_hien_tai = hop_dong_hien_tai.dat_phong.phong
        luu_tru_hien_tai = hop_dong_hien_tai
        vai_tro_luu_tru = "Người thuê chính"
        ngay_bat_dau_luu_tru = hop_dong_hien_tai.ngay_bat_dau
        ngay_ket_thuc_luu_tru = hop_dong_hien_tai.ngay_ket_thuc

    # Nếu không có hợp đồng chính, kiểm tra lưu trú Người ở cùng
    # thông qua danh tính cư dân đã xác minh.
    else:
        ket_qua_luu_tru = resolve_current_cotenant_residency(
            request.user
        )

        if (
            ket_qua_luu_tru.thanh_cong
            and ket_qua_luu_tru.residency
        ):
            luu_tru_hien_tai = ket_qua_luu_tru.residency

            phong_hien_tai = (
                ket_qua_luu_tru.residency
                .hop_dong
                .dat_phong
                .phong
            )

            vai_tro_luu_tru = "Người ở cùng"

            ngay_bat_dau_luu_tru = (
                ket_qua_luu_tru.residency
                .ngay_vao
            )

            ngay_ket_thuc_luu_tru = (
                ket_qua_luu_tru.residency
                .hop_dong
                .ngay_ket_thuc
            )

    # =====================================================
    # CONTEXT
    # =====================================================

    cccd_kich_hoat = cccd_da_kich_hoat()
    ho_so_cccd = None
    if cccd_kich_hoat:
        ho_so_cccd = HoSoCCCD.objects.filter(nguoi_thue=nguoi_thue).first()

    context = {

        "nguoi_thue": nguoi_thue,
        "cccd_da_kich_hoat": cccd_kich_hoat,
        "ho_so_cccd": ho_so_cccd,
        "cccd_da_bo_sung": bool(
            ho_so_cccd
            and ho_so_cccd.mat_truoc
            and ho_so_cccd.mat_sau
        ),

        # Đặt phòng
        "danh_sach_dat_phong": danh_sach_dat_phong,
        "dat_phong_gan_nhat": dat_phong_gan_nhat,
        "so_dat_phong_cho_duyet": so_dat_phong_cho_duyet,

        # Hợp đồng
        "danh_sach_hop_dong": danh_sach_hop_dong,
        "hop_dong_hien_tai": hop_dong_hien_tai,
        "so_hop_dong": so_hop_dong,

        # Lưu trú hiện tại
        "phong_hien_tai": phong_hien_tai,
        "luu_tru_hien_tai": luu_tru_hien_tai,
        "vai_tro_luu_tru": vai_tro_luu_tru,
        "ngay_bat_dau_luu_tru": ngay_bat_dau_luu_tru,
        "ngay_ket_thuc_luu_tru": ngay_ket_thuc_luu_tru,

        # Hóa đơn
        "danh_sach_hoa_don": danh_sach_hoa_don,
        "hoa_don_gan_nhat": hoa_don_gan_nhat,
        "so_hoa_don_chua_thanh_toan": so_hoa_don_chua_thanh_toan,

        # Thông báo
        "thong_bao_gan_day": thong_bao_gan_day,
        "so_thong_bao_chua_doc": so_thong_bao_chua_doc,

        # Sửa chữa
        "danh_sach_sua_chua": danh_sach_sua_chua,
        "so_sua_chua_dang_xu_ly": so_sua_chua_dang_xu_ly,

        # Việc ưu tiên tiếp theo
        "viec_tiep_theo": lay_viec_tiep_theo(nguoi_thue),
    }

    return render(
        request,
        "core/tai_khoan.html",
        context
    )


def _lay_nguoi_thue_dang_dang_nhap(request):
    if not request.user.is_authenticated:
        return None

    return NguoiThue.objects.filter(
        tai_khoan=request.user,
        dang_hoat_dong=True,
    ).first()
