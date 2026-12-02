"""Focused schema-contract coverage for deposit confirmation sources."""
from datetime import timedelta
from importlib import import_module

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase
from django.utils import timezone

from core.dich_vu.tien_coc import confirm_deposit, report_paid
from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture


migration = import_module("core.migrations.0057_deposit_confirmation_source")


class _Values:
    def __init__(self, value):
        self.value = value

    def values_list(self, *_fields, **_kwargs):
        return self

    def first(self):
        return self.value


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def iterator(self):
        return iter(self.rows)


class _Manager:
    def __init__(self, rows, missing_pk=None):
        self.rows = rows
        self.missing_pk = missing_pk

    def filter(self, **kwargs):
        if kwargs.get("trang_thai") == "da_xac_nhan" and "thoi_diem_admin_xac_nhan__isnull" in kwargs:
            return _Values(self.missing_pk)
        return _Query([row for row in self.rows if row.trang_thai == kwargs.get("trang_thai")])


class _DepositModel:
    def __init__(self, rows, missing_pk=None):
        self.objects = _Manager(rows, missing_pk)


class _Apps:
    def __init__(self, rows=(), missing_pk=None):
        self.model = _DepositModel(rows, missing_pk)

    def get_model(self, app_label, model_name):
        assert (app_label, model_name) == ("core", "ThanhToanCocDatPhong")
        return self.model


class _LegacyDeposit:
    def __init__(self, timestamp):
        self.trang_thai = "da_xac_nhan"
        self.thoi_diem_admin_xac_nhan = timestamp
        self.nguon_xac_nhan = ""
        self.thoi_diem_xac_nhan = None
        self.update_fields = None

    def save(self, *, update_fields):
        self.update_fields = update_fields


class DepositConfirmationSourceMigrationTests(SimpleTestCase):
    def test_backfill_preserves_existing_admin_timestamp(self):
        timestamp = timezone.now() - timedelta(days=1)
        payment = _LegacyDeposit(timestamp)
        migration.backfill_legacy_confirmation_source(_Apps([payment]), None)
        self.assertEqual(payment.nguon_xac_nhan, "admin_manual")
        self.assertEqual(payment.thoi_diem_xac_nhan, timestamp)
        self.assertEqual(payment.update_fields, ["nguon_xac_nhan", "thoi_diem_xac_nhan"])

    def test_backfill_refuses_ambiguous_legacy_confirmation(self):
        with self.assertRaisesRegex(RuntimeError, "Cannot safely backfill"):
            migration.validate_legacy_confirmations(_Apps(missing_pk=17), None)


class DepositConfirmationSourceModelTests(Phase5BookingFixture):
    def test_manual_confirmation_sets_neutral_source_and_timestamp(self):
        booking, payment = self.new_booking()
        report_paid(actor=self.user, payment_id=payment.pk)
        from core.models import ChungTuThanhToan
        ChungTuThanhToan.objects.create(
            giao_dich_coc=payment, nguoi_tai_len=self.user,
            anh="payment_evidence/schema-manual.png", mime_type="image/png",
            ma_doi_chieu=payment.ma_tham_chieu,
        )
        confirm_deposit(
            actor=self.admin, payment_id=payment.pk, actual_amount=payment.so_tien,
            actual_received_at=timezone.now(), confirmed_bank_reference="SCHEMA-MANUAL-1",
        )
        payment.refresh_from_db()
        self.assertEqual(payment.nguon_xac_nhan, "admin_manual")
        self.assertEqual(payment.thoi_diem_xac_nhan, payment.thoi_diem_admin_xac_nhan)
        self.assertEqual(payment.nguoi_xac_nhan, self.admin)

    def test_ocr_policy_shape_needs_no_admin_or_receiver_bank_facts(self):
        _booking, payment = self.new_booking()
        payment.trang_thai = "da_xac_nhan"
        payment.nguon_xac_nhan = "ocr_policy"
        payment.thoi_diem_xac_nhan = timezone.now()
        payment.save()
        payment.refresh_from_db()
        self.assertIsNone(payment.thoi_diem_admin_xac_nhan)
        self.assertIsNone(payment.nguoi_xac_nhan)
        self.assertEqual(payment.ma_giao_dich_ngan_hang_xac_nhan, "")

    def test_unconfirmed_payment_cannot_claim_a_confirmation_source(self):
        _booking, payment = self.new_booking()
        payment.nguon_xac_nhan = "ocr_policy"
        payment.thoi_diem_xac_nhan = timezone.now()
        with self.assertRaises(ValidationError):
            payment.save()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                type(payment).objects.filter(pk=payment.pk).update(
                    nguon_xac_nhan="ocr_policy",
                    thoi_diem_xac_nhan=timezone.now(),
                )

    def test_refunded_confirmed_payment_retains_its_acceptance_provenance(self):
        _booking, payment = self.new_booking()
        payment.trang_thai = "da_xac_nhan"
        payment.nguon_xac_nhan = "ocr_policy"
        payment.thoi_diem_xac_nhan = timezone.now()
        payment.save()
        payment.trang_thai = "da_hoan_tien"
        payment.save()
        payment.refresh_from_db()
        self.assertEqual(payment.nguon_xac_nhan, "ocr_policy")
        self.assertIsNotNone(payment.thoi_diem_xac_nhan)
