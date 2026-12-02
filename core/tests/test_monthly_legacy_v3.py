"""No-database tests for legacy recognition and prior period protection."""
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as Obj
from unittest.mock import patch
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from core.dich_vu import dong_bo_hoa_don_thang as monthly
from core.tests.test_monthly_auto_max import sample_invoice, sample_contract


class MonthlyLegacyV3Tests(SimpleTestCase):
    databases = set()

    def paid(self, **overrides):
        data = dict(thang=10, nguon_dien="legacy", trang_thai="da_thanh_toan",
                    ngay_thanh_toan=datetime(2026, 10, 10, tzinfo=timezone.utc),
                    phuong_thuc="chuyen_khoan")
        data.update(overrides)
        return sample_invoice(**data)

    def test_paid_legacy_without_publication_date(self):
        invoice = self.paid()
        self.assertTrue(monthly._period_invoice_recorded(invoice))
        invoice.save.assert_not_called()
        self.assertIsNone(invoice.ngay_phat_hanh)

    def test_invalid_legacy_records_blocked(self):
        for overrides in ({"ngay_thanh_toan": None}, {"phuong_thuc": ""},
                          {"tong_tien": Decimal(0)}, {"nguon_dien": "mo_phong_demo"},
                          {"trang_thai": "chua_thanh_toan"}, {"trang_thai": "cho_xac_nhan"},
                          {"trang_thai": "draft"}, {"trang_thai": "huy"}):
            with self.subTest(overrides=overrides):
                self.assertFalse(monthly._period_invoice_recorded(self.paid(**overrides)))
        self.assertFalse(monthly._period_invoice_recorded(None))

    def test_issued_status_requires_known_state(self):
        for status in ("draft", "huy", "unknown"):
            self.assertFalse(monthly._period_invoice_recorded(self.paid(trang_thai=status, ngay_phat_hanh=datetime.now(timezone.utc))))
        self.assertTrue(monthly._period_invoice_recorded(self.paid(trang_thai="chua_thanh_toan", ngay_phat_hanh=datetime.now(timezone.utc))))

    def test_prior_paid_legacy_is_recognized(self):
        with patch.object(monthly.billing, "_cac_ky_truoc_ngay_ban_giao", return_value=[date(2026, 10, 1)]):
            monthly._check_previous_periods(sample_contract(), 2026, 11, [self.paid()])

    def test_reports_all_gaps_and_ambiguous_records(self):
        with patch.object(monthly.billing, "_cac_ky_truoc_ngay_ban_giao", return_value=[date(2026, m, 1) for m in (8, 9, 10)]):
            with self.assertRaises(ValidationError) as err:
                monthly._check_previous_periods(sample_contract(), 2026, 11, [self.paid(thang=9, trang_thai="chua_thanh_toan")])
        self.assertIn("08/2026, 10/2026", str(err.exception))
        self.assertIn("09/2026", str(err.exception))

    def test_current_paid_legacy_not_recalculated(self):
        invoice = self.paid(thang=11)
        with patch.object(monthly, "_build_values") as build:
            row = monthly._evaluate(sample_contract(), [invoice], Obj(pk=1), 2026, 11, True)
        self.assertEqual(row.status, "issued")
        build.assert_not_called()
        invoice.save.assert_not_called()

    def test_existing_draft_rechecks_prior_period_at_publication(self):
        contract = sample_contract()
        draft = sample_invoice(hop_dong=contract)
        with patch.object(monthly, "_load_invoices", return_value=[draft]), patch.object(monthly, "_check_monthly_contract", return_value=Obj(che_do_dien="mo_phong_demo")), patch.object(monthly.billing, "_cac_ky_truoc_ngay_ban_giao", return_value=[date(2026, 10, 1)]), patch.object(monthly.billing, "lap_ke_hoach_hoa_don_thang") as plan:
            with self.assertRaises(ValidationError):
                monthly.validate_monthly_snapshot_for_publication(draft)
        plan.assert_not_called()
        draft.save.assert_not_called()
