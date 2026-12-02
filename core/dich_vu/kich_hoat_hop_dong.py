"""Activation of a tenant-accepted contract.

This deliberately does not provision Smart Room resources or invoices. It is
the narrow, auditable bridge between the immutable tenant acceptance and the
existing contract/room lifecycle.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from core.dich_vu.hop_dong import require_admin
from core.dich_vu.vong_doi_hop_dong import dong_bo_vong_doi_hop_dong
from core.dich_vu.thong_bao import create_notification
from core.models import (
    DatPhong,
    HopDong,
    LichSuHopDong,
    NhatKyThaoTac,
    NguoiThue,
    PhanHoiHopDong,
    PhienBanHopDong,
    Phong,
    ThanhToanCocDatPhong,
)
from core.dich_vu.luu_tru import TRANG_THAI_DA_TRA_PHONG, TRANG_THAI_DANG_O
from core.dich_vu.bao_ve_luu_tru_chinh import (
    chiem_bao_ve_luu_tru_chinh,
    kiem_tra_lien_ket_danh_tinh_khi_kich_hoat_chinh,
)


def _invalid(message):
    raise ValidationError(message)


@transaction.atomic
def activate_accepted_contract(
    *, actor, contract_id, ip_address=None, allow_tenant_acceptance=False
):
    """Activate one accepted contract; tenant path is limited to its owner."""

    if not allow_tenant_acceptance:
        require_admin(actor)
    elif not actor or not actor.is_authenticated or not actor.is_active:
        raise PermissionDenied("Không có quyền kích hoạt hợp đồng.")

    try:
        room_id, tenant_id = HopDong.objects.values_list(
            "dat_phong__phong_id",
            "dat_phong__nguoi_thue_id",
        ).get(pk=contract_id)
    except HopDong.DoesNotExist as error:
        raise ValidationError("Không tìm thấy hợp đồng.") from error

    room = (
        Phong.objects.select_for_update()
        .select_related("co_so")
        .get(pk=room_id)
    )

    NguoiThue.objects.select_for_update().get(pk=tenant_id)

    booking = (
        DatPhong.objects.select_for_update()
        .select_related(
            "nguoi_thue",
            "nguoi_thue__tai_khoan",
        )
        .get(hop_dong__pk=contract_id)
    )

    contract = (
        HopDong.objects.select_for_update()
        .select_related(
            "dat_phong__nguoi_thue",
            "dat_phong__phong__co_so",
        )
        .get(pk=contract_id)
    )

    if booking.nguoi_thue_id != tenant_id:
        _invalid("Người thuê booking đã thay đổi; vui lòng thử lại.")

    if allow_tenant_acceptance:
        if actor.is_staff or actor.is_superuser:
            raise PermissionDenied(
                "Đường kích hoạt này chỉ dành cho người thuê."
            )

        if booking.nguoi_thue.tai_khoan_id != actor.id:
            raise PermissionDenied(
                "Không có quyền kích hoạt hợp đồng này."
            )

    if (
        contract.trang_thai in ("dang_hieu_luc", "sap_het_han")
        and contract.ngay_ky
    ):
        return contract, False

    if contract.trang_thai != "cho_kich_hoat":
        _invalid("Hợp đồng không ở trạng thái chờ kích hoạt.")

    if not contract.phien_ban_hien_tai_id:
        _invalid("Hợp đồng chưa có phiên bản hiện tại.")

    version = (
        PhienBanHopDong.objects.select_for_update()
        .filter(
            pk=contract.phien_ban_hien_tai_id,
            hop_dong=contract,
        )
        .first()
    )

    if not version:
        _invalid("Phiên bản hiện tại không thuộc hợp đồng.")

    response = (
        PhanHoiHopDong.objects.select_for_update()
        .filter(phien_ban=version)
        .first()
    )

    if not response:
        _invalid("Phiên bản hiện tại chưa có phản hồi.")

    if response.hanh_dong != "chap_thuan":
        _invalid("Phản hồi hiện tại không phải chấp thuận.")

    if response.ma_bam_phien_ban != version.ma_bam_sha256:
        _invalid("Hash phản hồi không khớp phiên bản hiện tại.")

    if (
        allow_tenant_acceptance
        and response.nguoi_phan_hoi_id != actor.id
    ):
        raise PermissionDenied(
            "Phản hồi chấp thuận không thuộc tài khoản hiện tại."
        )

    today = timezone.localdate()

    if (
        not contract.ngay_bat_dau
        or not contract.ngay_ket_thuc
        or contract.ngay_bat_dau > contract.ngay_ket_thuc
    ):
        _invalid("Thời hạn hợp đồng không hợp lệ.")

    if today < contract.ngay_bat_dau:
        _invalid(
            "Hợp đồng chưa đến ngày kích hoạt. Ngày sớm nhất: %s."
            % contract.ngay_bat_dau.strftime("%d/%m/%Y")
        )

    if today > contract.ngay_ket_thuc:
        _invalid(
            "Hợp đồng đã qua ngày kết thúc, không thể kích hoạt."
        )

    if booking.trang_thai not in ("cho_duyet", "da_duyet"):
        _invalid(
            "Booking không còn ở trạng thái hợp lệ để kích hoạt."
        )

    if (
        booking.phong_id != room.pk
        or booking.ngay_nhan_phong != contract.ngay_bat_dau
        or booking.ngay_tra_du_kien != contract.ngay_ket_thuc
        or not booking.da_dong_y_dieu_khoan
        or not (booking.noi_dung_dieu_khoan_snapshot or "").strip()
    ):
        _invalid(
            "Booking không còn khớp dữ liệu hợp đồng đã chấp thuận."
        )

    if (
        room.co_so.trang_thai != "hoat_dong"
        or room.trang_thai == "bao_tri"
    ):
        _invalid("Phòng hoặc cơ sở không còn khả dụng.")

    payment = (
        ThanhToanCocDatPhong.objects.select_for_update()
        .filter(
            dat_phong=booking,
            active_slot=1,
        )
        .first()
    )

    if (
        not payment
        or payment.trang_thai != "da_xac_nhan"
        or payment.so_tien_thuc_nhan is None
        or payment.so_tien_thuc_nhan <= 0
    ):
        _invalid("Tiền cọc chưa được xác nhận hợp lệ.")

    if payment.so_tien != booking.tien_coc_du_kien:
        _invalid("Tiền cọc không khớp snapshot booking.")

    if (
        contract.tien_coc_thuc_nhan is None
        or contract.tien_coc_thuc_nhan <= 0
    ):
        _invalid(
            "Hợp đồng thiếu số tiền cọc thực nhận hợp lệ."
        )

    conflict = (
        HopDong.objects.select_for_update()
        .filter(
            dat_phong__phong=room,
            trang_thai__in=(
                "dang_hieu_luc",
                "sap_het_han",
            ),
        )
        .exclude(pk=contract.pk)
        .exists()
    )

    if conflict:
        _invalid(
            "Phòng đang có hợp đồng khác có hiệu lực."
        )

    tenant_conflict = (
        HopDong.objects.select_for_update()
        .filter(
            dat_phong__nguoi_thue=booking.nguoi_thue,
            dat_phong__trang_thai="da_duyet",
            trang_thai__in=(
                "dang_hieu_luc",
                "sap_het_han",
            ),
            ngay_bat_dau__lte=today,
            ngay_ket_thuc__gte=today,
        )
        .exclude(pk=contract.pk)
        .exists()
    )

    if tenant_conflict:
        _invalid(
            "Người thuê đang có hợp đồng lưu trú hiện tại khác."
        )

    old_status = contract.trang_thai

    kiem_tra_lien_ket_danh_tinh_khi_kich_hoat_chinh(contract)
    chiem_bao_ve_luu_tru_chinh(contract)

    if contract.ngay_ky is None:
        contract.ngay_ky = timezone.now()

    contract.trang_thai = "dang_hieu_luc"
    contract.nguoi_cap_nhat = actor

    contract.save(
        update_fields=[
            "ngay_ky",
            "trang_thai",
            "nguoi_cap_nhat",
            "ngay_cap_nhat",
        ]
    )

    contract = dong_bo_vong_doi_hop_dong(
        contract,
        actor=actor,
    )

    contract.refresh_from_db()

    if contract.trang_thai not in (
        "dang_hieu_luc",
        "sap_het_han",
    ):
        _invalid(
            "Hợp đồng chưa thể chuyển sang trạng thái có hiệu lực."
        )

    if booking.trang_thai != "da_duyet":
        booking.trang_thai = "da_duyet"
        booking.nguoi_xu_ly = actor

        booking.save(
            update_fields=[
                "trang_thai",
                "nguoi_xu_ly",
                "ngay_cap_nhat",
            ]
        )

    if (
        booking.nguoi_thue.trang_thai_luu_tru
        == TRANG_THAI_DA_TRA_PHONG
    ):
        booking.nguoi_thue.trang_thai_luu_tru = TRANG_THAI_DANG_O

        booking.nguoi_thue.save(
            update_fields=[
                "trang_thai_luu_tru",
                "ngay_cap_nhat",
            ]
        )

    room.dong_bo_trang_thai()
    room.refresh_from_db()

    if room.trang_thai != "dang_thue":
        _invalid(
            "Không thể đồng bộ phòng sang đang thuê."
        )

    activation_text = (
        "Hệ thống tự kích hoạt hợp đồng sau khi người thuê "
        "chấp thuận phiên bản %s."
        if allow_tenant_acceptance
        else
        "Admin kích hoạt hợp đồng sau khi người thuê "
        "chấp thuận phiên bản %s."
    ) % version.so_phien_ban

    LichSuHopDong.objects.create(
        hop_dong=contract,
        hanh_dong="kich_hoat",
        trang_thai_cu=old_status,
        trang_thai_moi=contract.trang_thai,
        noi_dung=activation_text,
        nguoi_thuc_hien=actor,
        dia_chi_ip=ip_address,
    )

    NhatKyThaoTac.objects.create(
        nguoi_thuc_hien=actor,
        hanh_dong="kich_hoat",
        module="Hợp đồng",
        doi_tuong="HopDong",
        doi_tuong_id=contract.pk,
        tieu_de="Kích hoạt hợp đồng %s" % contract.so_hop_dong,
        du_lieu_cu={
            "trang_thai": old_status,
        },
        du_lieu_moi={
            "trang_thai": contract.trang_thai,
            "phien_ban": version.so_phien_ban,
            "tu_dong_sau_xac_nhan": bool(
                allow_tenant_acceptance
            ),
        },
    )

    create_notification(
        recipient=booking.nguoi_thue,
        reference="CONTRACT:%s:ACTIVATED" % contract.pk,
        notice_type="hop_dong",
        priority="quan_trong",
        title="Hợp đồng đã được kích hoạt",
        text=(
            "Hợp đồng %s đã có hiệu lực từ %s đến %s."
            % (
                contract.so_hop_dong,
                contract.ngay_bat_dau.strftime("%d/%m/%Y"),
                contract.ngay_ket_thuc.strftime("%d/%m/%Y"),
            )
        ),
        url="/hop-dong-cua-toi/%s/" % contract.pk,
    )

    return contract, True