"""Prepare and hand over a co-tenant account without retaining credentials."""

import secrets
import string
from dataclasses import dataclass

from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DEFAULT_DB_ALIAS, IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from core.dich_vu.luu_tru import (
    nguoi_o_cung_du_dieu_kien,
    queryset_hop_dong_luu_tru_hien_tai,
)
from core.models import (
    CapTaiKhoanNguoiOCung,
    DanhTinhNguoiOCung,
    HopDong,
    LienKetDanhTinhDaXacMinh,
    NguoiOCungPhong,
    NguoiThue,
    YeuCauNguoiOCung,
)


USERNAME_ATTEMPTS = 32
PASSWORD_ATTEMPTS = 8
PASSWORD_LENGTH = 24
PASSWORD_SPECIALS = "!@#$%^&*"


class AccountAlreadyHandedOff(Exception):
    """Credentials were already delivered and must never be recreated."""


class ExistingAccountLinked(Exception):
    """A pre-existing identity account is outside automatic handover."""


@dataclass(frozen=True)
class HandoverCredentials:
    username: str
    password: str


def _validate_link(link, residency):
    if (
        link.danh_tinh_id != residency.identity_id
        or link.revoked_at is not None
        or link.active_identity_key != residency.identity_id
        or link.active_user_key != link.user_id
    ):
        raise ValidationError("Lien ket tai khoan khong khop danh tinh luu tru.")


def _validate_prepared_account(prepared, residency, link):
    _validate_link(link, residency)
    if (
        prepared.residency_id != residency.pk
        or prepared.user_id != link.user_id
        or prepared.identity_link_id != link.pk
    ):
        raise ValidationError("Tai khoan chuan bi khong khop danh tinh va luu tru.")


def _create_inactive_user(full_name, database):
    ascii_name = (full_name or "").replace("đ", "d").replace("Đ", "D")
    base = slugify(ascii_name, allow_unicode=False).replace("-", "")[:20] or "nguoicung"
    for attempt in range(1, USERNAME_ATTEMPTS + 1):
        username = base if attempt == 1 else f"{base}_{attempt}"
        user = User(username=username, is_active=False)
        user.set_unusable_password()
        try:
            # Roll back only this candidate insert before checking a collision.
            with transaction.atomic(using=database):
                user.save(force_insert=True, using=database)
        except IntegrityError:
            if User.objects.using(database).filter(username=username).exists():
                continue
            raise
        return user
    raise ValidationError("Khong the chuan bi username duy nhat; hay thu lai.")


def _require_actor(actor, *, admin=False):
    if not getattr(actor, "is_authenticated", False) or not actor.pk or not actor.is_active:
        raise ValidationError("Tai khoan thuc hien khong hop le.")
    if admin and not (actor.is_staff or actor.is_superuser):
        raise ValidationError("Khong co quyen chuan bi tai khoan nguoi o cung.")


def _require_admin_audit_actor(actor):
    """Validate historical approval authorship without requiring current access."""
    if not actor or not actor.pk or not (actor.is_staff or actor.is_superuser):
        raise ValidationError("Nguon Admin xac minh danh tinh khong hop le.")


def _prepare_account_locked(*, residency, prepared_by, verified_by, database):
    """Prepare under caller authorization; both audit actors remain truthful."""
    _require_actor(prepared_by)
    _require_admin_audit_actor(verified_by)
    database = residency._state.db or DEFAULT_DB_ALIAS
    if not transaction.get_connection(database).in_atomic_block:
        raise ValidationError("Chuan bi tai khoan phai nam trong transaction duyet.")
    if not residency.pk or not residency.identity_id:
        raise ValidationError("Can luu tru va danh tinh hop le truoc khi chuan bi tai khoan.")

    with transaction.atomic(using=database):
        DanhTinhNguoiOCung.objects.using(database).select_for_update().get(
            pk=residency.identity_id,
        )
        try:
            resident = NguoiOCungPhong.objects.using(database).select_for_update().get(
                pk=residency.pk, identity_id=residency.identity_id,
            )
        except NguoiOCungPhong.DoesNotExist:
            raise ValidationError("Danh tinh khong khop luu tru da luu.") from None
        if resident.trang_thai != "dang_o" or not resident.da_xac_minh_boi_admin:
            raise ValidationError("Luu tru chua du dieu kien chuan bi tai khoan.")

        prepared = (
            CapTaiKhoanNguoiOCung.objects.using(database)
            .select_for_update().filter(residency=resident).first()
        )
        link = (
            LienKetDanhTinhDaXacMinh.objects.using(database)
            .select_for_update()
            .filter(danh_tinh_id=resident.identity_id, revoked_at__isnull=True)
            .first()
        )
        if prepared is not None:
            if link is None:
                raise ValidationError("Tai khoan chuan bi khong con lien ket danh tinh hop le.")
            _validate_prepared_account(prepared, resident, link)
            return prepared
        if link is not None:
            # Inactive does not mean absent: preserve both User and link.
            _validate_link(link, resident)
            return None

        user = _create_inactive_user(resident.ho_ten, database)
        prepared_at = timezone.now()
        link = LienKetDanhTinhDaXacMinh.objects.using(database).create(
            user=user,
            danh_tinh_id=resident.identity_id,
            verified_at=prepared_at,
            verified_by=verified_by,
            active_user_key=user.pk,
            active_identity_key=resident.identity_id,
        )
        prepared = CapTaiKhoanNguoiOCung(
            residency=resident,
            user=user,
            identity_link=link,
            prepared_by=prepared_by,
            prepared_at=prepared_at,
        )
        _validate_prepared_account(prepared, resident, link)
        prepared.save(force_insert=True, using=database)
        return prepared


def prepare_account_for_residency(*, residency, actor):
    """Prepare during Admin approval; existing linked accounts are preserved."""
    _require_actor(actor, admin=True)
    database = residency._state.db or DEFAULT_DB_ALIAS
    return _prepare_account_locked(
        residency=residency,
        prepared_by=actor,
        verified_by=actor,
        database=database,
    )


def _approved_request_for_lazy_provisioning(residency, database):
    proof = (
        YeuCauNguoiOCung.objects.using(database)
        .select_for_update()
        .select_related("nguoi_xu_ly")
        .filter(
            Q(nguoi_xu_ly__is_staff=True) | Q(nguoi_xu_ly__is_superuser=True),
            residency_id=residency.pk,
            identity_id=residency.identity_id,
            trang_thai="da_duyet",
            ngay_xu_ly__isnull=False,
            nguoi_xu_ly__isnull=False,
        )
        .first()
    )
    if proof is None:
        raise ValidationError("Khong co bang chung Admin da duyet luu tru nay.")
    return proof


def _lock_owned_current_residency(*, contract_id, residency_id, actor, database):
    _require_actor(actor)
    if actor.is_staff or actor.is_superuser:
        raise PermissionDenied("Khong tim thay luu tru duoc phep cap tai khoan.")
    tenant = NguoiThue.objects.using(database).filter(tai_khoan_id=actor.pk).first()
    if tenant is None:
        raise PermissionDenied("Khong tim thay luu tru duoc phep cap tai khoan.")

    contract_stub = (
        HopDong.objects.using(database)
        .select_related("dat_phong__phong")
        .filter(pk=contract_id, dat_phong__nguoi_thue=tenant)
        .first()
    )
    if contract_stub is None:
        raise PermissionDenied("Khong tim thay luu tru duoc phep cap tai khoan.")

    room_model = contract_stub.dat_phong.phong.__class__
    room_model.objects.using(database).select_for_update().get(
        pk=contract_stub.dat_phong.phong_id,
    )
    contract = (
        queryset_hop_dong_luu_tru_hien_tai(nguoi_thue=tenant)
        .using(database)
        .select_for_update()
        .filter(pk=contract_id)
        .first()
    )
    if contract is None:
        raise PermissionDenied("Khong tim thay luu tru duoc phep cap tai khoan.")
    resident = (
        NguoiOCungPhong.objects.using(database)
        .select_for_update()
        .filter(pk=residency_id, hop_dong_id=contract.pk)
        .first()
    )
    if resident is None:
        raise PermissionDenied("Khong tim thay luu tru duoc phep cap tai khoan.")
    if not nguoi_o_cung_du_dieu_kien(resident):
        raise ValidationError("Nguoi o cung khong con du dieu kien cap tai khoan.")
    DanhTinhNguoiOCung.objects.using(database).select_for_update().get(
        pk=resident.identity_id,
    )
    return resident


def _strong_password(user):
    alphabet = string.ascii_letters + string.digits + PASSWORD_SPECIALS
    randomizer = secrets.SystemRandom()
    for _attempt in range(PASSWORD_ATTEMPTS):
        characters = [
            secrets.choice(string.ascii_lowercase),
            secrets.choice(string.ascii_uppercase),
            secrets.choice(string.digits),
            secrets.choice(PASSWORD_SPECIALS),
        ]
        characters.extend(
            secrets.choice(alphabet) for _index in range(PASSWORD_LENGTH - len(characters))
        )
        randomizer.shuffle(characters)
        password = "".join(characters)
        try:
            validate_password(password, user=user)
        except ValidationError:
            continue
        return password
    raise ValidationError("Khong the tao mat khau an toan; hay thu lai.")


def handover_account_for_residency(*, contract_id, residency_id, actor):
    """Commit one handover before returning its one-time plaintext credentials."""
    database = actor._state.db or DEFAULT_DB_ALIAS
    credentials = None
    with transaction.atomic(using=database):
        resident = _lock_owned_current_residency(
            contract_id=contract_id,
            residency_id=residency_id,
            actor=actor,
            database=database,
        )
        prepared = (
            CapTaiKhoanNguoiOCung.objects.using(database)
            .select_for_update()
            .select_related("prepared_by")
            .filter(residency_id=resident.pk)
            .first()
        )
        lazy_created = False
        if prepared is None:
            existing_link = (
                LienKetDanhTinhDaXacMinh.objects.using(database)
                .select_for_update()
                .filter(danh_tinh_id=resident.identity_id, revoked_at__isnull=True)
                .first()
            )
            if existing_link is not None:
                _validate_link(existing_link, resident)
                raise ExistingAccountLinked
            proof = _approved_request_for_lazy_provisioning(resident, database)
            prepared = _prepare_account_locked(
                residency=resident,
                prepared_by=actor,
                verified_by=proof.nguoi_xu_ly,
                database=database,
            )
            lazy_created = True
        elif not (prepared.prepared_by.is_staff or prepared.prepared_by.is_superuser):
            raise ValidationError("Nguon chuan bi tai khoan khong hop le.")

        link = LienKetDanhTinhDaXacMinh.objects.using(database).select_for_update().get(
            pk=prepared.identity_link_id,
        )
        user = User.objects.using(database).select_for_update().get(pk=prepared.user_id)
        _validate_prepared_account(prepared, resident, link)
        if prepared.handed_off_at is not None or prepared.handed_off_by_id is not None:
            raise AccountAlreadyHandedOff
        if user.is_active or user.has_usable_password():
            raise ValidationError("Tai khoan chuan bi khong con o trang thai an toan.")
        if lazy_created and prepared.prepared_by_id != actor.pk:
            raise ValidationError("Nguoi chuan bi tai khoan khong khop thao tac handover.")

        password = _strong_password(user)
        user.set_password(password)
        user.is_active = True
        user.save(update_fields=["password", "is_active"], using=database)
        handed_off_at = timezone.now()
        prepared.handed_off_by = actor
        prepared.handed_off_at = handed_off_at
        prepared.save(update_fields=["handed_off_by", "handed_off_at"], using=database)
        credentials = HandoverCredentials(username=user.username, password=password)

    # The atomic block has committed before plaintext leaves the service.
    return credentials
