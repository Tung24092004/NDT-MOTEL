"""Safe financial handover guard: isolated tests, no test DB required."""
import inspect
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from django.core.exceptions import ValidationError
from core.dich_vu import tra_phong


class PrimaryHandoverDebtGuardTests(unittest.TestCase):
    def invoice(self, month, debt):
        return SimpleNamespace(nam=2026, thang=month, con_no=Decimal(str(debt)))

    def check(self, invoices, *, today=date(2026, 11, 22)):
        with patch.object(tra_phong, '_eligible_invoice_queryset', return_value=invoices):
            return tra_phong._validate_prior_debt_before_primary_handover(
                object(), object(), today=today,
            )

    def test_previous_month_unpaid_blocks_transfer(self):
        with self.assertRaises(ValidationError) as cm:
            self.check([self.invoice(10, 1500)])
        self.assertIn('10/2026', str(cm.exception))

    def test_previous_month_paid_permits_transfer(self):
        self.assertIsNone(self.check([self.invoice(10, 0)]))

    def test_current_final_invoice_does_not_block_established_handover(self):
        self.assertIsNone(self.check([self.invoice(11, 800)]))

    def test_multi_month_prior_debts_are_reported(self):
        with self.assertRaises(ValidationError) as cm:
            self.check([self.invoice(8, 150), self.invoice(10, 250)])
        self.assertIn('08/2026', str(cm.exception))
        self.assertIn('10/2026', str(cm.exception))

    def test_guard_is_wired_before_successor_deposit_transfer(self):
        src = inspect.getsource(tra_phong._handover_primary_tenant)
        self.assertLess(src.index('_validate_prior_debt_before_primary_handover'),
                        src.index('ChuyenGiaoNguoiThueChinh.objects.create'))
