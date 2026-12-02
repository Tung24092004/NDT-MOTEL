"""Nghiep vu hoa don."""
from core.dich_vu.hoa_don import calculate_electricity_charge
import csv
import calendar
from collections import Counter
from datetime import date, datetime, time
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from django.conf import settings
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.http import HttpResponse
from django.db.models import (
    Q, Count, Exists, OuterRef, Subquery, F, Sum, Value, DecimalField,
    ExpressionWrapper,
)
from django.db.models.functions import Coalesce
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_GET, require_http_methods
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
    DuThuaThanhToanHoaDon,
    BuTruCongNoBangCoc,
    ThanhToanHoaDonDemo,

    # Smart Room — Phase 1
    NguoiOCungPhong,
    FaceProfile,
    QuyenRaVao,
    LichSuRaVao,

    # Nhật ký thao tác
    NhatKyThaoTac,
)
from core.dich_vu.phan_quyen import la_admin
from core.dich_vu.hoa_don import (
    lap_ke_hoach_hoa_don_thang,
    billing_period,
    due_date_for_period,
    invoice_coverage,
    kwh_dien_mo_phong as _kwh_dien_mo_phong,
    nguoi_chiu_trach_nhiem_ky,
    parse_localized_whole_number,
    prorated_monthly_rent,
    review_invoice_draft,
)
from core.dich_vu.thong_bao import create_notification
from core.dich_vu.dong_bo_hoa_don_thang import snapshot_fingerprint


def hoa_don_cua_toi(request):

    # =====================================================
    # KIỂM TRA ĐĂNG NHẬP / QUYỀN USER
    # =====================================================

    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if request.user.is_staff or request.user.is_superuser:
        return redirect("dashboard_admin")

    # =====================================================
    # LẤY HỒ SƠ NGƯỜI THUÊ
    # =====================================================

    nguoi_thue = (
        NguoiThue.objects
        .filter(
            tai_khoan=request.user,
            dang_hoat_dong=True,
        )
        .first()
    )

    if not nguoi_thue:
        messages.error(
            request,
            "Tài khoản chưa được liên kết với thông tin người thuê đang hoạt động."
        )
        return redirect("tai_khoan")

    ngay_hien_tai = timezone.localdate()

    # =====================================================
    # LẤY DANH SÁCH HÓA ĐƠN
    # =====================================================

    hoa_don = (
        HoaDon.objects
        .filter(
            nguoi_chiu_trach_nhiem=nguoi_thue
        )
        .exclude(trang_thai="draft")
        .select_related(
            "hop_dong",
            "hop_dong__dat_phong",
            "hop_dong__dat_phong__phong",
            "hop_dong__dat_phong__phong__co_so",
        )
        .order_by(
            "-nam",
            "-thang",
            "-ngay_tao",
        )
        .annotate(demo_thanh_cong=Exists(ThanhToanHoaDonDemo.objects.filter(
            hoa_don=OuterRef("pk"), trang_thai="thanh_cong"
        )))
    )

    # =====================================================
    # THỐNG KÊ
    # =====================================================

    hoa_don = list(hoa_don)
    trang_thai_counts = Counter(item.trang_thai for item in hoa_don)
    tong_hoa_don = len(hoa_don)
    da_thanh_toan = trang_thai_counts["da_thanh_toan"]
    chua_thanh_toan = trang_thai_counts["chua_thanh_toan"]
    cho_xac_nhan = trang_thai_counts["cho_xac_nhan"]
    qua_han = trang_thai_counts["qua_han"]
    da_huy = trang_thai_counts["huy"]

    hoa_don_co_the_thanh_toan = []
    tong_con_lai = Decimal("0")
    for item in hoa_don:
        if item.trang_thai in ("chua_thanh_toan", "qua_han"):
            con_no = item.con_no
            if con_no > 0:
                hoa_don_co_the_thanh_toan.append(item)
                tong_con_lai += con_no
    hoa_don_han_gan_nhat = min(
        hoa_don_co_the_thanh_toan,
        key=lambda item: (item.han_thanh_toan or date.max, item.pk),
        default=None,
    )
    if len(hoa_don_co_the_thanh_toan) == 1:
        tom_tat_viec_can_lam = (
            f"Thanh toán hóa đơn tháng {hoa_don_han_gan_nhat.thang}/{hoa_don_han_gan_nhat.nam}"
        )
        tom_tat_hanh_dong_url = reverse(
            "thanh_toan_hoa_don_cua_toi", args=[hoa_don_han_gan_nhat.pk]
        )
    elif hoa_don_co_the_thanh_toan:
        tom_tat_viec_can_lam = f"{len(hoa_don_co_the_thanh_toan)} hóa đơn cần thanh toán"
        tom_tat_hanh_dong_url = ""
    elif cho_xac_nhan:
        tom_tat_viec_can_lam = "Thanh toán của bạn đang chờ xác nhận."
        tom_tat_hanh_dong_url = ""
    else:
        tom_tat_viec_can_lam = "Không có khoản nào cần thanh toán."
        tom_tat_hanh_dong_url = ""

    # =====================================================
    # RENDER
    # =====================================================

    return render(
        request,
        "core/hoa_don_cua_toi.html",
        {
            "hoa_don": hoa_don,
            "nguoi_thue": nguoi_thue,
            "tong_hoa_don": tong_hoa_don,
            "da_thanh_toan": da_thanh_toan,
            "chua_thanh_toan": chua_thanh_toan,
            "cho_xac_nhan": cho_xac_nhan,
            "qua_han": qua_han,
            "da_huy": da_huy,
            "ngay_hien_tai": ngay_hien_tai,
            "tong_con_lai": tong_con_lai,
            "hoa_don_han_gan_nhat": hoa_don_han_gan_nhat,
            "tom_tat_viec_can_lam": tom_tat_viec_can_lam,
            "tom_tat_hanh_dong_url": tom_tat_hanh_dong_url,
            "demo_mode": bool(getattr(settings, "PAYMENT_DEMO_MODE", False) and settings.DEBUG),
        }
    )


def chi_tiet_hoa_don_cua_toi(request, id):

    # =====================================================
    # KIỂM TRA ĐĂNG NHẬP / QUYỀN USER
    # =====================================================

    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if request.user.is_staff or request.user.is_superuser:
        return redirect("dashboard_admin")

    # =====================================================
    # LẤY HỒ SƠ NGƯỜI THUÊ
    # =====================================================

    nguoi_thue = (
        NguoiThue.objects
        .filter(
            tai_khoan=request.user,
            dang_hoat_dong=True,
        )
        .first()
    )

    if not nguoi_thue:
        messages.error(
            request,
            "Tài khoản chưa được liên kết với thông tin người thuê đang hoạt động."
        )
        return redirect("tai_khoan")

    # =====================================================
    # LẤY ĐÚNG HÓA ĐƠN THUỘC NGƯỜI ĐANG ĐĂNG NHẬP
    # =====================================================

    hoa_don = get_object_or_404(
        HoaDon.objects.select_related(
            "hop_dong",
            "hop_dong__dat_phong",
            "hop_dong__dat_phong__nguoi_thue",
            "hop_dong__dat_phong__phong",
            "hop_dong__dat_phong__phong__co_so",
        ),
        id=id,
        nguoi_chiu_trach_nhiem=nguoi_thue,
        trang_thai__in=("chua_thanh_toan", "cho_xac_nhan", "da_thanh_toan", "qua_han", "huy"),
    )
    thanh_toan_demo = hoa_don.thanh_toan_demo.select_related("nguoi_thue").all()
    demo_thanh_cong = thanh_toan_demo.filter(trang_thai="thanh_cong").first()
    thousand_test_result = hoa_don.chung_tu_thanh_toan.filter(
        trang_thai="da_chap_nhan", nguon_chap_nhan="ocr_thousand_test",
    ).order_by("-thoi_diem_ocr", "-pk").first()

    ngay_hien_tai = timezone.localdate()

    # =====================================================
    # TỔNG TIỀN
    # =====================================================

    try:
        tong_tien = hoa_don.tong_tien
    except (AttributeError, TypeError):
        tong_tien = (
            (hoa_don.tien_phong or 0)
            + (hoa_don.tien_dien or 0)
            + (hoa_don.tien_nuoc or 0)
            + (hoa_don.tien_dich_vu or 0)
            + (hoa_don.phi_khac or 0)
        )

    hoa_don.tong_tien_hien_thi = (
        tong_tien
    )

    # =====================================================
    # LỊCH SỬ THANH TOÁN
    # =====================================================

    lich_su_thanh_toan = (
        LichSuThanhToan.objects
        .filter(
            hoa_don=hoa_don
        )
        .select_related(
            "nguoi_thuc_hien"
        )
        .order_by(
            "-thoi_diem"
        )
    )

    # =====================================================
    # CỜ GIAO DIỆN
    # =====================================================

    co_the_thanh_toan = (
        hoa_don.trang_thai
        in [
            "chua_thanh_toan",
            "qua_han",
        ]
        and hoa_don.con_no > 0
        and not (demo_thanh_cong and getattr(settings, "PAYMENT_DEMO_MODE", False) and settings.DEBUG)
        and not (thousand_test_result and getattr(settings, "PAYMENT_THOUSAND_MODE", False) and settings.DEBUG)
    )

    # =====================================================
    # RENDER
    # =====================================================

    return render(
        request,
        "core/chi_tiet_hoa_don_cua_toi.html",
        {
            "hoa_don":
                hoa_don,
            "nguoi_thue":
                nguoi_thue,
            "lich_su_thanh_toan":
                lich_su_thanh_toan,
            "tong_tien":
                tong_tien,
            "co_the_thanh_toan":
                co_the_thanh_toan,
            "payment_attempts": hoa_don.chung_tu_thanh_toan.select_related(
                "nguoi_xu_ly"
            ).order_by("-so_lan", "-pk"),
            "thanh_toan_demo": thanh_toan_demo,
            "demo_thanh_cong": demo_thanh_cong,
            "thousand_test_result": thousand_test_result,
            "demo_mode": bool(getattr(settings, "PAYMENT_DEMO_MODE", False) and settings.DEBUG),
            "ngay_hien_tai":
                ngay_hien_tai,
        }
    )


def quan_ly_hoa_don(request):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    if request.GET.get("review") == "auto":
        from core.views_hoa_don_tu_dong import quan_ly_hoa_don_tu_dong
        return quan_ly_hoa_don_tu_dong(request)
    if request.GET.get("review") == "monthly":
        from core.views_hoa_don_tu_dong import redirect_legacy_monthly
        return redirect_legacy_monthly(request)

    # =========================================================
    # QUERYSET HÓA ĐƠN
    # =========================================================

    hoa_don = (
        HoaDon.objects
        .select_related(
            "hop_dong",
            "hop_dong__dat_phong",
            "hop_dong__dat_phong__nguoi_thue",
            "hop_dong__dat_phong__phong",
            "hop_dong__dat_phong__phong__co_so",
        )
        .order_by(
            "-nam",
            "-thang",
            "-ngay_tao",
        )
        .annotate(demo_thanh_cong=Exists(ThanhToanHoaDonDemo.objects.filter(
            hoa_don=OuterRef("pk"), trang_thai="thanh_cong"
        )))
    )

    monthly_review = request.GET.get("review") == "monthly"
    review_thang = request.GET.get("thang", "").strip()
    review_nam = request.GET.get("nam", "").strip()
    review_co_so = request.GET.get("co_so", "").strip()
    if monthly_review:
        try:
            thang = int(review_thang)
            nam = int(review_nam)
        except (TypeError, ValueError):
            thang = nam = None
        if thang is not None and nam is not None and 1 <= thang <= 12 and 2000 <= nam <= 2100:
            hoa_don = hoa_don.filter(thang=thang, nam=nam, trang_thai="draft")
            try:
                review_co_so_id = int(review_co_so)
            except (TypeError, ValueError):
                review_co_so_id = None
            if review_co_so_id:
                hoa_don = hoa_don.filter(hop_dong__dat_phong__phong__co_so_id=review_co_so_id)
        else:
            monthly_review = False

    # =========================================================
    # TÌM KIẾM
    # =========================================================

    tu_khoa = request.GET.get(
        "q",
        ""
    ).strip()

    if tu_khoa:
        hoa_don = hoa_don.filter(
            Q(
                hop_dong__so_hop_dong__icontains=tu_khoa
            )
            | Q(
                nguoi_chiu_trach_nhiem__ho_ten__icontains=tu_khoa
            )
            | Q(
                hop_dong__dat_phong__phong__so_phong__icontains=tu_khoa
            )
        )

    # =========================================================
    # LỌC TRẠNG THÁI
    # =========================================================

    trang_thai = request.GET.get(
        "trang_thai",
        ""
    ).strip()

    cac_trang_thai = [
        "draft",
        "chua_thanh_toan",
        "cho_xac_nhan",
        "da_thanh_toan",
        "qua_han",
    ]

    if trang_thai in cac_trang_thai:
        hoa_don = hoa_don.filter(
            trang_thai=trang_thai
        )
    else:
        trang_thai = ""

    # =========================================================
    # TÍNH TỔNG TIỀN CHO TỪNG HÓA ĐƠN
    # =========================================================

    # =========================================================
    # THỐNG KÊ
    #
    # Các số này tính theo DANH SÁCH HIỆN TẠI sau tìm kiếm/lọc.
    # =========================================================

    tong_hoa_don = hoa_don.count()

    so_hoa_don_chua_thanh_toan = hoa_don.filter(
        trang_thai="chua_thanh_toan"
    ).count()
    so_hoa_don_cho_xac_nhan = hoa_don.filter(
        trang_thai="cho_xac_nhan"
    ).count()
    so_hoa_don_da_thanh_toan = hoa_don.filter(
        trang_thai="da_thanh_toan"
    ).count()

    so_hoa_don_qua_han = hoa_don.filter(
        trang_thai="qua_han"
    ).count()

    paginator = Paginator(hoa_don, 10)
    try:
        page_obj = paginator.page(request.GET.get("page", 1))
    except (EmptyPage, PageNotAnInteger):
        page_obj = paginator.page(1)

    for hd in page_obj:
        if monthly_review:
            hd.review_fingerprint = snapshot_fingerprint(hd)
        hd.tong_tien_hien_thi = (
            hd.tien_phong
            + hd.tien_dien
            + hd.tien_nuoc
            + hd.tien_dich_vu
            + hd.phi_khac
        )

    pagination_params = request.GET.copy()
    pagination_params.pop("page", None)

    # =========================================================
    # CONTEXT
    # =========================================================

    context = {
        "hoa_don": page_obj,
        "page_obj": page_obj,
        "page_numbers": list(paginator.get_elided_page_range(page_obj.number)),
        "pagination_ellipsis": paginator.ELLIPSIS,
        "pagination_query": pagination_params.urlencode(),

        "monthly_review": monthly_review,
        "auto_review_period": f"{nam:04d}-{thang:02d}" if monthly_review else "",
        "review_co_so": review_co_so,

        "tu_khoa": tu_khoa,

        "trang_thai": trang_thai,

        "tong_hoa_don": tong_hoa_don,

        "so_hoa_don_chua_thanh_toan":
            so_hoa_don_chua_thanh_toan,

        "so_hoa_don_da_thanh_toan":
            so_hoa_don_da_thanh_toan,

        "so_hoa_don_qua_han":
            so_hoa_don_qua_han,
        "so_hoa_don_cho_xac_nhan":
            so_hoa_don_cho_xac_nhan,
    }

    return render(
        request,
        "core/quan_ly_hoa_don.html",
        context
    )


TRANG_THAI_CONG_NO = (
    "chua_thanh_toan",
    "cho_xac_nhan",
    "qua_han",
)

NHOM_TUOI_CONG_NO = (
    "chua_den_han",
    "qua_han_1_7",
    "qua_han_8_30",
    "qua_han_31_plus",
)


def _loc_nhom_tuoi_cong_no(queryset, nhom_tuoi, hom_nay):
    """Áp dụng một nhóm tuổi nợ với các biên ngày không giao nhau."""
    if nhom_tuoi == "chua_den_han":
        return queryset.filter(han_thanh_toan__gte=hom_nay)
    if nhom_tuoi == "qua_han_1_7":
        return queryset.filter(
            han_thanh_toan__gte=hom_nay - timedelta(days=7),
            han_thanh_toan__lt=hom_nay,
        )
    if nhom_tuoi == "qua_han_8_30":
        return queryset.filter(
            han_thanh_toan__gte=hom_nay - timedelta(days=30),
            han_thanh_toan__lte=hom_nay - timedelta(days=8),
        )
    if nhom_tuoi == "qua_han_31_plus":
        return queryset.filter(
            han_thanh_toan__lte=hom_nay - timedelta(days=31)
        )
    return queryset


def _tong_cong_no(queryset, money_field):
    return queryset.aggregate(
        tong=Coalesce(
            Sum("so_tien_con_no"),
            Value(Decimal("0")),
            output_field=money_field,
        )
    )["tong"]


def _csv_an_toan(value):
    """Ngăn dữ liệu do người dùng nhập trở thành công thức bảng tính."""
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def _parse_ngay_bao_cao(value):
    """Nhận ngày ISO từ form và ngày hiển thị theo định dạng Việt Nam."""
    parsed_date = parse_date(value)
    if parsed_date:
        return parsed_date

    try:
        return datetime.strptime(value, "%d/%m/%Y").date()
    except (TypeError, ValueError):
        return None


def _khoang_thoi_gian_bao_cao(ngay_bat_dau, ngay_ket_thuc):
    """Trả về cận thời gian theo múi giờ dự án, không dùng CONVERT_TZ của DB."""
    bat_dau = timezone.make_aware(datetime.combine(ngay_bat_dau, time.min))
    ket_thuc = timezone.make_aware(
        datetime.combine(ngay_ket_thuc + timedelta(days=1), time.min)
    )
    return bat_dau, ket_thuc


def _nhom_ky_bao_cao(ngay, che_do):
    if che_do == "thang":
        return ngay.replace(day=1)
    if che_do == "nam":
        return ngay.replace(month=1, day=1)
    return ngay


def _nhan_ky_bao_cao(ngay, che_do):
    if che_do == "thang":
        return ngay.strftime("%m/%Y")
    if che_do == "nam":
        return str(ngay.year)
    return ngay.strftime("%d/%m")


def _ty_le_thu(tong_da_thu, tong_phai_thu):
    if not tong_phai_thu:
        return None
    return (tong_da_thu / tong_phai_thu) * Decimal("100")


def _du_lieu_bao_cao_doanh_thu(request):
    """Tạo một nguồn dữ liệu dùng chung cho trang báo cáo và tệp CSV."""
    hom_nay = timezone.localdate()
    ngay_bat_dau_raw = request.GET.get("tu_ngay", "").strip()
    ngay_ket_thuc_raw = request.GET.get("den_ngay", "").strip()
    ngay_bat_dau = _parse_ngay_bao_cao(ngay_bat_dau_raw)
    ngay_ket_thuc = _parse_ngay_bao_cao(ngay_ket_thuc_raw)
    if not ngay_bat_dau:
        ngay_bat_dau = hom_nay.replace(day=1)
    if not ngay_ket_thuc:
        ngay_ket_thuc = hom_nay
    if ngay_bat_dau > ngay_ket_thuc:
        ngay_bat_dau, ngay_ket_thuc = ngay_ket_thuc, ngay_bat_dau
    thoi_diem_bat_dau, thoi_diem_ket_thuc = _khoang_thoi_gian_bao_cao(
        ngay_bat_dau,
        ngay_ket_thuc,
    )

    co_so = request.GET.get("co_so", "").strip()
    if not co_so.isdecimal():
        co_so = ""
    che_do = request.GET.get("che_do", "ngay").strip()
    if che_do not in ("ngay", "thang", "nam"):
        che_do = "ngay"

    money_field = DecimalField(max_digits=14, decimal_places=0)
    co_so_list = list(CoSo.objects.order_by("ten_co_so", "id"))
    facility_rows_by_id = {
        item.pk: {
            "ten_co_so": item.ten_co_so,
            "da_thu": Decimal("0"),
            "chua_thu": Decimal("0"),
            "hoa_don_ids": set(),
            "tong_hoa_don_phat_hanh": Decimal("0"),
            "da_thu_theo_hoa_don_phat_hanh": Decimal("0"),
        }
        for item in co_so_list
    }
    period_rows_by_date = {}

    def lay_dong_ky(ngay):
        key = _nhom_ky_bao_cao(ngay, che_do)
        return period_rows_by_date.setdefault(key, {
            "ky": _nhan_ky_bao_cao(key, che_do),
            "da_thu": Decimal("0"),
            "chua_thu": Decimal("0"),
            "hoa_don_ids": set(),
        })

    receipts = (
        LichSuThanhToan.objects
        .filter(da_vo_hieu=False)
        .filter(
            Q(
                thoi_diem__gte=thoi_diem_bat_dau,
                thoi_diem__lt=thoi_diem_ket_thuc,
            )
            | Q(
                thoi_diem_thuc_nhan__gte=thoi_diem_bat_dau,
                thoi_diem_thuc_nhan__lt=thoi_diem_ket_thuc,
            )
        )
        .select_related("hoa_don__hop_dong__dat_phong__phong__co_so")
        .order_by("thoi_diem", "pk")
    )
    # A receipt may carry a later explicit acknowledgement timestamp.  Filter
    # in Python so legacy rows (where it is null) still use their logged time.
    receipt_rows = []
    for receipt in receipts.iterator():
        recorded_at = receipt.thoi_diem_thuc_nhan or receipt.thoi_diem
        recorded_date = timezone.localtime(recorded_at).date()
        if not ngay_bat_dau <= recorded_date <= ngay_ket_thuc:
            continue
        if co_so and receipt.hoa_don.hop_dong.dat_phong.phong.co_so_id != int(co_so):
            continue
        receipt_rows.append((receipt, recorded_date))

    total_received = sum((item.so_tien for item, _ in receipt_rows), Decimal("0"))
    paid_invoice_count = len({item.hoa_don_id for item, _ in receipt_rows})
    buckets = {}
    for receipt, recorded_date in receipt_rows:
        bucket_date = _nhom_ky_bao_cao(recorded_date, che_do)
        buckets[bucket_date] = buckets.get(bucket_date, Decimal("0")) + receipt.so_tien
        co_so_id = receipt.hoa_don.hop_dong.dat_phong.phong.co_so_id
        facility_row = facility_rows_by_id.get(co_so_id)
        if facility_row:
            facility_row["da_thu"] += receipt.so_tien
            facility_row["hoa_don_ids"].add(receipt.hoa_don_id)
        period_row = lay_dong_ky(recorded_date)
        period_row["da_thu"] += receipt.so_tien
        period_row["hoa_don_ids"].add(receipt.hoa_don_id)

    total_expression = ExpressionWrapper(
        F("tien_phong") + F("tien_dien") + F("tien_nuoc")
        + F("tien_dich_vu") + F("phi_khac"),
        output_field=money_field,
    )
    actual_receipts = LichSuThanhToan.objects.filter(
        hoa_don=OuterRef("pk"), da_vo_hieu=False,
    ).values("hoa_don").annotate(total=Sum("so_tien")).values("total")[:1]
    applied_credit = DuThuaThanhToanHoaDon.objects.filter(
        hoa_don_nhan=OuterRef("pk"),
        trang_thai="da_chuyen_ky_sau",
    ).values("hoa_don_nhan").annotate(
        total=Sum("so_tien")
    ).values("total")[:1]

    deposit_offset = BuTruCongNoBangCoc.objects.filter(
        hoa_don=OuterRef("pk"),
    ).values("hoa_don").annotate(
        total=Sum("so_tien")
    ).values("total")[:1]

    unpaid_amount = ExpressionWrapper(
        total_expression
        - Coalesce(Subquery(actual_receipts, output_field=money_field), Value(Decimal("0")), output_field=money_field)
        - Coalesce(Subquery(applied_credit, output_field=money_field), Value(Decimal("0")), output_field=money_field)
        - Coalesce(Subquery(deposit_offset, output_field=money_field), Value(Decimal("0")), output_field=money_field),
        output_field=money_field,
    )
    invoices = HoaDon.objects.filter(
        ngay_phat_hanh__gte=thoi_diem_bat_dau,
        ngay_phat_hanh__lt=thoi_diem_ket_thuc,
    ).exclude(trang_thai__in=("draft", "huy")).annotate(so_tien_chua_thu=unpaid_amount)
    if co_so:
        invoices = invoices.filter(hop_dong__dat_phong__phong__co_so_id=int(co_so))
    invoices = invoices.select_related("hop_dong__dat_phong__phong__co_so")

    total_unpaid = Decimal("0")
    total_issued = Decimal("0")
    total_collected_for_issued = Decimal("0")
    for invoice in invoices:
        facility_row = facility_rows_by_id.get(invoice.hop_dong.dat_phong.phong.co_so_id)
        invoice_total = invoice.tong_tien
        invoice_balance = max(invoice.so_tien_chua_thu, Decimal("0"))
        invoice_collected = min(invoice_total - invoice_balance, invoice_total)
        total_issued += invoice_total
        total_collected_for_issued += invoice_collected
        total_unpaid += invoice_balance

        if facility_row:
            facility_row["chua_thu"] += invoice_balance
            facility_row["hoa_don_ids"].add(invoice.pk)
            facility_row["tong_hoa_don_phat_hanh"] += invoice_total
            facility_row["da_thu_theo_hoa_don_phat_hanh"] += invoice_collected

        issue_date = timezone.localtime(invoice.ngay_phat_hanh).date()
        period_row = lay_dong_ky(issue_date)
        period_row["chua_thu"] += invoice_balance
        period_row["hoa_don_ids"].add(invoice.pk)

    chart_data = [
        {"label": _nhan_ky_bao_cao(key, che_do), "value": int(value)}
        for key, value in sorted(buckets.items())
    ]

    facility_rows = []
    for facility_row in facility_rows_by_id.values():
        facility_row["so_hoa_don"] = len(facility_row.pop("hoa_don_ids"))
        facility_row["ty_le_thu"] = _ty_le_thu(
            facility_row.pop("da_thu_theo_hoa_don_phat_hanh"),
            facility_row.pop("tong_hoa_don_phat_hanh"),
        )
        facility_rows.append(facility_row)
    total_related_invoice_count = sum(
        row["so_hoa_don"] for row in facility_rows
    )

    period_rows = []
    for period_key in sorted(period_rows_by_date, reverse=True):
        period_row = period_rows_by_date[period_key]
        period_row["so_hoa_don"] = len(period_row.pop("hoa_don_ids"))
        period_rows.append(period_row)

    return {
        "co_so_list": co_so_list,
        "co_so": co_so,
        "che_do": che_do,
        "tu_ngay": ngay_bat_dau.isoformat(),
        "den_ngay": ngay_ket_thuc.isoformat(),
        "tong_da_thu": total_received,
        "tong_chua_thu": total_unpaid,
        "so_hoa_don_da_thanh_toan": paid_invoice_count,
        "tong_hoa_don_lien_quan": total_related_invoice_count,
        "ty_le_thu": _ty_le_thu(total_collected_for_issued, total_issued),
        "co_ty_le_thu": bool(total_issued),
        "chart_data": chart_data,
        "co_du_lieu_bieu_do": bool(chart_data),
        "facility_rows": facility_rows,
        "period_rows": period_rows,
        "co_du_lieu_bang": bool(facility_rows or period_rows),
        "export_query": request.GET.urlencode(),
    }


@require_GET
def bao_cao_doanh_thu(request):
    """Báo cáo thu tiền thực tế và công nợ trong phạm vi hóa đơn đã phát hành."""
    if not request.user.is_authenticated:
        return redirect("dang_nhap")
    if not la_admin(request):
        return redirect("tai_khoan")

    return render(
        request,
        "core/bao_cao_doanh_thu.html",
        _du_lieu_bao_cao_doanh_thu(request),
    )


@require_GET
def xuat_bao_cao_doanh_thu(request):
    """Xuất CSV UTF-8 BOM cho Excel với đúng bộ lọc của báo cáo."""
    if not request.user.is_authenticated:
        return redirect("dang_nhap")
    if not la_admin(request):
        return redirect("tai_khoan")

    report = _du_lieu_bao_cao_doanh_thu(request)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="bao-cao-doanh-thu.csv"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(["BÁO CÁO DOANH THU NDT MOTEL"])
    writer.writerow([
        "Phạm vi",
        f"{report['tu_ngay']} đến {report['den_ngay']}",
    ])
    writer.writerow([])
    writer.writerow(["Chỉ số", "Giá trị"])
    writer.writerow(["Tổng đã thu (VNĐ)", report["tong_da_thu"]])
    writer.writerow(["Tổng chưa thu (VNĐ)", report["tong_chua_thu"]])
    writer.writerow(["Hóa đơn có phát sinh thu", report["so_hoa_don_da_thanh_toan"]])
    writer.writerow([
        "Tỷ lệ thu hóa đơn phát hành (%)",
        "" if report["ty_le_thu"] is None else f"{report['ty_le_thu']:.2f}",
    ])
    writer.writerow([])
    writer.writerow(["Kỳ", "Đã thu (VNĐ)", "Chưa thu (VNĐ)", "Số hóa đơn liên quan"])
    for row in report["period_rows"]:
        writer.writerow([row["ky"], row["da_thu"], row["chua_thu"], row["so_hoa_don"]])
    writer.writerow([])
    writer.writerow(["Cơ sở", "Đã thu (VNĐ)", "Chưa thu (VNĐ)", "Số hóa đơn liên quan", "Tỷ lệ thu (%)"])
    for row in report["facility_rows"]:
        writer.writerow([
            row["ten_co_so"],
            row["da_thu"],
            row["chua_thu"],
            row["so_hoa_don"],
            "" if row["ty_le_thu"] is None else f"{row['ty_le_thu']:.2f}",
        ])
    return response


@require_GET
def bao_cao_cong_no(request):
    """Báo cáo tuổi nợ chỉ đọc dành cho quản trị viên."""
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    hom_nay = timezone.localdate()
    money_field = DecimalField(max_digits=14, decimal_places=0)
    actual_receipts = LichSuThanhToan.objects.filter(
        hoa_don=OuterRef("pk"), da_vo_hieu=False,
    ).values("hoa_don").annotate(total=Sum("so_tien")).values("total")[:1]
    applied_credit = DuThuaThanhToanHoaDon.objects.filter(
        hoa_don_nhan=OuterRef("pk"), trang_thai="da_chuyen_ky_sau",
    ).values("hoa_don_nhan").annotate(total=Sum("so_tien")).values("total")[:1]
    deposit_offset = BuTruCongNoBangCoc.objects.filter(
        hoa_don=OuterRef("pk"),
    ).values("hoa_don").annotate(total=Sum("so_tien")).values("total")[:1]
    actual_receipts_expression = Coalesce(
        Subquery(actual_receipts, output_field=money_field),
        Value(Decimal("0")),
        output_field=money_field,
    )

    cong_no = (
        HoaDon.objects
        .filter(trang_thai__in=TRANG_THAI_CONG_NO)
        .select_related(
            "hop_dong",
            "hop_dong__dat_phong",
            "hop_dong__dat_phong__nguoi_thue",
            "hop_dong__dat_phong__phong",
            "hop_dong__dat_phong__phong__co_so",
        )
        .annotate(
            so_tien_da_thu=actual_receipts_expression,
        )
    )

    tu_khoa = request.GET.get("q", "").strip()
    co_so = request.GET.get("co_so", "").strip()
    trang_thai = request.GET.get("trang_thai", "").strip()
    nhom_tuoi = request.GET.get("nhom_tuoi", "").strip()
    tu_han_raw = request.GET.get("tu_han", "").strip()
    den_han_raw = request.GET.get("den_han", "").strip()
    tu_han = parse_date(tu_han_raw)
    den_han = parse_date(den_han_raw)

    if tu_khoa:
        cong_no = cong_no.filter(
            Q(hop_dong__so_hop_dong__icontains=tu_khoa)
            | Q(nguoi_chiu_trach_nhiem__ho_ten__icontains=tu_khoa)
            | Q(hop_dong__dat_phong__phong__so_phong__icontains=tu_khoa)
        )
    if co_so.isdecimal():
        cong_no = cong_no.filter(
            hop_dong__dat_phong__phong__co_so_id=int(co_so)
        )
    else:
        co_so = ""
    if trang_thai in TRANG_THAI_CONG_NO:
        cong_no = cong_no.filter(trang_thai=trang_thai)
    else:
        trang_thai = ""
    if tu_han:
        cong_no = cong_no.filter(han_thanh_toan__gte=tu_han)
    else:
        tu_han_raw = ""
    if den_han:
        cong_no = cong_no.filter(han_thanh_toan__lte=den_han)
    else:
        den_han_raw = ""

    # Các thẻ thống kê cùng một scope nghiệp vụ, trước khi chọn nhóm tuổi.
    scope = list(cong_no.order_by("han_thanh_toan", "id"))
    for item in scope:
        item.so_tien_con_no = item.con_no
    scope = [item for item in scope if item.so_tien_con_no > 0]
    nhom_queryset = {
        code: [
            item for item in scope
            if (
                (code == "chua_den_han" and item.han_thanh_toan >= hom_nay)
                or (
                    code == "qua_han_1_7"
                    and hom_nay - timedelta(days=7) <= item.han_thanh_toan < hom_nay
                )
                or (
                    code == "qua_han_8_30"
                    and hom_nay - timedelta(days=30)
                    <= item.han_thanh_toan
                    <= hom_nay - timedelta(days=8)
                )
                or (
                    code == "qua_han_31_plus"
                    and item.han_thanh_toan <= hom_nay - timedelta(days=31)
                )
            )
        ]
        for code in NHOM_TUOI_CONG_NO
    }
    thong_ke = {
        "tong_so": len(scope),
        "tong_tien": sum(
            (item.so_tien_con_no for item in scope), Decimal("0")
        ),
    }
    for code, queryset in nhom_queryset.items():
        thong_ke[code] = {
            "so_luong": len(queryset),
            "tong_tien": sum(
                (item.so_tien_con_no for item in queryset), Decimal("0")
            ),
        }

    if nhom_tuoi in NHOM_TUOI_CONG_NO:
        cong_no = nhom_queryset[nhom_tuoi]
    else:
        nhom_tuoi = ""
        cong_no = scope

    if request.GET.get("xuat") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = (
            f'attachment; filename="bao-cao-cong-no-{hom_nay.isoformat()}.csv"'
        )
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow([
            "Mã hóa đơn", "Kỳ", "Hạn thanh toán", "Số ngày quá hạn",
            "Người thuê", "Hợp đồng", "Cơ sở", "Phòng",
            "Trạng thái", "Số tiền còn nợ (VND)",
        ])
        for item in cong_no:
            so_ngay_qua_han = max((hom_nay - item.han_thanh_toan).days, 0)
            writer.writerow([
                f"HD-{item.pk}",
                f"{item.thang:02d}/{item.nam}",
                item.han_thanh_toan.isoformat(),
                so_ngay_qua_han,
                _csv_an_toan(item.nguoi_chiu_trach_nhiem.ho_ten),
                _csv_an_toan(item.hop_dong.so_hop_dong),
                _csv_an_toan(item.hop_dong.dat_phong.phong.co_so.ten_co_so),
                _csv_an_toan(item.hop_dong.dat_phong.phong.so_phong),
                item.get_trang_thai_display(),
                item.so_tien_con_no,
            ])
        return response

    page_obj = Paginator(cong_no, 20).get_page(request.GET.get("page"))
    for item in page_obj.object_list:
        item.so_ngay_qua_han = max((hom_nay - item.han_thanh_toan).days, 0)

    pagination_params = request.GET.copy()
    pagination_params.pop("page", None)
    pagination_params.pop("xuat", None)
    export_params = pagination_params.copy()
    export_params["xuat"] = "csv"

    return render(request, "core/bao_cao_cong_no.html", {
        "page_obj": page_obj,
        "hoa_don": page_obj.object_list,
        "co_so_list": CoSo.objects.order_by("ten_co_so", "id"),
        "tu_khoa": tu_khoa,
        "co_so": co_so,
        "trang_thai": trang_thai,
        "nhom_tuoi": nhom_tuoi,
        "tu_han": tu_han_raw,
        "den_han": den_han_raw,
        "thong_ke": thong_ke,
        "hom_nay": hom_nay,
        "query_string": pagination_params.urlencode(),
        "export_query": export_params.urlencode(),
        "co_bo_loc": bool(tu_khoa or co_so or trang_thai or nhom_tuoi or tu_han_raw or den_han_raw),
    })


TRANG_THAI_HOP_DONG_CHOT_CHI_SO = (
    "dang_hieu_luc",
    "sap_het_han",
)

def _pham_vi_ky_hoa_don(thang, nam):
    ngay_dau = date(nam, thang, 1)
    ngay_cuoi = date(nam, thang, calendar.monthrange(nam, thang)[1])
    return ngay_dau, ngay_cuoi


def _doc_ky_hoa_don(request):
    hom_nay = timezone.localdate()
    thang_raw = request.POST.get("thang") if request.method == "POST" else request.GET.get("thang")
    nam_raw = request.POST.get("nam") if request.method == "POST" else request.GET.get("nam")
    if request.method == "POST" and (not thang_raw or not nam_raw):
        raise ValueError("POST lập hóa đơn phải có đầy đủ tháng và năm.")
    try:
        thang = int((thang_raw or hom_nay.month))
        nam = int((nam_raw or hom_nay.year))
    except (TypeError, ValueError):
        raise ValueError("Tháng và năm lập hóa đơn phải là số hợp lệ.")
    if not 1 <= thang <= 12 or not 2000 <= nam <= 2100:
        raise ValueError("Kỳ lập hóa đơn không hợp lệ.")
    return thang, nam


def _hop_dong_cho_chot_chi_so(thang, nam, co_so_id):
    ky_truoc = Q(nam__lt=nam) | Q(nam=nam, thang__lt=thang)
    ky_sau = Q(nam__gt=nam) | Q(nam=nam, thang__gt=thang)
    hoa_don_truoc = (
        HoaDon.objects
        .filter(hop_dong=OuterRef("pk"))
        .filter(ky_truoc)
        .order_by("-nam", "-thang", "-id")
    )
    ngay_dau, ngay_cuoi = _pham_vi_ky_hoa_don(thang, nam)
    return (
        HopDong.objects
        .filter(
            dat_phong__phong__co_so_id=co_so_id,
            trang_thai__in=TRANG_THAI_HOP_DONG_CHOT_CHI_SO,
            ngay_bat_dau__lte=ngay_cuoi,
            ngay_ket_thuc__gte=ngay_dau,
        )
        .select_related(
            "dat_phong__nguoi_thue",
            "dat_phong__phong",
            "dat_phong__phong__co_so",
        )
        .annotate(
            da_co_hoa_don=Exists(
                HoaDon.objects.filter(
                    hop_dong=OuterRef("pk"),
                    thang=thang,
                    nam=nam,
                )
            ),
            co_hoa_don_sau=Exists(
                HoaDon.objects
                .filter(hop_dong=OuterRef("pk"))
                .filter(ky_sau)
            ),
            chi_so_dien_cu_goi_y=Subquery(
                hoa_don_truoc.values("chi_so_dien_moi")[:1],
                output_field=DecimalField(max_digits=12, decimal_places=0),
            ),
        )
        .order_by(
            "dat_phong__phong__co_so__ten_co_so",
            "dat_phong__phong__so_phong",
            "id",
        )
    )


def _gan_du_lieu_chot_chi_so(hop_dongs, request, thang, nam):
    selected = set(request.POST.getlist("hop_dong_ids")) if request.method == "POST" else set()
    for hop_dong in hop_dongs:
        coverage = invoice_coverage(hop_dong, nam, thang)
        period_start, _ = billing_period(nam, thang)
        phong = hop_dong.dat_phong.phong
        hop_dong.han_thanh_toan_du_kien = due_date_for_period(hop_dong, period_start)
        hop_dong.ky_tinh_tu = coverage["start"] if coverage else None
        hop_dong.ky_tinh_den = coverage["end"] if coverage else None
        hop_dong.so_ngay_tinh = coverage["days"] if coverage else 0
        hop_dong.tong_so_ngay_ky = coverage["period_days"] if coverage else 0
        hop_dong.la_ky_mot_phan = bool(coverage and coverage["days"] != coverage["period_days"])
        hop_dong.tien_phong_du_kien = (
            prorated_monthly_rent(hop_dong.tien_thue_thang, coverage)
            if coverage else Decimal("0")
        )
        hop_dong.kwh_dien_du_kien = None
        hop_dong.don_gia_dien_du_kien = None
        hop_dong.tien_dien_du_kien = None
        hop_dong.so_nguoi_tinh_nuoc_du_kien = None
        hop_dong.don_gia_nuoc_du_kien = None
        hop_dong.tien_nuoc_du_kien = Decimal("0")
        hop_dong.tien_dich_vu_du_kien = phong.phi_dich_vu
        electricity_error = ""
        if coverage:
            try:
                invoice_plan = lap_ke_hoach_hoa_don_thang(
                    contract=hop_dong,
                    year=nam,
                    month=thang,
                    previous_reading=hop_dong.chi_so_dien_cu_goi_y,
                    current_reading="",
                )
            except ValidationError as error:
                electricity_error = "; ".join(error.messages)
            else:
                hop_dong.kwh_dien_du_kien = invoice_plan.kwh_tinh_tien
                hop_dong.don_gia_dien_du_kien = invoice_plan.don_gia_dien
                hop_dong.tien_dien_du_kien = invoice_plan.tien_dien
                hop_dong.so_nguoi_tinh_nuoc_du_kien = invoice_plan.so_nguoi_tinh_nuoc
                hop_dong.don_gia_nuoc_du_kien = invoice_plan.don_gia_nuoc
                hop_dong.tien_nuoc_du_kien = invoice_plan.tien_nuoc
                hop_dong.tien_dich_vu_du_kien = invoice_plan.tien_dich_vu
        hop_dong.tong_phi_co_dinh = (
            hop_dong.tien_phong_du_kien
            + (hop_dong.tien_dien_du_kien or Decimal("0"))
            + hop_dong.tien_nuoc_du_kien
            + hop_dong.tien_dich_vu_du_kien
        )
        hop_dong.ly_do_can_xu_ly = ""
        if coverage is None:
            hop_dong.ly_do_can_xu_ly = "Hợp đồng không giao với kỳ hóa đơn."
        elif hop_dong.co_hoa_don_sau:
            hop_dong.ly_do_can_xu_ly = "Đã có hóa đơn của kỳ sau."
        elif hop_dong.da_co_hoa_don:
            hop_dong.ly_do_can_xu_ly = "Đã có hóa đơn kỳ này."
        elif electricity_error:
            hop_dong.ly_do_can_xu_ly = electricity_error
        hop_dong.co_the_chot = (
            not hop_dong.da_co_hoa_don
            and not hop_dong.co_hoa_don_sau
            and coverage is not None
            and not electricity_error
        )
        hop_dong.da_chon = str(hop_dong.pk) in selected
    return hop_dongs


def _hop_dong_ids_duoc_chon(request):
    raw_ids = request.POST.getlist("hop_dong_ids")
    if not raw_ids:
        raise ValueError("Vui lòng chọn ít nhất một hợp đồng.")
    try:
        ids = sorted({int(value) for value in raw_ids})
    except (TypeError, ValueError):
        raise ValueError("Danh sách hợp đồng được chọn không hợp lệ.")
    if len(ids) > 100:
        raise ValueError("Mỗi lượt chỉ được chọn tối đa 100 hợp đồng.")
    return ids


def _lap_ke_hoach_hoa_don_thang(
    hop_dongs, *, thang, nam, co_so, readings=None, khoa_hoa_don=False,
):
    """Recalculate selected monthly invoices; this function never writes data."""
    ngay_dau, ngay_cuoi = _pham_vi_ky_hoa_don(thang, nam)
    ke_hoach, bi_chan = [], []
    for hop_dong in hop_dongs:
        phong = hop_dong.dat_phong.phong
        ly_do = ""
        if hop_dong.trang_thai not in TRANG_THAI_HOP_DONG_CHOT_CHI_SO:
            ly_do = "Hợp đồng không còn ở trạng thái được lập hóa đơn."
        elif phong.co_so_id != co_so.pk:
            ly_do = "Hợp đồng không thuộc cơ sở đã chọn."
        coverage = invoice_coverage(hop_dong, nam, thang)
        if not ly_do and coverage is None:
            ly_do = "Hợp đồng không giao với kỳ hóa đơn."
        hoa_don = HoaDon.objects.filter(hop_dong=hop_dong).order_by("-nam", "-thang", "-id")
        if khoa_hoa_don:
            hoa_don = hoa_don.select_for_update()
        hoa_don = list(hoa_don)
        if not ly_do and any(item.thang == thang and item.nam == nam for item in hoa_don):
            ly_do = "Đã có hóa đơn kỳ này."
        elif not ly_do and any((item.nam, item.thang) > (nam, thang) for item in hoa_don):
            ly_do = "Đã có hóa đơn của kỳ sau."

        if ly_do:
            bi_chan.append({"hop_dong": hop_dong, "ly_do": ly_do})
            continue

        chi_so_dien_cu_snapshot = next(
            (
                item.chi_so_dien_moi
                for item in hoa_don
                if (item.nam, item.thang) < (nam, thang)
                and item.chi_so_dien_moi is not None
            ),
            None,
        )
        reading = (readings or {}).get(hop_dong.pk, {})
        chi_so_dien_cu_nhap = reading.get("previous", "")
        chi_so_dien_moi_nhap = reading.get("current", "")
        if (
            chi_so_dien_cu_snapshot is not None
            and chi_so_dien_cu_nhap not in (None, "")
        ):
            try:
                chi_so_dien_cu_da_nhap = parse_localized_whole_number(
                    chi_so_dien_cu_nhap, label="Chỉ số điện cũ",
                )
            except ValueError as error:
                bi_chan.append({"hop_dong": hop_dong, "ly_do": str(error)})
                continue
            if chi_so_dien_cu_da_nhap != chi_so_dien_cu_snapshot:
                bi_chan.append({
                    "hop_dong": hop_dong,
                    "ly_do": "Chỉ số cũ không khớp snapshot hóa đơn gần nhất.",
                })
                continue
        chi_so_dien_cu = (
            chi_so_dien_cu_snapshot
            if chi_so_dien_cu_snapshot is not None
            else chi_so_dien_cu_nhap
        )
        try:
            invoice_plan = lap_ke_hoach_hoa_don_thang(
                contract=hop_dong,
                year=nam,
                month=thang,
                previous_reading=chi_so_dien_cu,
                current_reading=chi_so_dien_moi_nhap,
            )
        except ValidationError as error:
            bi_chan.append({"hop_dong": hop_dong, "ly_do": "; ".join(error.messages)})
            continue
        ke_hoach.append({
            "hop_dong": hop_dong,
            "ky_tinh_tu": invoice_plan.ky_tinh_tu,
            "ky_tinh_den": invoice_plan.ky_tinh_den,
            "so_ngay_tinh": invoice_plan.so_ngay_tinh,
            "tong_so_ngay_ky": invoice_plan.tong_so_ngay_ky,
            "la_ky_mot_phan": invoice_plan.so_ngay_tinh != invoice_plan.tong_so_ngay_ky,
            "tien_phong": invoice_plan.tien_phong,
            "tien_dien": invoice_plan.tien_dien,
            "chi_so_dien_cu": invoice_plan.chi_so_dien_cu,
            "chi_so_dien_moi": invoice_plan.chi_so_dien_moi,
            "don_gia_dien": invoice_plan.don_gia_dien,
            "nguon_dien": invoice_plan.nguon_dien,
            "kwh_dien": invoice_plan.kwh_tinh_tien,
            "tien_nuoc": invoice_plan.tien_nuoc,
            "so_nguoi_tinh_nuoc": invoice_plan.so_nguoi_tinh_nuoc,
            "don_gia_nuoc": invoice_plan.don_gia_nuoc,
            "tien_dich_vu": invoice_plan.tien_dich_vu,
            "tong_tien": invoice_plan.tong_tien,
            "han_thanh_toan": invoice_plan.han_thanh_toan,
        })
    return ke_hoach, bi_chan


def _doc_chi_so_dien_post(request, hop_dong_ids):
    """Read per-contract meter values; other electricity modes ignore them."""
    return {
        hop_dong_id: {
            "previous": request.POST.get(f"chi_so_cu_{hop_dong_id}", ""),
            "current": request.POST.get(f"chi_so_moi_{hop_dong_id}", ""),
        }
        for hop_dong_id in hop_dong_ids
    }


def _tao_draft_tu_ke_hoach(*, request, thang, nam, ke_hoach):
    hoa_don_da_tao = []
    for item in ke_hoach:
        hop_dong = item["hop_dong"]
        phong = hop_dong.dat_phong.phong
        hoa_don = HoaDon.objects.create(
            hop_dong=hop_dong, thang=thang, nam=nam,
            nguoi_chiu_trach_nhiem=nguoi_chiu_trach_nhiem_ky(
                hop_dong, date(nam, thang, 1),
            ),
            tien_phong=item["tien_phong"],
            tien_dien=item["tien_dien"], tien_nuoc=item["tien_nuoc"],
            chi_so_dien_cu=item["chi_so_dien_cu"],
            chi_so_dien_moi=item["chi_so_dien_moi"],
            don_gia_dien=item["don_gia_dien"],
            nguon_dien=item["nguon_dien"],
            kwh_tinh_tien=item["kwh_dien"],
            so_nguoi_tinh_nuoc=item["so_nguoi_tinh_nuoc"],
            don_gia_nuoc=item["don_gia_nuoc"],
            tien_dich_vu=item["tien_dich_vu"], phi_khac=0,
            chi_tiet_phi=(
                f"Lập hóa đơn tiền phòng {item['ky_tinh_tu']:%d/%m/%Y}-"
                f"{item['ky_tinh_den']:%d/%m/%Y} "
                f"({item['so_ngay_tinh']}/{item['tong_so_ngay_ky']} ngày)"
            ),
            han_thanh_toan=item["han_thanh_toan"], trang_thai="draft",
            nguoi_lap=request.user,
        )
        ghi_nhat_ky(
            request=request, hanh_dong="Tạo hàng loạt", module="Hóa đơn",
            doi_tuong="HoaDon", doi_tuong_id=hoa_don.pk,
            tieu_de=f"Lập hóa đơn {thang}/{nam}",
            noi_dung=f"Admin {request.user.username} lập hóa đơn cho hợp đồng {hop_dong.so_hop_dong}, phòng {phong.so_phong}.",
            du_lieu_cu={},
            du_lieu_moi={"hoa_don_id": hoa_don.pk, "so_hop_dong": hop_dong.so_hop_dong,
                           "thang": thang, "nam": nam, "tien_dien": str(item["tien_dien"]),
                           "tien_nuoc": str(item["tien_nuoc"]), "tien_dich_vu": str(item["tien_dich_vu"]),
                           "tong_tien": str(item["tong_tien"]), "han_thanh_toan": str(item["han_thanh_toan"])},
        )
        hoa_don_da_tao.append(hoa_don)
    return hoa_don_da_tao


@require_http_methods(["GET", "POST"])
def chot_chi_so_dien_hang_loat(request):
    """Compatibility URL: no independent invoice creation."""
    from core.views_hoa_don_tu_dong import redirect_legacy_monthly
    return redirect_legacy_monthly(request)


def chi_tiet_hoa_don(request, id):
    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    # ---------------------------------------------------------
    # LẤY HÓA ĐƠN
    # ---------------------------------------------------------

    hoa_don = get_object_or_404(
        HoaDon.objects.select_related(
            "hop_dong",
            "hop_dong__dat_phong",
            "hop_dong__dat_phong__nguoi_thue",
            "hop_dong__dat_phong__phong",
            "hop_dong__dat_phong__phong__co_so",
        ),
        id=id
    )
    thanh_toan_demo = hoa_don.thanh_toan_demo.select_related("nguoi_thue").all()
    thousand_test_result = hoa_don.chung_tu_thanh_toan.filter(
        trang_thai="da_chap_nhan", nguon_chap_nhan="ocr_thousand_test",
    ).order_by("-thoi_diem_ocr", "-pk").first()

    # ---------------------------------------------------------
    # TÍNH TỔNG TIỀN
    # ---------------------------------------------------------

    hoa_don.tong_tien_hien_thi = (
        hoa_don.tien_phong
        + hoa_don.tien_dien
        + hoa_don.tien_nuoc
        + hoa_don.tien_dich_vu
        + hoa_don.phi_khac
    )

    # ---------------------------------------------------------
    # LẤY LỊCH SỬ THANH TOÁN
    # ---------------------------------------------------------

    lich_su_thanh_toan = (
        LichSuThanhToan.objects
        .filter(
            hoa_don=hoa_don
        )
        .select_related(
            "nguoi_thuc_hien"
        )
        .order_by(
            "-thoi_diem"
        )
    )

    # ---------------------------------------------------------
    # TRẢ VỀ TRANG CHI TIẾT
    # ---------------------------------------------------------

    return render(
        request,
        "core/chi_tiet_hoa_don.html",
        {
            "hoa_don": hoa_don,
            "lich_su_thanh_toan": lich_su_thanh_toan,
            "draft_review": review_invoice_draft(hoa_don),
            "review_fingerprint": snapshot_fingerprint(hoa_don) if hoa_don.trang_thai == "draft" else "",
            "payment_attempts": hoa_don.chung_tu_thanh_toan.select_related(
                "nguoi_tai_len", "nguoi_xu_ly"
            ).order_by("-so_lan", "-pk"),
            "excesses": DuThuaThanhToanHoaDon.objects.filter(
                lich_su_thanh_toan__hoa_don=hoa_don
            ).select_related("hoa_don_nhan").order_by("-pk"),
            "carry_forward_candidates": HoaDon.objects.filter(
                nguoi_chiu_trach_nhiem=hoa_don.nguoi_chiu_trach_nhiem,
                trang_thai__in=("chua_thanh_toan", "qua_han"),
            ).exclude(pk=hoa_don.pk).select_related(
                "hop_dong__dat_phong__phong"
            ).order_by("nam", "thang", "pk"),
            "thanh_toan_demo": thanh_toan_demo,
            "thousand_test_result": thousand_test_result,
        }
    )


def tao_hoa_don(request):

    # =====================================================
    # KIỂM TRA ĐĂNG NHẬP / QUYỀN ADMIN
    # =====================================================

    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    # Legacy per-invoice entry used to publish immediately.  Preserve its URL
    # for old links, but force all new work through the monthly draft boundary.
    messages.info(request, "Lập hóa đơn đã chuyển sang quy trình theo kỳ: tạo bản nháp, kiểm tra và phát hành hàng loạt.")
    from core.views_hoa_don_tu_dong import redirect_legacy_monthly
    return redirect_legacy_monthly(request)

    # =====================================================
    # HÀM RENDER FORM
    # =====================================================

    def render_form():

        hop_dongs = (
            HopDong.objects
            .filter(
                trang_thai__in=[
                    "dang_hieu_luc",
                    "sap_het_han",
                ]
            )
            .select_related(
                "dat_phong__nguoi_thue",
                "dat_phong__phong",
                "dat_phong__phong__co_so",
            )
            .order_by("-ngay_bat_dau")
        )

        return render(
            request,
            "core/tao_hoa_don.html",
            {
                "hop_dongs": hop_dongs,
                "form_data": (
                    request.POST
                    if request.method == "POST"
                    else None
                ),
            }
        )

    # =====================================================
    # GET
    # =====================================================

    if request.method != "POST":
        return render_form()

    # =====================================================
    # POST
    # =====================================================

    try:

        # -------------------------------------------------
        # DỮ LIỆU ĐẦU VÀO
        # -------------------------------------------------

        hop_dong_id = request.POST.get(
            "hop_dong",
            ""
        ).strip()

        thang_raw = request.POST.get(
            "thang",
            ""
        ).strip()

        nam_raw = request.POST.get(
            "nam",
            ""
        ).strip()

        han_thanh_toan_raw = request.POST.get(
            "han_thanh_toan",
            ""
        ).strip()

        chi_tiet_phi = request.POST.get(
            "chi_tiet_phi",
            ""
        ).strip()

        ghi_chu = request.POST.get(
            "ghi_chu",
            ""
        ).strip()

        if (
            not hop_dong_id
            or not thang_raw
            or not nam_raw
            or not han_thanh_toan_raw
        ):
            messages.error(
                request,
                "Vui lòng nhập đầy đủ hợp đồng, tháng, năm và hạn thanh toán."
            )
            return render_form()

        # -------------------------------------------------
        # THÁNG / NĂM
        # -------------------------------------------------

        thang = int(thang_raw)
        nam = int(nam_raw)

        if thang < 1 or thang > 12:
            messages.error(
                request,
                "Tháng phải nằm trong khoảng từ 1 đến 12."
            )
            return render_form()

        if nam < 2000 or nam > 2100:
            messages.error(
                request,
                "Năm hóa đơn không hợp lệ."
            )
            return render_form()

        # -------------------------------------------------
        # HẠN THANH TOÁN
        # -------------------------------------------------

        han_thanh_toan = parse_date(
            han_thanh_toan_raw
        )

        if not han_thanh_toan:
            messages.error(
                request,
                "Vui lòng nhập hạn thanh toán hợp lệ."
            )
            return render_form()

        # -------------------------------------------------
        # CÁC KHOẢN TIỀN
        # -------------------------------------------------

        def parse_tien(field_name, mac_dinh="0"):

            raw = request.POST.get(
                field_name,
                ""
            ).strip()

            if raw == "":
                raw = str(mac_dinh or "0")

            return Decimal(raw)

        # =================================================
        # TRANSACTION
        # =================================================

        with transaction.atomic():

            # ---------------------------------------------
            # KHÓA HỢP ĐỒNG
            # ---------------------------------------------

            hop_dong = get_object_or_404(
                HopDong.objects
                .select_for_update()
                .select_related(
                    "dat_phong__nguoi_thue",
                    "dat_phong__phong",
                    "dat_phong__phong__co_so",
                ),
                id=hop_dong_id,
            )

            # ---------------------------------------------
            # CHỈ HỢP ĐỒNG ĐANG / SẮP HẾT HẠN
            # ---------------------------------------------

            if hop_dong.trang_thai not in [
                "dang_hieu_luc",
                "sap_het_han",
            ]:
                messages.error(
                    request,
                    "Chỉ có thể tạo hóa đơn cho hợp đồng đang có hiệu lực."
                )
                return render_form()

            nguoi_thue = (
                hop_dong
                .dat_phong
                .nguoi_thue
            )

            phong = (
                hop_dong
                .dat_phong
                .phong
            )

            # ---------------------------------------------
            # CHỐNG TRÙNG HÓA ĐƠN
            # ---------------------------------------------

            hoa_don_da_co = (
                HoaDon.objects
                .select_for_update()
                .filter(
                    hop_dong=hop_dong,
                    thang=thang,
                    nam=nam,
                )
                .exists()
            )

            if hoa_don_da_co:
                messages.error(
                    request,
                    (
                        f"Hợp đồng {hop_dong.so_hop_dong} "
                        f"đã có hóa đơn tháng {thang}/{nam}."
                    )
                )
                return render_form()

            # ---------------------------------------------
            # PARSE TIỀN
            # ---------------------------------------------

            tien_phong = parse_tien(
                "tien_phong",
                hop_dong.tien_thue_thang
            )

            (
                chi_so_dien_cu,
                chi_so_dien_moi,
                don_gia_dien,
                tien_dien,
            ) = calculate_electricity_charge(
                previous_reading=request.POST.get("chi_so_dien_cu", ""),
                current_reading=request.POST.get("chi_so_dien_moi", ""),
                unit_price=request.POST.get("don_gia_dien", ""),
            )

            tien_nuoc = parse_tien(
                "tien_nuoc"
            )

            tien_dich_vu = parse_tien(
                "tien_dich_vu"
            )

            phi_khac = parse_tien(
                "phi_khac"
            )

            # ---------------------------------------------
            # KHÔNG CHO TIỀN ÂM
            # ---------------------------------------------

            cac_khoan_tien = [
                tien_phong,
                tien_dien,
                tien_nuoc,
                tien_dich_vu,
                phi_khac,
            ]

            if any(
                tien < 0
                for tien in cac_khoan_tien
            ):
                messages.error(
                    request,
                    "Các khoản tiền không được nhỏ hơn 0."
                )
                return render_form()

            tong_tien = sum(
                cac_khoan_tien,
                Decimal("0")
            )

            if tong_tien <= 0:
                messages.error(
                    request,
                    "Tổng tiền hóa đơn phải lớn hơn 0."
                )
                return render_form()

            # ---------------------------------------------
            # TẠO HÓA ĐƠN
            # ---------------------------------------------

            hoa_don = HoaDon.objects.create(
                hop_dong=hop_dong,
                nguoi_chiu_trach_nhiem=nguoi_chiu_trach_nhiem_ky(
                    hop_dong, date(nam, thang, 1),
                ),
                thang=thang,
                nam=nam,
                tien_phong=tien_phong,
                tien_dien=tien_dien,
                chi_so_dien_cu=chi_so_dien_cu,
                chi_so_dien_moi=chi_so_dien_moi,
                don_gia_dien=don_gia_dien,
                tien_nuoc=tien_nuoc,
                tien_dich_vu=tien_dich_vu,
                phi_khac=phi_khac,
                chi_tiet_phi=chi_tiet_phi,
                han_thanh_toan=han_thanh_toan,
                ghi_chu=ghi_chu,
                trang_thai="chua_thanh_toan",
            )

            # ---------------------------------------------
            # THÔNG BÁO USER
            # ---------------------------------------------

            thong_bao_moi, _ = create_notification(
                recipient=hoa_don.nguoi_chiu_trach_nhiem,
                title=(
                    f"Hóa đơn tháng {thang}/{nam} đã được tạo"
                ),
                text=(
                    f"Hóa đơn tháng {thang}/{nam} "
                    f"cho phòng {phong.so_phong} "
                    f"đã được tạo. "
                    f"Tổng số tiền cần thanh toán là "
                    f"{tong_tien:,.0f} đồng. "
                    f"Hạn thanh toán: "
                    f"{han_thanh_toan.strftime('%d/%m/%Y')}."
                ),
                notice_type="thanh_toan",
                priority="binh_thuong",
                url=reverse("chi_tiet_hoa_don_cua_toi", args=[hoa_don.id]),
            )

            # ---------------------------------------------
            # AUDIT HÓA ĐƠN
            # ---------------------------------------------

            ghi_nhat_ky(
                request=request,
                hanh_dong="Tạo",
                module="Hóa đơn",
                doi_tuong="HoaDon",
                doi_tuong_id=hoa_don.id,
                tieu_de=(
                    f"Tạo hóa đơn {thang}/{nam}"
                ),
                noi_dung=(
                    f"Admin {request.user.username} "
                    f"tạo hóa đơn tháng {thang}/{nam} "
                    f"cho hợp đồng {hop_dong.so_hop_dong}, "
                    f"phòng {phong.so_phong}."
                ),
                du_lieu_cu={},
                du_lieu_moi={
                    "hoa_don_id":
                        hoa_don.id,
                    "so_hop_dong":
                        hop_dong.so_hop_dong,
                    "nguoi_thue":
                        nguoi_thue.ho_ten,
                    "phong":
                        phong.so_phong,
                    "thang":
                        thang,
                    "nam":
                        nam,
                    "tien_phong":
                        str(tien_phong),
                    "tien_dien":
                        str(tien_dien),
                    "chi_so_dien_cu":
                        str(chi_so_dien_cu),
                    "chi_so_dien_moi":
                        str(chi_so_dien_moi),
                    "don_gia_dien":
                        str(don_gia_dien),
                    "tien_nuoc":
                        str(tien_nuoc),
                    "tien_dich_vu":
                        str(tien_dich_vu),
                    "phi_khac":
                        str(phi_khac),
                    "tong_tien":
                        str(tong_tien),
                    "han_thanh_toan":
                        str(han_thanh_toan),
                    "trang_thai":
                        hoa_don.trang_thai,
                    "thong_bao_id":
                        thong_bao_moi.id,
                },
            )

            # ---------------------------------------------
            # AUDIT THÔNG BÁO
            # ---------------------------------------------

            ghi_nhat_ky(
                request=request,
                hanh_dong="Tạo",
                module="Thông báo",
                doi_tuong="ThongBao",
                doi_tuong_id=thong_bao_moi.id,
                tieu_de=(
                    f"Tạo thông báo hóa đơn "
                    f"{thang}/{nam}"
                ),
                noi_dung=(
                    f"Tạo thông báo hóa đơn "
                    f"{thang}/{nam} cho "
                    f"{nguoi_thue.ho_ten}."
                ),
                du_lieu_cu={},
                du_lieu_moi={
                    "thong_bao_id":
                        thong_bao_moi.id,
                    "hoa_don_id":
                        hoa_don.id,
                    "nguoi_thue_id":
                        nguoi_thue.id,
                    "loai":
                        thong_bao_moi.loai,
                    "muc_do":
                        thong_bao_moi.muc_do,
                },
            )

        messages.success(
            request,
            "Tạo hóa đơn thành công và đã gửi thông báo cho người thuê."
        )

        return redirect(
            "chi_tiet_hoa_don",
            id=hoa_don.id
        )

    except (
        ValueError,
        InvalidOperation,
    ):
        messages.error(
            request,
            "Dữ liệu hóa đơn không hợp lệ. Vui lòng kiểm tra lại các khoản tiền."
        )

        return render_form()
