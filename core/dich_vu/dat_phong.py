
"""Booking foundation without contract, resident or access side effects."""

from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone

from core.models import (
    ChinhSachHoTro,
    DatPhong,
    HopDong,
    KhaiBaoNguoiOCungDatPhong,
    NguoiThue,
    Phong,
)
from core.booking_identifiers import booking_business_reference
from core.dich_vu.ngay_thue import tinh_ngay_ket_thuc_theo_thang


def require_tenant(actor, tenant):
    if (
        not actor
        or not actor.is_authenticated
        or not actor.is_active
        or actor.is_staff
        or actor.is_superuser
    ):
        raise PermissionDenied("Chi User thue phong duoc thao tac.")

    if not tenant.dang_hoat_dong or tenant.tai_khoan_id != actor.pk:
        raise PermissionDenied("Ho so nguoi thue khong thuoc tai khoan.")


def calculate_checkout(checkin, months):
    if type(months) is not int or not 1 <= months <= 36:
        raise ValidationError("So thang thue phai tu 1 den 36.")

    return tinh_ngay_ket_thuc_theo_thang(checkin, months)


PROMOTION_CODES = ("sinh_vien", "khach_thue_moi", "khach_thue_lau_dai")
PROMOTION_LABELS = {
    "sinh_vien": "Sinh viên",
    "khach_thue_moi": "Khách thuê mới",
    "khach_thue_lau_dai": "Thuê lâu dài",
}


def chinh_sach_dat_phong_hieu_luc(*, checkin):
    """Read-only policy snapshot for a proposed check-in date.

    A duplicated active policy is ambiguous; fail closed for that category rather
    than silently choosing whichever record happens to sort first.
    """
    policies = ChinhSachHoTro.objects.filter(
        doi_tuong__in=PROMOTION_CODES,
        trang_thai=True,
        ngay_bat_dau__lte=checkin,
        ngay_ket_thuc__gte=checkin,
    ).order_by("doi_tuong", "pk")
    selected, duplicate = {}, set()
    for policy in policies:
        key = policy.doi_tuong
        if key in selected:
            duplicate.add(key)
        else:
            selected[key] = policy
    for key in duplicate:
        selected.pop(key, None)
    return selected


def mo_ta_uu_dai_dat_phong(*, checkin):
    """UI labels from the same data source as the authoritative quote."""
    policies = chinh_sach_dat_phong_hieu_luc(checkin=checkin)
    result = {}
    for code in PROMOTION_CODES:
        policy = policies.get(code)
        if policy is None:
            continue
        value = Decimal(str(policy.gia_tri_ho_tro))
        if not value.is_finite() or value <= 0:
            continue
        if policy.loai_ho_tro == "phan_tram" and value <= 100:
            amount = f"{value:g}%"
        elif policy.loai_ho_tro == "so_tien":
            amount = f"{int(value):,}".replace(",", ".") + " VNĐ"
        else:
            continue
        when = "mỗi tháng (từ 12 tháng)" if code == "khach_thue_lau_dai" else "tháng đầu"
        result[code] = f"{PROMOTION_LABELS[code]} · Giảm {amount} {when}"
    return result


def tinh_uu_dai_dat_phong(
    *, room, checkin, months, tenant=None, uu_dai="", minh_chung_sinh_vien=None,
):
    """Calculate selected promotion from active admin policy, never hardcoded rates.

    This function reads policy but never writes it; booking stores a frozen
    monetary snapshot at creation. Existing bookings/invoices remain untouched.
    """
    base = {
        "ma": "", "ten": "", "so_tien_giam_moi_thang": Decimal("0"),
        "so_thang_duoc_giam": 0, "tong_tien_giam": Decimal("0"),
    }
    if not uu_dai:
        if minh_chung_sinh_vien:
            raise ValidationError("Chỉ tải minh chứng khi chọn ưu đãi sinh viên.")
        return base
    if uu_dai not in PROMOTION_CODES:
        raise ValidationError("Ưu đãi không hợp lệ.")
    if uu_dai != "sinh_vien" and minh_chung_sinh_vien:
        raise ValidationError("Minh chứng sinh viên không phù hợp ưu đãi đã chọn.")

    if uu_dai == "sinh_vien" and not minh_chung_sinh_vien:
        raise ValidationError("Vui lòng tải minh chứng sinh viên.")
    if uu_dai == "khach_thue_moi":
        if tenant is None:
            raise ValidationError("Không thể xác minh lịch sử thuê.")
        if HopDong.objects.filter(
            dat_phong__nguoi_thue=tenant,
            trang_thai__in=("cho_hieu_luc", "dang_hieu_luc", "sap_het_han", "da_het_han"),
        ).exists():
            raise ValidationError("Ưu đãi chỉ dành cho khách chưa từng thuê.")
    if uu_dai == "khach_thue_lau_dai" and (
        type(months) is not int or not 12 <= months <= 36
    ):
        raise ValidationError("Ưu đãi thuê lâu dài yêu cầu thời hạn 12–36 tháng.")

    policy = chinh_sach_dat_phong_hieu_luc(checkin=checkin).get(uu_dai)
    if policy is None:
        raise ValidationError("Ưu đãi đã hết hiệu lực hoặc đang có cấu hình trùng. Vui lòng chọn lại.")
    value = Decimal(str(policy.gia_tri_ho_tro))
    if not value.is_finite() or value <= 0:
        raise ValidationError("Mức giảm ưu đãi không hợp lệ.")
    monthly = Decimal(str(room.gia_thue))
    if not monthly.is_finite() or monthly < 0:
        raise ValidationError("Giá thuê không hợp lệ.")
    if policy.loai_ho_tro == "phan_tram":
        if value > 100:
            raise ValidationError("Phần trăm ưu đãi không được vượt 100%.")
        reduction = monthly * value / Decimal("100")
    elif policy.loai_ho_tro == "so_tien":
        reduction = value
    else:
        raise ValidationError("Chỉ hỗ trợ ưu đãi giảm theo phần trăm hoặc số tiền.")
    reduction = min(monthly, reduction.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    count = months if uu_dai == "khach_thue_lau_dai" else 1
    return {
        "ma": uu_dai,
        "ten": f"{policy.ten_chinh_sach} ({value:g}{'%' if policy.loai_ho_tro == 'phan_tram' else ' VNĐ'})",
        "so_tien_giam_moi_thang": reduction,
        "so_thang_duoc_giam": count,
        "tong_tien_giam": reduction * count,
    }


def rental_quote(
    *,
    room,
    checkin,
    months,
    tenant=None,
    uu_dai="",
    minh_chung_sinh_vien=None,
):
    """Tinh bao gia hien tai, khong ghi du lieu kinh doanh."""

    if checkin < timezone.localdate():
        raise ValidationError("Ngày nhận phòng không ở quá khứ.")

    checkout = calculate_checkout(checkin, months)

    uu_dai_result = tinh_uu_dai_dat_phong(
        room=room,
        checkin=checkin,
        months=months,
        tenant=tenant,
        uu_dai=uu_dai,
        minh_chung_sinh_vien=minh_chung_sinh_vien,
    )

    tien_thue_goc = room.gia_thue * months
    tien_giam = uu_dai_result["tong_tien_giam"]
    tien_thue_sau_giam = tien_thue_goc - tien_giam

    return {
        "checkin": checkin,
        "months": months,
        "checkout": checkout,
        "monthly_rent": room.gia_thue,
        "estimated_rent": tien_thue_goc,
        "deposit": room.tien_coc_mac_dinh,
        "estimated_term_total": (
            tien_thue_sau_giam + room.tien_coc_mac_dinh
        ),
        "discount": uu_dai_result,
        "discount_total": tien_giam,
        "estimated_rent_after_discount": tien_thue_sau_giam,
    }


def validate_reviewed_quote(*, quote, reviewed_quote):
    """Tu choi xac nhan neu bao gia da thay doi."""

    if reviewed_quote is None:
        return

    expected = {
        "quote_monthly_rent": str(quote["monthly_rent"]),
        "quote_deposit": str(quote["deposit"]),
        "quote_checkout": quote["checkout"].isoformat(),
    }

    provided = {
        key: value
        for key, value in reviewed_quote.items()
        if key in expected and value not in (None, "")
    }

    if not provided or any(
        str(value) != expected[key]
        for key, value in provided.items()
    ):
        raise ValidationError(
            "Chi phí hoặc thời hạn thuê đã thay đổi. "
            "Vui lòng xem lại dự tính trước khi xác nhận."
        )


def valid_booking_hold_filter(now=None):
    """Bo loc trang thai giu phong hop le."""

    now = now or timezone.now()

    pending = Q(trang_thai="cho_duyet") & (
        Q(han_thanh_toan_coc__isnull=True)
        | Q(han_thanh_toan_coc__gt=now)
        | Q(
            giao_dich_coc__trang_thai="cho_xac_nhan",
            giao_dich_coc__thoi_diem_user_bao_da_thanh_toan__lte=F(
                "han_thanh_toan_coc"
            ),
            giao_dich_coc__thoi_diem_user_bao_da_thanh_toan__gt=(
                now - timedelta(hours=24)
            ),
        )
        | Q(
            giao_dich_coc__trang_thai="da_xac_nhan",
            giao_dich_coc__thoi_diem_thuc_nhan__lte=F(
                "han_thanh_toan_coc"
            ),
            giao_dich_coc__thoi_diem_user_bao_da_thanh_toan__lte=F(
                "han_thanh_toan_coc"
            ),
        )
    )

    approved = Q(trang_thai="da_duyet") & (
        Q(hop_dong__isnull=True)
        | Q(
            hop_dong__trang_thai__in=(
                "cho_hieu_luc",
                "dang_hieu_luc",
                "sap_het_han",
            )
        )
    )

    return pending | approved


def room_has_hold(room, now=None):
    return DatPhong.objects.filter(
        phong=room
    ).filter(
        valid_booking_hold_filter(now)
    ).exists()


def room_has_rental_period_conflict(
    room,
    checkin,
    checkout,
    now=None,
    *,
    exclude_booking_id=None,
    exclude_contract_id=None,
    lock=False,
):
    """Kiem tra xung dot thoi gian dat phong va hop dong."""

    bookings = DatPhong.objects.filter(
        phong=room
    ).filter(
        valid_booking_hold_filter(now)
    ).filter(
        ngay_nhan_phong__lte=checkout
    ).filter(
        Q(ngay_tra_du_kien__gte=checkin)
        | Q(
            ngay_tra_du_kien__isnull=True,
            hop_dong__isnull=True,
        )
    )

    if exclude_booking_id is not None:
        bookings = bookings.exclude(pk=exclude_booking_id)

    if lock:
        bookings = bookings.select_for_update()

    if bookings.exists():
        return True

    contracts = HopDong.objects.filter(
        dat_phong__phong=room,
        ngay_bat_dau__lte=checkout,
        ngay_ket_thuc__gte=checkin,
    ).exclude(
        trang_thai__in=("da_huy", "da_het_han")
    )

    if exclude_contract_id is not None:
        contracts = contracts.exclude(
            pk=exclude_contract_id
        )

    if exclude_booking_id is not None:
        contracts = contracts.exclude(
            dat_phong_id=exclude_booking_id
        )

    if lock:
        contracts = contracts.select_for_update()

    return contracts.exists()


def room_is_bookable_for_rental(
    room,
    checkin,
    months,
    now=None,
):
    """Kiem tra phong co the dat trong ky thue."""

    rental_quote(
        room=room,
        checkin=checkin,
        months=months,
    )

    if (
        room.co_so.trang_thai != "hoat_dong"
        or room.trang_thai == "bao_tri"
    ):
        return False

    if (
        not room.so_nguoi_toi_da
        or room.so_nguoi_toi_da < 1
    ):
        return False

    checkout = calculate_checkout(checkin, months)

    return not room_has_rental_period_conflict(
        room,
        checkin,
        checkout,
        now,
    )


def hold_deadline(now=None):
    hours = getattr(
        settings,
        "BOOKING_DEPOSIT_HOLD_HOURS",
        24,
    )

    if type(hours) is not int or hours < 1:
        raise ValidationError(
            "BOOKING_DEPOSIT_HOLD_HOURS phai la so nguyen duong."
        )

    return (
        now or timezone.now()
    ) + timedelta(hours=hours)


def terms_policy():
    text = getattr(
        settings,
        "BOOKING_TERMS_TEXT",
        "",
    )
    rate = getattr(
        settings,
        "BOOKING_REFUND_PERCENT",
        None,
    )

    if (
        not isinstance(text, str)
        or not text.strip()
        or rate is None
    ):
        raise ValidationError(
            "Chua cau hinh dieu khoan/ty le hoan coc tai backend."
        )

    try:
        rate = Decimal(str(rate))
    except (
        InvalidOperation,
        TypeError,
        ValueError,
    ) as exc:
        raise ValidationError(
            "Ty le hoan coc khong hop le."
        ) from exc

    if (
        not rate.is_finite()
        or not 0 <= rate <= 100
        or rate != rate.quantize(Decimal(".01"))
    ):
        raise ValidationError(
            "Ty le hoan coc phai tu 0 den 100, toi da 2 so le."
        )

    return text, rate


@transaction.atomic
def create_booking(
    *,
    actor,
    room_id,
    checkin,
    months,
    people=1,
    companions=(),
    accept_terms=False,
    allow_sharing=False,
    note="",
    reviewed_quote=None,
    uu_dai="",
    minh_chung_sinh_vien=None,
):
    if (
        not actor
        or not actor.is_authenticated
        or not actor.is_active
        or actor.is_staff
        or actor.is_superuser
    ):
        raise PermissionDenied(
            "Chi User thue phong duoc dat phong."
        )

    # Khoa phong de tranh tao trung don giu cho.
    room = (
        Phong.objects.select_for_update()
        .select_related("co_so")
        .get(pk=room_id)
    )

    tenant = (
        NguoiThue.objects.select_for_update()
        .filter(tai_khoan=actor)
        .first()
    )

    if tenant is None:
        raise PermissionDenied(
            "Tai khoan chua co ho so thue."
        )

    require_tenant(actor, tenant)

    if checkin < timezone.localdate():
        raise ValidationError(
            "Ngay nhan phong khong o qua khu."
        )

    quote = rental_quote(
        room=room,
        checkin=checkin,
        months=months,
        tenant=tenant,
        uu_dai=uu_dai,
        minh_chung_sinh_vien=minh_chung_sinh_vien,
    )

    checkout = quote["checkout"]
    ket_qua_uu_dai = quote["discount"]

    if (
        type(people) is not int
        or not 1 <= people <= room.so_nguoi_toi_da
    ):
        raise ValidationError(
            "So nguoi vuot suc chua hoac khong duong."
        )

    if len(companions) + 1 != people:
        raise ValidationError(
            "Phai khai bao du nguoi di cung, "
            "khong tinh nguoi thue chinh hai lan."
        )

    if (
        accept_terms is not True
        or type(allow_sharing) is not bool
    ):
        raise ValidationError(
            "Can dong y dieu khoan va nhu cau ghep hop le."
        )

    text, rate = terms_policy()

    if not room_is_bookable_for_rental(
        room,
        checkin,
        months,
    ):
        raise ValidationError(
            "Phong khong kha dung hoac da co don giu cho."
        )

    validate_reviewed_quote(
        quote=quote,
        reviewed_quote=reviewed_quote,
    )

    booking = DatPhong(
        nguoi_thue=tenant,
        phong=room,
        ngay_nhan_phong=checkin,
        so_thang_thue=months,
        ngay_tra_du_kien=checkout,
        so_nguoi_o=people,
        dong_y_nhan_yeu_cau_ghep=allow_sharing,
        gia_thue_thang_tai_thoi_diem_dat=room.gia_thue,
        tien_coc_du_kien=room.tien_coc_mac_dinh,
        da_dong_y_dieu_khoan=True,
        thoi_diem_dong_y_dieu_khoan=timezone.now(),
        noi_dung_dieu_khoan_snapshot=text,
        ty_le_hoan_coc_snapshot=rate,
        han_thanh_toan_coc=hold_deadline(),
        ghi_chu=note,
        ma_hien_thi=booking_business_reference(),
        uu_dai_da_chon=ket_qua_uu_dai["ma"],
        ten_uu_dai_snapshot=ket_qua_uu_dai["ten"],
        so_tien_giam_moi_thang_snapshot=(
            ket_qua_uu_dai["so_tien_giam_moi_thang"]
        ),
        so_thang_duoc_giam_snapshot=(
            ket_qua_uu_dai["so_thang_duoc_giam"]
        ),
    )

    if uu_dai == "sinh_vien":
        booking.minh_chung_uu_dai = minh_chung_sinh_vien

    # Giu nguyen co che xu ly trung ma hien thi.
    booking.full_clean(
        validate_unique=False,
        validate_constraints=False,
    )

    for _ in range(5):
        try:
            with transaction.atomic():
                booking.save()
            break

        except IntegrityError:
            if not DatPhong.objects.filter(
                ma_hien_thi=booking.ma_hien_thi
            ).exists():
                raise

            booking.ma_hien_thi = (
                booking_business_reference()
            )
    else:
        raise ValidationError(
            "Khong the cap ma yeu cau duy nhat, vui long thu lai."
        )

    allowed = {
        "ho_ten",
        "ngay_sinh",
        "gioi_tinh",
        "cccd",
        "so_dien_thoai",
        "email",
        "quan_he",
        "ghi_chu",
    }

    for data in companions:
        if set(data) - allowed:
            raise ValidationError(
                "Du lieu nguoi khai bao chua field khong duoc phep."
            )

        KhaiBaoNguoiOCungDatPhong.objects.create(
            dat_phong=booking,
            **data,
        )

    return booking


@transaction.atomic
def cancel_booking(*, actor, booking_id, reason):
    from .huy_dat_phong import request_or_cancel_booking

    return request_or_cancel_booking(
        actor=actor,
        booking_id=booking_id,
        reason=reason,
    )
