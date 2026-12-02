from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import RequestFactory
from django.urls import resolve, reverse

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.views_smart_room import tenant_smart_room_permissions


class TenantSmartRoomPermissionsTests(BusinessFixture):
    @property
    def url(self):
        return reverse("tenant_smart_room_permissions")

    def render_context(self, user):
        request = RequestFactory().get(self.url)
        request.user = user
        captured = {}

        def capture_render(request, template, context):
            captured["template"] = template
            captured["context"] = context
            return HttpResponse("permissions")

        with patch("core.views_smart_room.render", side_effect=capture_render):
            response = tenant_smart_room_permissions(request)
        return response, captured

    def test_route_is_get_only_and_resolves_to_tenant_permission_page(self):
        self.assertEqual(resolve(self.url).func, tenant_smart_room_permissions)
        self.assertEqual(self.url, "/tai-khoan/smart-room/quyen-ra-vao/")

    def test_anonymous_and_admin_are_redirected(self):
        request = RequestFactory().get(self.url)
        request.user = AnonymousUser()
        self.assertRedirects(
            tenant_smart_room_permissions(request),
            reverse("dang_nhap"), fetch_redirect_response=False,
        )
        response, captured = self.render_context(self.admin)
        self.assertRedirects(response, reverse("dashboard_admin"), fetch_redirect_response=False)
        self.assertEqual(captured, {})

    def test_only_the_tenants_effective_permission_is_supplied(self):
        self.tenant.trang_thai_luu_tru = "dang_o"
        self.tenant.save(update_fields=["trang_thai_luu_tru"])
        contract = self.contract()
        own_right = self.permission(hop_dong=contract)
        self.permission(
            nguoi_thue=self.other,
            hop_dong=contract,
            ngay_bat_dau=self.today + timedelta(days=1),
        )

        response, captured = self.render_context(self.user)
        status = captured["context"]["tenant_smart"]
        self.assertEqual(response.status_code, 200)
        self.assertEqual(captured["template"], "core/tenant_smart_room_permissions.html")
        self.assertTrue(status["effective"])
        self.assertEqual([right.pk for right in status["effective_rights"]], [own_right.pk])

    def test_no_permission_and_stored_ineligible_permission_remain_distinct(self):
        _, empty = self.render_context(self.user)
        self.assertFalse(empty["context"]["tenant_smart"]["effective"])
        self.assertIsNone(empty["context"]["tenant_smart"]["right"])

        contract = self.contract()
        stored = self.permission(
            hop_dong=contract,
            ngay_bat_dau=self.today + timedelta(days=1),
        )
        _, ineligible = self.render_context(self.user)
        status = ineligible["context"]["tenant_smart"]
        self.assertFalse(status["effective"])
        self.assertEqual(status["right"], stored)
        self.assertFalse(status["evaluation"].du_dieu_kien)

    def test_multiple_effective_permissions_are_retained(self):
        self.tenant.trang_thai_luu_tru = "dang_o"
        self.tenant.save(update_fields=["trang_thai_luu_tru"])
        contract = self.contract()
        first = self.permission(hop_dong=contract)
        second = self.permission(hop_dong=contract, nguon_cap="thu_cong")

        _, captured = self.render_context(self.user)
        self.assertEqual(
            {right.pk for right in captured["context"]["tenant_smart"]["effective_rights"]},
            {first.pk, second.pk},
        )

    def test_template_reuses_permission_component_without_face_or_history_controls(self):
        root = Path(settings.BASE_DIR)
        template = (root / "templates/core/tenant_smart_room_permissions.html").read_text(encoding="utf-8")
        component = (root / "templates/core/partials/tenant_permission_status.html").read_text(encoding="utf-8")
        overview = (root / "templates/core/tenant_smart_room_overview.html").read_text(encoding="utf-8")
        base = (root / "templates/core/base.html").read_text(encoding="utf-8")
        self.assertIn("tenant_permission_status.html", template)
        self.assertIn("permission_workspace", component)
        self.assertIn("tenant-permission-workspace", component)
        self.assertIn("Trang chủ", template)
        self.assertIn("Smart Room", template)
        self.assertNotIn("Face ID", template)
        self.assertNotIn("Lịch sử ra vào", template)
        self.assertNotIn('method="post"', component.lower())
        self.assertNotIn("ma_the", component)
        self.assertIn("tenant_smart_room_permissions", overview)
        self.assertIn("tenant_smart_room_permissions", base)
        flyout = base.split('data-panel-id="tenant-smart"', 1)[1].split('</section>', 1)[0]
        self.assertIn('<strong>Quyền ra vào</strong>', flyout)
        self.assertNotIn('<strong>Tổng quan</strong>', flyout)
        self.assertNotIn('<strong>Ra vào &amp; Face ID</strong>', flyout)
        self.assertEqual(
            reverse("quyen_va_lich_su_ra_vao_cua_toi"),
            "/tai-khoan/quyen-va-lich-su-ra-vao/",
        )
