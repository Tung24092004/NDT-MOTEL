import base64
from io import BytesIO
from unittest.mock import patch

from PIL import Image
from django.contrib.messages import get_messages
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.auth.models import User
from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404, HttpResponse
from django.middleware.csrf import CsrfViewMiddleware
from django.contrib.sessions.middleware import SessionMiddleware
from django.test import RequestFactory, TransactionTestCase, override_settings
from django.urls import reverse

from core.models import HoSoCCCD, NguoiThue
from core.views_ho_so_cccd import tai_anh_cccd, xem_anh_cccd
from core.views_tai_khoan import tai_khoan


TEST_KEY = base64.b64encode(b"U" * 32).decode("ascii")


def fake_image(color=(20, 110, 80)):
    output = BytesIO()
    Image.new("RGB", (48, 30), color).save(output, format="JPEG")
    return SimpleUploadedFile("fake.jpg", output.getvalue(), content_type="image/jpeg")


@override_settings(
    CCCD_ENCRYPTION_KEYS={"test-user-key": TEST_KEY},
    CCCD_ACTIVE_KEY_ID="test-user-key",
)
class TenantCCCDIntegrationTests(TransactionTestCase):
    reset_sequences = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.file_fields = [
            HoSoCCCD._meta.get_field("mat_truoc"),
            HoSoCCCD._meta.get_field("mat_sau"),
        ]
        cls.original_storages = [field.storage for field in cls.file_fields]
        cls.test_storage = InMemoryStorage()
        for field in cls.file_fields:
            field.storage = cls.test_storage

    @classmethod
    def tearDownClass(cls):
        for field, storage in zip(cls.file_fields, cls.original_storages):
            field.storage = storage
        super().tearDownClass()

    def setUp(self):
        self.user = User.objects.create_user("cccd-owner", password="test-pass")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.user,
            ho_ten="Nguoi Dung Gia Lap",
            so_dien_thoai="0900000001",
            cccd="000000000001",
        )
        self.other_user = User.objects.create_user("cccd-other", password="test-pass")
        NguoiThue.objects.create(
            tai_khoan=self.other_user,
            ho_ten="Nguoi Dung Khac",
            so_dien_thoai="0900000002",
            cccd="000000000002",
        )
        self.factory = RequestFactory()

    def request(self, method, path, *, user=None, data=None):
        request = getattr(self.factory, method.lower())(path, data=data or {})
        request.user = user or self.user
        SessionMiddleware(lambda current: HttpResponse()).process_request(request)
        request._messages = FallbackStorage(request)
        return request

    def account_response(self):
        request = self.request("get", reverse("tai_khoan"))
        return tai_khoan(request)

    def upload(self, side, image=None):
        request = self.request(
            "post",
            reverse("tai_anh_cccd", args=[side]),
            data={"anh_cccd": image or fake_image()},
        )
        response = tai_anh_cccd(request, side=side)
        return response, [str(message) for message in get_messages(request)]

    def test_owner_upload_view_replace_and_complete_status(self):
        initial = self.account_response()
        self.assertEqual(initial.status_code, 200)
        self.assertIn("Chưa bổ sung", initial.content.decode("utf-8"))

        front, _ = self.upload("mat_truoc")
        self.assertEqual(front.status_code, 302)
        self.assertIn("Chưa bổ sung", self.account_response().content.decode("utf-8"))
        profile = HoSoCCCD.objects.get(nguoi_thue=self.tenant)
        old_name = profile.mat_truoc.name

        image_request = self.request("get", reverse("xem_anh_cccd", args=["mat_truoc"]))
        image_response = xem_anh_cccd(image_request, side="mat_truoc")
        self.assertEqual(image_response.status_code, 200)
        self.assertEqual(image_response["Content-Type"], "image/jpeg")
        self.assertEqual(image_response["Cache-Control"], "private, no-store, max-age=0")
        self.assertEqual(image_response["X-Content-Type-Options"], "nosniff")
        self.assertNotIn(old_name, image_response.headers.values())

        self.upload("mat_sau", fake_image((90, 40, 130)))
        self.assertIn("Đã bổ sung", self.account_response().content.decode("utf-8"))

        replaced, _ = self.upload("mat_truoc", fake_image((140, 60, 20)))
        self.assertEqual(replaced.status_code, 302)
        profile.refresh_from_db()
        self.assertNotEqual(profile.mat_truoc.name, old_name)
        self.assertFalse(self.test_storage.exists(old_name))

    def test_another_tenant_cannot_view_owner_image(self):
        self.upload("mat_truoc")
        request = self.request(
            "get",
            reverse("xem_anh_cccd", args=["mat_truoc"]),
            user=self.other_user,
        )

        with self.assertRaises(Http404):
            xem_anh_cccd(request, side="mat_truoc")

    def test_invalid_file_and_missing_key_do_not_create_profile(self):
        invalid = SimpleUploadedFile("fake.jpg", b"not-an-image", content_type="image/jpeg")
        response, _ = self.upload("mat_truoc", invalid)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(HoSoCCCD.objects.filter(nguoi_thue=self.tenant).exists())

        with override_settings(CCCD_ENCRYPTION_KEYS="", CCCD_ACTIVE_KEY_ID=""):
            _, messages = self.upload("mat_truoc")
        self.assertTrue(any("chưa được cấu hình khóa mã hóa" in message for message in messages))
        self.assertFalse(HoSoCCCD.objects.filter(nguoi_thue=self.tenant).exists())

    def test_storage_failure_keeps_existing_image(self):
        self.upload("mat_truoc")
        profile = HoSoCCCD.objects.get(nguoi_thue=self.tenant)
        old_name = profile.mat_truoc.name

        with patch.object(self.test_storage, "save", side_effect=OSError("synthetic storage failure")):
            _, messages = self.upload("mat_truoc")

        self.assertTrue(any("Ảnh cũ vẫn được giữ nguyên" in message for message in messages))
        profile.refresh_from_db()
        self.assertEqual(profile.mat_truoc.name, old_name)
        self.assertTrue(self.test_storage.exists(old_name))

    def test_upload_requires_csrf(self):
        request = self.request(
            "post",
            reverse("tai_anh_cccd", args=["mat_truoc"]),
            data={"anh_cccd": fake_image()},
        )
        middleware = CsrfViewMiddleware(lambda current: HttpResponse())
        response = middleware.process_view(request, tai_anh_cccd, ("mat_truoc",), {})

        self.assertEqual(response.status_code, 403)
        self.assertFalse(HoSoCCCD.objects.filter(nguoi_thue=self.tenant).exists())

    def test_account_page_remains_available_when_feature_is_not_activated(self):
        with patch("core.views_tai_khoan.cccd_da_kich_hoat", return_value=False):
            response = self.account_response()

        self.assertEqual(response.status_code, 200)
        content = response.content.decode("utf-8")
        self.assertIn("Chưa kích hoạt", content)
        self.assertIn("Tài khoản và các dịch vụ hiện tại vẫn hoạt động bình thường", content)

    def test_upload_endpoint_reports_not_activated_without_touching_profile(self):
        with patch("core.views_ho_so_cccd.cccd_da_kich_hoat", return_value=False):
            response, messages = self.upload("mat_truoc")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(any("chưa được kích hoạt trên hệ thống" in message for message in messages))
        self.assertFalse(HoSoCCCD.objects.filter(nguoi_thue=self.tenant).exists())
