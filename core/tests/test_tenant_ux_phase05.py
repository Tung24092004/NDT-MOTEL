"""Tenant IA and presentation contracts for Phase 05."""

from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import reverse

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture


class TenantNavigationContractTests(SimpleTestCase):
    def test_navigation_uses_the_canonical_tenant_domains(self):
        source = (Path(settings.BASE_DIR) / "templates/core/tenant_base.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("tenant_breadcrumb.html", source)
        self.assertIn("css/tenant/components.css", source)
        self.assertIn("js/tenant.js", source)

        self.assertNotIn("Tài khoản &amp; đặt phòng", source)
        self.assertNotIn("Ở ghép của tôi", source)
        self.assertNotIn("Smart Room", source)

    def test_dashboard_uses_overview_identity_and_distinct_sharing_wording(self):
        dashboard = (Path(settings.BASE_DIR) / "templates/core/tai_khoan.html").read_text(
            encoding="utf-8"
        )
        sharing = (Path(settings.BASE_DIR) / "templates/core/yeu_cau_ghep_cua_toi.html").read_text(
            encoding="utf-8"
        )

        self.assertIn('<header class="account-hub__heading">', dashboard)
        self.assertIn("<h1>Tài khoản</h1>", dashboard)
        self.assertNotIn("Tài khoản &amp; đặt phòng", dashboard)
        for route_name in ("dat_phong_cua_toi", "hop_dong_cua_toi", "hoa_don_cua_toi"):
            self.assertIn(f'href="{{% url \'{route_name}\' %}}"', dashboard)
        self.assertIn("yeu_cau_ghep", sharing)


class TenantPrimaryHomesRenderTests(BusinessFixture):
    def test_tenant_primary_homes_remain_available(self):
        self.client.force_login(self.user)
        for route_name in (
            "tai_khoan",
            "dat_phong_cua_toi",
            "hop_dong_cua_toi",
            "hoa_don_cua_toi",
            "yeu_cau_sua_chua_cua_toi",
            "yeu_cau_ghep_cua_toi",
            "thong_bao_cua_toi",
            "quyen_va_lich_su_ra_vao_cua_toi",
            "cap_nhat_thong_tin",
            "doi_mat_khau_user",
        ):
            with self.subTest(route_name=route_name):
                self.assertEqual(self.client.get(reverse(route_name)).status_code, 200)

    def test_tenant_dashboard_and_access_page_render_canonical_foundation(self):
        self.client.force_login(self.user)
        dashboard = self.client.get(reverse("tai_khoan"))
        access = self.client.get(reverse("quyen_va_lich_su_ra_vao_cua_toi"))

        self.assertEqual(dashboard.status_code, 200)
        self.assertEqual(access.status_code, 200)
        self.assertIn("/static/css/foundation/p5.css", dashboard.content.decode())
        self.assertEqual(dashboard.content.decode().count("<h1>Tài khoản</h1>"), 1)
        self.assertIn("Face ID", access.content.decode())
