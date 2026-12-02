"""Authoritative calculations and draft creation for invoices."""
import calendar
import hashlib
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.dich_vu.hop_dong import require_admin
from core.dich_vu.luu_tru import lay_hop_dong_luu_tru_hien_tai
from core.dich_vu.phu_luc_hop_dong import so_nguoi_tinh_nuoc_ky
from core.dich_vu.thong_bao import create_notification
from core.models import (
    ChungTuThanhToan,
    ChuyenGiaoNguoiThueChinh,
    HoaDon,
    HopDong,
    NhatKyThaoTac,
    ThongBao,
)


MIN_ELECTRICITY_UNIT_PRICE = Decimal("1")
MAX_ELECTRICITY_UNIT_PRICE = Decimal("100000")
BILLING_TIMEZONE = ZoneInfo("Asia/Bangkok")
DON_GIA_DIEN_MO_PHONG = Decimal("4")
KWH_SNAPSHOT_QUANTUM = Decimal("0.000001")


@dataclass(frozen=True)
class KeHoachTienDien:
    nguon_dien: str
    tien_dien: Decimal
    kwh_tinh_tien: Decimal | None
    chi_so_dien_cu: Decimal | None
    chi_so_dien_moi: Decimal | None
    don_gia_dien: Decimal | None


@dataclass(frozen=True)
class KeHoachHoaDonThang:
    ky_tinh_tu: date
    ky_tinh_den: date
    so_ngay_tinh: int
    tong_so_ngay_ky: int
    tien_phong: Decimal
    tien_dien: Decimal
    chi_so_dien_cu: Decimal | None
    chi_so_dien_moi: Decimal | None
    don_gia_dien: Decimal | None
    nguon_dien: str
    kwh_tinh_tien: Decimal | None
    tien_nuoc: Decimal
    so_nguoi_tinh_nuoc: int
    don_gia_nuoc: Decimal
    tien_dich_vu: Decimal
    tong_tien: Decimal
    han_thanh_toan: date


@dataclass(frozen=True)
class KeHoachHoaDonCuoi:
    thang: int
    nam: int
    ky_tinh_tu: date
    ky_tinh_den: date
    so_ngay_tinh: int
    tong_so_ngay_ky: int
    tien_phong: Decimal
    tien_dien: Decimal
    chi_so_dien_cu: Decimal | None
    chi_so_dien_moi: Decimal | None
    don_gia_dien: Decimal | None
    nguon_dien: str
    kwh_tinh_tien: Decimal | None
    tien_nuoc: Decimal
    so_nguoi_tinh_nuoc: int
    don_gia_nuoc: Decimal
    tien_dich_vu: Decimal
    tong_tien: Decimal
    han_thanh_toan: date
    hoa_don_nhap_id: int | None
    che_do_dien: str


def nguoi_chiu_trach_nhiem_ky(contract, period_start):
    """Resolve the immutable liable tenant for one calendar billing month."""
    pending_effect = (
        ChuyenGiaoNguoiThueChinh.objects
        .filter(
            hop_dong=contract,
            ngay_hieu_luc_tai_chinh__gt=period_start,
        )
        .select_related("nguoi_thue_cu")
        .order_by("ngay_hieu_luc_tai_chinh", "pk")
        .first()
    )
    if pending_effect:
        return pending_effect.nguoi_thue_cu
    return contract.dat_phong.nguoi_thue


def parse_localized_whole_number(raw_value, *, label):
    """Parse a non-decimal integer while accepting Vietnamese thousands separators."""
    raw = str(raw_value or "").strip().replace("\u00a0", "").replace(" ", "")
    if not raw:
        raise ValueError(f"{label} không được để trống.")
    if "." in raw and "," in raw:
        raise ValueError(f"{label} không đúng định dạng.")
    separator = "." if "." in raw else "," if "," in raw else None
    if separator:
        groups = raw.split(separator)
        if not groups[0] or any(len(group) != 3 for group in groups[1:]):
            raise ValueError(f"{label} không đúng định dạng.")
        raw = "".join(groups)
    if not raw.isascii() or not raw.isdigit():
        raise ValueError(f"{label} phải là số nguyên không âm.")
    return Decimal(raw)


def calculate_electricity_charge(*, previous_reading, current_reading, unit_price):
    previous = parse_localized_whole_number(previous_reading, label="Chỉ số điện cũ")
    current = parse_localized_whole_number(current_reading, label="Chỉ số điện mới")
    price = parse_localized_whole_number(unit_price, label="Đơn giá điện")
    if current < previous:
        raise ValueError("Chỉ số điện mới không được nhỏ hơn chỉ số điện cũ.")
    if not MIN_ELECTRICITY_UNIT_PRICE <= price <= MAX_ELECTRICITY_UNIT_PRICE:
        raise ValueError("Đơn giá điện phải lớn hơn 0 và không vượt quá 100.000 VNĐ/kWh.")
    return previous, current, price, (current - previous) * price


def kwh_dien_mo_phong(phong_id, thang, nam):
    """Return the existing stable 50--150 kWh demo value for one full month."""
    seed = f"{phong_id}:{nam}:{thang}".encode("utf-8")
    return Decimal(50 + (int.from_bytes(hashlib.sha256(seed).digest()[:4], "big") % 101))


def lap_ke_hoach_tien_dien(
    *, room, year, month, coverage_days, period_days,
    previous_reading="", current_reading="",
):
    """Apply one explicit electricity policy without writing invoice facts."""
    try:
        billing_period(year, month)
    except ValueError as error:
        raise ValidationError("Kỳ tính điện không hợp lệ.") from error
    mode = room.che_do_dien
    if mode == "chua_phan_loai":
        raise ValidationError(
            "Phòng dùng dữ liệu điện lịch sử chưa được phân loại; cần chọn rõ phí cố định, công tơ thật hoặc mô phỏng demo."
        )
    if mode == "phi_co_dinh":
        if room.phi_dien_co_dinh is None or room.phi_dien_co_dinh < 0:
            raise ValidationError("Phòng chưa có phí điện cố định hợp lệ.")
        return KeHoachTienDien(
            "phi_co_dinh", Decimal(room.phi_dien_co_dinh), None,
            None, None, None,
        )
    if mode == "cong_to_that":
        if room.tien_dien_moi_so is None or room.tien_dien_moi_so <= 0:
            raise ValidationError("Phòng chưa có đơn giá điện công tơ thực tế hợp lệ.")
        if previous_reading in (None, "") or current_reading in (None, ""):
            raise ValidationError("Chưa có đủ chỉ số công tơ thực tế cho kỳ hóa đơn.")
        try:
            old, new, price, amount = calculate_electricity_charge(
                previous_reading=previous_reading,
                current_reading=current_reading,
                unit_price=room.tien_dien_moi_so,
            )
        except ValueError as error:
            raise ValidationError(str(error)) from error
        return KeHoachTienDien(
            "cong_to_that", amount, new - old, old, new, price,
        )
    if mode == "mo_phong_demo":
        if coverage_days <= 0 or period_days <= 0 or coverage_days > period_days:
            raise ValidationError("Phạm vi ngày tính điện mô phỏng không hợp lệ.")
        full_month_kwh = kwh_dien_mo_phong(room.pk, month, year)
        exact_kwh = (
            full_month_kwh * Decimal(coverage_days) / Decimal(period_days)
        )
        amount = (exact_kwh * DON_GIA_DIEN_MO_PHONG).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP,
        )
        return KeHoachTienDien(
            "mo_phong_demo",
            amount,
            exact_kwh.quantize(KWH_SNAPSHOT_QUANTUM, rounding=ROUND_HALF_UP),
            None,
            None,
            DON_GIA_DIEN_MO_PHONG,
        )
    raise ValidationError("Chế độ tính điện của phòng không hợp lệ.")


def billing_period(year, month):
    """Calendar-month billing period in the approved Bangkok business zone."""
    try:
        start = date(int(year), int(month), 1)
    except (TypeError, ValueError) as error:
        raise ValidationError("Ky hoa don phai la YYYY-MM hop le.") from error
    next_start = date(start.year + (start.month == 12), (start.month % 12) + 1, 1)
    return start, next_start


def invoice_coverage(contract, year, month):
    """Return the inclusive overlap between a contract and a calendar month."""
    period_start, next_period_start = billing_period(year, month)
    period_end = next_period_start - timedelta(days=1)
    coverage_start = max(contract.ngay_bat_dau, period_start)
    coverage_end = min(contract.ngay_ket_thuc, period_end)
    if coverage_start > coverage_end:
        return None
    return {
        "period_start": period_start,
        "period_end": period_end,
        "start": coverage_start,
        "end": coverage_end,
        "days": (coverage_end - coverage_start).days + 1,
        "period_days": calendar.monthrange(period_start.year, period_start.month)[1],
    }


def prorated_monthly_rent(monthly_rent, coverage):
    """Prorate monthly rent for an inclusive invoice coverage period."""
    return (
        Decimal(monthly_rent) * Decimal(coverage["days"]) / Decimal(coverage["period_days"])
    ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def uu_dai_tien_phong_ky(contract, year, month, coverage):
    """Read-only rent promotion from the original booking snapshot.

    The first eligible month is the calendar month of contract start. For a
    partial month the saved *monthly* reduction is prorated like the rent.
    Never use the current Admin policy: later edits must not rewrite a booking.
    """
    booking = contract.dat_phong
    code = (getattr(booking, "uu_dai_da_chon", "") or "").strip()
    amount = Decimal(getattr(booking, "so_tien_giam_moi_thang_snapshot", 0) or 0)
    count = int(getattr(booking, "so_thang_duoc_giam_snapshot", 0) or 0)
    if not code and amount == 0 and count == 0:
        return Decimal("0")
    if code not in ("sinh_vien", "khach_thue_moi", "khach_thue_lau_dai"):
        raise ValidationError("Snapshot mã ưu đãi không hợp lệ; cần rà soát.")
    if amount < 0 or count < 0 or count > 36 or amount > Decimal(contract.tien_thue_thang):
        raise ValidationError("Snapshot số tiền hoặc thời hạn ưu đãi không hợp lệ.")
    if code in ("sinh_vien", "khach_thue_moi") and count > 1:
        raise ValidationError("Ưu đãi tháng đầu có số kỳ không hợp lệ.")
    index = (year - contract.ngay_bat_dau.year) * 12 + month - contract.ngay_bat_dau.month
    if index < 0 or index >= count or not amount:
        return Decimal("0")
    rent = prorated_monthly_rent(contract.tien_thue_thang, coverage)
    reduction = (amount * Decimal(coverage["days"]) / Decimal(coverage["period_days"])).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP,
    )
    return min(rent, reduction)


def tien_phong_sau_uu_dai(contract, year, month, coverage):
    base = prorated_monthly_rent(contract.tien_thue_thang, coverage)
    reduction = uu_dai_tien_phong_ky(contract, year, month, coverage)
    return base - reduction


def due_date_for_period(contract, period_start):
    """Payment day in the following calendar month, clamped to month end."""
    due_year = period_start.year + (period_start.month == 12)
    due_month = (period_start.month % 12) + 1
    due_day = min(contract.ngay_thanh_toan_hang_thang, calendar.monthrange(due_year, due_month)[1])
    return date(due_year, due_month, due_day)


def lap_ke_hoach_hoa_don_thang(
    *, contract, year, month, previous_reading="", current_reading="",
):
    """Build one read-only monthly plan shared by preview and draft creation."""
    coverage = invoice_coverage(contract, year, month)
    if coverage is None:
        raise ValidationError("Hợp đồng không giao với kỳ hóa đơn.")

    room = contract.dat_phong.phong
    electricity = lap_ke_hoach_tien_dien(
        room=room,
        year=year,
        month=month,
        coverage_days=coverage["days"],
        period_days=coverage["period_days"],
        previous_reading=previous_reading,
        current_reading=current_reading,
    )
    occupants = so_nguoi_tinh_nuoc_ky(contract, month, year)
    water_unit_price = Decimal(room.tien_nuoc_moi_khoi)
    water = water_unit_price * occupants
    rent = tien_phong_sau_uu_dai(contract, year, month, coverage)
    service = Decimal(room.phi_dich_vu)
    total = rent + electricity.tien_dien + water + service
    if total <= 0:
        raise ValidationError("Tổng tiền hóa đơn phải lớn hơn 0.")

    return KeHoachHoaDonThang(
        ky_tinh_tu=coverage["start"],
        ky_tinh_den=coverage["end"],
        so_ngay_tinh=coverage["days"],
        tong_so_ngay_ky=coverage["period_days"],
        tien_phong=rent,
        tien_dien=electricity.tien_dien,
        chi_so_dien_cu=electricity.chi_so_dien_cu,
        chi_so_dien_moi=electricity.chi_so_dien_moi,
        don_gia_dien=electricity.don_gia_dien,
        nguon_dien=electricity.nguon_dien,
        kwh_tinh_tien=electricity.kwh_tinh_tien,
        tien_nuoc=water,
        so_nguoi_tinh_nuoc=occupants,
        don_gia_nuoc=water_unit_price,
        tien_dich_vu=service,
        tong_tien=total,
        han_thanh_toan=due_date_for_period(contract, coverage["period_start"]),
    )


def _cac_ky_truoc_ngay_ban_giao(contract, handover_date):
    period = date(contract.ngay_bat_dau.year, contract.ngay_bat_dau.month, 1)
    current = date(handover_date.year, handover_date.month, 1)
    while period < current:
        yield period
        period = date(
            period.year + (period.month == 12),
            (period.month % 12) + 1,
            1,
        )


def lap_ke_hoach_hoa_don_cuoi(
    *, contract, handover_date, previous_reading="", current_reading="",
    lock=False,
):
    """Build a server-derived final invoice plan without writing money facts."""
    if handover_date < contract.ngay_bat_dau or handover_date > contract.ngay_ket_thuc:
        raise ValidationError("Ngày bàn giao không nằm trong thời hạn hợp đồng.")

    invoices = HoaDon.objects.filter(hop_dong=contract).order_by("nam", "thang", "pk")
    if lock:
        invoices = invoices.select_for_update()
    invoices = list(invoices)
    by_period = {(item.nam, item.thang): item for item in invoices}

    # Use the same recognition rule as monthly billing (including verifiable
    # historical paid legacy rows). Import locally to avoid a module cycle.
    from core.dich_vu.dong_bo_hoa_don_thang import _period_invoice_recorded
    for period in _cac_ky_truoc_ngay_ban_giao(contract, handover_date):
        invoice = by_period.get((period.year, period.month))
        if not _period_invoice_recorded(invoice):
            raise ValidationError(
                f"Kỳ {period:%m/%Y} chưa có hóa đơn hợp lệ; cần rà soát trước khi bàn giao."
            )

    if any((item.nam, item.thang) > (handover_date.year, handover_date.month) for item in invoices):
        raise ValidationError("Đã có hóa đơn của kỳ sau ngày bàn giao; không thể tự quyết toán an toàn.")

    current_invoice = by_period.get((handover_date.year, handover_date.month))
    if current_invoice is not None:
        if current_invoice.trang_thai != "draft":
            raise ValidationError(
                "Hóa đơn cùng kỳ đã phát hành hoặc kết thúc; hệ thống chưa có cơ chế điều chỉnh an toàn."
            )
        if ChungTuThanhToan.objects.filter(hoa_don=current_invoice).exists():
            raise ValidationError("Hóa đơn nháp cùng kỳ đã có chứng từ thanh toán; không thể thay đổi số tiền.")

    period_start, next_period_start = billing_period(handover_date.year, handover_date.month)
    period_end = next_period_start - timedelta(days=1)
    coverage_start = max(contract.ngay_bat_dau, period_start)
    coverage_end = min(handover_date, contract.ngay_ket_thuc, period_end)
    coverage = {
        "start": coverage_start,
        "end": coverage_end,
        "days": (coverage_end - coverage_start).days + 1,
        "period_days": calendar.monthrange(period_start.year, period_start.month)[1],
    }
    room = contract.dat_phong.phong
    rent = tien_phong_sau_uu_dai(contract, handover_date.year, handover_date.month, coverage)

    previous_invoice = next(
        (
            item for item in reversed(invoices)
            if (item.nam, item.thang) < (handover_date.year, handover_date.month)
            and item.chi_so_dien_moi is not None
        ),
        None,
    )
    old_source = previous_invoice.chi_so_dien_moi if previous_invoice else previous_reading
    electricity_plan = lap_ke_hoach_tien_dien(
        room=room,
        year=handover_date.year,
        month=handover_date.month,
        coverage_days=coverage["days"],
        period_days=coverage["period_days"],
        previous_reading=old_source,
        current_reading=current_reading,
    )

    water_unit_price = Decimal(room.tien_nuoc_moi_khoi)
    # Count everyone whose residence overlaps the checkout calendar month,
    # including people who joined or left before the handover. One person is
    # counted once per month, consistently with regular monthly invoices.
    occupants = so_nguoi_tinh_nuoc_ky(contract, handover_date.month, handover_date.year)
    water = water_unit_price * occupants
    service = Decimal(room.phi_dich_vu)
    total = rent + electricity_plan.tien_dien + water + service
    if total <= 0:
        raise ValidationError("Tổng tiền hóa đơn cuối phải lớn hơn 0.")

    return KeHoachHoaDonCuoi(
        thang=handover_date.month,
        nam=handover_date.year,
        ky_tinh_tu=coverage_start,
        ky_tinh_den=coverage_end,
        so_ngay_tinh=coverage["days"],
        tong_so_ngay_ky=coverage["period_days"],
        tien_phong=rent,
        tien_dien=electricity_plan.tien_dien,
        chi_so_dien_cu=electricity_plan.chi_so_dien_cu,
        chi_so_dien_moi=electricity_plan.chi_so_dien_moi,
        don_gia_dien=electricity_plan.don_gia_dien,
        nguon_dien=electricity_plan.nguon_dien,
        kwh_tinh_tien=electricity_plan.kwh_tinh_tien,
        tien_nuoc=water,
        so_nguoi_tinh_nuoc=occupants,
        don_gia_nuoc=water_unit_price,
        tien_dich_vu=service,
        tong_tien=total,
        han_thanh_toan=due_date_for_period(contract, period_start),
        hoa_don_nhap_id=current_invoice.pk if current_invoice else None,
        che_do_dien=electricity_plan.nguon_dien,
    )


def phat_hanh_hoa_don_cuoi(
    *, actor, contract, handover_date, previous_reading="", current_reading="",
):
    """Create/update and publish the final invoice inside the caller transaction."""
    require_admin(actor)
    plan = lap_ke_hoach_hoa_don_cuoi(
        contract=contract,
        handover_date=handover_date,
        previous_reading=previous_reading,
        current_reading=current_reading,
        lock=True,
    )
    invoice = (
        HoaDon.objects.select_for_update().get(pk=plan.hoa_don_nhap_id)
        if plan.hoa_don_nhap_id
        else HoaDon(hop_dong=contract, thang=plan.thang, nam=plan.nam)
    )
    invoice.nguoi_chiu_trach_nhiem = nguoi_chiu_trach_nhiem_ky(
        contract, date(plan.nam, plan.thang, 1),
    )
    invoice.tien_phong = plan.tien_phong
    invoice.tien_dien = plan.tien_dien
    invoice.chi_so_dien_cu = plan.chi_so_dien_cu
    invoice.chi_so_dien_moi = plan.chi_so_dien_moi
    invoice.don_gia_dien = plan.don_gia_dien
    invoice.nguon_dien = plan.nguon_dien
    invoice.kwh_tinh_tien = plan.kwh_tinh_tien
    invoice.tien_nuoc = plan.tien_nuoc
    invoice.so_nguoi_tinh_nuoc = plan.so_nguoi_tinh_nuoc
    invoice.don_gia_nuoc = plan.don_gia_nuoc
    invoice.tien_dich_vu = plan.tien_dich_vu
    invoice.phi_khac = Decimal("0")
    invoice.chi_tiet_phi = (
        f"Hóa đơn cuối {plan.ky_tinh_tu:%d/%m/%Y}-{plan.ky_tinh_den:%d/%m/%Y} "
        f"({plan.so_ngay_tinh}/{plan.tong_so_ngay_ky} ngày); điện: {plan.che_do_dien}"
        + (f", {plan.kwh_tinh_tien} kWh." if plan.kwh_tinh_tien is not None else ".")
        + (f" Ưu đãi tiền phòng: -{uu_dai_tien_phong_ky(contract, plan.nam, plan.thang, {'days': plan.so_ngay_tinh, 'period_days': plan.tong_so_ngay_ky}):.0f}đ."
           if uu_dai_tien_phong_ky(contract, plan.nam, plan.thang, {'days': plan.so_ngay_tinh, 'period_days': plan.tong_so_ngay_ky}) else "")
    )
    invoice.han_thanh_toan = plan.han_thanh_toan
    invoice.trang_thai = "draft"
    invoice.nguoi_lap = actor
    invoice.save()
    published, _ = publish_invoice_draft(
        actor=actor,
        invoice_id=invoice.pk,
        _expected_rent=plan.tien_phong,
    )
    return published, plan


@transaction.atomic
def create_invoice_draft(*, actor, contract_id, year, month):
    """Create exactly one rent-only draft for an explicit eligible period.

    Meter and variable fee policies are not approved for this boundary, so the
    first draft includes only the authoritative contract rent snapshot.
    """
    require_admin(actor)
    period_start, next_period_start = billing_period(year, month)
    today = timezone.localdate(timezone=BILLING_TIMEZONE)
    if period_start < date(today.year, today.month, 1):
        raise ValidationError("Khong tao lai draft cho ky trong qua khu.")

    contract = HopDong.objects.select_for_update().select_related(
        "dat_phong__nguoi_thue", "dat_phong__phong"
    ).get(pk=contract_id)
    current = lay_hop_dong_luu_tru_hien_tai(nguoi_thue=contract.dat_phong.nguoi_thue)
    if not current or current.pk != contract.pk:
        raise ValidationError("Hop dong khong phai tenancy hien tai hop le.")
    coverage = invoice_coverage(contract, year, month)
    if coverage is None:
        raise ValidationError("Hop dong khong giao voi ky hoa don.")
    if contract.tien_thue_thang is None or contract.tien_thue_thang <= 0:
        raise ValidationError("Hop dong thieu gia thue snapshot hop le.")

    try:
        invoice = HoaDon.objects.create(
            hop_dong=contract, thang=period_start.month, nam=period_start.year,
            nguoi_chiu_trach_nhiem=nguoi_chiu_trach_nhiem_ky(contract, period_start),
            tien_phong=tien_phong_sau_uu_dai(contract, year, month, coverage), tien_dien=Decimal("0"),
            tien_nuoc=Decimal("0"), tien_dich_vu=Decimal("0"), phi_khac=Decimal("0"),
            han_thanh_toan=due_date_for_period(contract, period_start),
            trang_thai="draft", nguoi_lap=actor,
            chi_tiet_phi=(
                f"Tien phong {coverage['start']:%d/%m/%Y}-{coverage['end']:%d/%m/%Y} "
                f"({coverage['days']}/{coverage['period_days']} ngay); chua bao gom dien, nuoc, dich vu."
                + (f" Uu dai tien phong: -{uu_dai_tien_phong_ky(contract, year, month, coverage):.0f}d."
                   if uu_dai_tien_phong_ky(contract, year, month, coverage) else "")
            ),
        )
    except IntegrityError as error:
        raise ValidationError("Ky hoa don nay da ton tai cho hop dong.") from error

    NhatKyThaoTac.objects.create(
        nguoi_thuc_hien=actor, hanh_dong="tao", module="Hoa don",
        doi_tuong="HoaDon", doi_tuong_id=invoice.pk,
        tieu_de=f"Tao draft hoa don {period_start:%m/%Y}",
        du_lieu_moi={"period": period_start.strftime("%Y-%m"), "status": "draft", "rent": str(invoice.tien_phong)},
    )
    return invoice


def _validate_draft_for_publication(invoice, *, expected_rent=None):
    """Validate a loaded draft using the same rules as the publish mutation."""
    contract = invoice.hop_dong
    current = lay_hop_dong_luu_tru_hien_tai(nguoi_thue=contract.dat_phong.nguoi_thue)
    period_start, next_period_start = billing_period(invoice.nam, invoice.thang)
    if not current or current.pk != contract.pk:
        raise ValidationError("Tenancy không còn hợp lệ để phát hành.")
    coverage = invoice_coverage(contract, invoice.nam, invoice.thang)
    if coverage is None:
        raise ValidationError("Hợp đồng không giao với kỳ hóa đơn.")
    if invoice.han_thanh_toan != due_date_for_period(contract, period_start):
        raise ValidationError("Hạn thanh toán draft không khớp quy tắc hợp đồng.")
    amounts = (invoice.tien_phong, invoice.tien_dien, invoice.tien_nuoc, invoice.tien_dich_vu, invoice.phi_khac)
    if any(amount is None or amount < 0 for amount in amounts) or invoice.tong_tien <= 0:
        raise ValidationError("Các khoản tiền draft không hợp lệ.")
    if expected_rent is None:
        # Final handover publication supplies expected_rent explicitly.
        # Ordinary monthly publication must match the live, reviewed plan.
        from core.dich_vu.dong_bo_hoa_don_thang import validate_monthly_snapshot_for_publication
        validate_monthly_snapshot_for_publication(invoice)
        expected_rent = tien_phong_sau_uu_dai(
            contract, invoice.nam, invoice.thang, coverage,
        )
    if invoice.tien_phong != expected_rent:
        raise ValidationError("Tiền phòng draft không khớp kỳ thuê của hợp đồng.")
    water_snapshot = (
        invoice.so_nguoi_tinh_nuoc,
        invoice.don_gia_nuoc,
    )
    if water_snapshot == (None, None):
        return
    if None in water_snapshot:
        raise ValidationError("Snapshot tiền nước của hóa đơn tháng không đầy đủ.")
    expected_water = (
        Decimal(invoice.so_nguoi_tinh_nuoc) * Decimal(invoice.don_gia_nuoc)
    )
    if invoice.tien_nuoc != expected_water:
        raise ValidationError("Tiền nước không khớp snapshot số người và đơn giá.")
    current_occupants = so_nguoi_tinh_nuoc_ky(
        contract,
        invoice.thang,
        invoice.nam,
    )
    current_water_unit_price = Decimal(
        contract.dat_phong.phong.tien_nuoc_moi_khoi
    )
    if (
        invoice.so_nguoi_tinh_nuoc != current_occupants
        or invoice.don_gia_nuoc != current_water_unit_price
    ):
        raise ValidationError(
            "Lịch sử cư trú hoặc đơn giá nước đã thay đổi; "
            "cần cập nhật bản nháp trước khi phát hành."
        )


def review_invoice_draft(invoice):
    """Return server-derived review data safe for the Admin detail template."""
    if invoice.trang_thai != "draft":
        return {"can_publish": False, "blocked_reason": ""}
    try:
        _validate_draft_for_publication(invoice)
    except ValidationError as error:
        return {"can_publish": False, "blocked_reason": error.messages[0]}
    return {"can_publish": True, "blocked_reason": ""}


@transaction.atomic
def publish_invoice_draft(*, actor, invoice_id, _expected_rent=None):
    """Atomically publish one reviewed draft without accepting payment."""
    require_admin(actor)
    invoice = HoaDon.objects.select_for_update().select_related(
        "hop_dong__dat_phong__nguoi_thue", "hop_dong__dat_phong__phong"
    ).get(pk=invoice_id)
    if invoice.trang_thai != "draft":
        return invoice, False
    _validate_draft_for_publication(
        invoice,
        expected_rent=_expected_rent,
    )
    contract = invoice.hop_dong
    invoice.trang_thai = "chua_thanh_toan"
    invoice.ngay_phat_hanh = timezone.now()
    invoice.save(update_fields=["trang_thai", "ngay_phat_hanh", "ngay_cap_nhat"])
    NhatKyThaoTac.objects.create(
        nguoi_thuc_hien=actor, hanh_dong="cap_nhat", module="Hoa don",
        doi_tuong="HoaDon", doi_tuong_id=invoice.pk,
        tieu_de=f"Phat hanh hoa don {invoice.thang:02d}/{invoice.nam}",
        du_lieu_cu={"trang_thai": "draft"}, du_lieu_moi={"trang_thai": "chua_thanh_toan"},
    )
    create_notification(
        recipient=invoice.nguoi_chiu_trach_nhiem,
        reference=f"INVOICE:{invoice.pk}:PUBLISHED",
        notice_type="thanh_toan", priority="quan_trong",
        title="Hóa đơn đã được phát hành",
        text=f"Hóa đơn {invoice.thang:02d}/{invoice.nam} đã được phát hành. Tổng thanh toán: {invoice.tong_tien:,.0f} đồng. Hạn thanh toán: {invoice.han_thanh_toan:%d/%m/%Y}.",
        url=f"/hoa-don-cua-toi/{invoice.pk}/",
    )
    return invoice, True


@transaction.atomic
def publish_invoice_drafts(*, actor, invoice_ids):
    """Publish selected reviewed drafts as one retry-safe batch."""
    require_admin(actor)
    try:
        ids = sorted({int(invoice_id) for invoice_id in invoice_ids})
    except (TypeError, ValueError) as error:
        raise ValidationError("Danh sach hoa don duoc chon khong hop le.") from error
    if not ids:
        raise ValidationError("Can chon it nhat mot hoa don nhap de phat hanh.")
    invoices = list(HoaDon.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    if len(invoices) != len(ids):
        raise ValidationError("Mot hoa don da khong con ton tai; vui long tai lai danh sach.")
    blocked = []
    for invoice in invoices:
        if invoice.trang_thai != "draft":
            blocked.append(f"HD-{invoice.pk} da duoc phat hanh hoac khong con la ban nhap")
            continue
        review = review_invoice_draft(invoice)
        if not review["can_publish"]:
            blocked.append(f"HD-{invoice.pk}: {review['blocked_reason']}")
    if blocked:
        raise ValidationError(blocked)
    for invoice in invoices:
        # Reuse the single-invoice mutation while its row lock is held. Its
        # deterministic notification key makes retries idempotent.
        publish_invoice_draft(actor=actor, invoice_id=invoice.pk)
    return invoices
