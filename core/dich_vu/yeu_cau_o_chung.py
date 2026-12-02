"""Nền tảng đồng ý của người thuê chính cho yêu cầu ở ghép.

Module này chỉ xử lý luồng:
người nộp yêu cầu -> người thuê chính quyết định -> tạo YeuCauNguoiOCung.

Module không tự tạo lưu trú, quyền ra vào, thay đổi số người đang ở
hoặc phụ lục hợp đồng.
"""

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.dich_vu.luu_tru import (
    danh_gia_hop_dong,
    nguoi_o_cung_du_dieu_kien,
)
from core.dich_vu.thong_bao_dat_phong import notify_tenant
from core.dich_vu.thong_bao_quan_tri import notify_admin_event
from core.models import (
    DanhTinhNguoiOCung,
    HopDong,
    NguoiOCungPhong,
    NguoiThue,
    YeuCauNguoiOCung,
    YeuCauOChung,
)


def _require_key(key):
    if not isinstance(key, str) or not key or len(key) > 64:
        raise ValidationError("Mã chống gửi trùng không hợp lệ.")


def _lock_target(contract_id):
    stub = (
        HopDong.objects
        .select_related("dat_phong__phong")
        .get(pk=contract_id)
    )

    stub.dat_phong.phong.__class__.objects.select_for_update().get(
        pk=stub.dat_phong.phong_id
    )

    return (
        HopDong.objects
        .select_for_update()
        .select_related(
            "dat_phong__phong",
            "dat_phong__nguoi_thue__tai_khoan",
        )
        .get(pk=contract_id)
    )


def _require_target_eligible(contract):
    principal = contract.dat_phong.nguoi_thue
    room = contract.dat_phong.phong

    if not danh_gia_hop_dong(contract).du_dieu_kien:
        raise ValidationError(
            "Hợp đồng của phòng không còn hiệu lực."
        )

    if (
        not principal.tai_khoan_id
        or not principal.dang_hoat_dong
        or principal.trang_thai_luu_tru not in ("dang_o", "tam_vang")
    ):
        raise ValidationError(
            "Người thuê chính không còn lưu trú hợp lệ."
        )

    if room.trang_thai != "dang_thue":
        raise ValidationError(
            "Phòng không còn ở trạng thái đang thuê."
        )

    active_count = NguoiOCungPhong.objects.filter(
        hop_dong=contract,
        trang_thai="dang_o",
    ).count()

    if (
        room.so_nguoi_toi_da <= 0
        or 1 + active_count >= room.so_nguoi_toi_da
    ):
        raise ValidationError(
            "Phòng đã đủ sức chứa."
        )

    return principal


def _lock_applicant_profile(actor):
    actor = User.objects.select_for_update().get(pk=actor.pk)

    try:
        applicant = NguoiThue.objects.select_for_update().get(
            tai_khoan=actor
        )
    except NguoiThue.DoesNotExist as exc:
        raise ValidationError(
            "Tài khoản của bạn chưa có hồ sơ người thuê."
        ) from exc

    return actor, applicant


def _require_no_active_residency(actor, applicant):
    # Chặn nếu người nộp đang là người thuê chính của một lưu trú còn hiệu lực.
    if (
        HopDong.objects.filter(
            dat_phong__nguoi_thue=applicant,
            dat_phong__trang_thai="da_duyet",
            trang_thai__in=("dang_hieu_luc", "sap_het_han"),
            ngay_bat_dau__lte=timezone.localdate(),
            ngay_ket_thuc__gte=timezone.localdate(),
        ).exists()
        and applicant.dang_hoat_dong
        and applicant.trang_thai_luu_tru in ("dang_o", "tam_vang")
    ):
        raise ValidationError(
            "Bạn đang có lưu trú chính hiện tại nên không thể gửi yêu cầu ở ghép."
        )

    # Người đã được liên kết với một lưu trú Người ở cùng đang hoạt động
    # cũng không được gửi thêm yêu cầu ở ghép.
    #
    # Khóa toàn bộ ứng viên trước khi quyết định để khi người thuê chính
    # đồng ý, trạng thái lưu trú được kiểm tra lại theo dữ liệu hiện tại.
    active = (
        NguoiOCungPhong.objects
        .select_for_update()
        .select_related("hop_dong__dat_phong")
        .filter(
            identity__lien_ket_tai_khoan__user=actor,
            identity__lien_ket_tai_khoan__revoked_at__isnull=True,
            trang_thai="dang_o",
        )
    )

    if any(
        nguoi_o_cung_du_dieu_kien(residency)
        for residency in active
    ):
        raise ValidationError(
            "Bạn đang có lưu trú với vai trò Người ở cùng nên "
            "không thể gửi thêm yêu cầu ở ghép."
        )


def _notify_submit(request):
    applicant = NguoiThue.objects.get(
        tai_khoan=request.nguoi_nop
    )

    room = request.hop_dong_muc_tieu.dat_phong.phong

    # Thông báo cho người gửi.
    notify_tenant(
        tenant=applicant,
        reference=f"ROOMMATE_REQUEST:{request.pk}:SUBMITTED",
        title="Yêu cầu ở ghép đã được gửi",
        text=(
            f"Yêu cầu ở ghép vào phòng {room.so_phong} đã được gửi "
            "và đang chờ người thuê chính quyết định."
        ),
        notice_type="he_thong",
        url="/yeu-cau-o-chung/",
    )

    # Thông báo cho người thuê chính của phòng.
    notify_tenant(
        tenant=request.nguoi_thue_chinh,
        reference=f"ROOMMATE_REQUEST:{request.pk}:PRINCIPAL_NEW",
        title="Có yêu cầu ở ghép mới",
        text=(
            f"{applicant.ho_ten} đã gửi yêu cầu ở ghép "
            f"vào phòng {room.so_phong} của bạn."
        ),
        notice_type="he_thong",
        url="/yeu-cau-o-chung/nhan/",
    )


@transaction.atomic
def submit_roommate_request(
    *,
    actor,
    target_contract_id,
    idempotency_key,
):
    """Gửi yêu cầu ở ghép một lần và kiểm tra lại phòng khi đang khóa."""
    _require_key(idempotency_key)

    contract = _lock_target(target_contract_id)

    actor, applicant = _lock_applicant_profile(actor)

    principal = _require_target_eligible(contract)

    if applicant.pk == principal.pk:
        raise ValidationError(
            "Bạn không thể gửi yêu cầu ở ghép vào chính phòng mình đang thuê."
        )

    _require_no_active_residency(
        actor,
        applicant,
    )

    existing = (
        YeuCauOChung.objects
        .select_for_update()
        .filter(
            ma_idempotency=idempotency_key,
        )
        .first()
    )

    if existing:
        if (
            existing.nguoi_nop_id != actor.pk
            or existing.hop_dong_muc_tieu_id != contract.pk
        ):
            raise ValidationError(
                "Mã chống gửi trùng đã thuộc một yêu cầu khác."
            )

        return existing, False

    active = (
        YeuCauOChung.objects
        .select_for_update()
        .filter(
            pending_applicant_key=actor.pk,
            pending_contract_key=contract.pk,
        )
        .first()
    )

    if active:
        return active, False

    try:
        request = YeuCauOChung.objects.create(
            nguoi_nop=actor,
            hop_dong_muc_tieu=contract,
            nguoi_thue_chinh=principal,
            ma_idempotency=idempotency_key,
        )

    except IntegrityError:
        request = YeuCauOChung.objects.get(
            pending_applicant_key=actor.pk,
            pending_contract_key=contract.pk,
        )

        return request, False

    _notify_submit(request)

    return request, True


def _locked_request(request_id):
    return (
        YeuCauOChung.objects
        .select_for_update()
        .select_related(
            "nguoi_nop",
            "hop_dong_muc_tieu__dat_phong__phong",
            "hop_dong_muc_tieu__dat_phong__nguoi_thue__tai_khoan",
            "nguoi_thue_chinh__tai_khoan",
        )
        .get(pk=request_id)
    )


@transaction.atomic
def decline_roommate_request(
    *,
    request_id,
    actor,
    expected_revision,
    reason,
):
    """Người thuê chính từ chối yêu cầu ở ghép đang chờ."""
    request = _locked_request(request_id)

    contract = _lock_target(
        request.hop_dong_muc_tieu_id
    )

    request = _locked_request(request_id)

    if request.nguoi_thue_chinh.tai_khoan_id != actor.pk:
        raise ValidationError(
            "Bạn không có quyền quyết định yêu cầu này."
        )

    if request.trang_thai == "tu_choi":
        return request, False

    if (
        request.revision != expected_revision
        or request.trang_thai != "cho_chu_phong"
    ):
        return request, False

    _require_target_eligible(contract)

    reason = (reason or "").strip()

    if not reason:
        raise ValidationError(
            "Vui lòng nhập lý do từ chối."
        )

    request.trang_thai = "tu_choi"
    request.ly_do_tu_choi = reason
    request.nguoi_quyet_dinh = actor
    request.ngay_quyet_dinh = timezone.now()
    request.revision += 1
    request.save()

    applicant = NguoiThue.objects.get(
        tai_khoan=request.nguoi_nop
    )

    room = request.hop_dong_muc_tieu.dat_phong.phong

    notify_tenant(
        tenant=applicant,
        reference=f"ROOMMATE_REQUEST:{request.pk}:DECLINED",
        title="Yêu cầu ở ghép đã bị từ chối",
        text=(
            f"Người thuê chính của phòng {room.so_phong} "
            "đã từ chối yêu cầu ở ghép của bạn."
        ),
        notice_type="he_thong",
        url="/yeu-cau-o-chung/",
    )

    return request, True


@transaction.atomic
def accept_roommate_request(
    *,
    request_id,
    actor,
    expected_revision,
):
    """Người thuê chính đồng ý và chuyển sang yêu cầu chuẩn để Admin duyệt."""
    request = _locked_request(request_id)

    contract = _lock_target(
        request.hop_dong_muc_tieu_id
    )

    request = _locked_request(request_id)

    if request.nguoi_thue_chinh.tai_khoan_id != actor.pk:
        raise ValidationError(
            "Bạn không có quyền quyết định yêu cầu này."
        )

    if request.trang_thai == "da_chuyen_admin":
        return request, False

    if (
        request.revision != expected_revision
        or request.trang_thai != "cho_chu_phong"
    ):
        return request, False

    principal = _require_target_eligible(contract)

    applicant_actor, applicant = _lock_applicant_profile(
        request.nguoi_nop
    )

    if applicant.pk == principal.pk:
        raise ValidationError(
            "Người gửi không thể được thêm vào chính lưu trú của mình."
        )

    _require_no_active_residency(
        applicant_actor,
        applicant,
    )

    canonical_key = f"roommate-request:{request.pk}"

    canonical, created = YeuCauNguoiOCung.objects.get_or_create(
        ma_idempotency=canonical_key,
        defaults={
            "hop_dong": contract,
            "nguoi_yeu_cau": principal,
            "identity": (
                DanhTinhNguoiOCung.objects
                .filter(cccd=applicant.cccd)
                .first()
            ),
            "ho_ten": applicant.ho_ten,
            "ngay_sinh": applicant.ngay_sinh,
            "gioi_tinh": applicant.gioi_tinh,
            "cccd": applicant.cccd,
            "so_dien_thoai": applicant.so_dien_thoai,
            "ngay_vao": timezone.localdate(),
        },
    )

    if (
        canonical.hop_dong_id != contract.pk
        or canonical.nguoi_yeu_cau_id != principal.pk
    ):
        raise ValidationError(
            "Hồ sơ Người ở cùng không khớp với yêu cầu ở ghép."
        )

    request.yeu_cau_chuan = canonical
    request.trang_thai = "da_chuyen_admin"
    request.nguoi_quyet_dinh = actor
    request.ngay_quyet_dinh = timezone.now()
    request.revision += 1
    request.save()

    notify_tenant(
        tenant=applicant,
        reference=f"ROOMMATE_REQUEST:{request.pk}:HANDED_OFF",
        title="Yêu cầu ở ghép đã được đồng ý",
        text=(
            f"Người thuê chính của phòng "
            f"{contract.dat_phong.phong.so_phong} đã đồng ý yêu cầu của bạn. "
            "Hồ sơ đang chờ quản trị viên xét duyệt."
        ),
        notice_type="he_thong",
        url="/yeu-cau-o-chung/",
    )

    # Thông báo phía quản trị viên vẫn thuộc luồng xét duyệt
    # hồ sơ Người ở cùng, nên giữ loại "hop_dong" hiện có.
    notify_admin_event(
        reference=f"ROOMMATE_REQUEST:{request.pk}:CANONICAL_REVIEW",
        notification_type="hop_dong",
        title="Cần duyệt yêu cầu Người ở cùng",
        text=(
            f"Yêu cầu ở ghép của {applicant.ho_ten} vào phòng "
            f"{contract.dat_phong.phong.so_phong} đã được người thuê chính "
            "đồng ý và đang chờ quản trị viên xét duyệt."
        ),
        url=f"/quan-tri/yeu-cau-nguoi-o-cung/{canonical.pk}/",
    )

    return request, True