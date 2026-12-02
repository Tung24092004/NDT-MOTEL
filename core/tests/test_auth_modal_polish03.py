"""Context contracts for AUTH-POLISH-03."""

from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import CoSo, Phong


class AuthModalPolish03Tests(TestCase):
    def setUp(self):
        facility = CoSo.objects.create(ten_co_so="Context facility")
        self.room = Phong.objects.create(
            co_so=facility,
            so_phong="CTX-203",
            gia_thue=Decimal("3000000"),
            dien_tich=Decimal("24"),
            trang_thai="trong",
        )
        self.detail_url = reverse("chi_tiet_phong", args=[self.room.pk])
        self.booking_next = reverse("dat_phong", args=[self.room.pk])

    def _modal_payload(self, **overrides):
        payload = {
            "auth_modal": "1",
            "return_to": self.detail_url,
            "next": self.booking_next,
            "auth_context": "booking",
            "auth_room": self.room.so_phong,
        }
        payload.update(overrides)
        return payload

    def test_sidebar_auth_is_generic_and_booking_cta_has_structured_room_context(self):
        home = self.client.get(reverse("home"))
        self.assertContains(home, 'data-auth-login-title', html=False)
        self.assertNotContains(home, 'data-auth-context="booking"', html=False)

        detail = self.client.get(self.detail_url)
        self.assertContains(detail, 'data-auth-context="booking"', html=False)
        self.assertContains(detail, f'data-auth-room="{self.room.so_phong}"', html=False)

    def test_booking_login_error_reopens_contextual_login_with_next(self):
        response = self.client.post(
            reverse("dang_nhap"),
            self._modal_payload(username="missing-context-user", password="wrong"),
        )
        self.assertRedirects(response, self.detail_url, fetch_redirect_response=False)
        response = self.client.get(self.detail_url)
        self.assertContains(response, 'data-auth-initial-mode="login"', html=False)
        self.assertContains(response, 'data-auth-initial-context="booking"', html=False)
        self.assertContains(response, f'data-auth-initial-room="{self.room.so_phong}"', html=False)
        self.assertContains(response, self.booking_next, html=False)

    def test_booking_register_error_reopens_contextual_register_with_next(self):
        response = self.client.post(
            reverse("dang_ky"),
            self._modal_payload(
                username="context-register",
                password="new-password",
                password_confirm="different-password",
                ho_ten="Context Register",
                so_dien_thoai="0900006203",
                email="context-register@example.com",
                cccd="000000006203",
            ),
        )
        self.assertRedirects(response, self.detail_url, fetch_redirect_response=False)
        response = self.client.get(self.detail_url)
        self.assertContains(response, 'data-auth-initial-mode="register"', html=False)
        self.assertContains(response, 'data-auth-initial-context="booking"', html=False)
        self.assertContains(response, self.booking_next, html=False)

    def test_booking_registration_success_returns_to_contextual_login_handoff(self):
        response = self.client.post(
            reverse("dang_ky"),
            self._modal_payload(
                username="context-success",
                password="R9!c2W@k8Z#",
                password_confirm="R9!c2W@k8Z#",
                ho_ten="Context Success",
                so_dien_thoai="0900006204",
                email="context-success@example.com",
                cccd="000000006204",
            ),
        )
        self.assertRedirects(response, self.detail_url, fetch_redirect_response=False)
        self.assertTrue(User.objects.filter(username="context-success").exists())
        self.assertNotIn("_auth_user_id", self.client.session)

        response = self.client.get(self.detail_url)
        self.assertContains(response, 'data-auth-initial-mode="login"', html=False)
        self.assertContains(response, 'data-auth-initial-context="booking"', html=False)
        self.assertContains(response, "Đăng nhập để tiếp tục đặt phòng.")
        self.assertContains(response, self.booking_next, html=False)
