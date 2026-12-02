import re
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import (
    DatPhong,
    HopDong,
    NguoiThue,
    Phong,
    YeuCauSuaChua,
    YeuCauTraPhong,
)
from core.views_quan_tri import dashboard_admin, quan_ly_dat_phong


class AdminDashboardP6GTests(BusinessFixture):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.superuser = User.objects.create_superuser("p6g-superuser", password="test-only")

    def setUp(self):
        self.bookings = [
            self.booking(status, tenant=(self.tenant if index % 2 == 0 else self.other))
            for index, status in enumerate(
                ("cho_duyet", "da_duyet", "tu_choi", "da_huy", "da_duyet", "cho_duyet")
            )
        ]

    def test_role_contract(self):
        guest = self.client.get(reverse("dashboard_admin"))
        self.assertRedirects(guest, reverse("dang_nhap"), fetch_redirect_response=False)

        self.client.force_login(self.user)
        tenant = self.client.get(reverse("dashboard_admin"))
        self.assertRedirects(tenant, reverse("tai_khoan"), fetch_redirect_response=False)

        for admin in (self.admin, self.superuser):
            with self.subTest(admin=admin.username):
                self.client.force_login(admin)
                self.assertEqual(self.client.get(reverse("dashboard_admin")).status_code, 200)

    def test_template_uses_only_p5_and_the_p6g_asset(self):
        source = (
            Path(settings.BASE_DIR) / "templates" / "core" / "dashboard_admin.html"
        ).read_text(encoding="utf-8")

        self.assertEqual(source.count('class="ndt-f5 ndt-f5-page ndt-admin-dashboard"'), 1)
        self.assertIn("css/foundation/p5.css", source)
        self.assertIn("css/admin_dashboard_p6g.css", source)
        for legacy in (
            "css/foundation/tokens.css",
            "css/foundation/typography.css",
            "css/foundation/components.css",
            "css/foundation/utilities.css",
            "css/admin_dashboard.css",
        ):
            self.assertNotIn(legacy, source)
        self.assertNotIn("p5-dialog.js", source)
        self.assertNotIn("<form", source)
        self.assertNotIn("<script", source)
        self.assertNotIn("<style", source)
        self.assertNotIn("window.confirm", source)

    def test_context_metrics_latest_booking_order_and_get_non_mutation(self):
        before = {
            "rooms": list(Phong.objects.order_by("pk").values_list("pk", "trang_thai")),
            "bookings": list(DatPhong.objects.order_by("pk").values_list("pk", "trang_thai")),
            "contracts": list(HopDong.objects.order_by("pk").values_list("pk", "trang_thai")),
        }
        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard_admin"))

        expected_metrics = {
            "tong_phong": Phong.objects.count(),
            "phong_trong": Phong.objects.filter(trang_thai="trong").count(),
            "phong_da_dat": Phong.objects.filter(trang_thai="da_dat").count(),
            "phong_dang_thue": Phong.objects.filter(trang_thai="dang_thue").count(),
            "phong_bao_tri": Phong.objects.filter(trang_thai="bao_tri").count(),
            "tong_nguoi_thue": NguoiThue.objects.count(),
            "tong_dat_phong": DatPhong.objects.count(),
            "dat_phong_cho_duyet": DatPhong.objects.filter(trang_thai="cho_duyet").count(),
            "dat_phong_da_duyet": DatPhong.objects.filter(trang_thai="da_duyet").count(),
            "dat_phong_tu_choi": DatPhong.objects.filter(trang_thai="tu_choi").count(),
            "dat_phong_da_huy": DatPhong.objects.filter(trang_thai="da_huy").count(),
            "tong_hop_dong": HopDong.objects.count(),
            "hop_dong_dang_hieu_luc": HopDong.objects.filter(trang_thai="dang_hieu_luc").count(),
            "hop_dong_sap_het_han": HopDong.objects.filter(trang_thai="sap_het_han").count(),
            "hop_dong_cho_hieu_luc": HopDong.objects.filter(trang_thai="cho_hieu_luc").count(),
            "hop_dong_da_het_han": HopDong.objects.filter(trang_thai="da_het_han").count(),
        }
        for name, expected in expected_metrics.items():
            with self.subTest(metric=name):
                self.assertEqual(response.context[name], expected)

        latest_ids = list(DatPhong.objects.order_by("-id").values_list("id", flat=True)[:5])
        self.assertEqual(
            [booking.id for booking in response.context["danh_sach_dat_phong"]],
            latest_ids,
        )
        after = {
            "rooms": list(Phong.objects.order_by("pk").values_list("pk", "trang_thai")),
            "bookings": list(DatPhong.objects.order_by("pk").values_list("pk", "trang_thai")),
            "contracts": list(HopDong.objects.order_by("pk").values_list("pk", "trang_thai")),
        }
        self.assertEqual(after, before)

    def test_current_approved_counters_exclude_only_terminal_contracts(self):
        approved_without_contract = self.bookings[1]
        approved_with_active_contract = self.bookings[4]
        HopDong.objects.create(
            dat_phong=approved_with_active_contract,
            so_hop_dong=f"P6G-ACTIVE-{approved_with_active_contract.pk}",
            ngay_bat_dau=self.today,
            ngay_ket_thuc=approved_with_active_contract.ngay_tra_du_kien,
            tien_thue_thang=self.room.gia_thue,
            trang_thai="dang_hieu_luc",
        )

        terminal_bookings = []
        for status in ("da_huy", "da_het_han"):
            booking = self.booking("da_duyet", tenant=self.other)
            contract = HopDong.objects.create(
                dat_phong=booking,
                so_hop_dong=f"P6G-{status}-{booking.pk}",
                ngay_bat_dau=self.today,
                ngay_ket_thuc=booking.ngay_tra_du_kien,
                tien_thue_thang=self.room.gia_thue,
                trang_thai=status,
            )
            if status == "da_huy":
                YeuCauTraPhong.objects.create(
                    hop_dong=contract,
                    nguoi_thue=booking.nguoi_thue,
                    phong=booking.phong,
                    ngay_tra_du_kien=self.today,
                    trang_thai="da_hoan_tat",
                    tinh_trang_ban_giao="san_sang_cho_thue",
                    nguoi_xu_ly=self.admin,
                    ngay_xu_ly=timezone.now(),
                    nguon_ket_thuc="tra_phong_ban_giao",
                    ma_idempotency=f"p6g-checkout-{booking.pk}",
                )
            terminal_bookings.append(booking)

        request = RequestFactory().get("/admin/")
        request.user = self.admin
        with patch(
            "core.views_quan_tri.render",
            side_effect=lambda _request, _template, context: context,
        ):
            dashboard = dashboard_admin(request)
            booking_management = quan_ly_dat_phong(request)

        self.assertEqual(dashboard["dat_phong_da_duyet"], 2)
        self.assertEqual(booking_management["da_duyet"], 2)
        self.assertTrue(DatPhong.objects.filter(pk=approved_without_contract.pk).exists())
        self.assertTrue(DatPhong.objects.filter(pk=approved_with_active_contract.pk).exists())
        historical_ids = {booking.pk for booking in booking_management["dat_phong"]}
        for booking in terminal_bookings:
            self.assertTrue(DatPhong.objects.filter(pk=booking.pk, trang_thai="da_duyet").exists())
            self.assertIn(booking.pk, historical_ids)

    def test_real_links_display_labels_and_semantic_statuses(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard_admin"))
        self.assertContains(response, f'href="{reverse("quan_ly_phong")}"', html=False)
        self.assertNotContains(response, "Việc cần theo dõi")
        for booking in DatPhong.objects.order_by("-id")[:5]:
            self.assertContains(response, reverse("chi_tiet_dat_phong", args=[booking.pk]))
            self.assertContains(response, booking.get_trang_thai_display())
        for raw in (">cho_duyet<", ">da_duyet<", ">tu_choi<", ">da_huy<"):
            self.assertNotContains(response, raw)
        self.assertContains(response, "ndt-f5-badge--success")
        self.assertContains(response, "ndt-f5-badge--pending")
        self.assertContains(response, "ndt-f5-badge--danger")

    def test_action_queue_shows_only_actionable_records_and_canonical_links(self):
        pending_booking = self.bookings[0]
        repair = YeuCauSuaChua.objects.create(
            nguoi_thue=self.tenant, phong=self.room, tieu_de="Rò nước", noi_dung="Cần kiểm tra",
            loai_su_co="nuoc", trang_thai="moi",
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard_admin"))
        queue = response.context["action_queue"]
        self.assertTrue(any(item["url"] == reverse("chi_tiet_dat_phong", args=[pending_booking.pk]) for item in queue))
        self.assertTrue(any(item["url"] == reverse("chi_tiet_sua_chua", args=[repair.pk]) for item in queue))
        self.assertContains(response, reverse("chi_tiet_dat_phong", args=[pending_booking.pk]))
        self.assertContains(response, reverse("chi_tiet_sua_chua", args=[repair.pk]))
        self.assertContains(response, "Xét duyệt")
        self.assertContains(response, "Tiếp nhận")

        DatPhong.objects.filter(trang_thai="cho_duyet").update(trang_thai="da_huy")
        repair.trang_thai = "hoan_thanh"; repair.save(update_fields=["trang_thai"])
        response = self.client.get(reverse("dashboard_admin"))
        self.assertEqual(response.context["action_queue"], [])
        self.assertContains(response, "Không có việc đang chờ xử lý")
        self.assertContains(response, "Các nghiệp vụ hiện tại đã được xử lý.")

    def test_action_queue_uses_explicit_business_ctas(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard_admin"))
        queue = response.context["action_queue"]
        self.assertTrue(queue)
        self.assertTrue(all(item.get("action_label") for item in queue))
        self.assertContains(response, "Xét duyệt")

    def test_action_queue_includes_pending_checkout_with_canonical_link(self):
        booking = self.bookings[4]
        contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong=f"P6G-CHECKOUT-{booking.pk}",
            ngay_bat_dau=self.today,
            ngay_ket_thuc=booking.ngay_tra_du_kien,
            tien_thue_thang=self.room.gia_thue,
            trang_thai="dang_hieu_luc",
        )
        checkout = YeuCauTraPhong.objects.create(
            hop_dong=contract,
            nguoi_thue=booking.nguoi_thue,
            phong=booking.phong,
            ngay_tra_du_kien=self.today,
            ma_idempotency=f"p6g-pending-checkout-{booking.pk}",
        )
        request = RequestFactory().get("/admin/")
        request.user = self.admin

        with patch(
            "core.views_quan_tri.render",
            side_effect=lambda _request, _template, context: context,
        ):
            dashboard = dashboard_admin(request)

        item = next(
            entry for entry in dashboard["action_queue"]
            if entry["url"] == reverse(
                "chi_tiet_yeu_cau_tra_phong",
                args=[checkout.pk],
            )
        )
        self.assertEqual(item["action_label"], "Xác nhận bàn giao")
        self.assertEqual(item["status"], "Chờ xác nhận")

    def test_dashboard_keeps_approved_lower_two_column_composition(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard_admin"))
        self.assertEqual(len(response.context["room_status_distribution"]), 4)
        self.assertEqual(sum(item["count"] for item in response.context["room_status_distribution"]), Phong.objects.count())
        self.assertContains(response, "ndt-admin-dashboard__lower-grid")
        self.assertContains(response, "ndt-admin-dashboard__donut")
        self.assertContains(response, "Đặt phòng gần nhất")

    def test_booking_cells_have_mobile_labels_and_empty_state_is_real(self):
        source = (
            Path(settings.BASE_DIR) / "templates" / "core" / "dashboard_admin.html"
        ).read_text(encoding="utf-8")
        body = source.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
        self.assertEqual(body.count("<td"), body.count("data-label="))

        DatPhong.objects.all().delete()
        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboard_admin"))
        self.assertContains(response, 'class="ndt-f5-empty"', html=False)
        self.assertContains(response, "Chưa có dữ liệu đặt phòng")
        self.assertNotContains(response, "data-booking-id")

    def test_module_css_is_scoped_and_does_not_duplicate_foundation(self):
        css = (
            Path(settings.BASE_DIR) / "static" / "css" / "admin_dashboard_p6g.css"
        ).read_text(encoding="utf-8")
        selector_headers = re.findall(r"(?m)^\s*([^@}\n][^{\n]*)\{", css)
        selectors = []
        for header in selector_headers:
            selectors.extend(part.strip() for part in header.split(","))
        self.assertTrue(selectors)
        self.assertEqual(
            [selector for selector in selectors if not selector.startswith(".ndt-f5.ndt-admin-dashboard")],
            [],
        )
        self.assertNotIn("!important", css)
        self.assertNotRegex(
            css,
            r"(?m)^\.ndt-f5-(?:button|table|badge)\s*\{",
        )
