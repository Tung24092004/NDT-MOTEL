"""Focused monthly-billing issue and carry-forward UX regressions."""
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse

from core.dich_vu.hoa_don import create_invoice_draft, publish_invoice_drafts
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import HoaDon, ThongBao


class MonthlyBillingIssueCompletionTests(BusinessFixture):
    def contract(self):
        return super().contract(
            start=self.today.replace(day=1), end=self.today + timedelta(days=95)
        )

    def draft(self, contract, month=None):
        month = month or self.today.month
        year = self.today.year
        return create_invoice_draft(
            actor=self.admin, contract_id=contract.pk, year=year, month=month
        )

    def test_batch_issue_is_idempotent_and_records_issue_date(self):
        contract = self.contract()
        draft = self.draft(contract)
        invoices = publish_invoice_drafts(actor=self.admin, invoice_ids=[draft.pk])
        self.assertEqual([item.pk for item in invoices], [draft.pk])
        draft.refresh_from_db()
        self.assertEqual(draft.trang_thai, "chua_thanh_toan")
        self.assertIsNotNone(draft.ngay_phat_hanh)
        notice = ThongBao.objects.get(ma_tham_chieu=f"INVOICE:{draft.pk}:PUBLISHED")
        self.assertEqual(notice.nguoi_thue_id, self.tenant.pk)
        self.assertEqual(notice.url_lien_ket, f"/hoa-don-cua-toi/{draft.pk}/")
        with self.assertRaises(ValidationError):
            publish_invoice_drafts(actor=self.admin, invoice_ids=[draft.pk])
        self.assertEqual(ThongBao.objects.filter(ma_tham_chieu=f"INVOICE:{draft.pk}:PUBLISHED").count(), 1)

    def test_duplicate_contract_period_is_not_created(self):
        contract = self.contract()
        self.draft(contract)
        with self.assertRaises(ValidationError):
            self.draft(contract)
        self.assertEqual(HoaDon.objects.filter(hop_dong=contract).count(), 1)

    def test_unissued_draft_stays_hidden_from_tenant_payment(self):
        contract = self.contract()
        draft = self.draft(contract)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("chi_tiet_hoa_don_cua_toi", args=[draft.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("thanh_toan_hoa_don_cua_toi", args=[draft.pk])).status_code, 404)
        self.assertFalse(ThongBao.objects.filter(nguoi_thue=self.tenant).exists())

    def test_carry_forward_ui_offers_only_same_tenant_payable_invoices(self):
        contract = self.contract()
        source = HoaDon.objects.create(
            hop_dong=contract, thang=self.today.month, nam=self.today.year,
            tien_phong=Decimal("2500000"), han_thanh_toan=self.today,
            trang_thai="chua_thanh_toan",
        )
        target = HoaDon.objects.create(
            hop_dong=contract, thang=(self.today.month % 12) + 1,
            nam=self.today.year + (self.today.month == 12), tien_phong=Decimal("2500000"),
            han_thanh_toan=self.today + timedelta(days=31), trang_thai="chua_thanh_toan",
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse("chi_tiet_hoa_don", args=[source.pk]))
        self.assertIn(target, response.context["carry_forward_candidates"])
        self.assertNotContains(response, 'name="hoa_don_nhan_id" inputmode="numeric"')
