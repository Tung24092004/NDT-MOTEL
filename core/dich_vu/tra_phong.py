"""Atomic request and handover service for primary-tenant checkout."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import re

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.urls import reverse
from django.utils import timezone

from core.booking_identifiers import normalize_cccd
from core.dich_vu.bao_ve_luu_tru_chinh import (
    chiem_bao_ve_luu_tru_chinh,
    giai_phong_bao_ve_luu_tru_chinh,
)
from core.dich_vu.bao_ve_luu_tru_nguoi_o_cung import (
    giai_phong_bao_ve_luu_tru_nguoi_o_cung,
)
from core.dich_vu.luu_tru import (
    danh_gia_hop_dong,
    nguoi_thue_con_hop_dong_luu_tru_hieu_luc,
)
from core.dich_vu.quyen_ra_vao import grant_access, revoke_access
from core.dich_vu.tien_coc import normalize_confirmed_bank_reference
from core.dich_vu.hoa_don import (
    lap_ke_hoach_hoa_don_cuoi,
    phat_hanh_hoa_don_cuoi,
)
from core.dich_vu.chung_tu_thanh_toan import (
    create_for_checkout_refund,
    mark_reviewed,
)
from core.dich_vu.claim_giao_dich_ngan_hang import claim_outbound_transaction
from core.dich_vu.thong_bao import create_notification
from core.dich_vu.thong_bao_quan_tri import notify_admin_event
from core.dich_vu.vong_doi_hop_dong import dong_bo_vong_doi_hop_dong
from core.models import (
    BuTruCongNoBangCoc,
    ChuyenGiaoNguoiThueChinh,
    ChungTuThanhToan,
    ClaimGiaoDichNganHang,
    DanhTinhNguoiOCung,
    DatPhong,
    DuThuaThanhToanHoaDon,
    FaceProfile,
    HoaDon,
    HopDong,
    LichSuHopDong,
    LienKetDanhTinhDaXacMinh,
    NguoiOCungPhong,
    NguoiThue,
    NhatKyThaoTac,
    PayOSBankEvent,
    Phong,
    QuyenRaVao,
    QuyetToanCocDatPhong,
    QuyetToanCocTraPhong,
    ThanhToanCocDatPhong,
    YeuCauTraPhong,
)


CHECKOUT_PENDING = "cho_xac_nhan"
CHECKOUT_COMPLETED = "da_hoan_tat"
CHECKOUT_REJECTED = "tu_choi"
CHECKOUT_CANCELLED = "da_huy"
MAINTENANCE_REQUIRED = "can_bao_tri"
READY_TO_LET = "san_sang_cho_thue"
REFUND_DESTINATION_KEY = "thong_tin_nhan_hoan_tien"
BANK_ACCOUNT_PATTERN = re.compile(r"[0-9A-Za-z]{4,34}")


@dataclass(frozen=True)
class KetQuaDieuKienTraPhong:
    du_dieu_kien: bool
    ly_do: str = ""
    ma: str = ""
    tong_con_no: str = "0"
    trang_thai_coc: str = ""


@dataclass(frozen=True)
class DuKienQuyetToanCocTraPhong:
    tien_coc_thuc_nhan: Decimal
    cong_no: Decimal
    khau_tru_bo_sung: Decimal
    tong_khau_tru: Decimal
    tien_bu_tru_cong_no: Decimal
    tien_hoan: Decimal
    so_con_thieu: Decimal
    giao_dich_coc_id: int | None


@dataclass(frozen=True)
class KhaNangXacNhanQuyetToanTraPhong:
    """Read-only UI preflight; the write path must still validate again."""

    du_dieu_kien: bool
    coc_da_xac_dinh: bool
    hoa_don_du_dieu_kien: bool
    ly_do_chan: tuple[str, ...] = ()


def _require_idempotency_key(idempotency_key):
    if not idempotency_key or len(idempotency_key) > 64:
        raise ValidationError("Idempotency key không hợp lệ.")


def _require_admin(actor):
    if not getattr(actor, "is_authenticated", False) or not (
        actor.is_staff or actor.is_superuser
    ):
        raise ValidationError("Không có quyền xác nhận trả phòng.")


def _normalize_refund_destination(*, bank_name, account_number, account_holder):
    bank = " ".join((bank_name or "").split())
    account = "".join((account_number or "").split())
    holder = " ".join((account_holder or "").split())
    errors = {}
    if not bank or len(bank) > 100:
        errors["ngan_hang_nhan"] = "Vui lòng nhập ngân hàng nhận tiền hợp lệ."
    if not BANK_ACCOUNT_PATTERN.fullmatch(account):
        errors["so_tai_khoan_nhan"] = (
            "Số tài khoản nhận tiền phải có 4-34 ký tự chữ hoặc số."
        )
    if not holder or len(holder) > 150:
        errors["chu_tai_khoan_nhan"] = "Vui lòng nhập chủ tài khoản hợp lệ."
    if errors:
        raise ValidationError(errors)
    return {
        "phuong_thuc": "tai_khoan_ngan_hang",
        "ngan_hang": bank,
        "so_tai_khoan": account,
        "chu_tai_khoan": holder,
    }


def lay_thong_tin_nhan_hoan_tien(checkout, *, che_so_tai_khoan=False):
    """Read the request-owned refund destination without copying it elsewhere."""
    snapshot = (checkout.kiem_tra_he_thong or {}).get(REFUND_DESTINATION_KEY)
    if not isinstance(snapshot, dict):
        return None
    required = ("ngan_hang", "so_tai_khoan", "chu_tai_khoan")
    if not all(snapshot.get(field) for field in required):
        return None
    result = {field: snapshot[field] for field in required}
    if che_so_tai_khoan:
        account = result["so_tai_khoan"]
        result["so_tai_khoan"] = f"****{account[-4:]}"
    return result


def _locked_contract_context(contract_id):
    """Follow the established writer order: room -> tenant -> contract."""
    contract = (
        HopDong.objects.select_related(
            "dat_phong__phong",
            "dat_phong__nguoi_thue",
        )
        .get(pk=contract_id)
    )
    Phong.objects.select_for_update().get(pk=contract.dat_phong.phong_id)
    NguoiThue.objects.select_for_update().get(pk=contract.dat_phong.nguoi_thue_id)
    return (
        HopDong.objects.select_for_update()
        .select_related(
            "dat_phong__phong",
            "dat_phong__nguoi_thue",
        )
        .get(pk=contract_id)
    )


def _locked_request(request_id):
    return (
        YeuCauTraPhong.objects.select_for_update()
        .select_related(
            "hop_dong__dat_phong__phong",
            "hop_dong__dat_phong__nguoi_thue",
            "nguoi_thue",
            "phong",
        )
        .get(pk=request_id)
    )


def _eligible_invoice_queryset(contract, tenant):
    return (
        HoaDon.objects.filter(
            hop_dong=contract,
            nguoi_chiu_trach_nhiem=tenant,
            ngay_phat_hanh__isnull=False,
        )
        .exclude(trang_thai__in=("draft", "huy"))
        .order_by("nam", "thang", "pk")
    )


def _financial_snapshot(contract, *, tenant=None):
    tenant = tenant or contract.dat_phong.nguoi_thue
    outstanding = sum(
        (invoice.con_no for invoice in _eligible_invoice_queryset(contract, tenant)),
        start=Decimal("0"),
    )
    deposit = (
        ThanhToanCocDatPhong.objects.filter(dat_phong=contract.dat_phong)
        .order_by("-so_lan", "-pk")
        .first()
    )
    return {
        "tong_con_no": str(outstanding),
        "trang_thai_coc": deposit.trang_thai if deposit else "khong_co",
        "giao_dich_coc_id": deposit.pk if deposit else None,
    }


def _whole_amount(value, *, field, label):
    raw = "0" if value in (None, "") else value
    try:
        amount = Decimal(str(raw).strip())
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({field: f"{label} không hợp lệ."})
    if amount != amount.to_integral_value() or amount < 0:
        raise ValidationError({field: f"{label} phải là số nguyên không âm."})
    return amount


def _deposit_available(contract, *, for_update=False):
    manual_payment = models.Q(
        trang_thai__in=("da_xac_nhan", "da_doi_soat_thieu"),
        thoi_diem_thuc_nhan__isnull=False,
        ma_giao_dich_ngan_hang_xac_nhan_chuan__isnull=False,
        nguoi_xac_nhan__isnull=False,
    ) & ~models.Q(ma_giao_dich_ngan_hang_xac_nhan_chuan="")
    ocr_payment = models.Q(
        trang_thai="da_xac_nhan",
        nguon_xac_nhan="ocr_policy",
        thoi_diem_xac_nhan__isnull=False,
        so_tien_thuc_nhan=models.F("so_tien"),
        chung_tu__trang_thai="da_chap_nhan",
        chung_tu__ket_qua_ocr="dat",
        chung_tu__nguon_chap_nhan="ocr_policy",
        chung_tu__hash_anh__isnull=False,
        chung_tu__ma_giao_dich_ocr__isnull=False,
        chung_tu__thoi_diem_ocr__isnull=False,
    ) & ~models.Q(chung_tu__hash_anh="") & ~models.Q(chung_tu__ma_giao_dich_ocr="")
    payments = ThanhToanCocDatPhong.objects.filter(
        dat_phong=contract.dat_phong,
        so_tien_thuc_nhan__gt=0,
    )
    eligibility = manual_payment | ocr_payment
    # A provider claim can only exist after the new schema has been deployed.
    # This keeps legacy checkout usable before migration and after feature disable.
    if ClaimGiaoDichNganHang.objects.filter(
        nguon="payos", huong="inbound", ma_giao_dich_chuan__in=payments.values(
            "ma_giao_dich_ngan_hang_xac_nhan_chuan",
        ),
    ).exists():
        provider_event = PayOSBankEvent.objects.filter(
            payment_request__deposit_id=models.OuterRef("pk"), state=PayOSBankEvent.State.APPLIED,
            claim__nguon="payos", claim__huong="inbound",
            claim__ma_giao_dich_chuan=models.OuterRef("ma_giao_dich_ngan_hang_xac_nhan_chuan"),
            amount=models.OuterRef("so_tien_thuc_nhan"),
        )
        payments = payments.annotate(provider_verified=models.Exists(provider_event))
        eligibility |= models.Q(trang_thai="da_xac_nhan", nguon_xac_nhan="payos",
                               thoi_diem_thuc_nhan__isnull=False, provider_verified=True)
    payments = payments.filter(eligibility).order_by("-so_lan", "-pk")
    if for_update:
        payments = payments.select_for_update()
    payments = list(payments[:2])
    if len(payments) > 1:
        raise ValidationError(
            "Có nhiều giao dịch cọc thực nhận chưa được hợp nhất; cần đối soát trước khi trả phòng."
        )
    payment = payments[0] if payments else None
    if payment is None:
        return Decimal("0"), None
    evidence = ChungTuThanhToan.objects.filter(
        giao_dich_coc=payment, trang_thai="da_chap_nhan",
    )
    if payment.nguon_xac_nhan == "ocr_policy":
        evidence = evidence.filter(
            ket_qua_ocr="dat",
            nguon_chap_nhan="ocr_policy",
            hash_anh__isnull=False,
            ma_giao_dich_ocr__isnull=False,
            thoi_diem_ocr__isnull=False,
        ).exclude(hash_anh="").exclude(ma_giao_dich_ocr="")
    if not getattr(payment, "provider_verified", False) and not evidence.exists():
        return Decimal("0"), payment
    refunded = QuyetToanCocDatPhong.objects.filter(
        giao_dich_coc=payment,
        ket_qua="hoan_tien",
    ).aggregate(total=models.Sum("so_tien"))["total"] or Decimal("0")
    return max(payment.so_tien_thuc_nhan - refunded, Decimal("0")), payment


def _validate_checkout_deposit(contract, *, for_update=False):
    available, payment = _deposit_available(contract, for_update=for_update)
    agreed = contract.tien_coc or Decimal("0")
    if agreed > 0 and payment is None:
        raise ValidationError(
            "Hợp đồng có cọc thỏa thuận nhưng không có giao dịch thực nhận đã đối soát; "
            "không thể tự quyết toán."
        )
    if payment is not None and available == 0 and payment.so_tien_thuc_nhan > 0:
        refunded = QuyetToanCocDatPhong.objects.filter(
            giao_dich_coc=payment, ket_qua="hoan_tien",
        ).aggregate(total=models.Sum("so_tien"))["total"] or Decimal("0")
        if refunded < payment.so_tien_thuc_nhan:
            raise ValidationError("Giao dịch cọc chưa có chứng từ đối soát hợp lệ.")
    return available, payment


def _ensure_no_pending_invoice_evidence(contract, tenant):
    if ChungTuThanhToan.objects.filter(
        hoa_don__in=_eligible_invoice_queryset(contract, tenant),
        trang_thai="cho_doi_soat",
    ).exists():
        raise ValidationError(
            "Có chứng từ thanh toán hóa đơn đang chờ đối soát; cần xử lý trước khi bù trừ cọc."
        )


def tinh_quyet_toan_coc_tra_phong(
    *, request, khau_tru_bo_sung=0, ly_do_khau_tru="",
    cong_no_bo_sung=0,
):
    """Read-only, server-derived checkout settlement preview."""
    existing = getattr(request, "quyet_toan_coc_tra_phong", None)
    if existing is not None:
        return DuKienQuyetToanCocTraPhong(
            existing.tien_coc_thuc_nhan,
            existing.cong_no_chot,
            existing.khau_tru_bo_sung,
            existing.tong_khau_tru,
            existing.tien_bu_tru_cong_no,
            existing.tien_hoan,
            existing.so_con_thieu,
            existing.giao_dich_coc_id,
        )
    additional = _whole_amount(
        khau_tru_bo_sung,
        field="khau_tru_bo_sung",
        label="Khoản khấu trừ bổ sung",
    )
    projected_debt = _whole_amount(
        cong_no_bo_sung,
        field="cong_no_bo_sung",
        label="Công nợ dự kiến bổ sung",
    )
    reason = (ly_do_khau_tru or "").strip()
    if additional > 0 and not reason:
        raise ValidationError({
            "ly_do_khau_tru": "Cần nêu lý do cho khoản khấu trừ bổ sung.",
        })
    deposit, payment = _deposit_available(request.hop_dong)
    debt = sum(
        (
            invoice.con_no
            for invoice in _eligible_invoice_queryset(
                request.hop_dong, request.nguoi_thue,
            )
        ),
        start=Decimal("0"),
    )
    debt += projected_debt
    total = debt + additional
    return DuKienQuyetToanCocTraPhong(
        deposit,
        debt,
        additional,
        total,
        min(deposit, debt),
        max(deposit - total, Decimal("0")),
        max(total - deposit, Decimal("0")),
        payment.pk
        if payment and payment.trang_thai in ("da_xac_nhan", "da_doi_soat_thieu")
        else None,
    )


def _record_checkout_deposit_settlement(
    *, request, actor, khau_tru_bo_sung=0, ly_do_khau_tru="",
    refund_reference="",
):
    existing = QuyetToanCocTraPhong.objects.select_for_update().filter(
        yeu_cau_tra_phong=request,
    ).first()
    if existing:
        return existing, False

    # Re-lock financial inputs after the room/tenant/contract writer locks.
    _deposit_available(request.hop_dong, for_update=True)
    invoices = list(
        _eligible_invoice_queryset(request.hop_dong, request.nguoi_thue)
        .select_for_update()
    )
    preview = tinh_quyet_toan_coc_tra_phong(
        request=request,
        khau_tru_bo_sung=khau_tru_bo_sung,
        ly_do_khau_tru=ly_do_khau_tru,
    )
    if preview.tien_hoan > 0 and not lay_thong_tin_nhan_hoan_tien(request):
        raise ValidationError(
            "Yêu cầu trả phòng chưa có thông tin tài khoản nhận hoàn tiền."
        )
    reference = normalize_confirmed_bank_reference(refund_reference)
    if preview.tien_hoan == 0 and reference:
        raise ValidationError({
            "ma_giao_dich_hoan_tien": "Không phát sinh tiền hoàn nên không cần mã giao dịch.",
        })
    if preview.tien_hoan > 0 and reference:
        raise ValidationError({
            "ma_giao_dich_hoan_tien": (
                "Chỉ ghi nhận mã hoàn tiền cùng chứng từ ở bước xác nhận hoàn tiền."
            ),
        })
    refund_completed = False
    settlement = QuyetToanCocTraPhong.objects.create(
        yeu_cau_tra_phong=request,
        giao_dich_coc_id=preview.giao_dich_coc_id,
        nguoi_nhan=request.nguoi_thue,
        tien_coc_thuc_nhan=preview.tien_coc_thuc_nhan,
        cong_no_chot=preview.cong_no,
        khau_tru_bo_sung=preview.khau_tru_bo_sung,
        ly_do_khau_tru=(ly_do_khau_tru or "").strip(),
        tong_khau_tru=preview.tong_khau_tru,
        tien_bu_tru_cong_no=preview.tien_bu_tru_cong_no,
        tien_hoan=preview.tien_hoan,
        so_con_thieu=preview.so_con_thieu,
        trang_thai_hoan=(
            "khong_phat_sinh"
            if preview.tien_hoan == 0
            else "da_hoan_tien" if refund_completed else "cho_hoan_tien"
        ),
        ma_giao_dich_hoan_tien=reference if refund_completed else None,
        thoi_diem_hoan_tien=timezone.now() if refund_completed else None,
        nguoi_xac_nhan=actor,
    )

    remaining = preview.tien_bu_tru_cong_no
    for invoice in invoices:
        if remaining <= 0:
            break
        amount = min(invoice.con_no, remaining)
        if amount <= 0:
            continue
        BuTruCongNoBangCoc.objects.create(
            quyet_toan=settlement,
            hoa_don=invoice,
            so_tien=amount,
        )
        remaining -= amount
    if remaining != 0:
        raise ValidationError("Không thể phân bổ đủ tiền cọc bù trừ công nợ.")

    _audit(
        actor,
        "cap_nhat",
        request,
        title="Ghi nhận quyết toán cọc trả phòng",
        content="Đã chốt snapshot quyết toán và phân bổ bù trừ công nợ.",
        after={
            "quyet_toan_id": settlement.pk,
            "tien_coc_thuc_nhan": str(settlement.tien_coc_thuc_nhan),
            "cong_no_chot": str(settlement.cong_no_chot),
            "khau_tru_bo_sung": str(settlement.khau_tru_bo_sung),
            "tien_hoan": str(settlement.tien_hoan),
            "so_con_thieu": str(settlement.so_con_thieu),
            "trang_thai_hoan": settlement.trang_thai_hoan,
        },
    )
    return settlement, True


@transaction.atomic
def xac_nhan_da_hoan_tien_coc_tra_phong(
    *, request_id, actor, refund_reference, uploaded_evidence=None,
):
    """Record an externally completed refund; never initiates a transfer."""
    _require_admin(actor)
    request = _locked_request(request_id)
    settlement = QuyetToanCocTraPhong.objects.select_for_update().filter(
        yeu_cau_tra_phong=request,
    ).first()
    if settlement is None:
        raise ValidationError("Yêu cầu chưa có quyết toán cọc.")
    reference = normalize_confirmed_bank_reference(refund_reference)
    if not reference:
        raise ValidationError({
            "ma_giao_dich_hoan_tien": "Cần mã giao dịch hoàn tiền thực tế.",
        })
    if settlement.trang_thai_hoan == "da_hoan_tien":
        if settlement.ma_giao_dich_hoan_tien == reference:
            return settlement, False
        raise ValidationError("Khoản hoàn tiền đã được ghi nhận bằng giao dịch khác.")
    if settlement.trang_thai_hoan != "cho_hoan_tien" or settlement.tien_hoan <= 0:
        raise ValidationError("Quyết toán này không có khoản hoàn tiền đang chờ.")
    if QuyetToanCocTraPhong.objects.select_for_update().filter(
        ma_giao_dich_hoan_tien=reference,
    ).exclude(pk=settlement.pk).exists():
        raise ValidationError("Mã giao dịch hoàn tiền đã được sử dụng.")
    if QuyetToanCocDatPhong.objects.select_for_update().filter(
        ma_giao_dich_hoan_tien=reference,
    ).exists() or DuThuaThanhToanHoaDon.objects.select_for_update().filter(
        ma_giao_dich_hoan=reference,
    ).exists():
        raise ValidationError("Mã giao dịch hoàn tiền đã được sử dụng ở nghiệp vụ khác.")
    if uploaded_evidence is None:
        raise ValidationError("Cần tải chứng từ hoàn tiền để Admin đối soát.")

    evidence = None
    try:
        evidence = create_for_checkout_refund(
            actor=actor,
            settlement=settlement,
            uploaded=uploaded_evidence,
            refund_reference=reference,
        )
        claim_outbound_transaction(
            reference=reference,
            source="hoan_coc_tra_phong",
            target=f"checkout_deposit:{settlement.pk}",
            evidence=evidence,
        )
        mark_reviewed(
            evidence,
            accepted=True,
            reviewer=actor,
            note="Admin xác nhận chứng từ giao dịch hoàn tiền trả phòng.",
            acceptance_source="admin_refund_manual",
        )
        settlement.trang_thai_hoan = "da_hoan_tien"
        settlement.ma_giao_dich_hoan_tien = reference
        settlement.thoi_diem_hoan_tien = timezone.now()
        settlement.save(update_fields=[
            "trang_thai_hoan",
            "ma_giao_dich_hoan_tien",
            "thoi_diem_hoan_tien",
        ])
        _audit(
            actor,
            "cap_nhat",
            request,
            title="Xác nhận đã hoàn tiền cọc",
            content="Admin đã kiểm tra chứng từ và ghi nhận giao dịch hoàn tiền thực tế.",
            before={"trang_thai_hoan": "cho_hoan_tien"},
            after={
                "trang_thai_hoan": settlement.trang_thai_hoan,
                "ma_giao_dich_hoan_tien": reference,
                "chung_tu_id": evidence.pk,
            },
        )
        create_notification(
            recipient=settlement.nguoi_nhan,
            reference=f"CHECKOUT_SETTLEMENT:{settlement.pk}:REFUNDED",
            notice_type="thanh_toan",
            priority="quan_trong",
            title="Đã xác nhận hoàn tiền cọc",
            text=(
                f"Khoản hoàn cọc {settlement.tien_hoan:,.0f} VNĐ đã được "
                "Admin đối soát chứng từ."
            ),
            url=reverse("chi_tiet_hop_dong_cua_toi", args=[request.hop_dong_id]),
        )
        return settlement, True
    except Exception:
        if evidence and evidence.anh and evidence.anh.name:
            evidence.anh.storage.delete(evidence.anh.name)
        raise


def _first_day_next_month(day):
    return date(day.year + (day.month == 12), (day.month % 12) + 1, 1)


def _locked_successor(contract, today):
    candidate = (
        NguoiOCungPhong.objects
        .filter(
            hop_dong=contract,
            trang_thai="dang_o",
            da_xac_minh_boi_admin=True,
            ngay_vao__lte=today,
        )
        .filter(models.Q(ngay_ra__isnull=True) | models.Q(ngay_ra__gte=today))
        .order_by("ngay_vao", "pk")
        .values("pk", "identity_id")
        .first()
    )
    if candidate is None:
        return None, None, None

    DanhTinhNguoiOCung.objects.select_for_update().get(pk=candidate["identity_id"])
    resident = (
        NguoiOCungPhong.objects.select_for_update()
        .select_related("identity")
        .get(pk=candidate["pk"])
    )
    if (
        resident.hop_dong_id != contract.pk
        or resident.trang_thai != "dang_o"
        or not resident.da_xac_minh_boi_admin
        or resident.ngay_vao > today
        or (resident.ngay_ra is not None and resident.ngay_ra < today)
    ):
        raise ValidationError("Nguoi ke nhiem khong con la cu dan hop le.")

    link = (
        LienKetDanhTinhDaXacMinh.objects.select_for_update()
        .select_related("user")
        .filter(
            danh_tinh_id=resident.identity_id,
            revoked_at__isnull=True,
            active_identity_key=resident.identity_id,
        )
        .first()
    )
    if link is None or link.active_user_key != link.user_id or not link.user.is_active:
        raise ValidationError("Nguoi ke nhiem chua co tai khoan danh tinh hop le.")

    tenant = (
        NguoiThue.objects.select_for_update()
        .filter(tai_khoan_id=link.user_id, dang_hoat_dong=True)
        .first()
    )
    if tenant is None:
        raise ValidationError("Nguoi ke nhiem chua co ho so NguoiThue dang hoat dong.")
    if (
        not resident.identity.cccd
        or normalize_cccd(tenant.cccd) != normalize_cccd(resident.identity.cccd)
        or len(normalize_cccd(tenant.cccd)) != 12
    ):
        raise ValidationError("CCCD ho so NguoiThue khong khop danh tinh nguoi ke nhiem.")
    if nguoi_thue_con_hop_dong_luu_tru_hieu_luc(tenant):
        raise ValidationError("Nguoi ke nhiem dang co hop dong luu tru hieu luc khac.")

    return resident, tenant, link


def _rebind_successor_face_profile(resident, tenant):
    identity_profile = (
        FaceProfile.objects.select_for_update()
        .filter(danh_tinh_nguoi_o_cung_id=resident.identity_id)
        .first()
    )
    tenant_profile = (
        FaceProfile.objects.select_for_update()
        .filter(nguoi_thue=tenant)
        .first()
    )
    if identity_profile and tenant_profile and identity_profile.pk != tenant_profile.pk:
        raise ValidationError("Nguoi ke nhiem co nhieu ho so Face ID xung dot.")
    if not identity_profile:
        return tenant_profile

    identity_profile.nguoi_thue = tenant
    identity_profile.danh_tinh_nguoi_o_cung = None
    identity_profile.nguoi_o_cung = None
    identity_profile.loai_chu_the = "nguoi_thue"
    identity_profile.save(update_fields=[
        "nguoi_thue", "danh_tinh_nguoi_o_cung", "nguoi_o_cung",
        "loai_chu_the", "ngay_cap_nhat",
    ])
    return identity_profile


def _revoke_role_access(*, contract, tenant=None, resident=None, today):
    rights = QuyenRaVao.objects.select_for_update().filter(
        hop_dong=contract,
        phong_id=contract.dat_phong.phong_id,
    ).exclude(trang_thai__in=("het_han", "bi_thu_hoi"))
    if tenant is not None:
        rights = rights.filter(
            nguoi_thue=tenant, nguoi_o_cung__isnull=True, loai_quyen="chu_phong",
        )
    else:
        rights = rights.filter(
            nguoi_thue__isnull=True, nguoi_o_cung=resident, loai_quyen="nguoi_o_cung",
        )
    for right in rights.order_by("pk"):
        revoke_access(
            permission_id=right.pk,
            status="bi_thu_hoi",
            end_date=today,
            note="Thu hoi do chuyen giao nguoi thue chinh.",
        )


def _complete_request_after_handover(request, *, actor, note, contract, old_tenant, new_tenant):
    request.trang_thai = CHECKOUT_COMPLETED
    request.tinh_trang_ban_giao = READY_TO_LET
    request.nguoi_xu_ly = actor
    request.ngay_xu_ly = timezone.now()
    request.ghi_chu_xu_ly = note
    request.nguon_ket_thuc = "tra_phong_ban_giao"
    request.kiem_tra_he_thong = {
        **(request.kiem_tra_he_thong or {}),
        "luc_hoan_tat": _financial_snapshot(contract, tenant=old_tenant),
        "chuyen_nguoi_thue_chinh": {
            "nguoi_thue_cu_id": old_tenant.pk,
            "nguoi_thue_moi_id": new_tenant.pk,
        },
        "cong_no_cu_khong_chuyen": True,
        "coc_giu_nguyen_va_chuyen_quyen": True,
    }
    request.revision += 1
    request.save()


def _validate_prior_debt_before_primary_handover(contract, tenant, *, today):
    """Never transfer the entire deposit while prior-period tenant debt remains.

    The handover-date invoice is deliberately excluded: it remains assigned to
    the outgoing tenant, as under the existing financial-effective-date policy.
    Earlier debts must be cleared before transferring ownership of the deposit;
    this path has no immutable split/offset settlement for the old debtor.
    """
    unpaid = []
    for invoice in _eligible_invoice_queryset(contract, tenant):
        if (invoice.nam, invoice.thang) >= (today.year, today.month):
            continue
        debt = invoice.con_no
        if debt > 0:
            unpaid.append(f"{invoice.thang:02d}/{invoice.nam}: {debt:,.0f} VND")
    if unpaid:
        raise ValidationError(
            "Người thuê chính còn công nợ kỳ trước (" + "; ".join(unpaid)
            + "). Chưa thể chuyển toàn bộ cọc sang người kế nhiệm; "
            "cần thanh toán hoặc xử lý công nợ an toàn trước."
        )


def _handover_primary_tenant(*, request, contract, actor, today, note, room_condition):
    resident, new_tenant, _link = _locked_successor(contract, today)
    if resident is None:
        return None
    if room_condition == MAINTENANCE_REQUIRED:
        raise ValidationError("Khong the chuyen chu phong khi phong duoc danh dau can bao tri.")
    # Financial guard: do not grant the successor all of the old tenant's
    # deposit while issued bills from earlier months remain unpaid.
    _validate_prior_debt_before_primary_handover(
        contract, request.nguoi_thue, today=today,
    )

    existing = ChuyenGiaoNguoiThueChinh.objects.select_for_update().filter(
        yeu_cau_tra_phong=request,
    ).first()
    if existing:
        return existing

    booking = DatPhong.objects.select_for_update().get(pk=contract.dat_phong_id)
    old_tenant = contract.dat_phong.nguoi_thue
    if booking.nguoi_thue_id != old_tenant.pk or request.nguoi_thue_id != old_tenant.pk:
        raise ValidationError("Nguoi thue chinh hien tai khong khop yeu cau tra phong.")

    available_deposit, evidenced_deposit = _validate_checkout_deposit(
        contract, for_update=True,
    )
    transfer_at = timezone.now()
    handover = ChuyenGiaoNguoiThueChinh.objects.create(
        hop_dong=contract,
        yeu_cau_tra_phong=request,
        nguoi_thue_cu=old_tenant,
        nguoi_thue_moi=new_tenant,
        luu_tru_ke_nhiem=resident,
        giao_dich_coc=evidenced_deposit,
        tien_coc_chuyen_quyen=available_deposit,
        thoi_diem_chuyen_giao=transfer_at,
        ngay_hieu_luc_tai_chinh=_first_day_next_month(today),
        nguoi_xac_nhan=actor,
    )

    giai_phong_bao_ve_luu_tru_chinh(contract)
    giai_phong_bao_ve_luu_tru_nguoi_o_cung(resident)
    _revoke_role_access(contract=contract, tenant=old_tenant, today=today)
    _revoke_role_access(contract=contract, resident=resident, today=today)

    resident.trang_thai = "da_roi"
    resident.ngay_ra = today
    resident.ghi_chu = (f"{resident.ghi_chu}\nChuyen thanh nguoi thue chinh luc {transfer_at.isoformat()}.").strip()
    resident.save(update_fields=[
        "trang_thai", "ngay_ra", "ghi_chu", "active_identity_key", "ngay_cap_nhat",
    ])
    contract.so_nguoi_o = 1 + NguoiOCungPhong.objects.filter(
        hop_dong=contract,
        trang_thai="dang_o",
    ).count()
    contract.save(update_fields=["so_nguoi_o", "ngay_cap_nhat"])

    booking.nguoi_thue = new_tenant
    booking.save(update_fields=["nguoi_thue", "ngay_cap_nhat"])
    contract.dat_phong = booking

    if not nguoi_thue_con_hop_dong_luu_tru_hieu_luc(old_tenant):
        old_tenant.trang_thai_luu_tru = "da_tra_phong"
        old_tenant.save(update_fields=["trang_thai_luu_tru", "ngay_cap_nhat"])
    new_tenant.trang_thai_luu_tru = "dang_o"
    new_tenant.save(update_fields=["trang_thai_luu_tru", "ngay_cap_nhat"])

    _rebind_successor_face_profile(resident, new_tenant)
    chiem_bao_ve_luu_tru_chinh(contract)
    grant_access(
        contract_id=contract.pk,
        tenant_id=new_tenant.pk,
        source="duyet_ghep",
        actor=actor,
        start_date=today,
        end_date=contract.ngay_ket_thuc,
        note="Cap lai theo chuyen giao nguoi thue chinh.",
    )

    _complete_request_after_handover(
        request, actor=actor, note=note, contract=contract,
        old_tenant=old_tenant, new_tenant=new_tenant,
    )
    LichSuHopDong.objects.create(
        hop_dong=contract,
        hanh_dong="cap_nhat",
        trang_thai_cu=contract.trang_thai,
        trang_thai_moi=contract.trang_thai,
        noi_dung=(
            f"Chuyen nguoi thue chinh tu {old_tenant.ho_ten} "
            f"sang {new_tenant.ho_ten}; trach nhiem tai chinh co hieu luc "
            f"tu {handover.ngay_hieu_luc_tai_chinh:%d/%m/%Y}."
        ),
        nguoi_thuc_hien=actor,
    )
    create_notification(
        recipient=old_tenant,
        reference=f"CHECKOUT_REQUEST:{request.pk}:PRIMARY_HANDOVER:OLD",
        notice_type="hop_dong",
        priority="quan_trong",
        title="Đã hoàn tất bàn giao người thuê chính",
        text=(
            f"Phòng {request.phong.so_phong} đã được bàn giao; trách nhiệm "
            f"tài chính mới chuyển sang {new_tenant.ho_ten} từ "
            f"{handover.ngay_hieu_luc_tai_chinh:%d/%m/%Y}."
        ),
        url=reverse("chi_tiet_hop_dong_cua_toi", args=[contract.pk]),
    )
    create_notification(
        recipient=new_tenant,
        reference=f"CHECKOUT_REQUEST:{request.pk}:PRIMARY_HANDOVER:NEW",
        notice_type="hop_dong",
        priority="quan_trong",
        title="Bạn đã trở thành người thuê chính",
        text=(
            f"Quyền người thuê chính phòng {request.phong.so_phong} đã được chuyển giao. "
            f"Cọc thực nhận còn khả dụng: {available_deposit:,.0f} VNĐ."
        ),
        url=reverse("chi_tiet_hop_dong_cua_toi", args=[contract.pk]),
    )
    return handover


def _condition_for_contract(contract, *, today=None):
    if today is None:
        today = timezone.localdate()

    status = danh_gia_hop_dong(contract, today)
    snapshot = _financial_snapshot(contract)
    if not status.du_dieu_kien:
        return KetQuaDieuKienTraPhong(
            False,
            status.ly_do,
            status.ma_trang_thai,
            snapshot["tong_con_no"],
            snapshot["trang_thai_coc"],
        )

    return KetQuaDieuKienTraPhong(
        True,
        tong_con_no=snapshot["tong_con_no"],
        trang_thai_coc=snapshot["trang_thai_coc"],
    )


def kiem_tra_dieu_kien_gui(*, actor, contract_id, today=None):
    """Read-only eligibility check for a tenant's checkout request."""
    if not getattr(actor, "is_authenticated", False):
        return KetQuaDieuKienTraPhong(False, "Cần đăng nhập để gửi yêu cầu.", "chua_dang_nhap")

    contract = (
        HopDong.objects.select_related("dat_phong__nguoi_thue")
        .filter(pk=contract_id)
        .first()
    )
    if not contract:
        return KetQuaDieuKienTraPhong(False, "Không tìm thấy hợp đồng.", "khong_tim_thay")
    if contract.dat_phong.nguoi_thue.tai_khoan_id != actor.pk:
        return KetQuaDieuKienTraPhong(False, "Bạn không có quyền gửi yêu cầu cho hợp đồng này.", "khong_co_quyen")
    return _condition_for_contract(contract, today=today)


def kiem_tra_dieu_kien_hoan_tat(*, request, today=None):
    """Recheck the contract at handover time; debt and deposit remain warnings."""
    if request.hop_dong_id != request.hop_dong.pk:
        return KetQuaDieuKienTraPhong(False, "Liên kết hợp đồng không nhất quán.", "sai_hop_dong")
    if request.nguoi_thue_id != request.hop_dong.dat_phong.nguoi_thue_id:
        return KetQuaDieuKienTraPhong(False, "Người thuê không khớp hợp đồng.", "sai_nguoi_thue")
    if request.phong_id != request.hop_dong.dat_phong.phong_id:
        return KetQuaDieuKienTraPhong(False, "Phòng không khớp hợp đồng.", "sai_phong")
    return _condition_for_contract(request.hop_dong, today=today)


def danh_gia_kha_nang_xac_nhan_quyet_toan(
    *, request, today=None, cho_phep_nhap_chi_so_cong_to=False,
):
    """Assess persisted checkout inputs without writing or replacing POST checks.

    Meter readings are form inputs, so neutral readings are used only to let the
    invoice planner validate persisted prerequisites. The real readings and the
    full plan are validated again by ``xac_nhan_ban_giao_va_tra_phong``.
    """
    if getattr(request, "quyet_toan_coc_tra_phong", None) is not None:
        return KhaNangXacNhanQuyetToanTraPhong(True, True, True)

    today = today or timezone.localdate()
    reasons = []
    condition = kiem_tra_dieu_kien_hoan_tat(request=request, today=today)
    if not condition.du_dieu_kien:
        reasons.append(condition.ly_do)

    deposit_ready = True
    try:
        _validate_checkout_deposit(request.hop_dong)
    except ValidationError as exc:
        deposit_ready = False
        reasons.extend(exc.messages)

    try:
        _ensure_no_pending_invoice_evidence(request.hop_dong, request.nguoi_thue)
    except ValidationError as exc:
        reasons.extend(exc.messages)

    invoice_ready = True
    room = request.hop_dong.dat_phong.phong
    if room.che_do_dien == "cong_to_that":
        invoice_ready = bool(cho_phep_nhap_chi_so_cong_to)
        if not invoice_ready:
            reasons.append(
                "Phòng dùng công tơ thực tế; cần nhập chỉ số cuối tại thời điểm bàn giao để xác nhận."
            )
    else:
        try:
            final_plan = lap_ke_hoach_hoa_don_cuoi(
                contract=request.hop_dong,
                handover_date=today,
            )
        except ValidationError as exc:
            invoice_ready = False
            reasons.extend(exc.messages)
        else:
            preview = tinh_quyet_toan_coc_tra_phong(
                request=request,
                cong_no_bo_sung=final_plan.tong_tien,
            )
            if (
                preview.tien_hoan > 0
                and not lay_thong_tin_nhan_hoan_tien(request)
            ):
                reasons.append(
                    "Yêu cầu trả phòng chưa có thông tin tài khoản nhận hoàn tiền."
                )

    unique_reasons = tuple(dict.fromkeys(reason for reason in reasons if reason))
    return KhaNangXacNhanQuyetToanTraPhong(
        du_dieu_kien=not unique_reasons,
        coc_da_xac_dinh=deposit_ready,
        hoa_don_du_dieu_kien=invoice_ready,
        ly_do_chan=unique_reasons,
    )


def _audit(actor, action, request, *, title, content, before=None, after=None):
    NhatKyThaoTac.objects.create(
        nguoi_thuc_hien=actor,
        hanh_dong=action,
        module="Trả phòng",
        doi_tuong="YeuCauTraPhong",
        doi_tuong_id=request.pk,
        tieu_de=title,
        noi_dung=content,
        du_lieu_cu=before,
        du_lieu_moi=after,
    )


@transaction.atomic
def tao_yeu_cau_tra_phong(
    *,
    actor,
    contract_id,
    ngay_tra_du_kien,
    idempotency_key,
    ghi_chu="",
    ngan_hang_nhan="",
    so_tai_khoan_nhan="",
    chu_tai_khoan_nhan="",
):
    """Create one pending request for the tenant's current primary contract."""
    _require_idempotency_key(idempotency_key)
    if not isinstance(ngay_tra_du_kien, date):
        raise ValidationError("Ngày trả dự kiến không hợp lệ.")
    if ngay_tra_du_kien < timezone.localdate():
        raise ValidationError("Ngày trả dự kiến không thể ở quá khứ.")

    contract = _locked_contract_context(contract_id)
    if contract.dat_phong.nguoi_thue.tai_khoan_id != getattr(actor, "pk", None):
        raise ValidationError("Bạn không có quyền gửi yêu cầu cho hợp đồng này.")

    refund_destination = _normalize_refund_destination(
        bank_name=ngan_hang_nhan,
        account_number=so_tai_khoan_nhan,
        account_holder=chu_tai_khoan_nhan,
    )

    existing = YeuCauTraPhong.objects.select_for_update().filter(
        nguoi_thue=contract.dat_phong.nguoi_thue,
        ma_idempotency=idempotency_key,
    ).first()
    if existing:
        return existing, False

    condition = _condition_for_contract(contract)
    if not condition.du_dieu_kien:
        raise ValidationError(condition.ly_do)

    pending = YeuCauTraPhong.objects.select_for_update().filter(
        hop_dong=contract,
        trang_thai=CHECKOUT_PENDING,
    ).first()
    if pending:
        return pending, False

    request = YeuCauTraPhong.objects.create(
        hop_dong=contract,
        nguoi_thue=contract.dat_phong.nguoi_thue,
        phong=contract.dat_phong.phong,
        ngay_tra_du_kien=ngay_tra_du_kien,
        ghi_chu_nguoi_thue=(ghi_chu or "").strip(),
        ma_idempotency=idempotency_key,
        kiem_tra_he_thong={
            "luc_gui": _financial_snapshot(contract),
            REFUND_DESTINATION_KEY: refund_destination,
        },
    )
    _audit(
        actor,
        "tao",
        request,
        title="Tạo yêu cầu trả phòng",
        content="Tenant đã gửi yêu cầu trả phòng; chưa làm thay đổi hợp đồng.",
        after={"trang_thai": request.trang_thai, "revision": request.revision},
    )
    notify_admin_event(
        reference=f"CHECKOUT_REQUEST:{request.pk}:CREATED",
        notification_type="hop_dong",
        title="Yêu cầu trả phòng mới",
        text=(
            f"{request.nguoi_thue.ho_ten} đã gửi yêu cầu trả phòng "
            f"{request.phong.so_phong}, dự kiến ngày "
            f"{request.ngay_tra_du_kien:%d/%m/%Y}."
        ),
        url=reverse("chi_tiet_yeu_cau_tra_phong", args=[request.pk]),
    )
    return request, True


@transaction.atomic
def huy_yeu_cau_tra_phong(*, request_id, actor):
    request = _locked_request(request_id)
    if request.nguoi_thue.tai_khoan_id != getattr(actor, "pk", None):
        raise ValidationError("Bạn không có quyền hủy yêu cầu này.")
    if request.trang_thai == CHECKOUT_CANCELLED:
        return request, False
    if request.trang_thai != CHECKOUT_PENDING:
        raise ValidationError("Chỉ có thể hủy yêu cầu đang chờ xác nhận.")

    request.trang_thai = CHECKOUT_CANCELLED
    request.nguoi_xu_ly = actor
    request.ngay_xu_ly = timezone.now()
    request.ghi_chu_xu_ly = "Tenant đã hủy yêu cầu trước khi bàn giao."
    request.revision += 1
    request.save()
    _audit(
        actor,
        "huy",
        request,
        title="Hủy yêu cầu trả phòng",
        content=request.ghi_chu_xu_ly,
        before={"trang_thai": CHECKOUT_PENDING},
        after={"trang_thai": request.trang_thai, "revision": request.revision},
    )
    return request, True


@transaction.atomic
def tu_choi_yeu_cau_tra_phong(*, request_id, actor, ly_do):
    _require_admin(actor)
    request = _locked_request(request_id)
    reason = (ly_do or "").strip()
    if not reason:
        raise ValidationError("Cần nêu lý do từ chối trả phòng.")
    if request.trang_thai == CHECKOUT_REJECTED:
        return request, False
    if request.trang_thai != CHECKOUT_PENDING:
        raise ValidationError("Chỉ có thể từ chối yêu cầu đang chờ xác nhận.")

    request.trang_thai = CHECKOUT_REJECTED
    request.nguoi_xu_ly = actor
    request.ngay_xu_ly = timezone.now()
    request.ghi_chu_xu_ly = reason
    request.revision += 1
    request.save()
    _audit(
        actor,
        "tu_choi",
        request,
        title="Từ chối yêu cầu trả phòng",
        content=reason,
        before={"trang_thai": CHECKOUT_PENDING},
        after={"trang_thai": request.trang_thai, "revision": request.revision},
    )
    create_notification(
        recipient=request.nguoi_thue,
        reference=f"CHECKOUT_REQUEST:{request.pk}:REJECTED",
        notice_type="hop_dong",
        priority="quan_trong",
        title="Yêu cầu trả phòng đã bị từ chối",
        text=f"Yêu cầu trả phòng {request.phong.so_phong} đã bị từ chối. Lý do: {reason}",
        url=reverse("chi_tiet_hop_dong_cua_toi", args=[request.hop_dong_id]),
    )
    return request, True


def _expire_pending_request(request, actor, reason):
    request.trang_thai = CHECKOUT_CANCELLED
    request.nguoi_xu_ly = actor
    request.ngay_xu_ly = timezone.now()
    request.ghi_chu_xu_ly = reason
    request.revision += 1
    request.save()
    _audit(
        actor,
        "huy",
        request,
        title="Hủy yêu cầu trả phòng đã quá hạn",
        content=reason,
        before={"trang_thai": CHECKOUT_PENDING},
        after={"trang_thai": request.trang_thai, "revision": request.revision},
    )


@transaction.atomic
def xac_nhan_ban_giao_va_tra_phong(
    *,
    request_id,
    actor,
    tinh_trang_ban_giao,
    ghi_chu="",
    khau_tru_bo_sung=0,
    ly_do_khau_tru="",
    refund_reference="",
    chi_so_dien_cu="",
    chi_so_dien_moi="",
):
    """Perform one handover confirmation and delegate closure to the lifecycle."""
    _require_admin(actor)
    if tinh_trang_ban_giao not in {READY_TO_LET, MAINTENANCE_REQUIRED}:
        raise ValidationError("Tình trạng bàn giao phòng không hợp lệ.")

    request = _locked_request(request_id)
    if request.trang_thai == CHECKOUT_COMPLETED:
        return request, False
    if request.trang_thai != CHECKOUT_PENDING:
        raise ValidationError("Chỉ có thể xác nhận yêu cầu đang chờ bàn giao.")

    contract = _locked_contract_context(request.hop_dong_id)
    request.hop_dong = contract
    today = timezone.localdate()
    if contract.ngay_ket_thuc < today:
        dong_bo_vong_doi_hop_dong(contract, actor=actor, today=today)
        _expire_pending_request(
            request,
            actor,
            "Hợp đồng đã hết hạn trước thời điểm Admin xác nhận bàn giao.",
        )
        return request, True

    condition = kiem_tra_dieu_kien_hoan_tat(request=request, today=today)
    if not condition.du_dieu_kien:
        raise ValidationError(condition.ly_do)

    if normalize_confirmed_bank_reference(refund_reference):
        raise ValidationError(
            "Hoàn tiền được xác nhận ở bước riêng sau bàn giao và phải có chứng từ."
        )
    _validate_checkout_deposit(contract, for_update=True)
    _ensure_no_pending_invoice_evidence(contract, request.nguoi_thue)
    final_invoice, final_plan = phat_hanh_hoa_don_cuoi(
        actor=actor,
        contract=contract,
        handover_date=today,
        previous_reading=chi_so_dien_cu,
        current_reading=chi_so_dien_moi,
    )

    completion_note = (ghi_chu or "").strip()
    handover = _handover_primary_tenant(
        request=request,
        contract=contract,
        actor=actor,
        today=today,
        note=completion_note,
        room_condition=tinh_trang_ban_giao,
    )
    if handover is not None:
        room = Phong.objects.select_for_update().get(pk=request.phong_id)
        room.dong_bo_trang_thai()
        _audit(
            actor,
            "cap_nhat",
            request,
            title="Chuyen giao nguoi thue chinh",
            content="Nguoi o cung hop le da duoc chuyen thanh nguoi thue chinh.",
            before={"trang_thai": CHECKOUT_PENDING},
            after={
                "trang_thai": request.trang_thai,
                "revision": request.revision,
                "chuyen_giao_id": handover.pk,
                "trang_thai_phong": room.trang_thai,
            },
        )
        return request, True

    settlement, _ = _record_checkout_deposit_settlement(
        request=request,
        actor=actor,
        khau_tru_bo_sung=khau_tru_bo_sung,
        ly_do_khau_tru=ly_do_khau_tru,
        refund_reference=refund_reference,
    )

    previous_contract_status = contract.trang_thai
    contract.trang_thai = "da_huy"
    contract.ngay_huy = timezone.now()
    contract.ly_do_huy = "Trả phòng đã bàn giao thực tế."
    contract.nguoi_cap_nhat = actor
    contract.save(
        update_fields=[
            "trang_thai",
            "ngay_huy",
            "ly_do_huy",
            "nguoi_cap_nhat",
            "ngay_cap_nhat",
        ]
    )
    dong_bo_vong_doi_hop_dong(
        contract,
        actor=actor,
        today=today,
        reason="Trả phòng đã bàn giao thực tế.",
    )

    room = Phong.objects.select_for_update().get(pk=request.phong_id)
    room.dong_bo_trang_thai()
    if tinh_trang_ban_giao == MAINTENANCE_REQUIRED:
        if room.trang_thai != "trong":
            raise ValidationError(
                "Không thể chuyển phòng sang bảo trì vì phòng đang được dữ liệu "
                "booking/hợp đồng giữ chỗ."
            )
        room.trang_thai = "bao_tri"
        room.save(update_fields=["trang_thai", "ngay_cap_nhat"])

    request.trang_thai = CHECKOUT_COMPLETED
    request.tinh_trang_ban_giao = tinh_trang_ban_giao
    request.nguoi_xu_ly = actor
    request.ngay_xu_ly = timezone.now()
    request.ghi_chu_xu_ly = completion_note
    request.nguon_ket_thuc = "tra_phong_ban_giao"
    request.kiem_tra_he_thong = {
        **(request.kiem_tra_he_thong or {}),
        "luc_hoan_tat": _financial_snapshot(
            contract, tenant=request.nguoi_thue,
        ),
        "quyet_toan_coc_id": settlement.pk,
        "hoa_don_cuoi_id": final_invoice.pk,
        "ky_hoa_don_cuoi": f"{final_plan.thang:02d}/{final_plan.nam}",
        "cong_no_chot": str(settlement.cong_no_chot),
        "tien_bu_tru_cong_no": str(settlement.tien_bu_tru_cong_no),
        "so_con_thieu": str(settlement.so_con_thieu),
        "trang_thai_hoan": settlement.trang_thai_hoan,
    }
    request.revision += 1
    request.save()

    LichSuHopDong.objects.create(
        hop_dong=contract,
        hanh_dong="cap_nhat",
        trang_thai_cu=previous_contract_status,
        trang_thai_moi="da_huy",
        noi_dung="Trả phòng đã được Admin xác nhận bàn giao thực tế.",
        nguoi_thuc_hien=actor,
    )
    _audit(
        actor,
        "cap_nhat",
        request,
        title="Hoàn tất trả phòng",
        content="Đã xác nhận bàn giao và đồng bộ lifecycle hợp đồng.",
        before={"trang_thai": CHECKOUT_PENDING},
        after={
            "trang_thai": request.trang_thai,
            "revision": request.revision,
            "tinh_trang_ban_giao": request.tinh_trang_ban_giao,
            "trang_thai_phong": room.trang_thai,
        },
    )
    create_notification(
        recipient=request.nguoi_thue,
        reference=f"CHECKOUT_REQUEST:{request.pk}:COMPLETED",
        notice_type="hop_dong",
        priority="quan_trong",
        title="Bàn giao trả phòng đã hoàn tất",
        text=(
            f"Phòng {request.phong.so_phong} đã được xác nhận bàn giao. "
            f"Hóa đơn cuối: {final_invoice.tong_tien:,.0f} VNĐ; "
            f"trạng thái hoàn cọc: {settlement.get_trang_thai_hoan_display()}."
        ),
        url=reverse("chi_tiet_hop_dong_cua_toi", args=[contract.pk]),
    )
    return request, True
