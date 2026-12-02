"""Focused unit coverage for the data-safe portion of migration 0044."""
from importlib import import_module

from django.test import SimpleTestCase


migration = import_module('core.migrations.0044_deposit_confirmed_bank_reference_key')


class _Deposit:
    def __init__(self, pk, raw):
        self.pk = pk
        self.ma_giao_dich_ngan_hang_xac_nhan = raw
        self.ma_giao_dich_ngan_hang_xac_nhan_chuan = 'UNTOUCHED'


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def order_by(self, *_fields):
        return self

    def iterator(self):
        return iter(self.rows)


class _Manager:
    def __init__(self, rows):
        self.rows = rows
        self.updated = None

    def all(self):
        return _Query(self.rows)

    def bulk_update(self, rows, fields):
        self.updated = (list(rows), fields)


class _DepositModel:
    def __init__(self, rows):
        self.objects = _Manager(rows)


class _Apps:
    def __init__(self, rows):
        self.model = _DepositModel(rows)

    def get_model(self, app_label, model_name):
        assert (app_label, model_name) == ('core', 'ThanhToanCocDatPhong')
        return self.model


class DepositReferenceMigrationTests(SimpleTestCase):
    def test_blank_and_whitespace_legacy_values_remain_null(self):
        rows = [_Deposit(1, None), _Deposit(2, ''), _Deposit(3, '   ')]
        migration.backfill_normalized_receiver_references(_Apps(rows), None)
        self.assertEqual([row.ma_giao_dich_ngan_hang_xac_nhan_chuan for row in rows], [None, None, None])

    def test_nonblank_legacy_values_are_trimmed_and_uppercased(self):
        rows = [_Deposit(1, '  ab-cd  ')]
        migration.backfill_normalized_receiver_references(_Apps(rows), None)
        self.assertEqual(rows[0].ma_giao_dich_ngan_hang_xac_nhan_chuan, 'AB-CD')

    def test_duplicate_normalized_legacy_values_fail_without_bulk_rewrite(self):
        rows = [_Deposit(1, 'bank-ref'), _Deposit(2, ' BANK-REF ')]
        apps = _Apps(rows)
        with self.assertRaisesRegex(RuntimeError, 'Duplicate normalized receiver bank reference'):
            migration.validate_no_duplicate_normalized_receiver_references(apps, None)
        self.assertIsNone(apps.model.objects.updated)

    def test_historical_confirmed_blanks_stay_null_without_invented_facts(self):
        rows = [_Deposit(10, ''), _Deposit(11, None)]
        migration.backfill_normalized_receiver_references(_Apps(rows), None)
        self.assertEqual([row.ma_giao_dich_ngan_hang_xac_nhan_chuan for row in rows], [None, None])
