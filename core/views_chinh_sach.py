"""Read-only tenant presentation; existing workflows remain unchanged."""

from django.shortcuts import render

from django.utils import timezone

from django.views.decorators.http import require_safe

from .models import ChinhSachHoTro


@require_safe
def chinh_sach_ho_tro(request):
    today = timezone.localdate()

    policies = ChinhSachHoTro.objects.filter(
        trang_thai=True,
        ngay_bat_dau__lte=today,
        ngay_ket_thuc__gte=today,
    ).order_by("-ngay_bat_dau", "pk")

    return render(
        request,
        "core/chinh_sach_ho_tro.html",
        {"policies": policies},
    )


from decimal import Decimal, InvalidOperation

from django.shortcuts import get_object_or_404, redirect
from django.contrib import messages
from django.db.models import Q, Count, Exists, OuterRef
from django.utils.dateparse import parse_date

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


def quan_ly_chinh_sach(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    chinh_sach = (
        ChinhSachHoTro.objects
        .all()
        .order_by("-ngay_tao")
    )

    tu_khoa = request.GET.get(
        "q",
        "",
    ).strip()

    if tu_khoa:
        chinh_sach = chinh_sach.filter(
            Q(ten_chinh_sach__icontains=tu_khoa)
            | Q(doi_tuong_khac__icontains=tu_khoa)
            | Q(mo_ta__icontains=tu_khoa)
        )

    return render(
        request,
        "core/quan_ly_chinh_sach.html",
        {
            "chinh_sach": chinh_sach,
            "tu_khoa": tu_khoa,
        },
    )


def chi_tiet_chinh_sach(request, id):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    chinh_sach = get_object_or_404(
        ChinhSachHoTro,
        id=id,
    )

    return render(
        request,
        "core/chi_tiet_chinh_sach.html",
        {
            "chinh_sach": chinh_sach,
        },
    )


def tao_chinh_sach(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    if request.method == "POST":
        ten_chinh_sach = request.POST.get(
            "ten_chinh_sach",
            "",
        ).strip()

        doi_tuong = request.POST.get(
            "doi_tuong",
            "sinh_vien",
        ).strip()

        loai_ho_tro = request.POST.get(
            "loai_ho_tro",
            "phan_tram",
        ).strip()

        gia_tri_raw = request.POST.get(
            "gia_tri_ho_tro",
            "",
        ).strip()

        ngay_bat_dau_raw = request.POST.get(
            "ngay_bat_dau",
            "",
        ).strip()

        ngay_ket_thuc_raw = request.POST.get(
            "ngay_ket_thuc",
            "",
        ).strip()

        dieu_kien = request.POST.get(
            "dieu_kien",
            "",
        ).strip()

        mo_ta = request.POST.get(
            "mo_ta",
            "",
        ).strip()

        # Chỉ giữ các nhóm ưu đãi thực sự dùng
        # trong luồng thuê phòng.
        doi_tuong_hop_le = {
            "sinh_vien",
            "khach_thue_moi",
            "khach_thue_lau_dai",
        }

        # Luồng ưu đãi hiện tại chỉ cần:
        # - giảm theo phần trăm
        # - giảm số tiền cố định
        loai_ho_tro_hop_le = {
            "phan_tram",
            "so_tien",
        }

        try:
            if not ten_chinh_sach:
                raise ValueError(
                    "Vui lòng nhập tên ưu đãi."
                )

            if doi_tuong not in doi_tuong_hop_le:
                raise ValueError(
                    "Đối tượng áp dụng không hợp lệ."
                )

            if loai_ho_tro not in loai_ho_tro_hop_le:
                raise ValueError(
                    "Hình thức ưu đãi không hợp lệ."
                )

            gia_tri_ho_tro = Decimal(
                gia_tri_raw or "0"
            )

            if gia_tri_ho_tro <= 0:
                raise ValueError(
                    "Giá trị ưu đãi phải lớn hơn 0."
                )

            if (
                loai_ho_tro == "phan_tram"
                and gia_tri_ho_tro > 100
            ):
                raise ValueError(
                    "Mức giảm theo phần trăm "
                    "không được vượt quá 100%."
                )

            ngay_bat_dau = parse_date(
                ngay_bat_dau_raw
            )

            ngay_ket_thuc = parse_date(
                ngay_ket_thuc_raw
            )

            if not ngay_bat_dau:
                raise ValueError(
                    "Ngày bắt đầu không hợp lệ."
                )

            if not ngay_ket_thuc:
                raise ValueError(
                    "Ngày kết thúc không hợp lệ."
                )

            if ngay_ket_thuc < ngay_bat_dau:
                raise ValueError(
                    "Ngày kết thúc không được "
                    "trước ngày bắt đầu."
                )

            ChinhSachHoTro.objects.create(
                ten_chinh_sach=ten_chinh_sach,
                doi_tuong=doi_tuong,

                # Các trường cũ vẫn giữ trong model
                # để không cần migration, nhưng không
                # còn tham gia nghiệp vụ ưu đãi mới.
                doi_tuong_khac="",
                ngan_sach=Decimal("0"),
                so_luong_nguoi_duoc_ap_dung=0,

                loai_ho_tro=loai_ho_tro,
                gia_tri_ho_tro=gia_tri_ho_tro,
                ngay_bat_dau=ngay_bat_dau,
                ngay_ket_thuc=ngay_ket_thuc,
                dieu_kien=dieu_kien,
                trang_thai=(
                    request.POST.get("trang_thai")
                    == "on"
                ),
                mo_ta=mo_ta,
            )

            messages.success(
                request,
                "Tạo ưu đãi thành công.",
            )

            return redirect(
                "quan_ly_chinh_sach"
            )

        except (ValueError, InvalidOperation) as exc:
            messages.error(
                request,
                str(exc)
                or (
                    "Dữ liệu ưu đãi không hợp lệ. "
                    "Vui lòng kiểm tra lại."
                ),
            )

    return render(
        request,
        "core/tao_chinh_sach.html",
    )


def xu_ly_chinh_sach(request, id):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        messages.error(
            request,
            "Bạn không có quyền thực hiện thao tác này.",
        )

        return redirect("tai_khoan")

    chinh_sach = get_object_or_404(
        ChinhSachHoTro,
        id=id,
    )

    if request.method == "POST":
        hanh_dong = request.POST.get(
            "hanh_dong",
            "",
        ).strip()

        # =================================================
        # BẬT ƯU ĐÃI
        # =================================================
        if hanh_dong == "bat":
            chinh_sach.trang_thai = True

            chinh_sach.save(
                update_fields=["trang_thai"]
            )

            messages.success(
                request,
                (
                    f'Đã kích hoạt ưu đãi '
                    f'"{chinh_sach.ten_chinh_sach}".'
                ),
            )

        # =================================================
        # TẮT ƯU ĐÃI
        # =================================================
        elif hanh_dong == "tat":
            chinh_sach.trang_thai = False

            chinh_sach.save(
                update_fields=["trang_thai"]
            )

            messages.success(
                request,
                (
                    f'Đã tắt ưu đãi '
                    f'"{chinh_sach.ten_chinh_sach}".'
                ),
            )

        # =================================================
        # XÓA ƯU ĐÃI
        # =================================================
        elif hanh_dong == "xoa":
            ten = chinh_sach.ten_chinh_sach

            chinh_sach.delete()

            messages.success(
                request,
                f'Đã xóa ưu đãi "{ten}".',
            )

            return redirect(
                "quan_ly_chinh_sach"
            )

        # =================================================
        # CẬP NHẬT ƯU ĐÃI
        # =================================================
        elif hanh_dong == "cap_nhat":
            ten_chinh_sach = request.POST.get(
                "ten_chinh_sach",
                "",
            ).strip()

            doi_tuong = request.POST.get(
                "doi_tuong",
                "",
            ).strip()

            loai_ho_tro = request.POST.get(
                "loai_ho_tro",
                "",
            ).strip()

            gia_tri_raw = request.POST.get(
                "gia_tri_ho_tro",
                "",
            ).strip()

            ngay_bat_dau_raw = request.POST.get(
                "ngay_bat_dau",
                "",
            ).strip()

            ngay_ket_thuc_raw = request.POST.get(
                "ngay_ket_thuc",
                "",
            ).strip()

            dieu_kien = request.POST.get(
                "dieu_kien",
                "",
            ).strip()

            mo_ta = request.POST.get(
                "mo_ta",
                "",
            ).strip()

            doi_tuong_hop_le = {
                "sinh_vien",
                "khach_thue_moi",
                "khach_thue_lau_dai",
            }

            loai_ho_tro_hop_le = {
                "phan_tram",
                "so_tien",
            }

            try:
                if not ten_chinh_sach:
                    raise ValueError(
                        "Vui lòng nhập tên ưu đãi."
                    )

                if doi_tuong not in doi_tuong_hop_le:
                    raise ValueError(
                        "Đối tượng áp dụng không hợp lệ."
                    )

                if (
                    loai_ho_tro
                    not in loai_ho_tro_hop_le
                ):
                    raise ValueError(
                        "Hình thức ưu đãi không hợp lệ."
                    )

                gia_tri_ho_tro = Decimal(
                    gia_tri_raw or "0"
                )

                if gia_tri_ho_tro <= 0:
                    raise ValueError(
                        "Giá trị ưu đãi phải lớn hơn 0."
                    )

                if (
                    loai_ho_tro == "phan_tram"
                    and gia_tri_ho_tro > 100
                ):
                    raise ValueError(
                        "Mức giảm theo phần trăm "
                        "không được vượt quá 100%."
                    )

                ngay_bat_dau = parse_date(
                    ngay_bat_dau_raw
                )

                ngay_ket_thuc = parse_date(
                    ngay_ket_thuc_raw
                )

                if not ngay_bat_dau:
                    raise ValueError(
                        "Ngày bắt đầu không hợp lệ."
                    )

                if not ngay_ket_thuc:
                    raise ValueError(
                        "Ngày kết thúc không hợp lệ."
                    )

                if ngay_ket_thuc < ngay_bat_dau:
                    raise ValueError(
                        "Ngày kết thúc không được "
                        "trước ngày bắt đầu."
                    )

            except (
                ValueError,
                InvalidOperation,
            ) as exc:
                messages.error(
                    request,
                    str(exc)
                    or "Dữ liệu ưu đãi không hợp lệ.",
                )

                return redirect(
                    "chi_tiet_chinh_sach",
                    id=chinh_sach.id,
                )

            chinh_sach.ten_chinh_sach = (
                ten_chinh_sach
            )

            chinh_sach.doi_tuong = doi_tuong

            # Không còn dùng "Đối tượng khác"
            # trong luồng ưu đãi chuẩn.
            chinh_sach.doi_tuong_khac = ""

            chinh_sach.loai_ho_tro = (
                loai_ho_tro
            )

            chinh_sach.gia_tri_ho_tro = (
                gia_tri_ho_tro
            )

            # Hai trường cũ được giữ trong DB
            # để tương thích schema hiện tại.
            chinh_sach.ngan_sach = Decimal("0")

            chinh_sach.so_luong_nguoi_duoc_ap_dung = 0

            chinh_sach.ngay_bat_dau = (
                ngay_bat_dau
            )

            chinh_sach.ngay_ket_thuc = (
                ngay_ket_thuc
            )

            chinh_sach.dieu_kien = dieu_kien
            chinh_sach.mo_ta = mo_ta

            chinh_sach.trang_thai = (
                request.POST.get("trang_thai")
                == "on"
            )

            chinh_sach.save()

            messages.success(
                request,
                "Cập nhật ưu đãi thành công.",
            )

        # =================================================
        # THAO TÁC KHÔNG HỢP LỆ
        # =================================================
        else:
            messages.error(
                request,
                "Vui lòng chọn một thao tác hợp lệ.",
            )

        return redirect(
            "chi_tiet_chinh_sach",
            id=chinh_sach.id,
        )

    return redirect(
        "chi_tiet_chinh_sach",
        id=chinh_sach.id,
    )