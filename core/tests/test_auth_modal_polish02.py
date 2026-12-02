"""AUTH-POLISH-02 contracts for failed public modal authentication."""

from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import CoSo, Phong


class AuthModalPolish02Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("modal-user", password="Correct-pass-6202")
        co_so = CoSo.objects.create(ten_co_so="Cơ sở modal")
        self.phong = Phong.objects.create(
            co_so=co_so,
            so_phong="M6202",
            gia_thue=Decimal("3000000"),
            dien_tich=Decimal("24"),
        )
        self.return_to = reverse("chi_tiet_phong", args=[self.phong.pk])
        self.booking_next = (
            f"{reverse('dat_phong', args=[self.phong.pk])}"
            "?ngay_nhan_phong=2030-01-15&so_thang_thue=3"
        )

    def test_failed_modal_login_returns_to_context_with_safe_next_and_error(self):
        response = self.client.post(
            reverse("dang_nhap"),
            {
                "auth_modal": "1",
                "return_to": self.return_to,
                "next": self.booking_next,
                "username": self.user.username,
                "password": "wrong-password",
            },
        )
        self.assertRedirects(response, self.return_to, fetch_redirect_response=False)

        response = self.client.get(self.return_to)
        self.assertContains(response, 'data-auth-initial-mode="login"', html=False)
        self.assertContains(response, "Tên đăng nhập hoặc mật khẩu không đúng.")
        self.assertContains(response, "ngay_nhan_phong=2030-01-15", html=False)
        self.assertContains(response, "so_thang_thue=3", html=False)
        self.assertContains(response, self.user.username)
        self.assertNotContains(response, "wrong-password")

    def test_failed_modal_register_preserves_non_sensitive_fields_and_next(self):
        payload = {
            "auth_modal": "1",
            "return_to": self.return_to,
            "next": self.booking_next,
            "username": "modal-register",
            "password": "new-password",
            "password_confirm": "different-password",
            "ho_ten": "Modal registration",
            "so_dien_thoai": "0900006202",
            "email": "modal-register@example.com",
            "cccd": "000000006202",
        }
        response = self.client.post(reverse("dang_ky"), payload)
        self.assertRedirects(response, self.return_to, fetch_redirect_response=False)

        response = self.client.get(self.return_to)
        self.assertContains(response, 'data-auth-initial-mode="register"', html=False)
        self.assertContains(response, '"password_confirm"', html=False)
        self.assertContains(response, payload["username"])
        self.assertContains(response, payload["ho_ten"])
        self.assertContains(response, "ngay_nhan_phong=2030-01-15", html=False)
        self.assertContains(response, "so_thang_thue=3", html=False)
        self.assertNotContains(response, f'value="{payload["password"]}"', html=False)
        self.assertNotContains(response, f'value="{payload["password_confirm"]}"', html=False)

    def test_unsafe_modal_return_uses_existing_direct_fallback(self):
        response = self.client.post(
            reverse("dang_nhap"),
            {
                "auth_modal": "1",
                "return_to": "https://outside.example/",
                "next": self.booking_next,
                "username": self.user.username,
                "password": "wrong-password",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/dang_nhap.html")
