"""Canonical room-access grant lifecycle; a FaceProfile never grants access."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.dich_vu.luu_tru import (
    danh_gia_hop_dong,
    danh_gia_quyen_ra_vao,
    nguoi_o_cung_du_dieu_kien,
    nguoi_thue_dang_luu_tru,
)
from core.models import (
    HopDong,
    NguoiOCungPhong,
    NguoiThue,
    Phong,
    QuyenRaVao,
)
from core.quy_tac_nghiep_vu import (
    KNOWN_PERMISSION_SOURCES,
    eligible_permissions,
)


def _key(contract_id, room_id, tenant_id=None, resident_id=None):
    subject = (
        f"tenant:{tenant_id}"
        if tenant_id
        else f"resident:{resident_id}"
    )
    return f"contract:{contract_id}:room:{room_id}:{subject}"


def _lock_context(contract_id):
    # Lock order shared with residency writers: room -> contract -> subject -> right.
    stub = (
        HopDong.objects
        .select_related("dat_phong")
        .get(pk=contract_id)
    )

    room = (
        Phong.objects
        .select_for_update()
        .get(pk=stub.dat_phong.phong_id)
    )

    contract = (
        HopDong.objects
        .select_for_update()
        .select_related("dat_phong")
        .get(pk=contract_id)
    )

    return room, contract


@transaction.atomic
def grant_access(
    *,
    contract_id,
    tenant_id=None,
    resident_id=None,
    source,
    actor=None,
    start_date=None,
    end_date=None,
    card_code="",
    note="",
):
    """Create one active entitlement or return its existing equivalent."""

    # "duyet_ghep" is a canonical automatic source for an approved
    # co-tenant residency. It must go through this same service instead
    # of creating QuyenRaVao directly elsewhere.
    if source not in KNOWN_PERMISSION_SOURCES:
        raise ValidationError(
            "Nguon cap quyen khong hop le cho luong hien tai."
        )

    if bool(tenant_id) == bool(resident_id):
        raise ValidationError(
            "Quyen ra vao phai co dung mot chu the."
        )

    room, contract = _lock_context(contract_id)

    if not danh_gia_hop_dong(contract).du_dieu_kien:
        raise ValidationError(
            "Hop dong khong con hieu luc de cap quyen ra vao."
        )

    if tenant_id:
        subject = (
            NguoiThue.objects
            .select_for_update()
            .get(pk=tenant_id)
        )

        kind = "chu_phong"

        if (
            subject.pk != contract.dat_phong.nguoi_thue_id
            or not nguoi_thue_dang_luu_tru(subject)
        ):
            raise ValidationError(
                "Nguoi thue khong con du dieu kien luu tru."
            )

    else:
        subject = (
            NguoiOCungPhong.objects
            .select_for_update()
            .get(pk=resident_id)
        )

        kind = "nguoi_o_cung"

        if (
            not subject.identity_id
            or subject.hop_dong_id != contract.pk
            or not nguoi_o_cung_du_dieu_kien(subject)
        ):
            raise ValidationError(
                "Nguoi o cung khong con du dieu kien luu tru."
            )

    start_date = start_date or timezone.localdate()

    if end_date is None:
        end_date = contract.ngay_ket_thuc

        if resident_id and subject.ngay_ra:
            end_date = min(
                end_date,
                subject.ngay_ra,
            )

    if (
        start_date < contract.ngay_bat_dau
        or start_date > contract.ngay_ket_thuc
        or end_date < start_date
        or end_date > contract.ngay_ket_thuc
    ):
        raise ValidationError(
            "Thoi han quyen nam ngoai thoi han hop dong."
        )

    if resident_id:
        if start_date < subject.ngay_vao:
            raise ValidationError(
                "Ngày bắt đầu quyền không được trước ngày bắt đầu lưu trú."
            )

        if subject.ngay_ra and end_date > subject.ngay_ra:
            raise ValidationError(
                "Ngày kết thúc quyền không được sau ngày kết thúc lưu trú."
            )

    if end_date < timezone.localdate():
        raise ValidationError(
            "Ngày kết thúc không thể là ngày đã qua."
        )

    key = _key(
        contract.pk,
        room.pk,
        tenant_id=tenant_id,
        resident_id=resident_id,
    )

    existing_rights = list(
        QuyenRaVao.objects
        .select_for_update()
        .filter(
            hop_dong=contract,
            phong=room,
            nguon_cap__in=KNOWN_PERMISSION_SOURCES,
            loai_quyen=kind,
            nguoi_thue_id=tenant_id,
            nguoi_o_cung_id=resident_id,
            trang_thai__in=("hoat_dong", "tam_khoa"),
        )
        .order_by("pk")
    )

    today = timezone.localdate()

    for existing in existing_rights:
        if existing.trang_thai == "tam_khoa":
            raise ValidationError(
                "Quyền đang tạm khóa; hãy kích hoạt lại quyền hiện có."
            )

    for existing in existing_rights:
        if (
            existing.ngay_ket_thuc
            and existing.ngay_ket_thuc < today
        ):
            revoke_access(
                permission_id=existing.pk,
                status="het_han",
                end_date=existing.ngay_ket_thuc,
                note=(
                    "Quyền đã hết thời hạn trước khi "
                    "cấp quyền mới."
                ),
            )
        else:
            return existing, False

    try:
        # Keep the unique-key race isolated in a savepoint so the outer
        # lifecycle transaction remains queryable on an idempotent retry.
        with transaction.atomic():
            right = QuyenRaVao.objects.create(
                hop_dong=contract,
                phong=room,
                nguon_cap=source,
                loai_quyen=kind,
                trang_thai="hoat_dong",
                ngay_bat_dau=start_date,
                ngay_ket_thuc=end_date,
                ma_the=card_code,
                ghi_chu=note,
                nguoi_tao=actor,
                nguoi_thue_id=tenant_id,
                nguoi_o_cung_id=resident_id,
                active_access_key=key,
            )

        return right, True

    except IntegrityError:
        existing = (
            QuyenRaVao.objects
            .select_for_update()
            .get(active_access_key=key)
        )

        if existing.trang_thai != "hoat_dong":
            raise ValidationError(
                "Quyền đang tạm khóa; hãy kích hoạt lại quyền hiện có."
            )

        return existing, False


@transaction.atomic
def _transition_access(
    *,
    permission_id,
    target,
):
    stub = QuyenRaVao.objects.get(pk=permission_id)

    if not stub.hop_dong_id:
        raise ValidationError(
            "Quyền chưa gắn hợp đồng hợp lệ."
        )

    _lock_context(stub.hop_dong_id)

    if stub.nguoi_thue_id:
        (
            NguoiThue.objects
            .select_for_update()
            .get(pk=stub.nguoi_thue_id)
        )

    elif stub.nguoi_o_cung_id:
        (
            NguoiOCungPhong.objects
            .select_for_update()
            .get(pk=stub.nguoi_o_cung_id)
        )

    right = (
        QuyenRaVao.objects
        .select_for_update()
        .get(pk=permission_id)
    )

    if right.trang_thai == target:
        return right, False

    if target == "tam_khoa":
        if right.trang_thai != "hoat_dong":
            raise ValidationError(
                "Chỉ có thể tạm khóa quyền đang hoạt động."
            )

    else:
        if right.trang_thai != "tam_khoa":
            raise ValidationError(
                "Chỉ có thể kích hoạt lại quyền đang tạm khóa."
            )

        if not eligible_permissions(
            QuyenRaVao.objects.filter(pk=right.pk),
            status="tam_khoa",
        ).exists():
            reason = (
                danh_gia_quyen_ra_vao(right)
                .ly_do
                .replace(
                    "Quyền không ở trạng thái hoạt động",
                    "",
                )
                .strip("; ")
            )

            raise ValidationError(
                f"Không thể kích hoạt lại: "
                f"{reason or 'quyền không còn đủ điều kiện.'}"
            )

        key = _key(
            right.hop_dong_id,
            right.phong_id,
            tenant_id=right.nguoi_thue_id,
            resident_id=right.nguoi_o_cung_id,
        )

        if (
            QuyenRaVao.objects
            .filter(
                hop_dong_id=right.hop_dong_id,
                phong_id=right.phong_id,
                nguoi_thue_id=right.nguoi_thue_id,
                nguoi_o_cung_id=right.nguoi_o_cung_id,
                nguon_cap__in=KNOWN_PERMISSION_SOURCES,
                trang_thai="hoat_dong",
            )
            .exclude(pk=right.pk)
            .exists()
        ):
            raise ValidationError(
                "Đã có quyền hoạt động cho người và phòng này."
            )

        if (
            QuyenRaVao.objects
            .filter(active_access_key=key)
            .exclude(pk=right.pk)
            .exists()
        ):
            raise ValidationError(
                "Đã có quyền khác giữ khóa cấp quyền này."
            )

        right.active_access_key = key

    right.trang_thai = target

    right.save(
        update_fields=[
            "trang_thai",
            "active_access_key",
            "ngay_cap_nhat",
        ]
    )

    return right, True


def suspend_access(*, permission_id):
    return _transition_access(
        permission_id=permission_id,
        target="tam_khoa",
    )


def restore_access(*, permission_id):
    return _transition_access(
        permission_id=permission_id,
        target="hoat_dong",
    )


@transaction.atomic
def revoke_access(
    *,
    permission_id,
    status="bi_thu_hoi",
    end_date=None,
    note="",
):
    """Idempotently close a grant while retaining its history."""

    if status not in ("bi_thu_hoi", "het_han"):
        raise ValidationError(
            "Trang thai thu hoi quyen khong hop le."
        )

    right = (
        QuyenRaVao.objects
        .select_for_update()
        .get(pk=permission_id)
    )

    if right.trang_thai in ("bi_thu_hoi", "het_han"):
        return right, False

    right.trang_thai = status
    right.active_access_key = None

    end_date = end_date or timezone.localdate()

    if (
        not right.ngay_ket_thuc
        or right.ngay_ket_thuc > end_date
    ):
        right.ngay_ket_thuc = end_date

    if note and note not in (right.ghi_chu or ""):
        right.ghi_chu = (
            f"{right.ghi_chu or ''}\n{note}"
        ).strip()

    right.save(
        update_fields=[
            "trang_thai",
            "active_access_key",
            "ngay_ket_thuc",
            "ghi_chu",
            "ngay_cap_nhat",
        ]
    )

    return right, True