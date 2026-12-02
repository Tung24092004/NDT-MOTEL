from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse


class GuestSidebarTests(TestCase):
    def test_guest_sidebar_links_only_to_available_public_destinations(self):
        response = self.client.get(reverse("home"))

        self.assertContains(response, '<span class="ndt-side-label">Tìm phòng</span>')
        self.assertNotContains(response, 'data-panel="public-discovery"')
        self.assertContains(response, 'href="%s"' % reverse("danh_sach_phong"))
        self.assertContains(response, 'href="%s"' % reverse("huong_dan_thue_phong"))
        self.assertContains(response, 'href="%s"' % reverse("trung_tam_tro_giup"))
        self.assertNotContains(response, 'trang_thai=trong')
        self.assertNotContains(response, 'ndt-public-nav-group')
        self.assertNotContains(response, 'ndt-public-nav-links')
        self.assertContains(response, 'data-auth-mode="login"')
        self.assertContains(response, 'data-auth-mode="register"')

    def test_room_list_marks_discovery_and_its_room_link_active(self):
        response = self.client.get(reverse("danh_sach_phong"))

        self.assertContains(response, 'ndt-side-link is-active')

    def test_authenticated_user_sidebar_adds_search_before_booking_tools(self):
        user = User.objects.create_user("sidebar-room-search")
        self.client.force_login(user)

        response = self.client.get(
            reverse("danh_sach_phong"),
            {"loai_phong": "phong_tieu_chuan"},
        )
        html = response.content.decode()

        self.assertContains(response, '<span class="ndt-side-label">Tìm phòng</span>')
        self.assertContains(response, 'href="%s"' % reverse("danh_sach_phong"))
        self.assertContains(response, 'ndt-side-link is-active')
        self.assertContains(response, 'data-panel="tenant-booking"')
        self.assertContains(response, '<span class="ndt-side-label">Thuê phòng</span>')
        self.assertLess(
            html.index('<span class="ndt-side-label">Tìm phòng</span>'),
            html.index('data-panel="tenant-booking"'),
        )

        admin = User.objects.create_user("sidebar-admin", is_staff=True)
        self.client.force_login(admin)
        admin_response = self.client.get(reverse("home"))
        self.assertNotContains(
            admin_response,
            '<span class="ndt-side-label">Tìm phòng</span>',
        )
