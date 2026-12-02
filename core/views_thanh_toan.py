"""Nghiep vu thanh toan."""
import uuid
from decimal import Decimal, InvalidOperation
from core.views_payos import render_checkout
from django.http import Http404
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.db import transaction
from django.utils import timezone
from django.core.exceptions import ValidationError
from core.tien_ich import ghi_nhat_ky
from core.dich_vu.thong_bao_quan_tri import notify_admin_event
from core.dich_vu.thong_bao import create_notification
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
    ChungTuThanhToan,
    DuThuaThanhToanHoaDon,

    # Smart Room — Phase 1
    NguoiOCungPhong,
    FaceProfile,
    QuyenRaVao,
    LichSuRaVao,

    # Nhật ký thao tác
    NhatKyThaoTac,
)
from core.dich_vu.phan_quyen import la_admin
from core.dich_vu import chung_tu_thanh_toan
from core.dich_vu.thanh_toan_hoa_don import settle_verified_invoice_payment
from core.dich_vu.toan_ven_tai_chinh_hoa_don import (
    record_invoice_excess_refund,
    void_latest_invoice_receipt,
)
from core.dich_vu.xac_minh_chung_tu_ocr import (
    FAILURE_MESSAGES, REASSESSABLE_INVOICE_OCR_FAILURES,
    assess_and_settle, payment_reference,
    reassess_rejected_invoice_evidence, thousand_mode_enabled,
)




def thanh_toan_hoa_don_cua_toi(request, id):

    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if request.user.is_staff or request.user.is_superuser:
        return redirect("dashboard_admin")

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
            "Tài khoản chưa được liên kết với thông tin "
            "người thuê đang hoạt động."
        )
        return redirect("tai_khoan")

    hoa_don = get_object_or_404(
        HoaDon.objects.exclude(trang_thai="draft").select_related(
            "hop_dong",
            "hop_dong__dat_phong",
            "hop_dong__dat_phong__nguoi_thue",
            "hop_dong__dat_phong__phong",
            "hop_dong__dat_phong__phong__co_so",
        ),
        id=id,
        nguoi_chiu_trach_nhiem=nguoi_thue,
    )

    if request.method == "GET" and hoa_don.trang_thai in ("cho_xac_nhan", "huy"):
        return render_checkout(request, invoice=hoa_don)

    if hoa_don.trang_thai == "da_thanh_toan":
        messages.info(
            request,
            "Hóa đơn này đã được xác nhận thanh toán."
        )
        return redirect(
            "chi_tiet_hoa_don_cua_toi",
            id=hoa_don.id
        )

    if hoa_don.trang_thai == "huy":
        messages.error(
            request,
            "Hóa đơn đã hủy nên không thể thanh toán."
        )
        return redirect(
            "chi_tiet_hoa_don_cua_toi",
            id=hoa_don.id
        )

    if hoa_don.trang_thai == "cho_xac_nhan":
        messages.info(
            request,
            "Hóa đơn đã gửi yêu cầu xác nhận thanh toán. "
            "Vui lòng chờ quản trị viên kiểm tra."
        )
        return redirect(
            "chi_tiet_hoa_don_cua_toi",
            id=hoa_don.id
        )

    if hoa_don.trang_thai not in [
        "chua_thanh_toan",
        "qua_han",
    ]:
        messages.error(
            request,
            "Trạng thái hóa đơn hiện tại không cho phép thanh toán."
        )
        return redirect(
            "chi_tiet_hoa_don_cua_toi",
            id=hoa_don.id
        )

    if hoa_don.con_no <= 0:
        messages.info(
            request,
            "Hóa đơn không còn số dư phải trả. Không cần thanh toán thêm."
        )
        return redirect("chi_tiet_hoa_don_cua_toi", id=hoa_don.id)

    # Legacy OCR test mode must leave the actual VND balance unchanged.
    che_do_nghin = thousand_mode_enabled()
    if che_do_nghin and ChungTuThanhToan.objects.filter(
        hoa_don=hoa_don, trang_thai="da_chap_nhan", nguon_chap_nhan="ocr_thousand_test",
    ).exists():
        messages.info(request, "Hóa đơn này đã hoàn tất kiểm thử OCR theo đơn vị nghìn; số dư VNĐ không thay đổi.")
        return redirect("chi_tiet_hoa_don_cua_toi", id=hoa_don.id)
    context_chung = {}
    reassessable_evidence = (
        ChungTuThanhToan.objects.filter(
            hoa_don=hoa_don,
            nguoi_tai_len=request.user,
            trang_thai="tu_choi",
            ly_do_ocr__in=REASSESSABLE_INVOICE_OCR_FAILURES,
        )
        .order_by("-so_lan", "-pk")
        .first()
    )
    if ChungTuThanhToan.objects.filter(
        hoa_don=hoa_don, trang_thai="cho_doi_soat",
    ).exists():
        reassessable_evidence = None
    context_chung["reassessable_evidence"] = reassessable_evidence

    # =====================================================
    # GET — CHỌN PHƯƠNG THỨC
    # =====================================================

    if request.method == "GET":
        return render_checkout(request, invoice=hoa_don, support=context_chung)

    if request.method != "POST":
        return redirect(
            "thanh_toan_hoa_don_cua_toi",
            id=hoa_don.id
        )

    if request.POST.get("action") == "reassess_ocr":
        if not reassessable_evidence:
            messages.error(
                request,
                "Chứng từ này không đủ điều kiện kiểm tra lại.",
            )
            return redirect("thanh_toan_hoa_don_cua_toi", id=hoa_don.id)
        try:
            result = reassess_rejected_invoice_evidence(
                actor=request.user,
                invoice_id=hoa_don.id,
                evidence_id=reassessable_evidence.id,
                thousand_mode=che_do_nghin,
            )
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
            return redirect("thanh_toan_hoa_don_cua_toi", id=hoa_don.id)
        if isinstance(result, str):
            if result == "reference_review_pending":
                messages.info(request, "Chứng từ đã chuyển sang chờ đối soát thực nhận. Không chuyển khoản lại.")
                return redirect("chi_tiet_hoa_don_cua_toi", id=hoa_don.id)
            if result == "thousand_test_complete":
                messages.success(
                    request,
                    "Đã hoàn tất kiểm thử OCR theo đơn vị nghìn.",
                )
            else:
                messages.error(
                    request,
                    "Xác minh chứng từ thất bại: "
                    + FAILURE_MESSAGES[result],
                )
            return redirect("thanh_toan_hoa_don_cua_toi", id=hoa_don.id)
        messages.success(
            request,
            "Chứng từ đã được kiểm tra lại và đang chờ đối soát tiền thực nhận.",
        )
        return redirect("chi_tiet_hoa_don_cua_toi", id=hoa_don.id)

    buoc = request.POST.get(
        "buoc",
        ""
    ).strip()

    phuong_thuc = request.POST.get(
        "phuong_thuc",
        ""
    ).strip()

    if phuong_thuc not in [
        "tien_mat",
        "chuyen_khoan",
    ]:
        messages.error(
            request,
            "Vui lòng chọn phương thức thanh toán."
        )
        return redirect(
            "thanh_toan_hoa_don_cua_toi",
            id=hoa_don.id
        )

    # =====================================================
    # BƯỚC 1 → REVIEW
    # =====================================================

    if buoc == "xac_nhan":

        context_chung.update(
            {
                "phuong_thuc": phuong_thuc,
                "buoc_thanh_toan": "xac_thuc",
            }
        )

        return render_checkout(request, invoice=hoa_don, support=context_chung)

    # =====================================================
    # BƯỚC 2 → GỬI YÊU CẦU ADMIN
    # =====================================================

    if buoc != "xac_thuc":
        messages.error(
            request,
            "Yêu cầu thanh toán không hợp lệ."
        )
        return redirect(
            "thanh_toan_hoa_don_cua_toi",
            id=hoa_don.id
        )

    xac_nhan = request.POST.get(
        "xac_nhan",
        ""
    ).strip()

    if xac_nhan != "dong_y":
        messages.error(
            request,
            "Vui lòng xác nhận thông tin trước khi gửi yêu cầu."
        )

        context_chung.update(
            {
                "phuong_thuc": phuong_thuc,
                "buoc_thanh_toan": "xac_thuc",
            }
        )

        return render_checkout(request, invoice=hoa_don, support=context_chung)

    # =====================================================
    # LOCK HÓA ĐƠN — CHỐNG GỬI TRÙNG
    # =====================================================

    with chung_tu_thanh_toan.atomic_invoice_attempt_submission() as created_attempts:

        hoa_don_khoa = get_object_or_404(
            HoaDon.objects
            .exclude(trang_thai="draft")
            .select_for_update()
            .select_related(
                "hop_dong",
                "hop_dong__dat_phong",
                "hop_dong__dat_phong__nguoi_thue",
                "hop_dong__dat_phong__phong",
            ),
            id=id,
            nguoi_chiu_trach_nhiem=nguoi_thue,
        )

        if hoa_don_khoa.trang_thai == "cho_xac_nhan":
            messages.info(
                request,
                "Yêu cầu xác nhận thanh toán đã được gửi trước đó."
            )
            return redirect(
                "chi_tiet_hoa_don_cua_toi",
                id=hoa_don_khoa.id
            )

        if hoa_don_khoa.trang_thai == "da_thanh_toan":
            messages.info(
                request,
                "Hóa đơn đã được xác nhận thanh toán."
            )
            return redirect(
                "chi_tiet_hoa_don_cua_toi",
                id=hoa_don_khoa.id
            )

        if hoa_don_khoa.trang_thai == "huy":
            messages.error(
                request,
                "Hóa đơn đã hủy nên không thể gửi yêu cầu."
            )
            return redirect(
                "chi_tiet_hoa_don_cua_toi",
                id=hoa_don_khoa.id
            )

        if hoa_don_khoa.trang_thai not in [
            "chua_thanh_toan",
            "qua_han",
        ]:
            messages.error(
                request,
                "Trạng thái hóa đơn đã thay đổi. "
                "Vui lòng tải lại trang."
            )
            return redirect(
                "chi_tiet_hoa_don_cua_toi",
                id=hoa_don_khoa.id
            )

        if hoa_don_khoa.con_no <= 0:
            messages.info(
                request,
                "Hóa đơn không còn số dư phải trả. Không tạo yêu cầu thanh toán."
            )
            return redirect("chi_tiet_hoa_don_cua_toi", id=hoa_don_khoa.id)

        trang_thai_cu = hoa_don_khoa.trang_thai
        phuong_thuc_cu = hoa_don_khoa.phuong_thuc

        if phuong_thuc == "chuyen_khoan":
            try:
                if che_do_nghin and ChungTuThanhToan.objects.filter(
                    hoa_don=hoa_don_khoa, trang_thai="da_chap_nhan", nguon_chap_nhan="ocr_thousand_test",
                ).exists():
                    messages.info(request, "Hóa đơn này đã hoàn tất kiểm thử OCR theo đơn vị nghìn; số dư VNĐ không thay đổi.")
                    return redirect("chi_tiet_hoa_don_cua_toi", id=hoa_don_khoa.id)
                evidence = chung_tu_thanh_toan.create_for_invoice(
                    actor=request.user,
                    invoice=hoa_don_khoa,
                    uploaded=request.FILES.get("anh_chung_tu"),
                    payment_reference=payment_reference(hoa_don_khoa, thousand_mode=che_do_nghin),
                )
                if evidence._created_payment_attempt:
                    created_attempts.append(evidence)
                result = assess_and_settle(
                    invoice=hoa_don_khoa,
                    evidence=evidence,
                    uploaded=request.FILES.get("anh_chung_tu"), thousand_mode=che_do_nghin,
                )
                if result == "reference_review_pending":
                    messages.info(request, "Chứng từ đã chuyển sang chờ đối soát thực nhận. Không chuyển khoản lại.")
                    return redirect("chi_tiet_hoa_don_cua_toi", id=hoa_don_khoa.id)
                if result == "thousand_test_complete":
                    messages.success(request, "Đã hoàn tất kiểm thử OCR theo đơn vị nghìn. Hóa đơn và sổ thu không thay đổi.")
                    return redirect("chi_tiet_hoa_don_cua_toi", id=hoa_don_khoa.id)
                messages.error(request, "Xác minh chứng từ thất bại: " + FAILURE_MESSAGES[result])
                return redirect("thanh_toan_hoa_don_cua_toi", id=hoa_don_khoa.id)
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
                context_chung.update({"phuong_thuc": phuong_thuc, "buoc_thanh_toan": "xac_thuc"})
                return render_checkout(request, invoice=hoa_don, support=context_chung)

        # QUAN TRỌNG:
        # Khách chỉ gửi yêu cầu.
        # Không ghi ngày thanh toán.
        # Không sinh mã giao dịch.
        # Không ghi người xác nhận.
        # Không tạo LichSuThanhToan.

        hoa_don_khoa.trang_thai = "cho_xac_nhan"
        hoa_don_khoa.phuong_thuc = phuong_thuc
        hoa_don_khoa.ngay_thanh_toan = None
        hoa_don_khoa.ma_giao_dich = ""
        hoa_don_khoa.nguoi_xac_nhan = None

        hoa_don_khoa.save(
            update_fields=[
                "trang_thai",
                "phuong_thuc",
                "ngay_thanh_toan",
                "ma_giao_dich",
                "nguoi_xac_nhan",
                "ngay_cap_nhat",
            ]
        )

        thong_bao_moi, _ = create_notification(
            recipient=hoa_don_khoa.nguoi_chiu_trach_nhiem,
            reference=f"INVOICE:{hoa_don_khoa.pk}:PAYMENT_REPORTED:USER",
            title="Đã gửi yêu cầu xác nhận thanh toán",
            text=(
                f"Yêu cầu xác nhận thanh toán hóa đơn "
                f"{hoa_don_khoa.thang}/{hoa_don_khoa.nam} "
                f"phòng {hoa_don_khoa.hop_dong.dat_phong.phong.so_phong} "
                f"đã được gửi. Phương thức: "
                f"{hoa_don_khoa.get_phuong_thuc_display()}. "
                f"Quản trị viên sẽ kiểm tra trước khi "
                f"ghi nhận hóa đơn đã thanh toán."
            ),
            notice_type="thanh_toan",
            priority="binh_thuong",
            url=f"/hoa-don-cua-toi/{hoa_don_khoa.pk}/",
        )

        notify_admin_event(
            reference=f"INVOICE:{hoa_don_khoa.pk}:PAYMENT_REPORTED",
            notification_type="thanh_toan",
            title="Hóa đơn chờ xác nhận thanh toán",
            text=(
                f"{nguoi_thue.ho_ten} đã báo thanh toán hóa đơn "
                f"{hoa_don_khoa.thang}/{hoa_don_khoa.nam}, phòng "
                f"{hoa_don_khoa.hop_dong.dat_phong.phong.so_phong}, "
                f"số tiền {hoa_don_khoa.tong_tien:,.0f} đồng."
            ),
            url=f"/quan-ly-hoa-don/{hoa_don_khoa.pk}/",
        )

        ghi_nhat_ky(
            request=request,
            hanh_dong="Gửi yêu cầu",
            module="Hóa đơn",
            doi_tuong="HoaDon",
            doi_tuong_id=hoa_don_khoa.id,
            tieu_de=(
                f"Gửi yêu cầu xác nhận thanh toán "
                f"{hoa_don_khoa.thang}/{hoa_don_khoa.nam}"
            ),
            noi_dung=(
                f"Người thuê {request.user.username} "
                f"gửi yêu cầu xác nhận thanh toán hóa đơn "
                f"{hoa_don_khoa.thang}/{hoa_don_khoa.nam} "
                f"bằng {hoa_don_khoa.get_phuong_thuc_display()}."
            ),
            du_lieu_cu={
                "trang_thai": trang_thai_cu,
                "phuong_thuc": phuong_thuc_cu,
            },
            du_lieu_moi={
                "trang_thai": "cho_xac_nhan",
                "phuong_thuc": phuong_thuc,
                "so_tien": str(hoa_don_khoa.tong_tien),
                "thong_bao_id": thong_bao_moi.id,
            },
        )

        ghi_nhat_ky(
            request=request,
            hanh_dong="Tạo",
            module="Thông báo",
            doi_tuong="ThongBao",
            doi_tuong_id=thong_bao_moi.id,
            tieu_de="Thông báo yêu cầu xác nhận thanh toán",
            noi_dung=(
                f"Tạo thông báo yêu cầu xác nhận thanh toán "
                f"cho {nguoi_thue.ho_ten}."
            ),
            du_lieu_cu={},
            du_lieu_moi={
                "thong_bao_id": thong_bao_moi.id,
                "hoa_don_id": hoa_don_khoa.id,
                "loai": thong_bao_moi.loai,
            },
        )

    messages.success(
        request,
        "Đã gửi yêu cầu xác nhận thanh toán. "
        "Hóa đơn đang chờ quản trị viên kiểm tra."
    )

    return redirect(
        "chi_tiet_hoa_don_cua_toi",
        id=id
    )


def xu_ly_hoa_don(request, id):

    # =====================================================
    # KIỂM TRA ĐĂNG NHẬP / QUYỀN ADMIN
    # =====================================================

    if not request.user.is_authenticated:
        return redirect("dang_nhap")

    if not la_admin(request):
        return redirect("tai_khoan")

    if request.method != "POST":
        return redirect(
            "chi_tiet_hoa_don",
            id=id
        )

    hanh_dong = request.POST.get(
        "hanh_dong",
        ""
    ).strip()

    if hanh_dong not in [
        "xac_nhan_thanh_toan",
        "tu_choi_thanh_toan",
        "huy_thanh_toan",
    ]:
        messages.error(
            request,
            "Thao tác xử lý hóa đơn không hợp lệ."
        )
        return redirect(
            "chi_tiet_hoa_don",
            id=id
        )

    if hanh_dong == "xac_nhan_thanh_toan":
        try:
            if request.POST.get("ocr_review_token"):
                from core.dich_vu.doi_soat_hoa_don_ocr import confirm_review
                settlement = confirm_review(invoice_id=id, actor=request.user,
                    token=request.POST["ocr_review_token"])
            else:
                settlement = settle_verified_invoice_payment(
                    invoice_id=id,
                    amount=request.POST.get("so_tien_thuc_nhan", "").replace(".", "").replace(",", "").strip(),
                    transaction_reference=request.POST.get("ma_giao_dich_thuc_nhan", ""),
                    actor=request.user,
                    expected_attempt_id=request.POST.get("attempt_id", "").strip(),
                )
        except HoaDon.DoesNotExist:
            raise Http404
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
            return redirect("chi_tiet_hoa_don", id=id)
        messages.success(request, "Đã xác nhận thanh toán hóa đơn thành công.")
        return redirect("chi_tiet_hoa_don", id=settlement.invoice.pk)

    # =====================================================
    # TRANSACTION
    # =====================================================

    with transaction.atomic():

        hoa_don = get_object_or_404(
            HoaDon.objects
            .select_for_update()
            .select_related(
                "hop_dong",
                "hop_dong__dat_phong",
                "hop_dong__dat_phong__nguoi_thue",
                "hop_dong__dat_phong__phong",
                "hop_dong__dat_phong__phong__co_so",
            ),
            id=id
        )

        hop_dong = hoa_don.hop_dong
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

        # =================================================
        # XÁC NHẬN THANH TOÁN
        # =================================================

        if hanh_dong == "xac_nhan_thanh_toan":

            # ---------------------------------------------
            # TRẠNG THÁI KHÔNG CHO XỬ LÝ
            # ---------------------------------------------

            if hoa_don.trang_thai == "huy":
                messages.error(
                    request,
                    "Hóa đơn đã hủy, không thể xác nhận thanh toán."
                )
                return redirect(
                    "chi_tiet_hoa_don",
                    id=hoa_don.id
                )

            if hoa_don.trang_thai == "da_thanh_toan":
                messages.info(
                    request,
                    "Hóa đơn này đã được thanh toán trước đó."
                )
                return redirect(
                    "chi_tiet_hoa_don",
                    id=hoa_don.id
                )

            if hoa_don.trang_thai != "cho_xac_nhan":
                messages.warning(
                    request,
                    "Chỉ có thể xác nhận hóa đơn đang chờ đối soát thanh toán."
                )
                return redirect(
                    "chi_tiet_hoa_don",
                    id=hoa_don.id
                )

            # ---------------------------------------------
            # PHƯƠNG THỨC THANH TOÁN
            # ---------------------------------------------

            # The method is the tenant's submitted payment method.  Admin
            # confirmation records receipt facts and must not rewrite it from
            # a client-editable POST field.
            phuong_thuc = hoa_don.phuong_thuc

            if phuong_thuc not in [
                "tien_mat",
                "chuyen_khoan",
            ]:
                messages.error(
                    request,
                    "Vui lòng chọn phương thức thanh toán hợp lệ."
                )
                return redirect(
                    "chi_tiet_hoa_don",
                    id=hoa_don.id
                )

            trang_thai_cu = (
                hoa_don.trang_thai
            )

            # The invoice row is locked before this lookup.  A transfer can
            # only settle its one active evidence attempt; old/rejected rows
            # must remain immutable audit evidence.
            try:
                evidence = chung_tu_thanh_toan.active_invoice_attempt(hoa_don, for_update=True)
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
                return redirect("chi_tiet_hoa_don", id=hoa_don.id)
            requested_attempt_id = request.POST.get("attempt_id", "").strip()
            if requested_attempt_id and (not evidence or str(evidence.pk) != requested_attempt_id):
                messages.error(request, "Chứng từ được chọn không còn là attempt đang chờ đối soát.")
                return redirect("chi_tiet_hoa_don", id=hoa_don.id)
            if phuong_thuc == "chuyen_khoan" and not evidence:
                messages.warning(request, "Không tìm thấy chứng từ đang chờ đối soát cho hóa đơn này.")
                return redirect("chi_tiet_hoa_don", id=hoa_don.id)

            # ---------------------------------------------
            # TỰ SINH MÃ GIAO DỊCH
            # ---------------------------------------------

            try:
                so_tien_thuc_nhan = Decimal(
                    request.POST.get("so_tien_thuc_nhan", "").replace(".", "").replace(",", "").strip()
                )
            except (InvalidOperation, AttributeError):
                messages.error(request, "Số tiền thực nhận không hợp lệ.")
                return redirect("chi_tiet_hoa_don", id=hoa_don.id)
            if so_tien_thuc_nhan <= 0:
                messages.error(request, "Số tiền thực nhận phải lớn hơn 0.")
                return redirect("chi_tiet_hoa_don", id=hoa_don.id)
            ma_giao_dich = request.POST.get("ma_giao_dich_thuc_nhan", "").strip()
            if phuong_thuc == "chuyen_khoan" and not ma_giao_dich:
                messages.error(request, "Cần mã giao dịch/ngân hàng thực nhận cho chuyển khoản.")
                return redirect("chi_tiet_hoa_don", id=hoa_don.id)
            thoi_diem_thuc_nhan = timezone.now()
            con_no_truoc = hoa_don.con_no
            lich_su = LichSuThanhToan.objects.create(
                hoa_don=hoa_don, so_tien=so_tien_thuc_nhan,
                phuong_thuc=phuong_thuc, ma_giao_dich=ma_giao_dich,
                noi_dung=f"Admin xác nhận thực nhận hóa đơn {hoa_don.thang}/{hoa_don.nam}.",
                nguoi_thuc_hien=request.user, chung_tu=evidence,
                thoi_diem_thuc_nhan=thoi_diem_thuc_nhan,
            )
            if so_tien_thuc_nhan > con_no_truoc:
                DuThuaThanhToanHoaDon.objects.create(
                    lich_su_thanh_toan=lich_su,
                    so_tien=so_tien_thuc_nhan - con_no_truoc,
                )
            da_tat_toan = hoa_don.con_no == 0

            # ---------------------------------------------
            # CẬP NHẬT HÓA ĐƠN
            # ---------------------------------------------

            hoa_don.trang_thai = "da_thanh_toan" if da_tat_toan else (
                "qua_han" if hoa_don.han_thanh_toan < timezone.localdate() else "chua_thanh_toan"
            )
            hoa_don.ngay_thanh_toan = thoi_diem_thuc_nhan if da_tat_toan else None
            hoa_don.phuong_thuc = phuong_thuc
            hoa_don.ma_giao_dich = ma_giao_dich if da_tat_toan else ""
            hoa_don.nguoi_xac_nhan = request.user

            hoa_don.save(
                update_fields=[
                    "trang_thai",
                    "ngay_thanh_toan",
                    "phuong_thuc",
                    "ma_giao_dich",
                    "nguoi_xac_nhan",
                    "ngay_cap_nhat",
                ]
            )

            if evidence:
                chung_tu_thanh_toan.mark_reviewed(evidence, accepted=True, reviewer=request.user)

            create_notification(
                recipient=hoa_don.nguoi_chiu_trach_nhiem,
                reference=f"INVOICE:{hoa_don.pk}:PAYMENT_CONFIRMED:{lich_su.pk}",
                notice_type="thanh_toan",
                title=("Thanh toán hóa đơn đã được xác nhận" if da_tat_toan
                       else "Đã ghi nhận một phần thanh toán hóa đơn"),
                text=(f"Đã ghi nhận {so_tien_thuc_nhan:,} đồng cho hóa đơn "
                      f"{hoa_don.thang}/{hoa_don.nam}."
                      if da_tat_toan else
                      f"Đã ghi nhận {so_tien_thuc_nhan:,} đồng cho hóa đơn "
                      f"{hoa_don.thang}/{hoa_don.nam}; còn nợ {hoa_don.con_no:,} đồng."),
                url=f"/hoa-don-cua-toi/{hoa_don.pk}/",
            )

            # ---------------------------------------------
            # LỊCH SỬ THANH TOÁN
            # ---------------------------------------------

            """Legacy full-total writer disabled; authoritative receipt is created above."""
            """
            lich_su = (
                LichSuThanhToan.objects.create(
                    hoa_don=hoa_don,
                    so_tien=hoa_don.tong_tien,
                    phuong_thuc=phuong_thuc,
                    ma_giao_dich=ma_giao_dich,
                    noi_dung=(
                        f"Xác nhận thanh toán hóa đơn "
                        f"{hoa_don.thang}/{hoa_don.nam}."
                    ),
                    nguoi_thuc_hien=request.user,
                    dia_chi_ip=(
                        request.META
                        .get(
                            "HTTP_X_FORWARDED_FOR",
                            ""
                        )
                        .split(",")[0]
                        .strip()
                        or request.META.get(
                            "REMOTE_ADDR"
                        )
                    ),
                )
            )

            # ---------------------------------------------
            # THÔNG BÁO USER
            # ---------------------------------------------

            """
            thong_bao_moi = (
                ThongBao.objects.create(
                    nguoi_thue=nguoi_thue,
                    tieu_de=(
                        "Thanh toán hóa đơn thành công"
                    ),
                    noi_dung=(
                        f"Hóa đơn tháng "
                        f"{hoa_don.thang}/{hoa_don.nam} "
                        f"của phòng {phong.so_phong} "
                        f"đã được xác nhận thanh toán. "
                        f"Số tiền: "
                        f"{hoa_don.tong_tien:,.0f} đồng. "
                        f"Mã giao dịch: {ma_giao_dich}."
                    ),
                    loai="thanh_toan",
                    muc_do="binh_thuong",
                    url_lien_ket=f"/hoa-don-cua-toi/{hoa_don.pk}/",
                )
            )

            if not da_tat_toan:
                thong_bao_moi.tieu_de = "Đã ghi nhận một phần thanh toán"
                thong_bao_moi.noi_dung = (
                    f"Admin đã xác nhận nhận {so_tien_thuc_nhan:,.0f} đồng cho hóa đơn "
                    f"{hoa_don.thang}/{hoa_don.nam}. Còn phải thanh toán: {hoa_don.con_no:,.0f} đồng."
                )
                thong_bao_moi.save(update_fields=["tieu_de", "noi_dung", "ngay_cap_nhat"])

            # ---------------------------------------------
            # AUDIT HÓA ĐƠN
            # ---------------------------------------------

            ghi_nhat_ky(
                request=request,
                hanh_dong="Thanh toán",
                module="Hóa đơn",
                doi_tuong="HoaDon",
                doi_tuong_id=hoa_don.id,
                tieu_de=(
                    f"Xác nhận thanh toán hóa đơn "
                    f"{hoa_don.thang}/{hoa_don.nam}"
                ),
                noi_dung=(
                    f"Admin {request.user.username} "
                    f"xác nhận thanh toán hóa đơn "
                    f"{hoa_don.thang}/{hoa_don.nam} "
                    f"của hợp đồng "
                    f"{hop_dong.so_hop_dong}."
                ),
                du_lieu_cu={
                    "trang_thai":
                        trang_thai_cu,
                },
                du_lieu_moi={
                    "trang_thai":
                        hoa_don.trang_thai,
                    "so_tien":
                        str(hoa_don.tong_tien),
                    "phuong_thuc":
                        phuong_thuc,
                    "ma_giao_dich":
                        ma_giao_dich,
                    "nguoi_xac_nhan":
                        request.user.username,
                    "lich_su_thanh_toan_id":
                        lich_su.id,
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
                    f"Tạo thông báo thanh toán "
                    f"{hoa_don.thang}/{hoa_don.nam}"
                ),
                noi_dung=(
                    f"Tạo thông báo xác nhận thanh toán "
                    f"cho {nguoi_thue.ho_ten}."
                ),
                du_lieu_cu={},
                du_lieu_moi={
                    "thong_bao_id":
                        thong_bao_moi.id,
                    "hoa_don_id":
                        hoa_don.id,
                    "ma_giao_dich":
                        ma_giao_dich,
                    "loai":
                        thong_bao_moi.loai,
                    "muc_do":
                        thong_bao_moi.muc_do,
                },
            )

            messages.success(
                request,
                "Đã xác nhận thanh toán hóa đơn thành công."
            )

        # =================================================
        # HỦY / HOÀN TRẠNG THÁI THANH TOÁN
        # =================================================

        elif hanh_dong == "tu_choi_thanh_toan":
            if hoa_don.trang_thai != "cho_xac_nhan":
                messages.warning(request, "Chỉ có thể từ chối hóa đơn đang chờ đối soát.")
                return redirect("chi_tiet_hoa_don", id=hoa_don.id)
            reason = request.POST.get("ly_do_tu_choi", "").strip()
            if not reason:
                messages.error(request, "Vui lòng nhập lý do từ chối chứng từ.")
                return redirect("chi_tiet_hoa_don", id=hoa_don.id)
            trang_thai_cu = hoa_don.trang_thai
            phuong_thuc_cu = hoa_don.phuong_thuc
            try:
                evidence = chung_tu_thanh_toan.active_invoice_attempt(hoa_don, for_update=True)
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
                return redirect("chi_tiet_hoa_don", id=hoa_don.id)
            requested_attempt_id = request.POST.get("attempt_id", "").strip()
            if requested_attempt_id and (not evidence or str(evidence.pk) != requested_attempt_id):
                messages.error(request, "Chứng từ được chọn không còn là attempt đang chờ đối soát.")
                return redirect("chi_tiet_hoa_don", id=hoa_don.id)
            if hoa_don.phuong_thuc == "chuyen_khoan" and not evidence:
                messages.warning(request, "Không tìm thấy chứng từ đang chờ đối soát cho hóa đơn này.")
                return redirect("chi_tiet_hoa_don", id=hoa_don.id)
            evidence_state_old = evidence.trang_thai if evidence else "khong_co"
            submission_revision = (evidence.ngay_cap_nhat if evidence else hoa_don.ngay_cap_nhat)
            hoa_don.trang_thai = "qua_han" if hoa_don.han_thanh_toan and hoa_don.han_thanh_toan < timezone.localdate() else "chua_thanh_toan"
            hoa_don.phuong_thuc = ""
            hoa_don.save(update_fields=["trang_thai", "phuong_thuc", "ngay_cap_nhat"])
            if evidence:
                chung_tu_thanh_toan.mark_reviewed(evidence, accepted=False, reviewer=request.user, note=reason)
            rejection_marker = (
                f"INVOICE:{hoa_don.pk}:PAYMENT_REJECTED:"
                f"{submission_revision.strftime('%Y%m%d%H%M%S%f')}"
            )
            tenant_notice, _created = create_notification(
                recipient=hoa_don.nguoi_chiu_trach_nhiem,
                reference=rejection_marker,
                title="Chứng từ thanh toán hóa đơn cần gửi lại",
                text=(
                        f"Chứng từ thanh toán hóa đơn {hoa_don.thang}/{hoa_don.nam} "
                        f"phòng {phong.so_phong} chưa được chấp nhận. Lý do: {reason}. "
                        "Vui lòng kiểm tra và gửi lại chứng từ hợp lệ."
                ),
                notice_type="thanh_toan",
                priority="quan_trong",
                url=f"/hoa-don-cua-toi/{hoa_don.pk}/",
            )
            ghi_nhat_ky(
                request=request,
                hanh_dong="tu_choi",
                module="Hóa đơn",
                doi_tuong="HoaDon",
                doi_tuong_id=hoa_don.pk,
                tieu_de=f"Từ chối chứng từ hóa đơn {hoa_don.thang}/{hoa_don.nam}",
                noi_dung=(
                    f"Admin {request.user.username} từ chối chứng từ thanh toán "
                    f"hóa đơn {hoa_don.thang}/{hoa_don.nam}."
                ),
                du_lieu_cu={
                    "trang_thai": trang_thai_cu,
                    "phuong_thuc": phuong_thuc_cu,
                    "trang_thai_chung_tu": evidence_state_old,
                },
                du_lieu_moi={
                    "trang_thai": hoa_don.trang_thai,
                    "phuong_thuc": hoa_don.phuong_thuc,
                    "trang_thai_chung_tu": evidence.trang_thai if evidence else "khong_co",
                    "ly_do_tu_choi": reason,
                    "thong_bao_id": tenant_notice.pk,
                },
            )
            messages.warning(request, "Đã từ chối chứng từ; hóa đơn chưa được ghi nhận thanh toán.")

        elif hanh_dong == "huy_thanh_toan":

            # ---------------------------------------------
            # CHỈ HỦY KHI ĐANG ĐÃ THANH TOÁN
            # ---------------------------------------------

            if hoa_don.trang_thai != "da_thanh_toan":
                messages.warning(
                    request,
                    "Hóa đơn này hiện không ở trạng thái đã thanh toán."
                )
                return redirect(
                    "chi_tiet_hoa_don",
                    id=hoa_don.id
                )

            trang_thai_cu = (
                hoa_don.trang_thai
            )

            ngay_thanh_toan_cu = (
                hoa_don.ngay_thanh_toan
            )

            phuong_thuc_cu = (
                hoa_don.phuong_thuc
            )

            ma_giao_dich_cu = (
                hoa_don.ma_giao_dich
            )

            try:
                void_result = void_latest_invoice_receipt(
                    invoice_id=hoa_don.pk,
                    actor=request.user,
                )
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
                return redirect("chi_tiet_hoa_don", id=hoa_don.pk)
            hoa_don = void_result.invoice

            # ---------------------------------------------
            # THÔNG BÁO USER
            # ---------------------------------------------

            thong_bao_moi, _ = create_notification(
                    recipient=hoa_don.nguoi_chiu_trach_nhiem,
                    title=(
                        "Điều chỉnh trạng thái thanh toán"
                    ),
                    text=(
                        f"Xác nhận thanh toán hóa đơn "
                        f"{hoa_don.thang}/{hoa_don.nam} "
                        f"của phòng {phong.so_phong} "
                        f"đã được quản trị viên hủy. "
                        f"Hóa đơn hiện ở trạng thái "
                        f"{hoa_don.get_trang_thai_display()}."
                    ),
                    notice_type="thanh_toan",
                    priority="quan_trong",
                    url=f"/hoa-don-cua-toi/{hoa_don.pk}/",
            )

            # ---------------------------------------------
            # AUDIT HÓA ĐƠN
            # ---------------------------------------------

            ghi_nhat_ky(
                request=request,
                hanh_dong="Hủy thanh toán",
                module="Hóa đơn",
                doi_tuong="HoaDon",
                doi_tuong_id=hoa_don.id,
                tieu_de=(
                    f"Hủy thanh toán hóa đơn "
                    f"{hoa_don.thang}/{hoa_don.nam}"
                ),
                noi_dung=(
                    f"Admin {request.user.username} "
                    f"hủy xác nhận thanh toán hóa đơn "
                    f"{hoa_don.thang}/{hoa_don.nam} "
                    f"của hợp đồng "
                    f"{hop_dong.so_hop_dong}."
                ),
                du_lieu_cu={
                    "trang_thai":
                        trang_thai_cu,
                    "ngay_thanh_toan": (
                        ngay_thanh_toan_cu.isoformat()
                        if ngay_thanh_toan_cu
                        else None
                    ),
                    "phuong_thuc":
                        phuong_thuc_cu,
                    "ma_giao_dich":
                        ma_giao_dich_cu,
                },
                du_lieu_moi={
                    "trang_thai":
                        hoa_don.trang_thai,
                    "ngay_thanh_toan":
                        None,
                    "phuong_thuc":
                        "",
                    "ma_giao_dich":
                        "",
                    "du_thua_vo_hieu_id":
                        void_result.invalidated_excess_id,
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
                    f"Tạo thông báo điều chỉnh thanh toán "
                    f"{hoa_don.thang}/{hoa_don.nam}"
                ),
                noi_dung=(
                    f"Tạo thông báo điều chỉnh thanh toán "
                    f"cho {nguoi_thue.ho_ten}."
                ),
                du_lieu_cu={},
                du_lieu_moi={
                    "thong_bao_id":
                        thong_bao_moi.id,
                    "hoa_don_id":
                        hoa_don.id,
                    "loai":
                        thong_bao_moi.loai,
                    "muc_do":
                        thong_bao_moi.muc_do,
                },
            )

            messages.success(
                request,
                "Đã hủy xác nhận thanh toán và cập nhật lại trạng thái hóa đơn."
            )

    return redirect(
        "chi_tiet_hoa_don",
        id=id
    )


def xu_ly_du_thua_thanh_toan(request, id):
    """Resolve a confirmed excess explicitly; never silently net invoices."""
    if not request.user.is_authenticated or not la_admin(request):
        return redirect("tai_khoan")
    if request.method != "POST":
        return redirect("chi_tiet_hoa_don", id=id)
    action = request.POST.get("hanh_dong", "").strip()
    if action == "hoan_tien_du":
        source_invoice_id = DuThuaThanhToanHoaDon.objects.filter(pk=id).values_list(
            "lich_su_thanh_toan__hoa_don_id", flat=True,
        ).first()
        if source_invoice_id is None:
            raise Http404
        try:
            excess, _ = record_invoice_excess_refund(
                excess_id=id,
                actor=request.user,
                refund_reference=request.POST.get("ma_giao_dich_hoan", ""),
                uploaded_evidence=request.FILES.get("chung_tu_hoan_tien"),
            )
        except DuThuaThanhToanHoaDon.DoesNotExist:
            raise Http404
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
            return redirect("chi_tiet_hoa_don", id=source_invoice_id)
        source_invoice = excess.lich_su_thanh_toan.hoa_don
        create_notification(
            recipient=source_invoice.nguoi_chiu_trach_nhiem,
            reference=f"INVOICE_EXCESS:{excess.pk}:da_hoan_tien",
            title="Khoản thanh toán dư đã được hoàn",
            text=f"Khoản dư {excess.so_tien:,.0f} đồng của hóa đơn {source_invoice.thang}/{source_invoice.nam} đã được hoàn và đối soát chứng từ.",
            notice_type="thanh_toan",
            priority="binh_thuong",
            url=f"/hoa-don-cua-toi/{source_invoice.pk}/",
        )
        messages.success(request, "Đã ghi nhận hoàn khoản thanh toán dư kèm chứng từ.")
        return redirect("chi_tiet_hoa_don", id=source_invoice.pk)
    with transaction.atomic():
        excess = get_object_or_404(
            DuThuaThanhToanHoaDon.objects.select_for_update().select_related(
                "lich_su_thanh_toan__hoa_don__hop_dong__dat_phong__nguoi_thue"
            ), id=id,
        )
        source_invoice = excess.lich_su_thanh_toan.hoa_don
        if excess.trang_thai != "cho_xu_ly":
            messages.info(request, "Khoản dư này đã được xử lý trước đó.")
            return redirect("chi_tiet_hoa_don", id=source_invoice.pk)
        if action == "chuyen_du_sang_hoa_don":
            try:
                target_id = int(request.POST.get("hoa_don_nhan_id", ""))
            except (TypeError, ValueError):
                messages.error(request, "Cần chọn mã hóa đơn nhận khoản dư.")
                return redirect("chi_tiet_hoa_don", id=source_invoice.pk)
            target = get_object_or_404(HoaDon.objects.select_for_update().select_related(
                "hop_dong__dat_phong__nguoi_thue"
            ), pk=target_id)
            if (target.pk == source_invoice.pk
                    or target.nguoi_chiu_trach_nhiem_id != source_invoice.nguoi_chiu_trach_nhiem_id
                    or target.trang_thai not in ("chua_thanh_toan", "qua_han")
                    or target.con_no < excess.so_tien):
                messages.error(request, "Hóa đơn nhận phải cùng người thuê, còn nợ và đủ lớn cho toàn bộ khoản dư.")
                return redirect("chi_tiet_hoa_don", id=source_invoice.pk)
            excess.trang_thai = "da_chuyen_ky_sau"
            excess.hoa_don_nhan = target
            if target.con_no == excess.so_tien:
                target.trang_thai = "da_thanh_toan"
                target.ngay_thanh_toan = timezone.now()
                target.nguoi_xac_nhan = request.user
                target.save(update_fields=["trang_thai", "ngay_thanh_toan", "nguoi_xac_nhan", "ngay_cap_nhat"])
        else:
            messages.error(request, "Cách xử lý khoản dư không hợp lệ.")
            return redirect("chi_tiet_hoa_don", id=source_invoice.pk)
        excess.nguoi_xu_ly = request.user
        excess.thoi_diem_xu_ly = timezone.now()
        excess.save(update_fields=["trang_thai", "hoa_don_nhan", "ma_giao_dich_hoan", "nguoi_xu_ly", "thoi_diem_xu_ly"])
        create_notification(
            recipient=source_invoice.nguoi_chiu_trach_nhiem,
            reference=f"INVOICE_EXCESS:{excess.pk}:{excess.trang_thai}",
            title="Khoản thanh toán dư đã được xử lý",
            text=f"Khoản dư {excess.so_tien:,.0f} đồng của hóa đơn {source_invoice.thang}/{source_invoice.nam} đã được xử lý.",
            notice_type="thanh_toan", priority="binh_thuong",
            url=f"/hoa-don-cua-toi/{source_invoice.pk}/",
        )
    messages.success(request, "Đã ghi nhận cách xử lý khoản thanh toán dư.")
    return redirect("chi_tiet_hoa_don", id=source_invoice.pk)
