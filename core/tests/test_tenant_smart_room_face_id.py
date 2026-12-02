from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import RequestFactory
from django.urls import resolve, reverse

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile
from core.views_smart_room import tenant_smart_room_face_id


class TenantSmartRoomFaceIdEntryTests(BusinessFixture):
    @property
    def url(self):
        return reverse("tenant_smart_room_face_id")

    def request(self, user):
        request = RequestFactory().get(self.url)
        request.user = user
        return request

    def test_stable_route_is_tenant_get_entry(self):
        self.assertEqual(resolve(self.url).func, tenant_smart_room_face_id)
        self.assertEqual(self.url, "/tai-khoan/smart-room/face-id/")

    def test_anonymous_and_admin_are_redirected(self):
        self.assertRedirects(
            tenant_smart_room_face_id(self.request(AnonymousUser())),
            reverse("dang_nhap"), fetch_redirect_response=False,
        )
        self.assertRedirects(
            tenant_smart_room_face_id(self.request(self.admin)),
            reverse("quan_ly_face_profile"), fetch_redirect_response=False,
        )

    def test_eligible_tenant_creates_only_own_profile_and_opens_it(self):
        self.tenant.trang_thai_luu_tru = "dang_o"
        self.tenant.save(update_fields=["trang_thai_luu_tru"])
        self.contract()

        response = tenant_smart_room_face_id(self.request(self.user))
        profile = FaceProfile.objects.get(nguoi_thue=self.tenant)
        self.assertRedirects(
            response, reverse("chi_tiet_face_profile", args=[profile.pk]),
            fetch_redirect_response=False,
        )
        self.assertFalse(FaceProfile.objects.filter(nguoi_thue=self.other).exists())

    def test_ineligible_tenant_receives_unavailable_state_without_profile(self):
        captured = {}

        def capture_render(request, template, context):
            captured["template"] = template
            captured["context"] = context
            return HttpResponse("unavailable")

        with patch("core.views_smart_room.render", side_effect=capture_render):
            response = tenant_smart_room_face_id(self.request(self.user))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(captured["template"], "core/face_id_unavailable.html")
        self.assertFalse(FaceProfile.objects.filter(nguoi_thue=self.tenant).exists())

    def test_tenant_templates_keep_camera_consent_and_no_admin_actions(self):
        with open("templates/core/tenant_face_detail.html", encoding="utf-8") as detail_file:
            detail = detail_file.read()
        with open("templates/core/face_id_unavailable.html", encoding="utf-8") as unavailable_file:
            unavailable = unavailable_file.read()
        with open("templates/core/base.html", encoding="utf-8") as base_file:
            base = base_file.read()
        self.assertIn("data-camera-toggle-mode", detail)
        self.assertIn("data-face-consent", detail)
        self.assertIn("face_id_dang_ky", detail)
        self.assertNotIn("tenant-face-detail__breadcrumb", detail)
        self.assertNotIn("tenant-face-unavailable__breadcrumb", unavailable)
        self.assertIn("Smart Room", detail)
        self.assertIn("Chưa thể thiết lập Face ID", unavailable)
        self.assertIn("Trạng thái hiện tại", unavailable)
        self.assertNotIn("quan_ly_face_profile", detail)
        flyout = base.split('data-panel-id="tenant-smart"', 1)[1].split('</section>', 1)[0]
        self.assertIn('<strong>Face ID</strong>', flyout)
        self.assertIn("tenant_smart_room_face_id", flyout)
