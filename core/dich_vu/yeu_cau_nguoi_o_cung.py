"""Atomic co-tenant request and direct-admit core; HTTP/UI layers are absent."""

from hashlib import sha256
import re
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from core.booking_identifiers import normalize_cccd, normalize_companion_cccd
from core.dich_vu.cap_tai_khoan_nguoi_o_cung import prepare_account_for_residency
from core.dich_vu.luu_tru import (
    danh_gia_hop_dong,
    nguoi_thue_dang_luu_tru,
    thu_hoi_quyen_nguoi_o_cung,
)
from core.dich_vu.phu_luc_hop_dong import ghi_nhan_thay_doi_cu_tru
from core.dich_vu.quyen_ra_vao import grant_access
from core.models import (
    DanhTinhNguoiOCung,
    HopDong,
    LienKetDanhTinhDaXacMinh,
    NguoiOCungPhong,
    NguoiThue,
    PhuLucHopDong,
    ThongBao,
    YeuCauNguoiOCung,
    YeuCauRoiLuuTruNguoiOCung,
)
from core.tien_ich import ghi_nhat_ky
from core.dich_vu.phan_giai_danh_tinh_cu_dan import (
    resolve_current_cotenant_residency,
)
from core.dich_vu.thong_bao_dat_phong import notify_user
from core.dich_vu.thong_bao_quan_tri import notify_admin_event
from core.dich_vu.thong_bao import create_notification


PENDING_STATES = ("cho_xac_minh", "cho_bo_sung")
TERMINAL_STATES = ("da_duyet", "tu_choi", "da_huy")
DEFAULT_LEAVE_REASON = "Admin ghi nhan nguoi o cung roi phong."
LEAVE_REQUEST_PENDING = "cho_xac_nhan"


def _audit(actor, action, request):
    try:
        ghi_nhat_ky(
            SimpleNamespace(user=actor, META={}),
            action,
            module="nguoi_o_cung",
            doi_tuong="YeuCauNguoiOCung",
            doi_tuong_id=request.pk,
            tieu_de="Co-tenant request",
            noi_dung=request.trang_thai,
            du_lieu_moi={
                "revision": request.revision,
                "trang_thai": request.trang_thai,
            },
        )
    except Exception:
        pass


def _notify_cotenant_request_admins(request, event, title, text):
    """Deliver one idempotent inbox notification to every active admin."""
    notify_admin_event(
        reference=f"COTENANT_REQUEST:{request.pk}:{event}",
        notification_type="hop_dong",
        title=title,
        text=text,
        url=reverse("chi_tiet_yeu_cau_nguoi_o_cung", args=[request.pk]),
    )


def _audit_direct_admit(actor, resident, idempotency_key):
    try:
        ghi_nhat_ky(
            SimpleNamespace(user=actor, META={}),
            "direct_admit_nguoi_o_cung",
            module="nguoi_o_cung",
            doi_tuong="NguoiOCungPhong",
            doi_tuong_id=resident.pk,
            tieu_de="Admin direct-admit co-tenant",
            noi_dung="Direct-admit da co hieu luc.",
            du_lieu_moi={"idempotency_key": idempotency_key},
        )
    except Exception:
        pass


def _audit_residency_lifecycle(
    actor,
    action,
    resident,
    idempotency_key,
):
    """Best-effort audit, consistent with the project-wide audit policy."""
    try:
        ghi_nhat_ky(
            SimpleNamespace(user=actor, META={}),
            action,
            module="nguoi_o_cung",
            doi_tuong="NguoiOCungPhong",
            doi_tuong_id=resident.pk,
            tieu_de="Co-tenant residency lifecycle",
            noi_dung=resident.trang_thai,
            du_lieu_moi={"idempotency_key": idempotency_key},
        )
    except Exception:
        pass


def _locked_request(request_id):
    return (
        YeuCauNguoiOCung.objects
        .select_for_update()
        .select_related(
            "hop_dong__dat_phong__phong",
            "nguoi_yeu_cau",
        )
        .get(pk=request_id)
    )


def _require_active_request_contract(request):
    if not danh_gia_hop_dong(request.hop_dong).du_dieu_kien:
        raise ValidationError("Hop dong khong con hieu luc.")

    if not nguoi_thue_dang_luu_tru(
        request.hop_dong.dat_phong.nguoi_thue,
        request.hop_dong,
    ):
        raise ValidationError(
            "Nguoi thue chinh khong con o trang thai luu tru."
        )


def _lock_contract_context(contract_id):
    """Canonical write lock order: room, contract, then request/identity."""
    contract = (
        HopDong.objects
        .select_related(
            "dat_phong__phong",
            "dat_phong__nguoi_thue",
        )
        .get(pk=contract_id)
    )

    room_model = contract.dat_phong.phong.__class__

    room_model.objects.select_for_update().get(
        pk=contract.dat_phong.phong_id
    )

    return (
        HopDong.objects
        .select_for_update()
        .select_related(
            "dat_phong__phong",
            "dat_phong__nguoi_thue",
        )
        .get(pk=contract_id)
    )


def _direct_admit_appendix_code(contract_id, idempotency_key):
    digest = sha256(
        idempotency_key.encode("utf-8")
    ).hexdigest()[:32]

    return f"PL-DA-{contract_id}-{digest}"


def _residency_lifecycle_appendix_code(
    prefix,
    residency_id,
    idempotency_key,
):
    digest = sha256(
        idempotency_key.encode("utf-8")
    ).hexdigest()[:32]

    return f"PL-{prefix}-{residency_id}-{digest}"


def _require_admin(actor):
    if not getattr(actor, "is_authenticated", False) or not (
        actor.is_staff or actor.is_superuser
    ):
        raise ValidationError(
            "Khong co quyen xu ly luu tru nguoi o cung."
        )


def _require_idempotency_key(idempotency_key):
    if not idempotency_key or len(idempotency_key) > 64:
        raise ValidationError(
            "Idempotency key khong hop le."
        )


def _leave_reason(reason):
    """Keep ordinary leave records unchanged while accepting a short admin note."""
    if reason is None:
        return DEFAULT_LEAVE_REASON

    if not isinstance(reason, str):
        raise ValidationError(
            "Ly do ghi nhan roi phong khong hop le."
        )

    reason = reason.strip()

    if not reason or len(reason) > 500:
        raise ValidationError(
            "Ly do ghi nhan roi phong phai co toi da 500 ky tu."
        )

    if re.search(r"(?<!\d)\d{9,12}(?!\d)", reason):
        raise ValidationError(
            "Ly do ghi nhan roi phong khong duoc chua "
            "so giay to danh tinh."
        )

    return reason


def _leave_request_reason(reason):
    if reason is None:
        return ""

    if not isinstance(reason, str):
        raise ValidationError(
            "Lý do yêu cầu rời lưu trú không hợp lệ."
        )

    reason = reason.strip()

    if len(reason) > 500:
        raise ValidationError(
            "Lý do yêu cầu rời lưu trú tối đa 500 ký tự."
        )

    if re.search(r"(?<!\d)\d{9,12}(?!\d)", reason):
        raise ValidationError(
            "Lý do yêu cầu rời lưu trú không được chứa "
            "số giấy tờ danh tính."
        )

    return reason


def _locked_leave_request(request_id):
    return (
        YeuCauRoiLuuTruNguoiOCung.objects
        .select_for_update()
        .select_related(
            "residency__hop_dong",
            "nguoi_yeu_cau",
        )
        .get(pk=request_id)
    )


def _current_residency_for_requester(user):
    resolved = resolve_current_cotenant_residency(user)

    if not resolved.thanh_cong:
        raise ValidationError(
            "Không tìm thấy lưu trú hiện tại của tài khoản."
        )

    return resolved.residency


def _notify_leave_request_admins(
    request,
    event,
    title,
    text,
):
    notify_admin_event(
        reference=f"COTENANT_LEAVE_REQUEST:{request.pk}:{event}",
        notification_type="hop_dong",
        title=title,
        text=text,
        url="/smart-room/nguoi-o-cung/yeu-cau-roi-luu-tru/",
    )


def _resolve_locked_identity(cccd):
    try:
        return (
            DanhTinhNguoiOCung.objects
            .select_for_update()
            .get(cccd=cccd)
        )
    except DanhTinhNguoiOCung.DoesNotExist:
        try:
            with transaction.atomic():
                return DanhTinhNguoiOCung.objects.create(
                    cccd=cccd
                )
        except IntegrityError:
            return (
                DanhTinhNguoiOCung.objects
                .select_for_update()
                .get(cccd=cccd)
            )


def _cap_quyen_ra_vao_cho_luu_tru(resident, actor):
    """
    Cấp quyền ra vào canonical cho đúng đợt lưu trú đang hoạt động.

    Face ID không tham gia vào việc xác định quyền.
    """
    if resident.trang_thai != "dang_o":
        raise ValidationError(
            "Chi co the cap quyen cho nguoi o cung dang luu tru."
        )

    contract = resident.hop_dong
    end_date = contract.ngay_ket_thuc

    if resident.ngay_ra:
        end_date = min(
            end_date,
            resident.ngay_ra,
        )

    return grant_access(
        contract_id=resident.hop_dong_id,
        resident_id=resident.pk,
        source="duyet_ghep",
        actor=actor,
        start_date=resident.ngay_vao,
        end_date=end_date,
        note=(
            "Tu dong cap theo luu tru nguoi o cung "
            "da duoc xac nhan."
        ),
    )


@transaction.atomic
def create_self_leave_request(
    *,
    actor,
    idempotency_key,
    reason="",
):
    """Create the single pending leave request for the caller's R05 residency."""
    _require_idempotency_key(idempotency_key)
    reason = _leave_request_reason(reason)

    resolved_residency = _current_residency_for_requester(actor)

    resident = (
        NguoiOCungPhong.objects
        .select_for_update()
        .get(pk=resolved_residency.pk)
    )

    if (
        resident.identity_id != resolved_residency.identity_id
        or resident.trang_thai != "dang_o"
    ):
        raise ValidationError(
            "Lưu trú hiện tại không còn hợp lệ."
        )

    existing = (
        YeuCauRoiLuuTruNguoiOCung.objects
        .select_for_update()
        .filter(
            nguoi_yeu_cau=actor,
            ma_idempotency=idempotency_key,
        )
        .first()
    )

    if existing:
        return existing, False

    pending = (
        YeuCauRoiLuuTruNguoiOCung.objects
        .select_for_update()
        .filter(
            residency=resident,
            trang_thai=LEAVE_REQUEST_PENDING,
        )
        .first()
    )

    if pending:
        return pending, False

    request = YeuCauRoiLuuTruNguoiOCung.objects.create(
        residency=resident,
        nguoi_yeu_cau=actor,
        ly_do=reason,
        ma_idempotency=idempotency_key,
    )

    notify_user(
        user=actor,
        reference=f"COTENANT_LEAVE_REQUEST:{request.pk}:CREATED",
        title="Yêu cầu rời lưu trú đã được gửi",
        text="Yêu cầu của bạn đang chờ Admin xác nhận.",
        notice_type="hop_dong",
    )

    _notify_leave_request_admins(
        request,
        "CREATED",
        "Có yêu cầu rời lưu trú",
        "Một cư dân đã gửi yêu cầu rời lưu trú cần xác nhận.",
    )

    return request, True


@transaction.atomic
def cancel_self_leave_request(*, request_id, actor):
    """Cancel only the caller's own pending request, idempotently."""
    resolved_residency = _current_residency_for_requester(actor)
    request = _locked_leave_request(request_id)

    if (
        request.nguoi_yeu_cau_id != actor.pk
        or request.residency_id != resolved_residency.pk
    ):
        raise ValidationError(
            "Không có quyền hủy yêu cầu này."
        )

    if request.trang_thai == "da_huy":
        return request, False

    if request.trang_thai != LEAVE_REQUEST_PENDING:
        raise ValidationError(
            "Chỉ có thể hủy yêu cầu đang chờ xác nhận."
        )

    request.trang_thai = "da_huy"
    request.nguoi_xu_ly = actor
    request.ngay_xu_ly = timezone.now()
    request.revision += 1

    request.save(
        update_fields=[
            "trang_thai",
            "nguoi_xu_ly",
            "ngay_xu_ly",
            "revision",
            "pending_residency_key",
            "ngay_cap_nhat",
        ]
    )

    _notify_leave_request_admins(
        request,
        "CANCELLED",
        "Yêu cầu rời lưu trú đã được hủy",
        "Cư dân đã hủy yêu cầu rời lưu trú trước khi xác nhận.",
    )

    return request, True


@transaction.atomic
def confirm_self_leave_request(
    *,
    request_id,
    actor,
    decision_reason="",
):
    """Admin-confirm the request by delegating the state change to leave_residency."""
    _require_admin(actor)

    request = _locked_leave_request(request_id)

    if request.trang_thai == "da_xac_nhan":
        return request, False

    if request.trang_thai != LEAVE_REQUEST_PENDING:
        raise ValidationError(
            "Chỉ có thể xác nhận yêu cầu đang chờ xử lý."
        )

    current = _current_residency_for_requester(
        request.nguoi_yeu_cau
    )

    if current.pk != request.residency_id:
        raise ValidationError(
            "Lưu trú được yêu cầu không còn là lưu trú hiện tại."
        )

    leave_residency(
        residency_id=request.residency_id,
        actor=actor,
        idempotency_key=(
            f"leave-request:{request.pk}:confirm"
        ),
        reason=(
            f"Admin confirmed resident self-leave "
            f"request #{request.pk}."
        ),
    )

    request.trang_thai = "da_xac_nhan"
    request.ly_do_xu_ly = _leave_request_reason(
        decision_reason
    )
    request.nguoi_xu_ly = actor
    request.ngay_xu_ly = timezone.now()
    request.revision += 1

    request.save(
        update_fields=[
            "trang_thai",
            "ly_do_xu_ly",
            "nguoi_xu_ly",
            "ngay_xu_ly",
            "revision",
            "pending_residency_key",
            "ngay_cap_nhat",
        ]
    )

    notify_user(
        user=request.nguoi_yeu_cau,
        reference=(
            f"COTENANT_LEAVE_REQUEST:"
            f"{request.pk}:CONFIRMED"
        ),
        title="Yêu cầu rời lưu trú đã được xác nhận",
        text=(
            "Admin đã xác nhận yêu cầu rời lưu trú của bạn."
        ),
        notice_type="hop_dong",
    )

    return request, True


@transaction.atomic
def reject_self_leave_request(
    *,
    request_id,
    actor,
    decision_reason="",
):
    """Admin reject one pending leave request without changing residency or access."""
    _require_admin(actor)

    request = _locked_leave_request(request_id)

    if request.trang_thai == "tu_choi":
        return request, False

    if request.trang_thai != LEAVE_REQUEST_PENDING:
        raise ValidationError(
            "Chỉ có thể từ chối yêu cầu đang chờ xử lý."
        )

    request.trang_thai = "tu_choi"
    request.ly_do_xu_ly = _leave_request_reason(
        decision_reason
    )
    request.nguoi_xu_ly = actor
    request.ngay_xu_ly = timezone.now()
    request.revision += 1

    request.save(
        update_fields=[
            "trang_thai",
            "ly_do_xu_ly",
            "nguoi_xu_ly",
            "ngay_xu_ly",
            "revision",
            "pending_residency_key",
            "ngay_cap_nhat",
        ]
    )

    notify_user(
        user=request.nguoi_yeu_cau,
        reference=(
            f"COTENANT_LEAVE_REQUEST:"
            f"{request.pk}:REJECTED"
        ),
        title="Yêu cầu rời lưu trú chưa được xác nhận",
        text=(
            "Admin đã từ chối yêu cầu rời lưu trú của bạn."
        ),
        notice_type="hop_dong",
    )

    return request, True


@transaction.atomic
def direct_admit(
    *,
    contract_id,
    actor,
    idempotency_key,
    **candidate,
):
    """Admit a verified co-tenant without manufacturing a tenant request."""
    _require_admin(actor)
    _require_idempotency_key(idempotency_key)

    ho_ten = (candidate.get("ho_ten") or "").strip()

    if not ho_ten:
        raise ValidationError("Ho ten la bat buoc.")

    cccd = normalize_companion_cccd(
        candidate.get("cccd")
    )

    if not cccd:
        raise ValidationError(
            "CCCD hop le la bat buoc."
        )

    ngay_vao = candidate.get("ngay_vao")

    if not ngay_vao:
        raise ValidationError(
            "Ngay vao la bat buoc."
        )

    contract = _lock_contract_context(contract_id)

    if not danh_gia_hop_dong(contract).du_dieu_kien:
        raise ValidationError(
            "Hop dong khong con hieu luc."
        )

    if (
        ngay_vao < contract.ngay_bat_dau
        or ngay_vao > contract.ngay_ket_thuc
    ):
        raise ValidationError(
            "Ngay vao nam ngoai thoi han hop dong."
        )

    if NguoiThue.objects.filter(cccd=cccd).exists():
        raise ValidationError(
            "CCCD nay thuoc nguoi thue chinh."
        )

    appendix_code = _direct_admit_appendix_code(
        contract.pk,
        idempotency_key,
    )

    prior_appendix = (
        PhuLucHopDong.objects
        .filter(ma_phu_luc=appendix_code)
        .first()
    )

    if prior_appendix:
        if prior_appendix.hop_dong_id != contract.pk:
            raise ValidationError(
                "Idempotency key da thuoc direct-admit khac."
            )

        resident_id = (
            prior_appendix.du_lieu_snapshot or {}
        ).get("resident_id")

        resident = (
            NguoiOCungPhong.objects
            .select_for_update()
            .get(pk=resident_id)
        )

        if resident.trang_thai == "dang_o":
            from core.dich_vu.bao_ve_luu_tru_nguoi_o_cung import (
                chiem_bao_ve_luu_tru_nguoi_o_cung,
            )

            chiem_bao_ve_luu_tru_nguoi_o_cung(
                resident
            )

        return resident, False

    room = contract.dat_phong.phong

    active_count = (
        NguoiOCungPhong.objects
        .filter(
            hop_dong=contract,
            trang_thai="dang_o",
        )
        .count()
    )

    if (
        room.so_nguoi_toi_da <= 0
        or 1 + active_count >= room.so_nguoi_toi_da
    ):
        raise ValidationError(
            "Phong da du suc chua."
        )

    identity = _resolve_locked_identity(cccd)

    active_residency = (
        NguoiOCungPhong.objects
        .select_for_update()
        .filter(
            identity=identity,
            trang_thai="dang_o",
        )
        .first()
    )

    if active_residency:
        raise ValidationError(
            "CCCD da thuoc mot nguoi o cung dang luu tru."
        )

    try:
        resident = NguoiOCungPhong.objects.create(
            hop_dong=contract,
            identity=identity,
            ho_ten=ho_ten,
            ngay_sinh=candidate.get("ngay_sinh"),
            gioi_tinh=candidate.get(
                "gioi_tinh",
                "",
            ),
            cccd=cccd,
            so_dien_thoai=candidate.get(
                "so_dien_thoai",
                "",
            ),
            quan_he=candidate.get(
                "quan_he",
                "",
            ),
            ngay_vao=ngay_vao,
            trang_thai="dang_o",
            da_xac_minh_boi_admin=True,
        )
    except IntegrityError as exc:
        raise ValidationError(
            "CCCD da thuoc mot nguoi o cung dang luu tru."
        ) from exc

    from core.dich_vu.bao_ve_luu_tru_nguoi_o_cung import (
        chiem_bao_ve_luu_tru_nguoi_o_cung,
    )

    chiem_bao_ve_luu_tru_nguoi_o_cung(resident)

    _cap_quyen_ra_vao_cho_luu_tru(
        resident,
        actor,
    )

    ghi_nhan_thay_doi_cu_tru(
        resident=resident,
        event="them_sau_ky",
        actor=actor,
        reason="Admin direct-admit verified co-tenant.",
        ma_tham_chieu=appendix_code,
    )

    create_notification(
        recipient=contract.dat_phong.nguoi_thue,
        reference=(
            f"COTENANT_DIRECT_ADMIT:"
            f"{contract.pk}:{idempotency_key}"
        ),
        notice_type="hop_dong",
        title="Người ở cùng đã được thêm",
        text=(
            "Admin đã ghi nhận người ở cùng "
            "đã xác minh."
        ),
        url=f"/hop-dong-cua-toi/{contract.pk}/",
    )

    _audit_direct_admit(
        actor,
        resident,
        idempotency_key,
    )

    return resident, True


@transaction.atomic
def leave_residency(
    *,
    residency_id,
    actor,
    idempotency_key,
    leave_date=None,
    reason=None,
):
    """Close an active residency without deleting its identity or history."""
    _require_admin(actor)
    _require_idempotency_key(idempotency_key)

    reason = _leave_reason(reason)

    stub = (
        NguoiOCungPhong.objects
        .only("hop_dong_id", "identity_id")
        .get(pk=residency_id)
    )

    contract = _lock_contract_context(
        stub.hop_dong_id
    )

    identity = (
        DanhTinhNguoiOCung.objects
        .select_for_update()
        .get(pk=stub.identity_id)
    )

    resident = (
        NguoiOCungPhong.objects
        .select_for_update()
        .get(pk=residency_id)
    )

    if (
        resident.hop_dong_id != contract.pk
        or resident.identity_id != identity.pk
    ):
        raise ValidationError(
            "Residency khong con khop hop dong "
            "hoac danh tinh."
        )

    if resident.trang_thai == "da_roi":
        return resident, False

    if resident.trang_thai != "dang_o":
        raise ValidationError(
            "Chi residency dang o moi co the "
            "ghi nhan roi phong."
        )

    if not danh_gia_hop_dong(contract).du_dieu_kien:
        raise ValidationError(
            "Hop dong khong con hieu luc."
        )

    leave_date = (
        leave_date or timezone.localdate()
    )

    if leave_date < resident.ngay_vao:
        raise ValidationError(
            "Ngay roi khong duoc truoc ngay vao."
        )

    appendix_code = (
        _residency_lifecycle_appendix_code(
            "LV",
            resident.pk,
            idempotency_key,
        )
    )

    from core.dich_vu.bao_ve_luu_tru_nguoi_o_cung import (
        giai_phong_bao_ve_luu_tru_nguoi_o_cung,
    )

    giai_phong_bao_ve_luu_tru_nguoi_o_cung(
        resident
    )

    resident.trang_thai = "da_roi"
    resident.ngay_ra = leave_date

    resident.save(
        update_fields=[
            "trang_thai",
            "ngay_ra",
            "active_identity_key",
            "ngay_cap_nhat",
        ]
    )

    ghi_nhan_thay_doi_cu_tru(
        resident=resident,
        event="roi_sau_ky",
        actor=actor,
        reason=reason,
        ma_tham_chieu=appendix_code,
    )

    thu_hoi_quyen_nguoi_o_cung(
        resident,
        ngay_thu_hoi=leave_date,
        nguon="Admin",
        trang_thai="bi_thu_hoi",
    )

    _audit_residency_lifecycle(
        actor,
        "cotenant_residency_left",
        resident,
        idempotency_key,
    )

    return resident, True


@transaction.atomic
def return_as_new_residency(
    *,
    residency_id,
    actor,
    idempotency_key,
    entry_date=None,
):
    """Return a departed person as a new residency row, never reactivate history."""
    _require_admin(actor)
    _require_idempotency_key(idempotency_key)

    stub = (
        NguoiOCungPhong.objects
        .only("hop_dong_id", "identity_id")
        .get(pk=residency_id)
    )

    contract = _lock_contract_context(
        stub.hop_dong_id
    )

    identity = (
        DanhTinhNguoiOCung.objects
        .select_for_update()
        .get(pk=stub.identity_id)
    )

    previous = (
        NguoiOCungPhong.objects
        .select_for_update()
        .get(pk=residency_id)
    )

    if (
        previous.hop_dong_id != contract.pk
        or previous.identity_id != identity.pk
    ):
        raise ValidationError(
            "Residency khong con khop hop dong "
            "hoac danh tinh."
        )

    if previous.trang_thai != "da_roi":
        raise ValidationError(
            "Chi residency da roi moi co the "
            "quay lai bang dot moi."
        )

    if not previous.da_xac_minh_boi_admin:
        raise ValidationError(
            "Can Admin xac minh ho so truoc khi "
            "ghi nhan quay lai."
        )

    if not danh_gia_hop_dong(contract).du_dieu_kien:
        raise ValidationError(
            "Hop dong khong con hieu luc."
        )

    entry_date = (
        entry_date or timezone.localdate()
    )

    if (
        entry_date < contract.ngay_bat_dau
        or entry_date > contract.ngay_ket_thuc
    ):
        raise ValidationError(
            "Ngay vao nam ngoai thoi han hop dong."
        )

    appendix_code = (
        _residency_lifecycle_appendix_code(
            "RT",
            previous.pk,
            idempotency_key,
        )
    )

    prior_appendix = (
        PhuLucHopDong.objects
        .filter(ma_phu_luc=appendix_code)
        .first()
    )

    if prior_appendix:
        resident_id = (
            prior_appendix.du_lieu_snapshot or {}
        ).get("resident_id")

        if not resident_id:
            raise ValidationError(
                "Du lieu idempotency quay lai "
                "khong hop le."
            )

        resident = (
            NguoiOCungPhong.objects
            .select_for_update()
            .get(pk=resident_id)
        )

        if resident.trang_thai == "dang_o":
            from core.dich_vu.bao_ve_luu_tru_nguoi_o_cung import (
                chiem_bao_ve_luu_tru_nguoi_o_cung,
            )

            chiem_bao_ve_luu_tru_nguoi_o_cung(
                resident
            )

        return resident, False

    active = (
        NguoiOCungPhong.objects
        .select_for_update()
        .filter(
            identity=identity,
            trang_thai="dang_o",
        )
        .first()
    )

    if active:
        raise ValidationError(
            "CCCD da thuoc mot nguoi o cung "
            "dang luu tru."
        )

    room = contract.dat_phong.phong

    active_count = (
        NguoiOCungPhong.objects
        .filter(
            hop_dong=contract,
            trang_thai="dang_o",
        )
        .count()
    )

    if (
        room.so_nguoi_toi_da <= 0
        or 1 + active_count >= room.so_nguoi_toi_da
    ):
        raise ValidationError(
            "Phong da du suc chua."
        )

    try:
        resident = NguoiOCungPhong.objects.create(
            hop_dong=contract,
            identity=identity,
            ho_ten=previous.ho_ten,
            ngay_sinh=previous.ngay_sinh,
            gioi_tinh=previous.gioi_tinh,
            cccd=identity.cccd or previous.cccd,
            so_dien_thoai=previous.so_dien_thoai,
            quan_he=previous.quan_he,
            ngay_vao=entry_date,
            trang_thai="dang_o",
            da_xac_minh_boi_admin=True,
            ghi_chu=previous.ghi_chu,
        )
    except IntegrityError as exc:
        raise ValidationError(
            "CCCD da thuoc mot nguoi o cung "
            "dang luu tru."
        ) from exc

    from core.dich_vu.bao_ve_luu_tru_nguoi_o_cung import (
        chiem_bao_ve_luu_tru_nguoi_o_cung,
    )

    chiem_bao_ve_luu_tru_nguoi_o_cung(resident)

    _cap_quyen_ra_vao_cho_luu_tru(
        resident,
        actor,
    )

    ghi_nhan_thay_doi_cu_tru(
        resident=resident,
        event="them_sau_ky",
        actor=actor,
        reason=(
            "Admin ghi nhan nguoi o cung quay lai "
            "bang dot luu tru moi."
        ),
        ma_tham_chieu=appendix_code,
    )

    _audit_residency_lifecycle(
        actor,
        "cotenant_residency_returned",
        resident,
        idempotency_key,
    )

    return resident, True


def close_active_residencies_for_contract(
    *,
    contract,
    leave_date,
    access_status,
    access_source,
):
    """Close active co-tenant stays because their parent tenancy has ended."""
    resident_refs = list(
        NguoiOCungPhong.objects
        .filter(
            hop_dong=contract,
            trang_thai="dang_o",
        )
        .order_by("identity_id", "pk")
        .values_list("pk", "identity_id")
    )

    closed = 0

    for resident_id, identity_id in resident_refs:
        (
            DanhTinhNguoiOCung.objects
            .select_for_update()
            .get(pk=identity_id)
        )

        resident = (
            NguoiOCungPhong.objects
            .select_for_update()
            .get(pk=resident_id)
        )

        if (
            resident.hop_dong_id != contract.pk
            or resident.trang_thai != "dang_o"
        ):
            continue

        from core.dich_vu.bao_ve_luu_tru_nguoi_o_cung import (
            giai_phong_bao_ve_luu_tru_nguoi_o_cung,
        )

        giai_phong_bao_ve_luu_tru_nguoi_o_cung(
            resident
        )

        resident.trang_thai = "da_roi"
        resident.ngay_ra = leave_date

        resident.save(
            update_fields=[
                "trang_thai",
                "ngay_ra",
                "active_identity_key",
                "ngay_cap_nhat",
            ]
        )

        thu_hoi_quyen_nguoi_o_cung(
            resident,
            ngay_thu_hoi=leave_date,
            nguon=access_source,
            trang_thai=access_status,
        )

        closed += 1

    return closed


@transaction.atomic
def create_request(
    *,
    contract_id,
    actor,
    idempotency_key,
    **candidate,
):
    """Create once for a stable client key; pending records are not residencies."""
    if (
        not idempotency_key
        or len(idempotency_key) > 64
    ):
        raise ValidationError(
            "Idempotency key khong hop le."
        )

    contract = _lock_contract_context(
        contract_id
    )

    if (
        contract.dat_phong.nguoi_thue.tai_khoan_id
        != actor.id
    ):
        raise ValidationError(
            "Khong co quyen tao request "
            "cho hop dong nay."
        )

    if not danh_gia_hop_dong(contract).du_dieu_kien:
        raise ValidationError(
            "Hop dong khong con hieu luc."
        )

    cccd = normalize_companion_cccd(
        candidate.get("cccd")
    )

    if not cccd:
        raise ValidationError(
            "CCCD hop le la bat buoc."
        )

    existing = (
        YeuCauNguoiOCung.objects
        .filter(ma_idempotency=idempotency_key)
        .first()
    )

    if existing:
        if (
            existing.hop_dong_id != contract.pk
            or existing.nguoi_yeu_cau_id
            != contract.dat_phong.nguoi_thue_id
        ):
            raise ValidationError(
                "Idempotency key da thuoc request khac."
            )

        return existing, False

    identity = (
        DanhTinhNguoiOCung.objects
        .filter(cccd=cccd)
        .first()
    )

    try:
        request = YeuCauNguoiOCung.objects.create(
            hop_dong=contract,
            nguoi_yeu_cau=(
                contract.dat_phong.nguoi_thue
            ),
            identity=identity,
            ma_idempotency=idempotency_key,
            cccd=cccd,
            ho_ten=candidate["ho_ten"],
            ngay_vao=candidate["ngay_vao"],
            ngay_sinh=candidate.get("ngay_sinh"),
            gioi_tinh=candidate.get(
                "gioi_tinh",
                "",
            ),
            so_dien_thoai=candidate.get(
                "so_dien_thoai",
                "",
            ),
            quan_he=candidate.get(
                "quan_he",
                "",
            ),
        )
    except IntegrityError:
        request = YeuCauNguoiOCung.objects.get(
            ma_idempotency=idempotency_key
        )

        if request.hop_dong_id != contract.pk:
            raise ValidationError(
                "Idempotency key da thuoc request khac."
            )

        return request, False

    _audit(
        actor,
        "tao_yeu_cau_nguoi_o_cung",
        request,
    )

    _notify_cotenant_request_admins(
        request,
        "SUBMITTED",
        "Yêu cầu thêm người ở cùng mới",
        (
            f"{request.nguoi_yeu_cau.ho_ten} đã gửi yêu cầu thêm "
            f"{request.ho_ten} vào hợp đồng {request.hop_dong.so_hop_dong}."
        ),
    )

    return request, True


def _transition(
    *,
    request_id,
    actor,
    expected_revision,
    allowed,
    target,
    reason="",
):
    request = _locked_request(request_id)

    _require_active_request_contract(request)

    if (
        request.revision != expected_revision
        or request.trang_thai not in allowed
    ):
        return request, False

    request.trang_thai = target
    request.revision += 1
    request.ly_do = reason

    if target in ("da_huy", "tu_choi"):
        request.nguoi_xu_ly = actor
        request.ngay_xu_ly = timezone.now()

    request.save()

    _audit(
        actor,
        f"cotenant_request_{target}",
        request,
    )

    return request, True


@transaction.atomic
def cancel_request(
    *,
    request_id,
    actor,
    expected_revision,
):
    request = _locked_request(request_id)

    if (
        request.nguoi_yeu_cau.tai_khoan_id
        != actor.id
    ):
        raise ValidationError(
            "Khong co quyen huy request nay."
        )

    _require_active_request_contract(request)

    if (
        request.revision != expected_revision
        or request.trang_thai
        not in ("cho_xac_minh", "cho_bo_sung")
    ):
        return request, False

    request.trang_thai = "da_huy"
    request.revision += 1
    request.nguoi_xu_ly = actor
    request.ngay_xu_ly = timezone.now()

    request.save()

    _audit(
        actor,
        "cotenant_request_da_huy",
        request,
    )

    _notify_cotenant_request_admins(
        request,
        "CANCELLED",
        "Yêu cầu thêm người ở cùng đã được hủy",
        (
            f"{request.nguoi_yeu_cau.ho_ten} đã hủy yêu cầu thêm "
            f"{request.ho_ten} vào hợp đồng {request.hop_dong.so_hop_dong}."
        ),
    )

    return request, True


@transaction.atomic
def request_supplement(
    *,
    request_id,
    actor,
    expected_revision,
    reason,
):
    if not reason.strip():
        raise ValidationError(
            "Can ly do bo sung."
        )

    return _transition(
        request_id=request_id,
        actor=actor,
        expected_revision=expected_revision,
        allowed=("cho_xac_minh",),
        target="cho_bo_sung",
        reason=reason,
    )


@transaction.atomic
def resubmit_request(
    *,
    request_id,
    actor,
    expected_revision,
    **changes,
):
    request = _locked_request(request_id)

    if (
        request.nguoi_yeu_cau.tai_khoan_id
        != actor.id
    ):
        raise ValidationError(
            "Khong co quyen sua request nay."
        )

    _require_active_request_contract(request)

    if (
        request.revision != expected_revision
        or request.trang_thai != "cho_bo_sung"
    ):
        return request, False

    for field in (
        "ho_ten",
        "ngay_sinh",
        "gioi_tinh",
        "cccd",
        "so_dien_thoai",
        "quan_he",
        "ngay_vao",
    ):
        if field in changes:
            setattr(
                request,
                field,
                changes[field],
            )

    request.cccd = (
        normalize_companion_cccd(request.cccd)
        or ""
    )

    if not request.cccd:
        raise ValidationError(
            "CCCD hop le la bat buoc."
        )

    request.identity = (
        DanhTinhNguoiOCung.objects
        .filter(cccd=request.cccd)
        .first()
    )

    request.trang_thai = "cho_xac_minh"
    request.revision += 1
    request.ly_do = ""

    request.save()

    _audit(
        actor,
        "cotenant_request_resubmit",
        request,
    )

    _notify_cotenant_request_admins(
        request,
        f"RESUBMITTED:{request.revision}",
        "Yêu cầu thêm người ở cùng đã được bổ sung",
        (
            f"{request.nguoi_yeu_cau.ho_ten} đã bổ sung hồ sơ của "
            f"{request.ho_ten}; yêu cầu đang chờ xét duyệt lại."
        ),
    )

    return request, True


@transaction.atomic
def reject_request(
    *,
    request_id,
    actor,
    expected_revision,
    reason,
):
    if not reason.strip():
        raise ValidationError(
            "Can ly do tu choi."
        )

    return _transition(
        request_id=request_id,
        actor=actor,
        expected_revision=expected_revision,
        allowed=(
            "cho_xac_minh",
            "cho_bo_sung",
        ),
        target="tu_choi",
        reason=reason,
    )


@transaction.atomic
def approve_request(
    *,
    request_id,
    actor,
    expected_revision,
):
    """Approve one pending request after rechecking the active residency gates."""
    _require_admin(actor)

    request_stub = (
        YeuCauNguoiOCung.objects
        .only("hop_dong_id")
        .get(pk=request_id)
    )

    contract = _lock_contract_context(
        request_stub.hop_dong_id
    )

    request = _locked_request(request_id)

    if (
        request.revision != expected_revision
        or request.trang_thai != "cho_xac_minh"
    ):
        return request, False

    _require_active_request_contract(request)

    if (
        request.nguoi_yeu_cau_id
        != contract.dat_phong.nguoi_thue_id
    ):
        raise ValidationError(
            "Owner request khong khop hop dong."
        )

    room = contract.dat_phong.phong

    active_count = (
        NguoiOCungPhong.objects
        .filter(
            hop_dong=contract,
            trang_thai="dang_o",
        )
        .count()
    )

    if (
        room.so_nguoi_toi_da <= 0
        or 1 + active_count >= room.so_nguoi_toi_da
    ):
        raise ValidationError(
            "Phong da du suc chua."
        )

    identity = _resolve_locked_identity(
        request.cccd
    )

    active_residency = (
        NguoiOCungPhong.objects
        .select_for_update()
        .filter(
            identity=identity,
            trang_thai="dang_o",
        )
        .first()
    )

    if active_residency:
        raise ValidationError(
            "CCCD da thuoc mot nguoi o cung "
            "dang luu tru."
        )

    try:
        resident = NguoiOCungPhong.objects.create(
            hop_dong=contract,
            identity=identity,
            ho_ten=request.ho_ten,
            ngay_sinh=request.ngay_sinh,
            gioi_tinh=request.gioi_tinh,
            cccd=request.cccd,
            so_dien_thoai=request.so_dien_thoai,
            quan_he=request.quan_he,
            ngay_vao=request.ngay_vao,
            trang_thai="dang_o",
            da_xac_minh_boi_admin=True,
        )
    except IntegrityError as exc:
        raise ValidationError(
            "CCCD da thuoc mot nguoi o cung "
            "dang luu tru."
        ) from exc

    from core.dich_vu.bao_ve_luu_tru_nguoi_o_cung import (
        chiem_bao_ve_luu_tru_nguoi_o_cung,
    )

    chiem_bao_ve_luu_tru_nguoi_o_cung(
        resident
    )

    _cap_quyen_ra_vao_cho_luu_tru(
        resident,
        actor,
    )

    source = getattr(
        request,
        "nguon_yeu_cau_o_chung",
        None,
    )

    if source is not None:
        link = (
            LienKetDanhTinhDaXacMinh.objects
            .select_for_update()
            .filter(
                user=source.nguoi_nop,
                revoked_at__isnull=True,
            )
            .first()
        )

        if link and (
            link.danh_tinh_id != identity.pk
            or link.active_user_key
            != source.nguoi_nop_id
        ):
            raise ValidationError(
                "Tai khoan nguoi nop da lien ket "
                "voi danh tinh khac."
            )

        if not link:
            LienKetDanhTinhDaXacMinh.objects.create(
                user=source.nguoi_nop,
                danh_tinh=identity,
                verified_at=timezone.now(),
                verified_by=actor,
                active_user_key=source.nguoi_nop_id,
                active_identity_key=identity.pk,
            )

    prepare_account_for_residency(residency=resident, actor=actor)

    request.identity = resident.identity
    request.residency = resident
    request.trang_thai = "da_duyet"
    request.revision += 1
    request.nguoi_xu_ly = actor
    request.ngay_xu_ly = timezone.now()

    request.save(
        update_fields=[
            "identity",
            "residency",
            "trang_thai",
            "revision",
            "nguoi_xu_ly",
            "ngay_xu_ly",
            "ngay_cap_nhat",
        ]
    )

    ghi_nhan_thay_doi_cu_tru(
        resident=resident,
        event="them_sau_ky",
        actor=actor,
        reason=(
            "Admin approved co-tenant request."
        ),
    )

    create_notification(
        recipient=request.nguoi_yeu_cau,
        reference=(
            f"COTENANT_REQUEST:"
            f"{request.pk}:APPROVED"
        ),
        notice_type="hop_dong",
        title=(
            "Yêu cầu người ở cùng đã được duyệt"
        ),
        text="Yêu cầu đã có hiệu lực.",
        url=(
            "/tai-khoan/nguoi-o-cung/"
            f"#nguoi-o-cung-{resident.pk}"
        ),
    )

    _audit(
        actor,
        "cotenant_request_da_duyet",
        request,
    )

    return request, True
