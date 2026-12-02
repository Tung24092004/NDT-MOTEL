"""Focused contracts for PASSWORD-CHANGE-01."""

from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import NguoiThue, NhatKyThaoTac


class PasswordChange01Tests(TestCase):
    current_password = "Current-pass-6201"
    new_password = "R9!c2W@k8Z#"

    def setUp(self):
        self.user = User.objects.create_user("password-change-user", password=self.current_password)
        NguoiThue.objects.create(
            tai_khoan=self.user,
            ho_ten="Password Change",
            cccd="000000006202",
            so_dien_thoai="0900006202",
        )

    def _post(self, **overrides):
        payload = {
            "mat_khau_hien_tai": self.current_password,
            "mat_khau_moi": self.new_password,
            "xac_nhan_mat_khau": self.new_password,
        }
        payload.update(overrides)
        return self.client.post(reverse("doi_mat_khau_user"), payload)

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(reverse("doi_mat_khau_user"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("dang_nhap"), response.url)

    def test_field_errors_cover_current_password_validators_confirmation_and_same_password(self):
        self.client.force_login(self.user)
        cases = (
            ({"mat_khau_hien_tai": "wrong"}, "mat_khau_hien_tai"),
            ({"mat_khau_moi": self.user.username, "xac_nhan_mat_khau": self.user.username}, "mat_khau_moi"),
            ({"xac_nhan_mat_khau": "different-password"}, "xac_nhan_mat_khau"),
            ({"mat_khau_moi": self.current_password, "xac_nhan_mat_khau": self.current_password}, "mat_khau_moi"),
        )
        for overrides, field in cases:
            with self.subTest(field=field):
                response = self._post(**overrides)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, f'id="{field.replace("_", "-")}-error"', html=False)
                self.assertNotContains(response, f'value="{self.current_password}"', html=False)

    def test_success_keeps_current_session_changes_credentials_and_writes_secret_free_audit(self):
        self.client.force_login(self.user)
        response = self._post()
        self.assertRedirects(response, reverse("tai_khoan"), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)
        self.assertIsNone(authenticate(username=self.user.username, password=self.current_password))
        self.assertIsNotNone(authenticate(username=self.user.username, password=self.new_password))

        audit = NhatKyThaoTac.objects.get(
            nguoi_thuc_hien=self.user,
            tieu_de="Đổi mật khẩu tài khoản",
        )
        self.assertEqual((audit.module, audit.doi_tuong, audit.doi_tuong_id), ("Tai khoan", "User", self.user.pk))
        serialized = " ".join((audit.noi_dung, str(audit.du_lieu_cu), str(audit.du_lieu_moi)))
        self.assertNotIn(self.current_password, serialized)
        self.assertNotIn(self.new_password, serialized)

    def test_admin_uses_the_same_django_validator_policy(self):
        admin = User.objects.create_user("password-change-admin", password=self.current_password, is_staff=True)
        self.client.force_login(admin)
        response = self.client.post(
            reverse("doi_mat_khau"),
            {
                "mat_khau_hien_tai": self.current_password,
                "mat_khau_moi": admin.username,
                "xac_nhan_mat_khau": admin.username,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="mat-khau-moi-error"', html=False)
