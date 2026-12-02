from datetime import date
from types import SimpleNamespace as Obj
from unittest.mock import patch
from django.test import SimpleTestCase
from core.dich_vu import dong_bo_hoa_don_thang as monthly


class MonthlyHistoryV4Tests(SimpleTestCase):
    databases = set()

    def test_missing_and_ambiguous_periods_are_distinct(self):
        legacy = Obj(pk=10, nam=2026, thang=9)
        with patch.object(monthly.billing, "_cac_ky_truoc_ngay_ban_giao", return_value=[date(2026,m,1) for m in (8,9,10)]), patch.object(monthly, "_period_invoice_recorded", return_value=False):
            rows = monthly.history_review(Obj(), 2026, 11, [legacy])
        self.assertEqual([(r[0],r[1]) for r in rows], [("08/2026",None),("09/2026",10),("10/2026",None)])
        self.assertIn("chưa xác định", rows[0][2])

    def test_recognized_period_not_flagged(self):
        with patch.object(monthly.billing, "_cac_ky_truoc_ngay_ban_giao", return_value=[date(2026,10,1)]), patch.object(monthly, "_period_invoice_recorded", return_value=True):
            self.assertEqual(monthly.history_review(Obj(),2026,11,[Obj(pk=1,nam=2026,thang=10)]), ())

    def test_legacy_and_future_records_preserved(self):
        draft=Obj(pk=20,nam=2026,thang=11,trang_thai="draft",nguon_dien="legacy")
        future=Obj(pk=22,nam=2027,thang=1,trang_thai="da_thanh_toan")
        before=(vars(draft).copy(),vars(future).copy())
        with patch.object(monthly.billing, "_cac_ky_truoc_ngay_ban_giao", return_value=[]):
            rows=monthly.history_review(Obj(),2026,11,[future,draft])
        self.assertEqual([r[1] for r in rows],[20,22])
        self.assertEqual((vars(draft),vars(future)),before)
