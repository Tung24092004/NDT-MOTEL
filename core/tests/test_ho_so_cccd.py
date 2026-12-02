import base64
from contextlib import nullcontext
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings

from core.dich_vu.ho_so_cccd import (
    MAX_UPLOAD_SIZE,
    chuan_hoa_anh,
    giai_ma_anh,
    ma_hoa_anh,
    thay_anh_cccd,
)
from core.models import HoSoCCCD, NguoiThue
from core.private_storage import PrivateCCCDStorage


KEY = base64.b64encode(b"K" * 32).decode("ascii")
KEY_SETTINGS = {
    "CCCD_ENCRYPTION_KEYS": {"key-test": KEY},
    "CCCD_ACTIVE_KEY_ID": "key-test",
}


def fake_image(*, image_format="JPEG", size=(32, 20), suffix=".jpg", metadata=False):
    output = BytesIO()
    image = Image.new("RGB", size, (24, 96, 168))
    options = {"comment": b"fake-sensitive-metadata"} if metadata else {}
    image.save(output, format=image_format, **options)
    return SimpleUploadedFile(f"fake{suffix}", output.getvalue(), content_type="application/octet-stream")


@override_settings(**KEY_SETTINGS)
class CCCDCryptoTests(SimpleTestCase):
    def test_aes_gcm_round_trip_uses_random_nonce(self):
        payload = b"synthetic-image-bytes"
        first, key_id = ma_hoa_anh(payload, tenant_id=7, side="mat_truoc")
        second, _ = ma_hoa_anh(payload, tenant_id=7, side="mat_truoc")

        self.assertNotEqual(first, second)
        self.assertEqual(giai_ma_anh(first, tenant_id=7, side="mat_truoc", expected_key_id=key_id), payload)

    def test_tampering_or_cross_tenant_access_fails_authentication(self):
        encrypted, key_id = ma_hoa_anh(b"fake", tenant_id=7, side="mat_sau")
        tampered = encrypted[:-1] + bytes((encrypted[-1] ^ 1,))

        with self.assertRaises(ValidationError):
            giai_ma_anh(tampered, tenant_id=7, side="mat_sau", expected_key_id=key_id)
        with self.assertRaises(ValidationError):
            giai_ma_anh(encrypted, tenant_id=8, side="mat_sau", expected_key_id=key_id)
        with self.assertRaises(ValidationError):
            giai_ma_anh(encrypted, tenant_id=7, side="mat_truoc", expected_key_id=key_id)

    def test_image_is_verified_and_reencoded_without_metadata(self):
        normalized, mime_type, size = chuan_hoa_anh(fake_image(metadata=True))

        self.assertEqual(mime_type, "image/jpeg")
        self.assertEqual(size, len(normalized))
        with Image.open(BytesIO(normalized)) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertNotIn("comment", image.info)

    def test_invalid_extension_oversize_and_dimensions_are_rejected(self):
        with self.assertRaises(ValidationError):
            chuan_hoa_anh(fake_image(suffix=".png"))
        with self.assertRaises(ValidationError):
            chuan_hoa_anh(SimpleUploadedFile("fake.jpg", b"x" * (MAX_UPLOAD_SIZE + 1)))
        with self.assertRaises(ValidationError):
            chuan_hoa_anh(fake_image(size=(8001, 1)))

    def test_missing_or_invalid_key_configuration_fails_closed(self):
        with override_settings(CCCD_ENCRYPTION_KEYS="", CCCD_ACTIVE_KEY_ID=""):
            with self.assertRaises(ImproperlyConfigured):
                ma_hoa_anh(b"fake", tenant_id=1, side="mat_truoc")
        wrong_size = base64.b64encode(b"short").decode("ascii")
        with override_settings(CCCD_ENCRYPTION_KEYS={"bad": wrong_size}, CCCD_ACTIVE_KEY_ID="bad"):
            with self.assertRaises(ImproperlyConfigured):
                ma_hoa_anh(b"fake", tenant_id=1, side="mat_truoc")

    def test_failed_model_save_deletes_new_ciphertext_and_keeps_old(self):
        tenant = SimpleNamespace(pk=7)
        old_file = SimpleNamespace(name="old.bin")
        profile = SimpleNamespace(mat_truoc=old_file)
        profile.save = Mock(side_effect=RuntimeError("synthetic save failure"))
        storage = Mock()
        storage.save.return_value = "new.bin"
        tenant_query = Mock()
        tenant_query.get.return_value = tenant
        profile_query = Mock()
        profile_query.get_or_create.return_value = (profile, False)
        model_field = HoSoCCCD._meta.get_field("mat_truoc")

        with (
            patch.object(model_field, "storage", storage),
            patch.object(NguoiThue.objects, "select_for_update", return_value=tenant_query),
            patch.object(HoSoCCCD.objects, "select_for_update", return_value=profile_query),
            patch("core.dich_vu.ho_so_cccd.transaction.atomic", return_value=nullcontext()),
            patch("core.dich_vu.ho_so_cccd.chuan_hoa_anh", return_value=(b"normalized", "image/jpeg", 10)),
            patch("core.dich_vu.ho_so_cccd.ma_hoa_anh", return_value=(b"encrypted", "key-test")),
        ):
            with self.assertRaises(RuntimeError):
                thay_anh_cccd(nguoi_thue=tenant, side="mat_truoc", uploaded=object())

        storage.delete.assert_called_once_with("new.bin")
        self.assertNotIn("old.bin", [call.args[0] for call in storage.delete.call_args_list])

    def test_model_has_only_explicit_cccd_view_permission(self):
        self.assertEqual(HoSoCCCD._meta.default_permissions, ())
        self.assertIn(("xem_ho_so_cccd", "Co quyen xem ho so CCCD"), HoSoCCCD._meta.permissions)

    def test_private_storage_refuses_public_urls(self):
        storage = PrivateCCCDStorage()
        with self.assertRaises(ValueError):
            storage.url("fake.bin")
