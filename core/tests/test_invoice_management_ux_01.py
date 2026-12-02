from datetime import date
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import reverse

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import HoaDon


class InvoiceManagementNavigationSourceTests(SimpleTestCase):
    def test_utility_links_are_real_segmented_navigation(self):
        template = (Path(settings.BASE_DIR) / "templates/core/quan_ly_hoa_don.html").read_text(encoding="utf-8")
        css = (Path(settings.BASE_DIR) / "static/css/invoice_management_p6d.css").read_text(encoding="utf-8")
        for route in ("bao_cao_cong_no", "bao_cao_doanh_thu", "doi_soat_ngoai_le_thanh_toan"):
            self.assertIn("{% url '" + route + "' %}", template)
        self.assertIn('aria-label="Điều hướng tài chính hóa đơn"', template)
        self.assertIn("invoice-pagination", template)
        self.assertIn("background: var(--ndt-f5-surface-muted)", css)
        self.assertNotIn("border-left: 1px solid var(--ndt-f5-line)", css)


class InvoiceManagementPaginationTests(BusinessFixture):
    def setUp(self):
        super().setUp()
        self.contract_obj = self.contract()
        self.invoices = []
        for index in range(16):
            invoice = HoaDon.objects.create(
                hop_dong=self.contract_obj,
                thang=(index % 12) + 1,
                nam=2025 + (index // 12),
                tien_phong=1000 + index,
                han_thanh_toan=date(2026, 12, 5),
                trang_thai="chua_thanh_toan" if index < 12 else "da_thanh_toan",
            )
            self.invoices.append(invoice)
        self.client.force_login(self.admin)

    def test_paginate_ten_then_six_without_duplicates(self):
        first = self.client.get(reverse("quan_ly_hoa_don"))
        second = self.client.get(reverse("quan_ly_hoa_don"), {"page": 2})

        self.assertEqual(first.context["page_obj"].paginator.per_page, 10)
        self.assertEqual(first.context["page_obj"].paginator.count, 16)
        self.assertEqual(len(first.context["hoa_don"]), 10)
        self.assertEqual(len(second.context["hoa_don"]), 6)
        first_ids = {item.pk for item in first.context["hoa_don"]}
        second_ids = {item.pk for item in second.context["hoa_don"]}
        self.assertFalse(first_ids & second_ids)
        self.assertEqual(first_ids | second_ids, {item.pk for item in self.invoices})
        self.assertContains(first, "Hiển thị 1–10 trong 16 hóa đơn")
        self.assertContains(second, "Hiển thị 11–16 trong 16 hóa đơn")

    def test_filter_is_preserved_between_pages_and_new_filter_starts_at_one(self):
        first = self.client.get(reverse("quan_ly_hoa_don"), {"trang_thai": "chua_thanh_toan"})
        second = self.client.get(reverse("quan_ly_hoa_don"), {"trang_thai": "chua_thanh_toan", "page": 2})
        reset = self.client.get(reverse("quan_ly_hoa_don"), {"q": self.tenant.ho_ten})

        self.assertEqual(first.context["page_obj"].paginator.count, 12)
        self.assertEqual(first.context["page_obj"].number, 1)
        self.assertEqual(second.context["page_obj"].number, 2)
        self.assertEqual(len(second.context["hoa_don"]), 2)
        self.assertIn("trang_thai=chua_thanh_toan", second.context["pagination_query"])
        self.assertEqual(reset.context["page_obj"].number, 1)

    def test_invalid_page_safely_returns_first_page(self):
        response = self.client.get(reverse("quan_ly_hoa_don"), {"page": "invalid"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].number, 1)
