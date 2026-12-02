import re
from pathlib import Path

from django.conf import settings
from django.test import Client, SimpleTestCase
from django.urls import reverse

from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture
from core.models import ThongBao


TEMPLATES = (
    "quan_ly_thong_bao.html",
    "tao_thong_bao.html",
    "chi_tiet_thong_bao.html",
    "thong_bao_admin.html",
    "chi_tiet_thong_bao_admin.html",
    "thong_bao_cua_toi.html",
    "chi_tiet_thong_bao_cua_toi.html",
)


class NotificationManagementP6FSourceTests(SimpleTestCase):
    def setUp(self):
        self.template_root = Path(settings.BASE_DIR) / "templates" / "core"
        self.sources = {
            name: (self.template_root / name).read_text(encoding="utf-8")
            for name in TEMPLATES
        }
        self.css = (
            Path(settings.BASE_DIR) / "static" / "css" / "notification_management_p6f.css"
        ).read_text(encoding="utf-8")
        self.js = (
            Path(settings.BASE_DIR) / "static" / "js" / "notification_management_p6f.js"
        ).read_text(encoding="utf-8")

    def test_all_seven_screens_opt_in_to_p5_and_p6f_namespace(self):
        self.assertEqual(len(self.sources), 7)
        redesigned_feeds = {"thong_bao_admin.html", "thong_bao_cua_toi.html"}
        for name, source in self.sources.items():
            self.assertIn("css/foundation/p5.css", source)
            self.assertIn("css/notification_management_p6f.css", source)
            if name in redesigned_feeds:
                self.assertIn("core/partials/notification_feed.html", source)
            else:
                self.assertIn("ndt-f5 ndt-f5-page ndt-notification-management", source)
            self.assertNotIn("css/notification.css", source)
            self.assertNotIn("ndt-foundation", source)

    def test_module_assets_are_not_loaded_by_shared_bases(self):
        for name in ("base.html", "tenant_base.html"):
            source = (self.template_root / name).read_text(encoding="utf-8")
            self.assertNotIn("notification_management_p6f.css", source)
            self.assertNotIn("notification_management_p6f.js", source)

    def test_filter_and_form_payload_contracts_are_preserved(self):
        source = self.sources["quan_ly_thong_bao.html"]
        for field in ('name="q"', 'name="loai"', 'name="muc_do"', 'name="da_doc"'):
            self.assertIn(field, source)

        feed = (self.template_root / "partials" / "notification_feed.html").read_text(encoding="utf-8")
        self.assertIn("Tất cả", feed)
        self.assertIn("Chưa đọc", feed)
        self.assertIn("data-notification-open-url", (self.template_root / "partials" / "notification_feed_item.html").read_text(encoding="utf-8"))

        create = self.sources["tao_thong_bao.html"]
        for field in ('name="nguoi_thue"', 'name="tieu_de"', 'name="noi_dung"', 'name="loai"', 'name="muc_do"'):
            self.assertIn(field, create)
        detail = self.sources["chi_tiet_thong_bao.html"]
        for action in ("cap_nhat", "da_doc", "chua_doc", "xoa"):
            self.assertIn(f'value="{action}"', detail)

    def test_delete_uses_accessible_p5_dialog_and_request_submit(self):
        detail = self.sources["chi_tiet_thong_bao.html"]
        self.assertIn("data-notification-confirm", detail)
        self.assertIn("core/foundation/p5_dialog_root.html", detail)
        self.assertIn("js/foundation/p5-dialog.js", detail)
        self.assertNotIn("onsubmit=", detail)
        self.assertNotIn("confirm(", detail)
        self.assertIn("window.NDTFoundationDialog.confirm", self.js)
        self.assertIn("form.requestSubmit", self.js)
        self.assertIn("event.submitter", self.js)
        self.assertNotIn("window.confirm", self.js)

    def test_p6f_css_is_namespaced_and_has_no_important(self):
        selector_headers = re.findall(r"(?m)^\s*([^@}\n][^{\n]*)\{", self.css)
        selectors = []
        for header in selector_headers:
            selectors.extend(part.strip() for part in header.split(","))
        unscoped = [selector for selector in selectors if not selector.startswith(".ndt-f5.ndt-notification-management")]
        self.assertEqual(unscoped, [])
        self.assertNotIn("!important", self.css)

    def test_semantic_badges_are_shared_by_admin_and_tenant(self):
        status = (self.template_root / "partials" / "notification_status_badge.html").read_text(encoding="utf-8")
        priority = (self.template_root / "partials" / "notification_priority_badge.html").read_text(encoding="utf-8")
        self.assertIn("ndt-f5-badge--success", status)
        self.assertIn("ndt-f5-badge--pending", status)
        self.assertIn("ndt-f5-badge--danger", priority)
        self.assertIn("ndt-f5-badge--warning", priority)

    def test_admin_list_uses_shared_breadcrumb_css_clamp_and_pagination(self):
        source = self.sources["quan_ly_thong_bao.html"]
        self.assertNotIn("notification-center__breadcrumb", source)
        self.assertNotIn("truncatechars:160", source)
        self.assertIn("-webkit-line-clamp: 2", source)
        self.assertIn("page_obj.paginator.page_range", source)
        self.assertIn("pagination_query", source)
        for route_name in ("thong_bao_admin", "tao_thong_bao", "chi_tiet_thong_bao"):
            self.assertIn(f"url '{route_name}'", source)

    def test_admin_inbox_uses_shared_clickable_feed(self):
        source = self.sources["thong_bao_admin.html"]
        self.assertNotIn('class="ndt-f5-breadcrumb"', source)
        self.assertNotIn("truncatechars:180", source)
        self.assertIn("core/partials/notification_feed.html", source)
        feed = (self.template_root / "partials" / "notification_feed.html").read_text(encoding="utf-8")
        item = (self.template_root / "partials" / "notification_feed_item.html").read_text(encoding="utf-8")
        self.assertIn("page_obj.paginator.page_range", feed)
        self.assertIn("url 'chi_tiet_thong_bao_admin'", item)
        self.assertIn("url 'mo_thong_bao'", item)

    def test_admin_detail_uses_teal_surface_shared_breadcrumb_and_back_link(self):
        source = self.sources["chi_tiet_thong_bao_admin.html"]
        self.assertNotIn('class="ndt-f5-breadcrumb"', source)
        self.assertIn("#075a60", source)
        self.assertIn("#08747a", source)
        self.assertIn("#f2f6f5", source)
        self.assertIn("url 'thong_bao_admin'", source)
        self.assertIn("url 'doc_thong_bao_admin'", source)
        self.assertIn("url_lien_ket_hop_le", source)
        self.assertIn(
            "thong_bao.noi_dung|sua_loi_tieng_viet|linebreaksbr",
            source,
        )


class NotificationManagementP6FRequestTests(Phase5BookingFixture):
    def setUp(self):
        super().setUp()
        self.tenant_notice = ThongBao.objects.create(
            nguoi_thue=self.tenant,
            tieu_de="Bao tri P6F",
            noi_dung="Thong bao thuoc dung nguoi thue.",
            loai="bao_tri",
            muc_do="quan_trong",
        )
        self.foreign_notice = ThongBao.objects.create(
            nguoi_thue=self.other,
            tieu_de="Thong bao ben ngoai",
            noi_dung="Khong duoc hien thi.",
            loai="he_thong",
        )
        self.admin_notice = ThongBao.objects.create(
            nguoi_nhan_user=self.admin,
            tieu_de="Admin P6F",
            noi_dung="Thong bao inbox admin.",
            loai="he_thong",
        )

    def _create_pagination_notices(self, amount=23):
        return ThongBao.objects.bulk_create([
            ThongBao(
                nguoi_thue=self.tenant,
                tieu_de=f"Page notice {index:02d}",
                noi_dung=f"Pagination content {index:02d}",
                loai="he_thong",
                muc_do="binh_thuong",
            )
            for index in range(amount)
        ])

    def _create_admin_pagination_notices(self, amount=17):
        return ThongBao.objects.bulk_create([
            ThongBao(
                nguoi_nhan_user=self.admin,
                tieu_de=f"Admin page notice {index:02d}",
                noi_dung=f"Admin pagination content {index:02d}",
                loai="he_thong",
                muc_do="binh_thuong",
                da_doc=index < 5,
            )
            for index in range(amount)
        ])

    def test_admin_inbox_paginates_ten_keeps_tab_counts_and_does_not_mark_read(self):
        self._create_admin_pagination_notices()
        self.client.force_login(self.admin)
        route = reverse("thong_bao_admin")
        admin_notices = ThongBao.objects.filter(nguoi_nhan_user=self.admin)
        expected_ids = list(
            admin_notices.order_by("-ngay_tao", "-pk").values_list("pk", flat=True)
        )
        states_before = dict(admin_notices.values_list("pk", "da_doc"))

        first_page = self.client.get(route)
        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(first_page.context["page_obj"].paginator.per_page, 10)
        self.assertEqual(first_page.context["tong_thong_bao"], 18)
        self.assertEqual(first_page.context["tong_chua_doc"], 13)
        self.assertEqual(
            [notice.pk for notice in first_page.context["thong_bao"]],
            expected_ids[:10],
        )
        self.assertContains(first_page, reverse("chi_tiet_thong_bao_admin", args=[expected_ids[0]]))

        second_page = self.client.get(route, {"page": 2})
        self.assertEqual(len(second_page.context["thong_bao"]), 8)
        self.assertEqual(
            [notice.pk for notice in second_page.context["thong_bao"]],
            expected_ids[10:],
        )

        unread_page = self.client.get(route, {"da_doc": "chua_doc"})
        self.assertEqual(unread_page.context["page_obj"].paginator.count, 13)
        self.assertEqual(unread_page.context["pagination_query"], "da_doc=chua_doc")
        self.assertContains(unread_page, "da_doc=chua_doc&amp;page=2")

        invalid_page = self.client.get(route, {"page": "invalid"})
        self.assertEqual(invalid_page.context["page_obj"].number, 1)
        last_page = self.client.get(route, {"page": 999})
        self.assertEqual(last_page.context["page_obj"].number, 2)
        self.assertEqual(states_before, dict(admin_notices.values_list("pk", "da_doc")))

    def test_admin_detail_keeps_ownership_get_read_state_and_safe_destination(self):
        detail_route = reverse("chi_tiet_thong_bao_admin", args=[self.admin_notice.pk])
        self.admin_notice.url_lien_ket = reverse("dashboard_admin")
        self.admin_notice.save(update_fields=["url_lien_ket"])

        self.client.force_login(self.admin)
        detail_response = self.client.get(detail_route)
        self.assertEqual(detail_response.status_code, 200)
        self.assertContains(detail_response, self.admin_notice.tieu_de)
        self.assertContains(detail_response, reverse("thong_bao_admin"))
        self.admin_notice.refresh_from_db()
        self.assertFalse(self.admin_notice.da_doc)

        self.assertEqual(
            self.client.get(reverse("chi_tiet_thong_bao_admin", args=[self.tenant_notice.pk])).status_code,
            404,
        )
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(detail_route), reverse("tai_khoan"))

        self.client.force_login(self.admin)
        read_response = self.client.post(
            reverse("doc_thong_bao_admin", args=[self.admin_notice.pk])
        )
        self.assertRedirects(
            read_response,
            reverse("dashboard_admin"),
            fetch_redirect_response=False,
        )
        self.admin_notice.refresh_from_db()
        self.assertTrue(self.admin_notice.da_doc)
        self.assertIsNotNone(self.admin_notice.ngay_doc)

    def test_admin_pagination_has_ten_items_stable_order_and_keeps_filters(self):
        self._create_pagination_notices()
        self.client.force_login(self.admin)
        filters = {
            "q": "Page notice",
            "loai": "he_thong",
            "muc_do": "binh_thuong",
            "da_doc": "chua_doc",
        }
        expected_ids = list(
            ThongBao.objects.filter(tieu_de__startswith="Page notice")
            .order_by("-ngay_tao", "-pk")
            .values_list("pk", flat=True)
        )

        first_page = self.client.get(reverse("quan_ly_thong_bao"), filters)
        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(first_page.context["page_obj"].paginator.per_page, 10)
        self.assertEqual(first_page.context["page_obj"].paginator.count, 23)
        self.assertEqual(
            [notice.pk for notice in first_page.context["thong_bao"]],
            expected_ids[:10],
        )

        second_page = self.client.get(
            reverse("quan_ly_thong_bao"),
            {**filters, "page": 2},
        )
        self.assertEqual(
            [notice.pk for notice in second_page.context["thong_bao"]],
            expected_ids[10:20],
        )
        self.assertEqual(
            second_page.context["pagination_query"],
            "q=Page+notice&loai=he_thong&muc_do=binh_thuong&da_doc=chua_doc",
        )
        self.assertContains(second_page, "q=Page+notice&amp;loai=he_thong&amp;muc_do=binh_thuong&amp;da_doc=chua_doc&amp;page=3")

    def test_admin_pagination_handles_invalid_and_out_of_range_pages(self):
        self._create_pagination_notices()
        self.client.force_login(self.admin)
        route = reverse("quan_ly_thong_bao")

        invalid_page = self.client.get(route, {"q": "Page notice", "page": "invalid"})
        self.assertEqual(invalid_page.status_code, 200)
        self.assertEqual(invalid_page.context["page_obj"].number, 1)

        last_page = self.client.get(route, {"q": "Page notice", "page": 999})
        self.assertEqual(last_page.status_code, 200)
        self.assertEqual(last_page.context["page_obj"].number, 3)
        self.assertEqual(len(last_page.context["thong_bao"]), 3)

    def test_tenant_pagination_keeps_filters_ownership_order_and_read_state(self):
        self._create_pagination_notices()
        self.client.force_login(self.user)
        route = reverse("thong_bao_cua_toi")
        filters = {
            "q": "Page notice",
            "loai": "he_thong",
            "muc_do": "binh_thuong",
            "da_doc": "chua_doc",
        }
        own_notices = ThongBao.objects.filter(
            nguoi_thue=self.tenant,
            tieu_de__startswith="Page notice",
        )
        expected_ids = list(
            own_notices.order_by("-ngay_tao", "-pk").values_list("pk", flat=True)
        )
        states_before = dict(own_notices.values_list("pk", "da_doc"))

        first_page = self.client.get(route, filters)
        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(first_page.context["page_obj"].paginator.per_page, 10)
        self.assertEqual(first_page.context["tong_ket_qua"], 23)
        self.assertEqual(
            [notice.pk for notice in first_page.context["thong_bao"]],
            expected_ids[:10],
        )
        self.assertContains(
            first_page,
            reverse("chi_tiet_thong_bao_cua_toi", args=[expected_ids[0]]),
        )
        self.assertNotContains(first_page, self.foreign_notice.tieu_de)

        invalid_page = self.client.get(route, {**filters, "page": "invalid"})
        self.assertEqual(invalid_page.context["page_obj"].number, 1)

        last_page = self.client.get(route, {**filters, "page": 999})
        self.assertEqual(last_page.context["page_obj"].number, 3)
        self.assertEqual(len(last_page.context["thong_bao"]), 3)
        self.assertEqual(
            last_page.context["pagination_query"],
            "q=Page+notice&loai=he_thong&muc_do=binh_thuong&da_doc=chua_doc",
        )
        self.assertEqual(states_before, dict(own_notices.values_list("pk", "da_doc")))

    def test_admin_and_tenant_filters_keep_existing_query_contract(self):
        self.client.force_login(self.admin)
        admin_response = self.client.get(reverse("quan_ly_thong_bao"), {"q": "P6F", "loai": "bao_tri", "muc_do": "quan_trong", "da_doc": "chua_doc"})
        self.assertEqual(admin_response.status_code, 200)
        self.assertContains(admin_response, self.tenant_notice.tieu_de)
        self.assertNotContains(admin_response, self.foreign_notice.tieu_de)

        self.client.force_login(self.user)
        tenant_response = self.client.get(reverse("thong_bao_cua_toi"), {"q": "P6F", "loai": "bao_tri", "muc_do": "quan_trong", "da_doc": "chua_doc"})
        self.assertEqual(tenant_response.status_code, 200)
        self.assertContains(tenant_response, self.tenant_notice.tieu_de)
        self.assertNotContains(tenant_response, self.foreign_notice.tieu_de)

    def test_tenant_detail_keeps_get_read_mutation_and_ownership(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("chi_tiet_thong_bao_cua_toi", args=[self.tenant_notice.pk]))
        self.assertEqual(response.status_code, 200)
        self.tenant_notice.refresh_from_db()
        self.assertTrue(self.tenant_notice.da_doc)
        self.assertIsNotNone(self.tenant_notice.ngay_doc)
        self.assertEqual(self.client.get(reverse("chi_tiet_thong_bao_cua_toi", args=[self.foreign_notice.pk])).status_code, 404)

    def test_supporting_get_endpoints_do_not_mutate_admin_notices(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("doc_thong_bao_admin", args=[self.admin_notice.pk]))
        self.assertEqual(response.status_code, 405)
        self.admin_notice.refresh_from_db()
        self.assertFalse(self.admin_notice.da_doc)

        response = self.client.get(reverse("xu_ly_thong_bao", args=[self.tenant_notice.pk]))
        self.assertEqual(response.status_code, 302)
        self.tenant_notice.refresh_from_db()
        self.assertFalse(self.tenant_notice.da_doc)

    def test_notification_post_endpoints_reject_missing_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        create_payload = {"nguoi_thue": self.tenant.pk, "tieu_de": "CSRF", "noi_dung": "Body", "loai": "he_thong", "muc_do": "binh_thuong"}
        self.assertEqual(client.post(reverse("tao_thong_bao"), create_payload).status_code, 403)
        self.assertEqual(client.post(reverse("xu_ly_thong_bao", args=[self.tenant_notice.pk]), {"hanh_dong": "xoa"}).status_code, 403)
        self.assertEqual(client.post(reverse("doc_thong_bao_admin", args=[self.admin_notice.pk])).status_code, 403)
        self.assertEqual(client.post(reverse("doc_tat_ca_thong_bao_admin")).status_code, 403)
        self.assertTrue(ThongBao.objects.filter(pk=self.tenant_notice.pk).exists())
        self.admin_notice.refresh_from_db()
        self.assertFalse(self.admin_notice.da_doc)
