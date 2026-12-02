"""Nghiep vu sua chua."""
from decimal import Decimal, InvalidOperation
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.db.models import Q, Count, Exists, OuterRef
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from core.tien_ich import ghi_nhat_ky
from core.models import (
    CoSo,
    Phong,
    HinhAnhPhong,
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
from core.dich_vu.phan_quyen import la_admin
from core.dich_vu.sua_chua import create_repair_request, transition_repair_request
from core.views_tai_khoan import _lay_nguoi_thue_dang_dang_nhap


def _lay_trang_thai_sua_chua_hop_le():
    return [
        "moi",
        "dang_xu_ly",
        "cho_thay_the",
        "hoan_thanh",
        "tu_choi",
    ]


def _lay_loai_su_co_hop_le():
    return [
        "dien",
        "nuoc",
        "thiet_bi",
        "phong",
        "wifi",
        "ve_sinh",
        "khac",
    ]


def _lay_muc_do_hop_le():
    return [
        "thap",
        "trung_binh",
        "cao",
        "khan_cap",
    ]


def _lay_phong_dang_thue_cua_nguoi_thue(nguoi_thue):
    return (
        Phong.objects
        .filter(
            dat_phong__nguoi_thue=nguoi_thue,
            dat_phong__trang_thai="da_duyet",
            dat_phong__hop_dong__trang_thai__in=[
                "dang_hieu_luc",
                "sap_het_han",
            ],
        )
        .distinct()
        .order_by("so_phong")
    )


def quan_ly_sua_chua(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    yeu_cau = (
        YeuCauSuaChua.objects
        .select_related(
            "nguoi_thue",
            "phong",
            "phong__co_so",
        )
        .order_by("-ngay_tao")
    )

    tu_khoa = request.GET.get("q", "").strip()
    trang_thai = request.GET.get("trang_thai", "").strip()

    if tu_khoa:
        yeu_cau = yeu_cau.filter(
            Q(tieu_de__icontains=tu_khoa)
            | Q(noi_dung__icontains=tu_khoa)
            | Q(nguoi_thue__ho_ten__icontains=tu_khoa)
            | Q(phong__so_phong__icontains=tu_khoa)
        )

    trang_thai_hop_le = _lay_trang_thai_sua_chua_hop_le()

    if trang_thai in trang_thai_hop_le:
        yeu_cau = yeu_cau.filter(trang_thai=trang_thai)
    else:
        trang_thai = ""

    tong_yeu_cau = yeu_cau.count()

    so_moi = yeu_cau.filter(
        trang_thai="moi"
    ).count()

    so_dang_xu_ly = yeu_cau.filter(
        trang_thai__in=["dang_xu_ly", "cho_thay_the"]
    ).count()

    so_hoan_thanh = yeu_cau.filter(
        trang_thai="hoan_thanh"
    ).count()

    for item in yeu_cau:
        item.chi_phi_hien_thi = item.chi_phi or 0

    return render(
        request,
        "core/quan_ly_sua_chua.html",
        {
            "yeu_cau": yeu_cau,
            "tu_khoa": tu_khoa,
            "trang_thai": trang_thai,
            "tong_yeu_cau": tong_yeu_cau,
            "so_moi": so_moi,
            "so_dang_xu_ly": so_dang_xu_ly,
            "so_hoan_thanh": so_hoan_thanh,
        }
    )


def chi_tiet_sua_chua(request, id):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    yeu_cau = get_object_or_404(
        YeuCauSuaChua.objects.select_related(
            "nguoi_thue",
            "phong",
            "phong__co_so",
        ),
        id=id
    )

    return render(
        request,
        "core/chi_tiet_sua_chua.html",
        {
            "yeu_cau": yeu_cau,
        }
    )


def xu_ly_sua_chua(request, id):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    yeu_cau = get_object_or_404(
        YeuCauSuaChua,
        id=id,
    )

    if request.method != "POST":
        return redirect(
            "chi_tiet_sua_chua",
            id=yeu_cau.id,
        )

    # =========================================================
    # FLOW TỐI GIẢN CHO ADMIN
    #
    # moi          -> dang_xu_ly
    # dang_xu_ly   -> hoan_thanh
    #
    # Admin không cần tự chọn trạng thái.
    # Người xử lý tự lấy từ tài khoản Admin hiện tại.
    # =========================================================

    hanh_dong = request.POST.get("hanh_dong", "").strip()

    if hanh_dong == "bat_dau_xu_ly":
        if yeu_cau.trang_thai != "moi":
            messages.error(
                request,
                "Yêu cầu này không còn ở trạng thái chờ tiếp nhận.",
            )
            return redirect(
                "chi_tiet_sua_chua",
                id=yeu_cau.id,
            )

        trang_thai_moi = "dang_xu_ly"

    elif hanh_dong == "hoan_tat":
        if yeu_cau.trang_thai not in ("dang_xu_ly", "cho_thay_the"):
            messages.error(
                request,
                "Yêu cầu này chưa ở trạng thái có thể hoàn tất.",
            )
            return redirect(
                "chi_tiet_sua_chua",
                id=yeu_cau.id,
            )

        trang_thai_moi = "hoan_thanh"

    else:
        messages.error(
            request,
            "Thao tác xử lý không hợp lệ.",
        )
        return redirect(
            "chi_tiet_sua_chua",
            id=yeu_cau.id,
        )

    # =========================================================
    # NGƯỜI XỬ LÝ
    #
    # Khi bắt đầu:
    # - tự lấy Admin đang đăng nhập.
    #
    # Khi hoàn tất:
    # - giữ người đã xử lý trước đó;
    # - fallback về Admin hiện tại nếu dữ liệu cũ chưa có.
    # =========================================================

    if hanh_dong == "bat_dau_xu_ly":
        nguoi_xu_ly = (
            request.user.get_full_name().strip()
            or request.user.username
        )
    else:
        nguoi_xu_ly = (
            yeu_cau.nguoi_xu_ly
            or request.user.get_full_name().strip()
            or request.user.username
        )

    # =========================================================
    # KẾT QUẢ XỬ LÝ
    #
    # Chỉ yêu cầu nhập khi hoàn tất.
    # =========================================================

    ket_qua_xu_ly = request.POST.get(
        "ket_qua_xu_ly",
        "",
    ).strip()

    if hanh_dong == "hoan_tat" and not ket_qua_xu_ly:
        messages.error(
            request,
            "Vui lòng nhập kết quả xử lý trước khi hoàn tất.",
        )
        return redirect(
            "chi_tiet_sua_chua",
            id=yeu_cau.id,
        )

    # Khi mới bắt đầu xử lý, giữ ghi chú hiện có.
    # Khi hoàn tất, lưu kết quả vào ghi_chu_admin để không cần
    # thay model/migration và tenant có thể xem lại kết quả.
    if hanh_dong == "hoan_tat":
        ghi_chu_admin = ket_qua_xu_ly
    else:
        ghi_chu_admin = yeu_cau.ghi_chu_admin or ""

    # Giữ nguyên dữ liệu chi phí cũ.
    # Flow nhanh hiện tại không yêu cầu Admin nhập lại.
    chi_phi = yeu_cau.chi_phi or Decimal("0")
    chi_tiet_chi_phi = yeu_cau.chi_tiet_chi_phi or ""

    # =========================================================
    # LƯU SNAPSHOT CŨ CHO NHẬT KÝ
    # =========================================================

    du_lieu_cu = {
        "trang_thai": yeu_cau.trang_thai,
        "nguoi_xu_ly": yeu_cau.nguoi_xu_ly or "",
        "chi_phi": str(yeu_cau.chi_phi or 0),
        "chi_tiet_chi_phi": yeu_cau.chi_tiet_chi_phi or "",
        "ghi_chu_admin": yeu_cau.ghi_chu_admin or "",
        "ngay_bat_dau_xu_ly": (
            yeu_cau.ngay_bat_dau_xu_ly.isoformat()
            if yeu_cau.ngay_bat_dau_xu_ly
            else None
        ),
        "ngay_hoan_thanh": (
            yeu_cau.ngay_hoan_thanh.isoformat()
            if yeu_cau.ngay_hoan_thanh
            else None
        ),
    }

    # =========================================================
    # CHUYỂN TRẠNG THÁI QUA SERVICE CANONICAL
    # =========================================================

    try:
        yeu_cau = transition_repair_request(
            actor=request.user,
            repair_id=yeu_cau.pk,
            target_status=trang_thai_moi,
            handler=nguoi_xu_ly,
            cost=chi_phi,
            cost_detail=chi_tiet_chi_phi,
            admin_note=ghi_chu_admin,
        )
    except ValidationError as error:
        messages.error(
            request,
            str(error),
        )
        return redirect(
            "chi_tiet_sua_chua",
            id=yeu_cau.id,
        )

    # =========================================================
    # SNAPSHOT MỚI CHO NHẬT KÝ
    # =========================================================

    du_lieu_moi = {
        "trang_thai": yeu_cau.trang_thai,
        "nguoi_xu_ly": yeu_cau.nguoi_xu_ly or "",
        "chi_phi": str(yeu_cau.chi_phi or 0),
        "chi_tiet_chi_phi": yeu_cau.chi_tiet_chi_phi or "",
        "ghi_chu_admin": yeu_cau.ghi_chu_admin or "",
        "ngay_bat_dau_xu_ly": (
            yeu_cau.ngay_bat_dau_xu_ly.isoformat()
            if yeu_cau.ngay_bat_dau_xu_ly
            else None
        ),
        "ngay_hoan_thanh": (
            yeu_cau.ngay_hoan_thanh.isoformat()
            if yeu_cau.ngay_hoan_thanh
            else None
        ),
    }

    # =========================================================
    # NHẬT KÝ THAO TÁC
    # =========================================================

    if hanh_dong == "bat_dau_xu_ly":
        tieu_de_nhat_ky = (
            f"Bắt đầu xử lý yêu cầu hỗ trợ #{yeu_cau.id}"
        )
        noi_dung_nhat_ky = (
            f"Admin {request.user.username} bắt đầu xử lý "
            f"yêu cầu hỗ trợ #{yeu_cau.id}."
        )
    else:
        tieu_de_nhat_ky = (
            f"Hoàn tất yêu cầu hỗ trợ #{yeu_cau.id}"
        )
        noi_dung_nhat_ky = (
            f"Admin {request.user.username} hoàn tất "
            f"yêu cầu hỗ trợ #{yeu_cau.id}."
        )

    ghi_nhat_ky(
        request=request,
        hanh_dong="Cập nhật",
        module="Phản ánh & hỗ trợ",
        doi_tuong="YeuCauSuaChua",
        doi_tuong_id=yeu_cau.id,
        tieu_de=tieu_de_nhat_ky,
        noi_dung=noi_dung_nhat_ky,
        du_lieu_cu=du_lieu_cu,
        du_lieu_moi=du_lieu_moi,
    )

    # =========================================================
    # PHẢN HỒI UI
    # =========================================================

    if hanh_dong == "bat_dau_xu_ly":
        messages.success(
            request,
            "Đã tiếp nhận và bắt đầu xử lý yêu cầu.",
        )
    else:
        messages.success(
            request,
            "Đã hoàn tất yêu cầu hỗ trợ.",
        )

    return redirect(
        "chi_tiet_sua_chua",
        id=yeu_cau.id,
    )

def tao_sua_chua(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    repair_errors = {}
    submitted = {}

    if request.method == "POST":
        submitted = {
            "nguoi_thue": request.POST.get("nguoi_thue", "").strip(),
            "phong": request.POST.get("phong", "").strip(),
            "tieu_de": request.POST.get("tieu_de", "").strip(),
            "noi_dung": request.POST.get("noi_dung", "").strip(),
            "loai_su_co": request.POST.get("loai_su_co", "").strip(),
            "muc_do": request.POST.get("muc_do", "").strip(),
            "chi_phi": request.POST.get("chi_phi", "").strip(),
            "chi_tiet_chi_phi": request.POST.get("chi_tiet_chi_phi", "").strip(),
            "ghi_chu_admin": request.POST.get("ghi_chu_admin", "").strip(),
        }
        try:
            nguoi_thue_id = request.POST.get(
                "nguoi_thue",
                ""
            ).strip()

            phong_id = request.POST.get(
                "phong",
                ""
            ).strip()

            nguoi_thue = get_object_or_404(
                NguoiThue,
                id=nguoi_thue_id,
                dang_hoat_dong=True,
            )

            phong = get_object_or_404(
                Phong,
                id=phong_id
            )

            # Kiểm tra phòng phải thực sự thuộc người thuê
            # thông qua hợp đồng đang có hiệu lực.
            phong_hop_le = _lay_phong_dang_thue_cua_nguoi_thue(
                nguoi_thue
            ).filter(
                id=phong.id
            ).exists()

            if not phong_hop_le:
                messages.error(
                    request,
                    "Phòng được chọn không thuộc hợp đồng đang hiệu lực của người thuê."
                )
                return redirect("tao_sua_chua")

            tieu_de = request.POST.get(
                "tieu_de",
                ""
            ).strip()

            noi_dung = request.POST.get(
                "noi_dung",
                ""
            ).strip()

            loai_su_co = request.POST.get(
                "loai_su_co",
                ""
            ).strip()

            muc_do = request.POST.get(
                "muc_do",
                ""
            ).strip()

            if not tieu_de or not noi_dung:
                if not tieu_de:
                    repair_errors["tieu_de"] = "Nhập tiêu đề sự cố."
                if not noi_dung:
                    repair_errors["noi_dung"] = "Nhập mô tả chi tiết."
                messages.error(
                    request,
                    "Vui lòng nhập đầy đủ tiêu đề và nội dung."
                )

            elif loai_su_co not in _lay_loai_su_co_hop_le():
                repair_errors["loai_su_co"] = "Chọn loại sự cố hợp lệ."
                messages.error(
                    request,
                    "Loại sự cố không hợp lệ."
                )

            elif muc_do not in _lay_muc_do_hop_le():
                repair_errors["muc_do"] = "Chọn mức độ hợp lệ."
                messages.error(
                    request,
                    "Mức độ sự cố không hợp lệ."
                )

            else:
                raw_chi_phi = request.POST.get(
                    "chi_phi",
                    "0"
                ).strip()

                try:
                    chi_phi = Decimal(
                        raw_chi_phi or "0"
                    )
                except (InvalidOperation, ValueError):
                    messages.error(
                        request,
                        "Chi phí không hợp lệ."
                    )
                    chi_phi = None

                if chi_phi is not None:

                    if chi_phi < 0:
                        messages.error(
                            request,
                            "Chi phí không được âm."
                        )

                    else:
                        chi_tiet_chi_phi = request.POST.get(
                            "chi_tiet_chi_phi",
                            ""
                        ).strip()

                        ghi_chu_admin = request.POST.get(
                            "ghi_chu_admin",
                            ""
                        ).strip()

                        try:
                            yeu_cau_moi = create_repair_request(
                                actor=request.user, tenant_id=nguoi_thue.pk, room_id=phong.pk,
                                title=tieu_de, content=noi_dung, issue_type=loai_su_co,
                                priority=muc_do, image=request.FILES.get("hinh_anh"),
                                cost=chi_phi, cost_detail=chi_tiet_chi_phi,
                                admin_note=ghi_chu_admin,
                            )
                        except ValidationError as error:
                            messages.error(request, str(error))
                            return redirect("tao_sua_chua")

                        ghi_nhat_ky(
                            request=request,
                            hanh_dong="Tạo",
                            module="Sửa chữa",
                            doi_tuong="YeuCauSuaChua",
                            doi_tuong_id=yeu_cau_moi.id,
                            tieu_de=(
                                f"Tạo yêu cầu sửa chữa "
                                f"#{yeu_cau_moi.id}"
                            ),
                            noi_dung=(
                                f"Admin {request.user.username} "
                                f"tạo yêu cầu sửa chữa cho người thuê "
                                f"{nguoi_thue.ho_ten}, phòng "
                                f"{phong.so_phong}: {tieu_de}."
                            ),
                            du_lieu_cu={},
                            du_lieu_moi={
                                "nguoi_thue": nguoi_thue.ho_ten,
                                "phong": phong.so_phong,
                                "tieu_de": tieu_de,
                                "loai_su_co": loai_su_co,
                                "muc_do": muc_do,
                                "chi_phi": str(chi_phi),
                                "trang_thai": "moi",
                            },
                        )

                        messages.success(
                            request,
                            "Tạo yêu cầu sửa chữa thành công."
                        )

                        return redirect(
                            "quan_ly_sua_chua"
                        )

        except (ValueError, InvalidOperation):
            messages.error(
                request,
                "Dữ liệu yêu cầu sửa chữa không hợp lệ."
            )

    nguoi_thues = (
        NguoiThue.objects
        .filter(dang_hoat_dong=True)
        .order_by("ho_ten")
    )

    phongs = (
        Phong.objects
        .all()
        .select_related("co_so")
        .order_by("so_phong")
    )

    return render(
        request,
        "core/tao_sua_chua.html",
        {
            "nguoi_thues": nguoi_thues,
            "phongs": phongs,
            "loai_su_co": YeuCauSuaChua.LOAI_SU_CO,
            "muc_do": YeuCauSuaChua.MUC_DO,
            "repair_errors": repair_errors,
            "submitted": submitted,
        }
    )


def yeu_cau_sua_chua_cua_toi(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if la_admin(request):
        return redirect("quan_ly_sua_chua")

    nguoi_thue = _lay_nguoi_thue_dang_dang_nhap(request)

    if not nguoi_thue:
        messages.error(
            request,
            "Không tìm thấy thông tin người thuê của tài khoản."
        )
        return redirect("tai_khoan")

    yeu_cau = (
        YeuCauSuaChua.objects
        .filter(nguoi_thue=nguoi_thue)
        .select_related(
            "phong",
            "phong__co_so",
        )
        .order_by("-ngay_tao", "-id")
    )

    trang_thai = request.GET.get(
        "trang_thai",
        ""
    ).strip()

    if trang_thai in _lay_trang_thai_sua_chua_hop_le():
        yeu_cau = yeu_cau.filter(
            trang_thai=trang_thai
        )
    else:
        trang_thai = ""

    page_obj = Paginator(yeu_cau, 10).get_page(
        request.GET.get("page")
    )
    pagination_range = page_obj.paginator.get_elided_page_range(
        page_obj.number,
        on_each_side=1,
        on_ends=1,
    )
    query = request.GET.copy()
    query.pop("page", None)

    return render(
        request,
        "core/yeu_cau_sua_chua_cua_toi.html",
        {
            "yeu_cau": page_obj,
            "page_obj": page_obj,
            "pagination_range": pagination_range,
            "query_string": query.urlencode(),
            "trang_thai": trang_thai,
            "trang_thai_choices": YeuCauSuaChua.TRANG_THAI,
        }
    )


def tao_yeu_cau_sua_chua(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if la_admin(request):
        return redirect("tao_sua_chua")

    nguoi_thue = _lay_nguoi_thue_dang_dang_nhap(request)

    if not nguoi_thue:
        messages.error(
            request,
            "Không tìm thấy thông tin người thuê của tài khoản.",
        )
        return redirect("tai_khoan")

    # Phòng được xác định tự động từ hợp đồng lưu trú hiện tại.
    # Tenant không cần tự chọn phòng khi gửi yêu cầu hỗ trợ.
    phongs = _lay_phong_dang_thue_cua_nguoi_thue(nguoi_thue)

    so_phong = phongs.count()

    if so_phong == 0:
        messages.error(
            request,
            "Bạn chưa có phòng đang thuê để gửi phản ánh."
        )
        return redirect("yeu_cau_sua_chua_cua_toi")

    # Luồng tenant hiện tại chỉ cần một phòng lưu trú chính.
    # Nếu dữ liệu bất thường có nhiều phòng, không tự đoán phòng.
    if so_phong > 1:
        messages.error(
            request,
            "Không thể tự xác định phòng hiện tại. Vui lòng liên hệ quản lý để được hỗ trợ.",
        )
        return redirect("yeu_cau_sua_chua_cua_toi")

    phong = phongs.first()

    repair_errors = {}
    submitted = {}

    if request.method == "POST":
        noi_dung = request.POST.get("noi_dung", "").strip()

        submitted = {
            "noi_dung": noi_dung,
        }

        if not noi_dung:
            repair_errors["noi_dung"] = "Vui lòng nhập nội dung cần hỗ trợ."
            messages.error(
                request,
                "Vui lòng mô tả vấn đề bạn cần hỗ trợ.",
            )
        else:
            try:
                create_repair_request(
                    actor=request.user,
                    tenant_id=nguoi_thue.pk,
                    room_id=phong.pk,
                    title="Yêu cầu hỗ trợ",
                    content=noi_dung,
                    issue_type="khac",
                    priority="trung_binh",
                    image=request.FILES.get("hinh_anh"),
                )
            except ValidationError as error:
                messages.error(request, str(error))
            else:
                messages.success(
                    request,
                    "Đã gửi phản ánh thành công. Bạn có thể theo dõi trạng thái xử lý tại đây."
                )
                return redirect("yeu_cau_sua_chua_cua_toi")

    return render(
        request,
        "core/tao_yeu_cau_sua_chua.html",
        {
            "phong": phong,
            "repair_errors": repair_errors,
            "submitted": submitted,
        },
    )
def chi_tiet_yeu_cau_sua_chua_cua_toi(request, id):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if la_admin(request):
        return redirect(
            "chi_tiet_sua_chua",
            id=id
        )

    nguoi_thue = _lay_nguoi_thue_dang_dang_nhap(request)

    if not nguoi_thue:
        messages.error(
            request,
            "Không tìm thấy thông tin người thuê của tài khoản."
        )
        return redirect("tai_khoan")

    yeu_cau = get_object_or_404(
        YeuCauSuaChua.objects.select_related(
            "phong",
            "phong__co_so",
        ),
        id=id,
        nguoi_thue=nguoi_thue,
    )

    return render(
        request,
        "core/chi_tiet_yeu_cau_sua_chua_cua_toi.html",
        {
            "yeu_cau": yeu_cau,
        }
    )
