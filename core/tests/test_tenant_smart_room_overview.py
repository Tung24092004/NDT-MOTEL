from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import RequestFactory
from django.urls import reverse, resolve
from django.utils import timezone

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import LichSuRaVao
from core.views_smart_room import tenant_smart_room_overview


class TenantSmartRoomOverviewTests(BusinessFixture):
    @property
    def url(self):
        return reverse("tenant_smart_room_overview")

    def render_context(self, user):
        request = RequestFactory().get(self.url)
        request.user = user
        captured = {}

        def capture_render(request, template, context):
            captured["template"] = template
            captured["context"] = context
            return HttpResponse("overview")

        with patch("core.views_smart_room.render", side_effect=capture_render):
            response = tenant_smart_room_overview(request)
        return response, captured

    def test_route_is_get_only_and_resolves_to_tenant_overview(self):
        self.assertEqual(resolve(self.url).func, tenant_smart_room_overview)
        self.assertEqual(self.url, "/tai-khoan/smart-room/")

    def test_anonymous_and_admin_are_redirected(self):
        anonymous_request = RequestFactory().get(self.url)
        anonymous_request.user = AnonymousUser()
        anonymous = tenant_smart_room_overview(anonymous_request)
        self.assertRedirects(anonymous, reverse("dang_nhap"), fetch_redirect_response=False)

        admin_response, captured = self.render_context(self.admin)
        self.assertRedirects(admin_response, reverse("dashboard_admin"), fetch_redirect_response=False)
        self.assertEqual(captured, {})

    def test_summary_is_tenant_scoped_and_uses_effective_permission(self):
        self.tenant.trang_thai_luu_tru = "dang_o"
        self.tenant.save(update_fields=["trang_thai_luu_tru"])
        contract = self.contract()
        effective_right = self.permission(hop_dong=contract)
        LichSuRaVao.objects.create(
            phong=self.room, nguoi_thue=self.tenant, loai_su_kien="vao",
            nguon="camera", ket_qua="cho_phep", thoi_diem=timezone.now(),
        )
        LichSuRaVao.objects.create(
            phong=self.room, nguoi_thue=self.other, loai_su_kien="ra",
            nguon="camera", ket_qua="tu_choi", thoi_diem=timezone.now(),
        )

        response, captured = self.render_context(self.user)
        context = captured["context"]
        self.assertEqual(response.status_code, 200)
        self.assertEqual(captured["template"], "core/tenant_smart_room_overview.html")
        self.assertEqual(context["nguoi_thue"], self.tenant)
        self.assertTrue(context["tenant_smart"]["effective"])
        self.assertEqual(context["tenant_smart"]["right"], effective_right)
        self.assertEqual(context["tong_lich_su"], 1)

    def test_stored_permission_without_current_effect_is_not_presented_as_effective(self):
        self.tenant.trang_thai_luu_tru = "dang_o"
        self.tenant.save(update_fields=["trang_thai_luu_tru"])
        contract = self.contract()
        right = self.permission(
            hop_dong=contract,
            ngay_bat_dau=self.today + timedelta(days=1),
        )

        _, captured = self.render_context(self.user)
        status = captured["context"]["tenant_smart"]
        self.assertFalse(status["effective"])
        self.assertEqual(status["right"], right)
        self.assertFalse(status["evaluation"].du_dieu_kien)

    def test_overview_template_is_summary_only_and_legacy_route_remains(self):
        with open("templates/core/tenant_smart_room_overview.html", encoding="utf-8") as template_file:
            template = template_file.read()
        self.assertIn("Tổng quan Smart Room", template)
        self.assertIn("Quyền ra vào", template)
        self.assertIn("Face ID", template)
        self.assertIn("Lịch sử ra vào", template)
        self.assertIn("tenant_smart_room_permissions", template)
        self.assertEqual(template.count("<a "), 1)
        self.assertNotIn("Admin", template)
        self.assertEqual(
            reverse("quyen_va_lich_su_ra_vao_cua_toi"),
            "/tai-khoan/quyen-va-lich-su-ra-vao/",
        )
