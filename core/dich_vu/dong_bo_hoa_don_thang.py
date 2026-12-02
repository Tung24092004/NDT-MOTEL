"""Prepare monthly drafts; never acknowledge or create a payment.

All money is derived from the existing billing service. The automatic path is
intentionally conservative about historical and manually edited drafts.
"""
import hashlib
import json
import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Q
from django.utils import timezone

from core.dich_vu import hoa_don as billing
from core.models import HoaDon, HopDong, NhatKyThaoTac

ACTIVE_CONTRACTS = ("dang_hieu_luc", "sap_het_han")
EXPLICIT_MODES = ("mo_phong_demo", "phi_co_dinh", "cong_to_that")
FINANCIAL_RELATIONS = {
    "bu_tru_bang_coc", "chung_tu_dieu_chinh_giam", "thanh_toan_demo",
    "lich_su_thanh_toan", "tin_dung_nhan", "ra_soat_thanh_toan_cu",
    "chung_tu_thanh_toan",
}
PLAN_FIELDS = (
    "tien_phong", "tien_dien", "chi_so_dien_cu", "chi_so_dien_moi",
    "don_gia_dien", "nguon_dien", "kwh_tinh_tien", "tien_nuoc",
    "so_nguoi_tinh_nuoc", "don_gia_nuoc", "tien_dich_vu", "han_thanh_toan",
)
MONTHLY_DESCRIPTION = re.compile(
    r"Lập hóa đơn tiền phòng \d{2}/\d{2}/\d{4}-\d{2}/\d{2}/\d{4} \(\d+/\d+ ngày\)(?:; Ưu đãi tiền phòng: -\d+đ)?"
)
TOKEN_SALT = "ndt-motel.monthly-invoice-review.v1"
TOKEN_MAX_AGE = 4 * 60 * 60


@dataclass(frozen=True)
class ReviewRow:
    contract_id: int
    contract_number: str
    room: str
    facility: str
    status: str
    reason: str = ""
    invoice_id: int = None
    amount: Decimal = None
    fingerprint: str = ""
    owner_name: str = ""
    due: date = None
    amount_parts: dict = None
    history_review: tuple = ()


def period_from_text(raw):
    if not re.fullmatch(r"\d{4}-\d{2}", raw or ""):
        raise ValidationError("Kỳ hóa đơn phải có dạng YYYY-MM.")
    year, month = map(int, raw.split("-"))
    if not 2000 <= year <= 2100:
        raise ValidationError("Năm hóa đơn không hợp lệ.")
    start, _ = billing.billing_period(year, month)
    today = timezone.localdate(timezone=billing.BILLING_TIMEZONE)
    if start > today.replace(day=1):
        raise ValidationError("Không tự động lập hóa đơn cho kỳ tương lai.")
    return year, month


def current_period():
    return timezone.localdate(timezone=billing.BILLING_TIMEZONE).strftime("%Y-%m")


def _rent_only_legacy(invoice):
    return (
        invoice.nguon_dien == "legacy"
        and all(getattr(invoice, f) == 0 for f in ("tien_dien", "tien_nuoc", "tien_dich_vu", "phi_khac"))
        and all(getattr(invoice, f) is None for f in (
            "chi_so_dien_cu", "chi_so_dien_moi", "don_gia_dien", "kwh_tinh_tien",
            "so_nguoi_tinh_nuoc", "don_gia_nuoc",
        ))
    )


def _check_unprocessed_draft(invoice):
    if invoice.trang_thai != "draft" or invoice.ngay_phat_hanh or invoice.ngay_thanh_toan:
        raise ValidationError("Hóa đơn không còn là bản nháp chưa phát hành.")
    if (
        invoice.phuong_thuc or invoice.ma_giao_dich or invoice.nguoi_xac_nhan_id
        or invoice.phi_khac != 0 or (invoice.ghi_chu or "").strip()
    ):
        raise ValidationError("Bản nháp có dữ liệu xử lý riêng; không tự động sửa.")


def _check_draft_shape(invoice):
    _check_unprocessed_draft(invoice)
    if (
        invoice.nguon_dien not in EXPLICIT_MODES
        or invoice.so_nguoi_tinh_nuoc is None or invoice.don_gia_nuoc is None
        or not MONTHLY_DESCRIPTION.fullmatch(invoice.chi_tiet_phi or "")
    ):
        raise ValidationError("Bản nháp lịch sử hoặc không đúng mẫu hóa đơn tháng mới; giữ nguyên để rà soát.")


def _check_no_financial_links(invoice):
    # Inspect reverse FK and one-to-one metadata, not instance descriptors: a
    # missing one-to-one is handled by .exists(), not by swallowing exceptions.
    relations = {
        f.name: f for f in HoaDon._meta.get_fields()
        if f.auto_created and not f.concrete and (f.one_to_many or f.one_to_one)
    }
    if not FINANCIAL_RELATIONS.issubset(relations):
        raise ValidationError("Cấu trúc quan hệ tài chính không đúng phiên bản; dừng đồng bộ.")
    for relation in relations.values():
        if relation.related_model._base_manager.filter(
            **{relation.field.attname: invoice.pk}
        ).exists():
            raise ValidationError(f"Bản nháp đã có dữ liệu liên quan ({relation.name}); giữ nguyên.")


def _check_monthly_contract(contract, year, month):
    if contract.trang_thai not in ACTIVE_CONTRACTS:
        raise ValidationError("Hợp đồng không còn ở trạng thái lập hóa đơn tháng.")
    room = contract.dat_phong.phong
    if room.co_so.trang_thai != "hoat_dong":
        raise ValidationError("Cơ sở không còn hoạt động.")
    if room.che_do_dien not in EXPLICIT_MODES:
        raise ValidationError("Phòng chưa phân loại chế độ điện.")
    if contract.tien_thue_thang is None or contract.tien_thue_thang <= 0:
        raise ValidationError("Hợp đồng thiếu giá thuê hợp lệ.")
    if not 1 <= contract.ngay_thanh_toan_hang_thang <= 31:
        raise ValidationError("Ngày thanh toán của hợp đồng không hợp lệ.")
    current = billing.lay_hop_dong_luu_tru_hien_tai(nguoi_thue=contract.dat_phong.nguoi_thue)
    if not current or current.pk != contract.pk:
        raise ValidationError("Hợp đồng không phải tenancy hiện tại hợp lệ.")
    coverage = billing.invoice_coverage(contract, year, month)
    if coverage is None:
        raise ValidationError("Hợp đồng không giao với kỳ hóa đơn.")
    if contract.yeu_cau_tra_phong.filter(
        trang_thai="cho_xac_nhan", ngay_tra_du_kien__lte=coverage["period_end"],
    ).exists():
        raise ValidationError("Có yêu cầu trả phòng chờ xác nhận trong hoặc trước kỳ này; chuyển sang xử lý trả phòng.")
    return room


def _period_invoice_recorded(invoice):
    """Recognize an existing valid period record, not proof of funds received."""
    if invoice is None or invoice.trang_thai not in (
        "chua_thanh_toan", "cho_xac_nhan", "qua_han", "da_thanh_toan",
    ):
        return False
    if invoice.ngay_phat_hanh is not None:
        return True
    # Historical paid snapshots may predate the publication timestamp field.
    # Do not synthesize dates or infer payment for unpaid legacy records.
    return (
        invoice.nguon_dien == "legacy"
        and invoice.trang_thai == "da_thanh_toan"
        and invoice.ngay_thanh_toan is not None
        and bool((invoice.phuong_thuc or "").strip())
        and invoice.tong_tien > 0
    )


def history_review(contract, year, month, invoices):
    """Read-only exception details; absence of an invoice is not proof of debt."""
    target = (year, month)
    by_period = {(i.nam, i.thang): i for i in invoices}
    rows = []
    for period in billing._cac_ky_truoc_ngay_ban_giao(contract, date(year, month, 1)):
        invoice = by_period.get((period.year, period.month))
        if invoice is None:
            rows.append((period.strftime("%m/%Y"), None, "Thiếu bản ghi; chưa xác định nghĩa vụ thu tiền."))
        elif not _period_invoice_recorded(invoice):
            rows.append((period.strftime("%m/%Y"), invoice.pk, "Có bản ghi cần đối chiếu; không lập trùng."))
    current = by_period.get(target)
    if current is not None and current.trang_thai == "draft" and current.nguon_dien == "legacy":
        rows.append((f"{month:02d}/{year}", current.pk, "Nháp lịch sử; giữ nguyên để rà soát."))
    for key, invoice in sorted(by_period.items()):
        if key > target:
            rows.append((f"{key[1]:02d}/{key[0]}", invoice.pk, "Đã có bản ghi kỳ sau; bảo toàn dữ liệu."))
    return tuple(rows)


def _check_previous_periods(contract, year, month, invoices):
    by_period = {(invoice.nam, invoice.thang): invoice for invoice in invoices}
    missing, review = [], []
    for period in billing._cac_ky_truoc_ngay_ban_giao(contract, date(year, month, 1)):
        previous = by_period.get((period.year, period.month))
        if previous is None:
            missing.append(f"{period:%m/%Y}")
        elif not _period_invoice_recorded(previous):
            review.append(f"{period:%m/%Y}")
    reasons = []
    if missing:
        reasons.append("Thiếu hóa đơn kỳ " + ", ".join(missing) + "; cần rà soát nghĩa vụ trước khi lập bù.")
    if review:
        reasons.append("Hóa đơn kỳ " + ", ".join(review) + " chưa đủ điều kiện công nhận; cần rà soát.")
    if reasons:
        raise ValidationError(" ".join(reasons))


def _build_values(contract, year, month, invoices, draft=None):
    room = _check_monthly_contract(contract, year, month)
    if any((item.nam, item.thang) > (year, month) for item in invoices):
        raise ValidationError("Đã có hóa đơn kỳ sau; không tự động sửa kỳ trước.")
    _check_previous_periods(contract, year, month, invoices)
    if draft is not None:
        _check_draft_shape(draft)
        _check_no_financial_links(draft)
        if draft.nguon_dien != room.che_do_dien:
            raise ValidationError("Chế độ điện đã đổi; cần kiểm tra riêng, không tự đổi nguồn điện.")

    previous, current = "", ""
    if room.che_do_dien == "cong_to_that":
        if draft is None:
            raise ValidationError("Cần nhập chỉ số công tơ thật tại màn hình lập hóa đơn chi tiết.")
        previous, current = draft.chi_so_dien_cu, draft.chi_so_dien_moi
        if previous is None or current is None:
            raise ValidationError("Bản nháp thiếu chỉ số công tơ đã nhập.")
        past = sorted(
            (item for item in invoices if (item.nam, item.thang) < (year, month)
             and item.chi_so_dien_moi is not None),
            key=lambda item: (item.nam, item.thang, item.pk), reverse=True,
        )
        if past and (
            past[0].chi_so_dien_moi != previous
            or past[0].trang_thai in ("draft", "huy") or not past[0].ngay_phat_hanh
        ):
            raise ValidationError("Chỉ số công tơ không khớp hóa đơn đã chốt trước đó.")

    plan = billing.lap_ke_hoach_hoa_don_thang(
        contract=contract, year=year, month=month,
        previous_reading=previous, current_reading=current,
    )
    owner = billing.nguoi_chiu_trach_nhiem_ky(contract, date(year, month, 1))
    if owner is None or not owner.pk:
        raise ValidationError("Không xác định được người chịu trách nhiệm của kỳ.")
    if draft is not None and owner.pk != draft.nguoi_chiu_trach_nhiem_id:
        raise ValidationError("Người chịu trách nhiệm đã khác snapshot; cần rà soát riêng.")
    values = {field: getattr(plan, field) for field in PLAN_FIELDS}
    values.update(
        phi_khac=Decimal("0"),
        chi_tiet_phi=(
            f"Lập hóa đơn tiền phòng {plan.ky_tinh_tu:%d/%m/%Y}-"
            f"{plan.ky_tinh_den:%d/%m/%Y} "
            f"({plan.so_ngay_tinh}/{plan.tong_so_ngay_ky} ngày)"
            + (f"; Ưu đãi tiền phòng: -{billing.uu_dai_tien_phong_ky(contract, year, month, {'days': plan.so_ngay_tinh, 'period_days': plan.tong_so_ngay_ky}):.0f}đ"
               if billing.uu_dai_tien_phong_ky(contract, year, month, {'days': plan.so_ngay_tinh, 'period_days': plan.tong_so_ngay_ky}) else "")
        ),
    )
    # Model validators enforce precision/size and nonnegative component amounts.
    for field, value in values.items():
        HoaDon._meta.get_field(field).clean(value, None)
    if any(values[f] < 0 for f in ("tien_phong", "tien_dien", "tien_nuoc", "tien_dich_vu", "phi_khac")):
        raise ValidationError("Khoản tiền âm không hợp lệ.")
    if plan.tong_tien <= 0:
        raise ValidationError("Tổng hóa đơn không hợp lệ.")
    return values, owner


def _differences(invoice, values):
    return {field: value for field, value in values.items() if getattr(invoice, field) != value}


def _snapshot(invoice):
    return {field: str(getattr(invoice, field)) for field in HoaDon.FINANCIAL_SNAPSHOT_FIELDS}


def snapshot_fingerprint(invoice):
    data = _snapshot(invoice)
    data.update(
        id=invoice.pk, hop_dong_id=invoice.hop_dong_id,
        owner_id=invoice.nguoi_chiu_trach_nhiem_id,
        status=invoice.trang_thai, updated=str(invoice.ngay_cap_nhat),
        published=str(invoice.ngay_phat_hanh),
    )
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=True).encode("ascii")).hexdigest()


def _plan_total(values):
    return sum((values[field] for field in ("tien_phong", "tien_dien", "tien_nuoc", "tien_dich_vu", "phi_khac")), Decimal("0"))


def _audit(actor, invoice, previous):
    NhatKyThaoTac.objects.create(
        nguoi_thuc_hien=actor, hanh_dong="cap_nhat" if previous else "tao",
        module="Hoa don", doi_tuong="HoaDon", doi_tuong_id=invoice.pk,
        tieu_de=f"Đồng bộ nháp tháng {invoice.thang:02d}/{invoice.nam}",
        du_lieu_cu=previous, du_lieu_moi=_snapshot(invoice),
    )


def _make_row(contract, status, reason="", invoice=None, amount=None, values=None, owner=None):
    room = contract.dat_phong.phong
    if invoice is not None:
        owner = invoice.nguoi_chiu_trach_nhiem
        due = invoice.han_thanh_toan
        parts = {field: getattr(invoice, field) for field in ("tien_phong", "tien_dien", "tien_nuoc", "tien_dich_vu", "phi_khac")}
    elif values is not None:
        due = values["han_thanh_toan"]
        parts = {field: values[field] for field in ("tien_phong", "tien_dien", "tien_nuoc", "tien_dich_vu", "phi_khac")}
    else:
        due, parts = None, None
    return ReviewRow(
        contract.pk, contract.so_hop_dong, room.so_phong, room.co_so.ten_co_so,
        status, reason,
        invoice.pk if invoice is not None else None,
        amount if amount is not None else (invoice.tong_tien if invoice is not None else None),
        snapshot_fingerprint(invoice) if status == "ready" and invoice is not None else "",
        owner.ho_ten if owner is not None else "", due, parts,
    )


def _evaluate(contract, invoices, actor, year, month, apply):
    same = next((i for i in invoices if (i.nam, i.thang) == (year, month)), None)
    if same is not None and same.trang_thai != "draft":
        if not _period_invoice_recorded(same):
            return _make_row(contract, "blocked", "Đã có hóa đơn hủy hoặc lịch sử không rõ trạng thái; giữ nguyên.", same)
        return _make_row(contract, "issued", "Đã có hóa đơn hợp lệ; không thay đổi.", same)
    try:
        values, owner = _build_values(contract, year, month, invoices, same)
    except ValidationError as error:
        return _make_row(contract, "blocked", "; ".join(error.messages), same)
    amount = _plan_total(values)
    if same is None:
        if not apply:
            return _make_row(contract, "missing", "Đủ dữ liệu để lập nháp.", amount=amount, values=values, owner=owner)
        same = HoaDon.objects.create(
            hop_dong=contract, thang=month, nam=year, nguoi_chiu_trach_nhiem=owner,
            trang_thai="draft", nguoi_lap=actor, **values,
        )
        _audit(actor, same, {})
        return _make_row(contract, "created", "Đã tạo nháp.", same)
    changed = _differences(same, values)
    if not changed:
        return _make_row(contract, "ready", "Sẵn sàng phát hành.", same)
    if not apply:
        return _make_row(contract, "stale", "Dữ liệu thay đổi; cần đồng bộ trước khi gửi.", same)
    before = _snapshot(same)
    for field, value in changed.items():
        setattr(same, field, value)
    same.save(update_fields=[*changed, "ngay_cap_nhat"])
    _audit(actor, same, before)
    return _make_row(contract, "updated", "Đã cập nhật nháp.", same)


def _contract_queryset(year, month, facility_id):
    start, next_start = billing.billing_period(year, month)
    candidates = HopDong.objects.filter(
        Q(trang_thai__in=ACTIVE_CONTRACTS, ngay_bat_dau__lt=next_start, ngay_ket_thuc__gte=start,
          dat_phong__phong__co_so__trang_thai="hoat_dong")
        | Q(hoa_don__thang=month, hoa_don__nam=year, hoa_don__trang_thai="draft")
    )
    if facility_id is not None:
        candidates = candidates.filter(dat_phong__phong__co_so_id=facility_id)
    return candidates.order_by("pk").values_list("pk", flat=True).distinct()


def _load_contract(contract_id, lock):
    queryset = HopDong.objects.select_related("dat_phong__nguoi_thue", "dat_phong__phong__co_so")
    if lock:
        queryset = queryset.select_for_update()
    return queryset.get(pk=contract_id)


def _load_invoices(contract, lock):
    q = HoaDon.objects.filter(hop_dong=contract).order_by("pk")
    if lock:
        q = q.select_for_update()
    return list(q)


def _retryable(error):
    return isinstance(error, OperationalError) and bool(error.args) and error.args[0] in (1205, 1213)


def run_month(*, actor, period, facility_id=None, apply=False):
    """Inspect or prepare one explicit period. Each contract is its own transaction."""
    billing.require_admin(actor)
    year, month = period_from_text(period)
    rows = []
    for contract_id in list(_contract_queryset(year, month, facility_id)):
        try:
            if apply:
                # Lock in the same contract-before-invoices order used by the
                # existing bulk draft creation service.
                with transaction.atomic():
                    contract = _load_contract(contract_id, True)
                    row = _evaluate(contract, _load_invoices(contract, True), actor, year, month, True)
            else:
                contract = _load_contract(contract_id, False)
                invoices = _load_invoices(contract, False)
                row = _evaluate(contract, invoices, actor, year, month, False)
                if row.status == "blocked" and contract.trang_thai in ACTIVE_CONTRACTS:
                    row = replace(row, history_review=history_review(contract, year, month, invoices))
        except (ValidationError, IntegrityError, HopDong.DoesNotExist) as error:
            reason = "; ".join(error.messages) if isinstance(error, ValidationError) else "Dữ liệu vừa thay đổi; kiểm tra lại."
            row = ReviewRow(contract_id, str(contract_id), "—", "—", "blocked", reason)
        except OperationalError as error:
            if not _retryable(error):
                raise
            row = ReviewRow(contract_id, str(contract_id), "—", "—", "blocked", "Bản ghi đang được xử lý; thử đồng bộ lại.")
        rows.append(row)
    return rows


def validate_monthly_snapshot_for_publication(invoice):
    """Do not change any billed amount while publishing a reviewed draft.

    Rent-only legacy drafts retain their original publication rules. Final
    handover publication calls the existing validator with expected_rent and
    is deliberately outside this monthly guard.
    """
    if _rent_only_legacy(invoice):
        _check_unprocessed_draft(invoice)
        _check_no_financial_links(invoice)
        return
    _check_draft_shape(invoice)
    contract = invoice.hop_dong
    values, _ = _build_values(contract, invoice.nam, invoice.thang, _load_invoices(contract, False), invoice)
    if _differences(invoice, values):
        raise ValidationError("Dữ liệu hóa đơn tháng đã thay đổi; chuẩn bị lại rồi rà soát số tiền trước khi gửi.")


def make_review_token(actor, period, facility_id, rows):
    billing.require_admin(actor)
    selected = [[row.invoice_id, row.fingerprint] for row in rows if row.status == "ready"]
    if not selected:
        return ""
    return signing.dumps(
        {"actor": actor.pk, "period": period, "facility": facility_id, "invoices": selected},
        salt=TOKEN_SALT, compress=True,
    )


def publish_reviewed_month(*, actor, period, facility_id, token):
    """Publish only drafts reviewed by this Admin, skip independent exceptions."""
    billing.require_admin(actor)
    year, month = period_from_text(period)
    try:
        payload = signing.loads(token, salt=TOKEN_SALT, max_age=TOKEN_MAX_AGE)
    except signing.BadSignature as error:
        raise ValidationError("Phiên rà soát không còn hợp lệ; tải lại danh sách.") from error
    if (payload.get("actor"), payload.get("period"), payload.get("facility")) != (actor.pk, period, facility_id):
        raise ValidationError("Phiên rà soát không khớp người dùng hoặc kỳ hóa đơn.")
    published, skipped = 0, []
    for invoice_id, fingerprint in payload["invoices"]:
        try:
            with transaction.atomic():
                contract_id = HoaDon.objects.values_list("hop_dong_id", flat=True).get(pk=invoice_id)
                contract = _load_contract(contract_id, True)
                invoice = next((i for i in _load_invoices(contract, True) if i.pk == invoice_id), None)
                if invoice is None or (invoice.nam, invoice.thang) != (year, month):
                    raise ValidationError("Hóa đơn không còn thuộc kỳ đang rà soát.")
                if facility_id is not None and contract.dat_phong.phong.co_so_id != facility_id:
                    raise ValidationError("Hóa đơn không còn thuộc cơ sở đang rà soát.")
                if invoice.trang_thai != "draft" or snapshot_fingerprint(invoice) != fingerprint:
                    raise ValidationError("Bản nháp đã thay đổi hoặc đã phát hành; không gửi lại.")
                # The existing publication service invokes the monthly snapshot
                # guard while the relevant rows remain locked.
                _, did_publish = billing.publish_invoice_draft(actor=actor, invoice_id=invoice.pk)
            published += int(did_publish)
            if not did_publish:
                skipped.append((invoice_id, "Đã được xử lý trước đó."))
        except (ValidationError, IntegrityError, HoaDon.DoesNotExist, HopDong.DoesNotExist) as error:
            reason = "; ".join(error.messages) if isinstance(error, ValidationError) else "Dữ liệu vừa thay đổi; kiểm tra lại."
            skipped.append((invoice_id, reason))
        except OperationalError as error:
            if not _retryable(error):
                raise
            skipped.append((invoice_id, "Bản ghi đang được xử lý; tải lại danh sách."))
    return published, skipped



def _check_web_fingerprint(invoice, fingerprint):
    if invoice.trang_thai != "draft":
        return
    if not fingerprint and _rent_only_legacy(invoice):
        # Preserve the original rent-only form/API. Monthly drafts require a
        # fresh reviewed snapshot in every browser publication path.
        return
    if not fingerprint or snapshot_fingerprint(invoice) != fingerprint:
        raise ValidationError("Bản nháp chưa được rà soát phiên bản hiện tại; tải lại trang trước khi phát hành.")


def publish_single_from_web(*, actor, invoice_id, review_fingerprint):
    """Keep the old detail-screen behavior with a review freshness check."""
    billing.require_admin(actor)
    try:
        with transaction.atomic():
            contract_id = HoaDon.objects.values_list("hop_dong_id", flat=True).get(pk=invoice_id)
            contract = _load_contract(contract_id, True)
            invoice = next((i for i in _load_invoices(contract, True) if i.pk == invoice_id), None)
            if invoice is None:
                raise ValidationError("Hóa đơn không còn tồn tại.")
            _check_web_fingerprint(invoice, review_fingerprint)
            return billing.publish_invoice_draft(actor=actor, invoice_id=invoice_id)
    except (HoaDon.DoesNotExist, HopDong.DoesNotExist, IntegrityError) as error:
        raise ValidationError("Dữ liệu vừa thay đổi; tải lại hóa đơn.") from error
    except OperationalError as error:
        if not _retryable(error):
            raise
        raise ValidationError("Hóa đơn đang được xử lý; thử lại.") from error


def publish_many_from_web(*, actor, invoice_ids, review_fingerprints):
    """Retain the original manual batch contract; guard every reviewed row."""
    billing.require_admin(actor)
    try:
        ids = sorted({int(pk) for pk in invoice_ids})
    except (TypeError, ValueError) as error:
        raise ValidationError("Danh sách hóa đơn không hợp lệ.") from error
    if not ids:
        raise ValidationError("Cần chọn ít nhất một hóa đơn nháp.")
    try:
        with transaction.atomic():
            contract_ids = sorted(set(HoaDon.objects.filter(pk__in=ids).values_list("hop_dong_id", flat=True)))
            # Same contract-before-invoice lock ordering as preparation.
            for contract_id in contract_ids:
                _load_contract(contract_id, True)
            invoices = list(HoaDon.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
            if len(invoices) != len(ids) or any(i.hop_dong_id not in contract_ids for i in invoices):
                raise ValidationError("Danh sách hóa đơn đã thay đổi; tải lại danh sách.")
            for invoice in invoices:
                _check_web_fingerprint(invoice, review_fingerprints.get(f"review_fingerprint_{invoice.pk}", ""))
            return billing.publish_invoice_drafts(actor=actor, invoice_ids=ids)
    except (HoaDon.DoesNotExist, HopDong.DoesNotExist, IntegrityError) as error:
        raise ValidationError("Dữ liệu vừa thay đổi; tải lại danh sách.") from error
    except OperationalError as error:
        if not _retryable(error):
            raise
        raise ValidationError("Hóa đơn đang được xử lý; thử lại.") from error
