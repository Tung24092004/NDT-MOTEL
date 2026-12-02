"""Xu ly anh va ma hoa ho so CCCD; khong phu thuoc giao dien."""
import base64
import binascii
import json
import re
import secrets
import warnings
from io import BytesIO
from pathlib import PurePath

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image, UnidentifiedImageError
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from core.models import HoSoCCCD, NguoiThue, cccd_ciphertext_upload_to


MAX_UPLOAD_SIZE = 5 * 1024 * 1024
MAX_DIMENSION = 8000
MAX_PIXELS = 40_000_000
MAX_CIPHERTEXT_SIZE = MAX_UPLOAD_SIZE + 1024
MAGIC = b"NDTCCCD1"
NONCE_SIZE = 12
SIDES = {"mat_truoc", "mat_sau"}
KEY_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
ALLOWED_FORMATS = {
    "JPEG": ("image/jpeg", ".jpg"),
    "PNG": ("image/png", ".png"),
    "WEBP": ("image/webp", ".webp"),
}


def _side(side):
    if side not in SIDES:
        raise ValidationError("Mat CCCD khong hop le.")
    return side


def _configured_keys():
    raw = getattr(settings, "CCCD_ENCRYPTION_KEYS", "")
    try:
        values = raw if isinstance(raw, dict) else json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        raise ImproperlyConfigured("Cau hinh khoa CCCD khong hop le.") from None
    if not isinstance(values, dict) or not values:
        raise ImproperlyConfigured("Chua cau hinh khoa ma hoa CCCD.")
    return values


def _key(key_id):
    if not isinstance(key_id, str) or not KEY_ID_PATTERN.fullmatch(key_id):
        raise ImproperlyConfigured("Key ID CCCD khong hop le.")
    encoded = _configured_keys().get(key_id)
    if not isinstance(encoded, str):
        raise ImproperlyConfigured("Khong tim thay khoa ma hoa CCCD.")
    try:
        decoded = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise ImproperlyConfigured("Khoa ma hoa CCCD khong hop le.") from None
    if len(decoded) != 32:
        raise ImproperlyConfigured("Khoa CCCD phai dung AES-256.")
    return decoded


def _active_key():
    key_id = getattr(settings, "CCCD_ACTIVE_KEY_ID", "")
    return key_id, _key(key_id)


def _aad(tenant_id, side, key_id):
    _side(side)
    if not isinstance(tenant_id, int) or tenant_id < 1:
        raise ValidationError("Nguoi thue chua co dinh danh hop le.")
    return b"|".join((MAGIC, str(tenant_id).encode("ascii"), side.encode("ascii"), key_id.encode("ascii")))


def ma_hoa_anh(payload, *, tenant_id, side):
    """Return a self-describing AES-256-GCM envelope and its key ID."""
    key_id, key = _active_key()
    nonce = secrets.token_bytes(NONCE_SIZE)
    key_id_bytes = key_id.encode("ascii")
    ciphertext = AESGCM(key).encrypt(nonce, payload, _aad(tenant_id, side, key_id))
    return MAGIC + bytes((len(key_id_bytes),)) + key_id_bytes + nonce + ciphertext, key_id


def giai_ma_anh(envelope, *, tenant_id, side, expected_key_id=""):
    """Authenticate header, tenant, side and ciphertext before returning bytes."""
    _side(side)
    minimum = len(MAGIC) + 1 + NONCE_SIZE + 16
    if not isinstance(envelope, bytes) or not minimum <= len(envelope) <= MAX_CIPHERTEXT_SIZE:
        raise ValidationError("Du lieu CCCD ma hoa khong hop le.")
    if not envelope.startswith(MAGIC):
        raise ValidationError("Du lieu CCCD ma hoa khong hop le.")
    offset = len(MAGIC)
    key_id_size = envelope[offset]
    offset += 1
    if not 1 <= key_id_size <= 64 or len(envelope) < offset + key_id_size + NONCE_SIZE + 16:
        raise ValidationError("Du lieu CCCD ma hoa khong hop le.")
    try:
        key_id = envelope[offset:offset + key_id_size].decode("ascii")
    except UnicodeDecodeError:
        raise ValidationError("Du lieu CCCD ma hoa khong hop le.") from None
    offset += key_id_size
    if expected_key_id and key_id != expected_key_id:
        raise ValidationError("Du lieu CCCD ma hoa khong hop le.")
    nonce = envelope[offset:offset + NONCE_SIZE]
    ciphertext = envelope[offset + NONCE_SIZE:]
    try:
        return AESGCM(_key(key_id)).decrypt(nonce, ciphertext, _aad(tenant_id, side, key_id))
    except InvalidTag:
        raise ValidationError("Khong the xac thuc du lieu CCCD.") from None


def chuan_hoa_anh(uploaded):
    """Validate real image content and re-encode it without client metadata."""
    if not uploaded:
        raise ValidationError("Vui long chon anh CCCD.")
    try:
        payload = uploaded.read(MAX_UPLOAD_SIZE + 1)
    finally:
        if hasattr(uploaded, "seek"):
            uploaded.seek(0)
    if not payload or len(payload) > MAX_UPLOAD_SIZE:
        raise ValidationError("Anh CCCD khong duoc vuot qua 5 MB.")
    raw_name = str(getattr(uploaded, "name", "") or "").replace("\\", "/").rsplit("/", 1)[-1]
    supplied_suffix = PurePath(raw_name).suffix.lower()
    if supplied_suffix == ".jpeg":
        supplied_suffix = ".jpg"
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(payload)) as image:
                image_format = image.format
                if image_format not in ALLOWED_FORMATS:
                    raise ValidationError("Chi chap nhan anh JPEG, PNG hoac WEBP.")
                mime_type, required_suffix = ALLOWED_FORMATS[image_format]
                if supplied_suffix != required_suffix:
                    raise ValidationError("Phan mo rong tep khong khop noi dung anh.")
                width, height = image.size
                if width < 1 or height < 1 or width > MAX_DIMENSION or height > MAX_DIMENSION:
                    raise ValidationError("Kich thuoc anh CCCD khong hop le.")
                if width * height > MAX_PIXELS:
                    raise ValidationError("Anh CCCD vuot qua gioi han pixel.")
                if getattr(image, "n_frames", 1) != 1:
                    raise ValidationError("Anh CCCD dong khong duoc ho tro.")
                image.load()
                if image_format == "JPEG":
                    clean = image.convert("RGB")
                    options = {"quality": 92, "optimize": True}
                elif image_format == "PNG":
                    clean = image.convert("RGBA" if "A" in image.getbands() else "RGB")
                    options = {"optimize": True}
                else:
                    clean = image.convert("RGBA" if "A" in image.getbands() else "RGB")
                    options = {"quality": 92, "method": 4}
                clean.info.clear()
                output = BytesIO()
                clean.save(output, format=image_format, **options)
    except ValidationError:
        raise
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError, ValueError):
        raise ValidationError("Tep tai len khong phai anh hop le.") from None
    normalized = output.getvalue()
    if not normalized or len(normalized) > MAX_UPLOAD_SIZE:
        raise ValidationError("Anh sau khi xu ly khong duoc vuot qua 5 MB.")
    return normalized, mime_type, len(normalized)


def thay_anh_cccd(*, nguoi_thue, side, uploaded):
    """Atomically replace one encrypted side; never delete the old file early."""
    side = _side(side)
    if not getattr(nguoi_thue, "pk", None):
        raise ValidationError("Nguoi thue chua duoc luu.")
    normalized, mime_type, normalized_size = chuan_hoa_anh(uploaded)
    encrypted, key_id = ma_hoa_anh(normalized, tenant_id=nguoi_thue.pk, side=side)
    new_name = ""
    storage = HoSoCCCD._meta.get_field(side).storage
    try:
        with transaction.atomic(durable=True):
            locked_tenant = NguoiThue.objects.select_for_update().get(pk=nguoi_thue.pk)
            profile, _ = HoSoCCCD.objects.select_for_update().get_or_create(nguoi_thue=locked_tenant)
            old_name = getattr(profile, side).name
            new_name = storage.save(
                cccd_ciphertext_upload_to(profile, "ciphertext.bin"),
                ContentFile(encrypted),
            )
            setattr(profile, side, new_name)
            setattr(profile, f"{side}_mime", mime_type)
            setattr(profile, f"{side}_kich_thuoc", normalized_size)
            setattr(profile, f"{side}_key_id", key_id)
            setattr(profile, f"{side}_cap_nhat", timezone.now())
            profile.save(update_fields=[
                side,
                f"{side}_mime",
                f"{side}_kich_thuoc",
                f"{side}_key_id",
                f"{side}_cap_nhat",
                "ngay_cap_nhat",
            ])
            if old_name and old_name != new_name:
                transaction.on_commit(lambda name=old_name: storage.delete(name), robust=True)
    except Exception:
        if new_name:
            storage.delete(new_name)
        raise
    return profile


def doc_anh_cccd(profile, *, side):
    """Read and authenticate ciphertext; authorization belongs to the future view."""
    side = _side(side)
    field = getattr(profile, side)
    if not field:
        raise ValidationError("Anh CCCD chua duoc bo sung.")
    with field.open("rb") as handle:
        envelope = handle.read(MAX_CIPHERTEXT_SIZE + 1)
    plaintext = giai_ma_anh(
        envelope,
        tenant_id=profile.nguoi_thue_id,
        side=side,
        expected_key_id=getattr(profile, f"{side}_key_id"),
    )
    return plaintext, getattr(profile, f"{side}_mime")


def xoa_anh_cccd(*, profile, side):
    """Clear the DB reference before deleting ciphertext after commit."""
    side = _side(side)
    storage = HoSoCCCD._meta.get_field(side).storage
    with transaction.atomic(durable=True):
        locked = HoSoCCCD.objects.select_for_update().get(pk=profile.pk)
        old_name = getattr(locked, side).name
        setattr(locked, side, "")
        setattr(locked, f"{side}_mime", "")
        setattr(locked, f"{side}_kich_thuoc", None)
        setattr(locked, f"{side}_key_id", "")
        setattr(locked, f"{side}_cap_nhat", None)
        locked.save(update_fields=[
            side,
            f"{side}_mime",
            f"{side}_kich_thuoc",
            f"{side}_key_id",
            f"{side}_cap_nhat",
            "ngay_cap_nhat",
        ])
        if old_name:
            transaction.on_commit(lambda name=old_name: storage.delete(name), robust=True)
