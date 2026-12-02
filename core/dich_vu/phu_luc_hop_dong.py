"""Snapshot bat bien va phu luc hop dong."""
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from core.booking_identifiers import normalize_cccd
from core.models import (
    BanChupHopDong,
    BanChupNguoiOCungHopDong,
    ChuyenGiaoNguoiThueChinh,
    NguoiOCungPhong,
    PhuLucHopDong,
)


def du_lieu_hop_dong_goc(hop_dong):
    booking = hop_dong.dat_phong
    tenant = booking.nguoi_thue
    room = booking.phong
    return {
        "so_hop_dong": hop_dong.so_hop_dong,
        "ngay_bat_dau": hop_dong.ngay_bat_dau.isoformat(),
        "ngay_ket_thuc_goc": hop_dong.ngay_ket_thuc.isoformat(),
        "ngay_ky": hop_dong.ngay_ky.isoformat() if hop_dong.ngay_ky else None,
        "tien_coc": str(hop_dong.tien_coc),
        "tien_coc_thuc_nhan": (
            str(hop_dong.tien_coc_thuc_nhan)
            if hop_dong.tien_coc_thuc_nhan is not None else None
        ),
        "so_thang_thue": booking.so_thang_thue,
        "tien_thue_thang": str(hop_dong.tien_thue_thang),
        "ngay_thanh_toan_hang_thang": hop_dong.ngay_thanh_toan_hang_thang,
        "phuong_thuc_thanh_toan": hop_dong.phuong_thuc_thanh_toan,
        "so_nguoi_o": hop_dong.so_nguoi_o,
        "cho_phep_ghep": hop_dong.cho_phep_ghep,
        "tien_phat_tre_han": str(hop_dong.tien_phat_tre_han),
        "dieu_khoan": hop_dong.dieu_khoan,
        "ghi_chu": hop_dong.ghi_chu,
        "nguoi_thue": {
            "ho_ten": tenant.ho_ten,
            "cccd": tenant.cccd,
            "so_dien_thoai": tenant.so_dien_thoai,
            "email": tenant.email,
        },
        "phong": {
            "so_phong": room.so_phong,
            "co_so": room.co_so.ten_co_so,
            "dia_chi": room.co_so.dia_chi,
        },
    }


def dam_bao_ban_chup_hop_dong(hop_dong, *, actor=None, legacy=False, source=None):
    return BanChupHopDong.objects.get_or_create(
        hop_dong=hop_dong,
        defaults={
            "du_lieu": du_lieu_hop_dong_goc(hop_dong),
            "ngay_chot": hop_dong.ngay_ky or timezone.now(),
            "nguoi_chot": actor,
            "nguon": source or ("legacy_migration" if legacy else "tao_hop_dong"),
            "la_du_lieu_legacy": legacy,
        },
    )


def snapshot_nguoi_o_cung_khi_ky(hop_dong):
    created = 0
    declarations = hop_dong.dat_phong.nguoi_di_cung_khai_bao.filter(
        trang_thai_xac_minh="da_xac_minh"
    ).order_by("id")
    for person in declarations:
        _, was_created = BanChupNguoiOCungHopDong.objects.get_or_create(
            hop_dong=hop_dong,
            khai_bao_dat_phong=person,
            loai_su_kien="co_mat_khi_ky",
            defaults={
                "ho_ten": person.ho_ten,
                "ngay_sinh": person.ngay_sinh,
                "gioi_tinh": person.gioi_tinh,
                "cccd": person.cccd,
                "so_dien_thoai": person.so_dien_thoai,
                "quan_he": person.quan_he,
                "trang_thai_xac_minh": person.trang_thai_xac_minh,
                "ngay_hieu_luc": hop_dong.ngay_bat_dau,
                "nguon": "khai_bao_dat_phong",
                "ghi_chu": "Snapshot tu khai bao dat phong tai thoi diem tao hop dong.",
            },
        )
        created += int(was_created)
    return created


def du_lieu_phien_ban_review(hop_dong, *, so_phien_ban, thoi_diem_tao):
    """Serialize only review terms a tenant needs to inspect."""
    booking, tenant, room = hop_dong.dat_phong, hop_dong.dat_phong.nguoi_thue, hop_dong.dat_phong.phong
    companions = hop_dong.ban_chup_nguoi_o_cung.filter(loai_su_kien="co_mat_khi_ky").order_by("ho_ten", "id")
    return {
        "so_phien_ban": so_phien_ban, "thoi_diem_tao_phien_ban": thoi_diem_tao.isoformat(),
        "so_hop_dong": hop_dong.so_hop_dong,
        "booking": {"id": booking.id, "ma_yeu_cau": booking.ma_yeu_cau},
        "nguoi_thue": {"ho_ten": tenant.ho_ten},
        "phong": {"so_phong": room.so_phong, "co_so": room.co_so.ten_co_so},
        "ngay_bat_dau": hop_dong.ngay_bat_dau.isoformat(), "ngay_ket_thuc": hop_dong.ngay_ket_thuc.isoformat(),
        "so_thang_thue": booking.so_thang_thue, "tien_thue_thang": str(hop_dong.tien_thue_thang),
        "tien_coc": str(hop_dong.tien_coc), "tien_coc_thuc_nhan": str(hop_dong.tien_coc_thuc_nhan),
        "ngay_thanh_toan_hang_thang": hop_dong.ngay_thanh_toan_hang_thang,
        "phuong_thuc_thanh_toan": hop_dong.phuong_thuc_thanh_toan,
        "so_nguoi_o": hop_dong.so_nguoi_o, "cho_phep_ghep": hop_dong.cho_phep_ghep,
        "tien_phat_tre_han": str(hop_dong.tien_phat_tre_han), "dieu_khoan": hop_dong.dieu_khoan,
        "trang_thai_khi_gui": "cho_nguoi_thue_xac_nhan",
        "nguoi_o_cung": [{"ho_ten": item.ho_ten, "quan_he": item.quan_he,
                            "trang_thai_xac_minh": item.trang_thai_xac_minh} for item in companions],
    }


@transaction.atomic
def tao_phu_luc_gia_han(*, request_obj, actor):
    old_end = request_obj.ngay_ket_thuc_cu
    new_end = request_obj.ngay_ket_thuc_de_xuat
    if not old_end or not new_end or new_end <= old_end:
        raise ValidationError("Ngay gia han khong hop le.")
    appendix, created = PhuLucHopDong.objects.get_or_create(
        yeu_cau_gia_han=request_obj,
        defaults={
            "hop_dong": request_obj.hop_dong,
            "loai": "gia_han",
            "ma_phu_luc": f"PL-GH-{request_obj.hop_dong_id}-{request_obj.pk}",
            "trang_thai": "da_duyet",
            "ngay_hieu_luc": old_end + timedelta(days=1),
            "noi_dung": f"Gia han hop dong them {request_obj.so_thang_gia_han} thang.",
            "ly_do": request_obj.ly_do,
            "ngay_ket_thuc_cu": old_end,
            "ngay_ket_thuc_moi": new_end,
            "du_lieu_snapshot": {
                "so_hop_dong": request_obj.hop_dong.so_hop_dong,
                "ngay_ket_thuc_cu": old_end.isoformat(),
                "ngay_ket_thuc_moi": new_end.isoformat(),
                "so_thang_gia_han": request_obj.so_thang_gia_han,
                "nguoi_duyet": actor.get_username() if actor else "",
            },
            "nguoi_tao": actor,
            "nguoi_duyet": actor,
            "ngay_duyet": timezone.now(),
        },
    )
    if appendix.hop_dong_id != request_obj.hop_dong_id:
        raise ValidationError("Phu luc khong khop hop dong cua yeu cau.")
    return appendix, created


@transaction.atomic
def ghi_nhan_thay_doi_cu_tru(
    *, resident, event, actor=None, reason="", ma_tham_chieu=None,
):
    allowed = {"them_sau_ky", "roi_sau_ky", "tu_choi", "yeu_cau_bo_sung"}
    if event not in allowed:
        raise ValidationError("Loai thay doi cu tru khong hop le.")
    effective_date = (
        resident.ngay_vao if event == "them_sau_ky"
        else resident.ngay_ra if event == "roi_sau_ky"
        else timezone.localdate()
    )
    code = ma_tham_chieu or f"PL-CT-{resident.hop_dong_id}-{resident.pk}-{event}-{effective_date:%Y%m%d}"
    appendix, _ = PhuLucHopDong.objects.get_or_create(
        ma_phu_luc=code,
        defaults={
            "hop_dong": resident.hop_dong,
            "loai": "thay_doi_cu_tru",
            "trang_thai": "da_duyet",
            "ngay_hieu_luc": effective_date,
            "noi_dung": reason or event,
            "ly_do": reason,
            "du_lieu_snapshot": {
                "resident_id": resident.pk,
                "event": event,
                "ho_ten": resident.ho_ten,
                "cccd": resident.cccd,
                "quan_he": resident.quan_he,
                "phong": resident.hop_dong.dat_phong.phong.so_phong,
            },
            "nguoi_tao": actor,
            "nguoi_duyet": actor,
            "ngay_duyet": timezone.now(),
        },
    )
    snapshot, created = BanChupNguoiOCungHopDong.objects.get_or_create(
        phu_luc=appendix,
        nguoi_o_cung=resident,
        loai_su_kien=event,
        defaults={
            "hop_dong": resident.hop_dong,
            "ho_ten": resident.ho_ten,
            "ngay_sinh": resident.ngay_sinh,
            "gioi_tinh": resident.gioi_tinh,
            "cccd": resident.cccd,
            "so_dien_thoai": resident.so_dien_thoai,
            "quan_he": resident.quan_he,
            "trang_thai_xac_minh": (
                "admin_xac_minh" if resident.da_xac_minh_boi_admin else resident.trang_thai
            ),
            "ngay_hieu_luc": effective_date,
            "nguon": "ho_so_nguoi_o_cung",
            "ghi_chu": reason,
        },
    )
    return appendix, snapshot, created


def _ma_nguoi_cu_tru(value, *, label):
    key = normalize_cccd(value)
    if not key.isdigit() or len(key) not in (9, 12):
        raise ValidationError(
            f"Không đủ CCCD hợp lệ để xác định duy nhất {label}."
        )
    return key


def _giao_ky(start, end, period_start, period_end):
    return start <= period_end and end >= period_start


def so_nguoi_tinh_nuoc_ky(hop_dong, thang, nam):
    """Count unique actual residents intersecting one calendar month.

    The function is read-only and fails closed when immutable history cannot
    identify people or contains a broken primary-tenant handover chain.
    """
    try:
        period_start = date(int(nam), int(thang), 1)
        period_end = date(int(nam), int(thang), monthrange(int(nam), int(thang))[1])
    except (TypeError, ValueError):
        raise ValidationError("Kỳ tính số người sử dụng nước không hợp lệ.") from None

    active_start = max(period_start, hop_dong.ngay_bat_dau)
    active_end = min(period_end, hop_dong.ngay_ket_thuc)
    if active_start > active_end:
        return 0

    people = set()
    transfers = list(
        ChuyenGiaoNguoiThueChinh.objects.filter(hop_dong=hop_dong)
        .select_related("nguoi_thue_cu", "nguoi_thue_moi")
        .order_by("thoi_diem_chuyen_giao", "pk")
    )
    current_tenant = transfers[0].nguoi_thue_cu if transfers else hop_dong.dat_phong.nguoi_thue
    original_key = _ma_nguoi_cu_tru(current_tenant.cccd, label="người thuê chính")
    snapshot = getattr(hop_dong, "ban_chup_goc", None)
    snapshot_cccd = ((snapshot.du_lieu or {}).get("nguoi_thue") or {}).get("cccd") if snapshot else ""
    if snapshot_cccd and _ma_nguoi_cu_tru(snapshot_cccd, label="người thuê chính trong bản chụp") != original_key:
        raise ValidationError("Lịch sử người thuê chính mâu thuẫn với bản chụp hợp đồng.")

    role_start = hop_dong.ngay_bat_dau
    for handover in transfers:
        if handover.nguoi_thue_cu_id != current_tenant.pk:
            raise ValidationError("Chuỗi chuyển giao người thuê chính không liên tục.")
        transfer_day = timezone.localtime(handover.thoi_diem_chuyen_giao).date()
        if transfer_day < role_start or transfer_day > hop_dong.ngay_ket_thuc:
            raise ValidationError("Ngày chuyển giao người thuê chính nằm ngoài hợp đồng.")
        if _giao_ky(role_start, transfer_day, active_start, active_end):
            people.add(_ma_nguoi_cu_tru(current_tenant.cccd, label="người thuê chính"))
        current_tenant = handover.nguoi_thue_moi
        role_start = transfer_day
    if current_tenant.pk != hop_dong.dat_phong.nguoi_thue_id:
        raise ValidationError("Người thuê chính hiện tại không khớp lịch sử chuyển giao.")
    if _giao_ky(role_start, hop_dong.ngay_ket_thuc, active_start, active_end):
        people.add(_ma_nguoi_cu_tru(current_tenant.cccd, label="người thuê chính"))

    snapshots = list(
        BanChupNguoiOCungHopDong.objects.filter(hop_dong=hop_dong)
        .filter(loai_su_kien__in=(
            "co_mat_khi_ky", "them_sau_ky", "roi_sau_ky",
            "legacy_khong_xac_dinh",
        ))
        .order_by("ngay_hieu_luc", "pk")
    )
    snapshot_events = defaultdict(list)
    for item in snapshots:
        if item.loai_su_kien == "legacy_khong_xac_dinh":
            raise ValidationError(
                "Lịch sử người ở cùng legacy không xác định, không thể tính nước an toàn."
            )
        key = _ma_nguoi_cu_tru(item.cccd, label="người ở cùng trong bản chụp")
        snapshot_events[key].append((item.ngay_hieu_luc, item.pk, item.loai_su_kien))

    row_keys = set()
    open_row_keys = set()
    residents = list(
        NguoiOCungPhong.objects.filter(hop_dong=hop_dong)
        .select_related("identity")
        .order_by("ngay_vao", "pk")
    )
    for resident in residents:
        if resident.trang_thai in ("cho_bo_sung", "cho_xac_minh", "tu_choi"):
            continue
        if resident.trang_thai == "da_roi" and resident.ngay_ra is None:
            raise ValidationError("Lịch sử người ở cùng đã rời nhưng thiếu ngày rời.")
        if resident.trang_thai == "dang_o" and resident.ngay_ra is not None:
            raise ValidationError("Lịch sử người ở cùng đang ở nhưng có ngày rời.")
        key = _ma_nguoi_cu_tru(
            resident.identity.cccd or resident.cccd,
            label="người ở cùng",
        )
        row_keys.add(key)
        stay_end = resident.ngay_ra or hop_dong.ngay_ket_thuc
        if stay_end < resident.ngay_vao:
            raise ValidationError("Khoảng cư trú người ở cùng không hợp lệ.")
        if resident.ngay_ra is None:
            open_row_keys.add(key)
        if _giao_ky(resident.ngay_vao, stay_end, active_start, active_end):
            people.add(key)

    for key in open_row_keys:
        events = snapshot_events.get(key, [])
        if events and events[-1][2] == "roi_sau_ky":
            raise ValidationError(
                "Lịch sử người ở cùng đã có sự kiện rời nhưng bản ghi cũ bị mở lại."
            )

    for key, events in snapshot_events.items():
        if key in row_keys:
            continue
        opened = None
        intervals = []
        for event_date, _event_id, event in events:
            if event in ("co_mat_khi_ky", "them_sau_ky"):
                if opened is not None:
                    raise ValidationError("Lịch sử vào ở của người ở cùng bị trùng hoặc mâu thuẫn.")
                opened = event_date
            elif event == "roi_sau_ky":
                if opened is None or event_date < opened:
                    raise ValidationError("Lịch sử rời phòng của người ở cùng không có lần vào hợp lệ.")
                intervals.append((opened, event_date))
                opened = None
        if opened is not None:
            intervals.append((opened, hop_dong.ngay_ket_thuc))
        if any(_giao_ky(start, end, active_start, active_end) for start, end in intervals):
            people.add(key)

    return len(people)
