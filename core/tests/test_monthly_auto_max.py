"""No-database unit checks for the automatic monthly invoice boundary."""
from contextlib import nullcontext
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from core.dich_vu import dong_bo_hoa_don_thang as monthly


def sample_invoice(**overrides):
    owner = Obj(pk=9, ho_ten="Test owner")
    fields = dict(
        pk=20, hop_dong_id=3, nguoi_chiu_trach_nhiem_id=9, nguoi_chiu_trach_nhiem=owner,
        nam=2026, thang=11, trang_thai="draft", ngay_phat_hanh=None, ngay_thanh_toan=None,
        phuong_thuc="", ma_giao_dich="", nguoi_xac_nhan_id=None, ghi_chu="",
        tien_phong=Decimal(4900), tien_dien=Decimal(400), chi_so_dien_cu=None,
        chi_so_dien_moi=None, don_gia_dien=Decimal(4), nguon_dien="mo_phong_demo",
        kwh_tinh_tien=Decimal(100), tien_nuoc=Decimal(15), so_nguoi_tinh_nuoc=1,
        don_gia_nuoc=Decimal(15), tien_dich_vu=Decimal(250), phi_khac=Decimal(0),
        chi_tiet_phi="Lập hóa đơn tiền phòng 01/11/2026-30/11/2026 (30/30 ngày)",
        han_thanh_toan=date(2026, 12, 5), ngay_cap_nhat=datetime(2026, 11, 22, tzinfo=timezone.utc),
        tong_tien=Decimal(5565), save=Mock(),
    )
    fields.update(overrides)
    return Obj(**fields)


def sample_contract():
    return Obj(pk=3, so_hop_dong="HD-TEST", dat_phong=Obj(phong=Obj(
        so_phong="PTEST", co_so=Obj(ten_co_so="Test facility"),
    )))


def values_from(invoice, **changes):
    values = {field: getattr(invoice, field) for field in monthly.PLAN_FIELDS}
    values.update(phi_khac=invoice.phi_khac, chi_tiet_phi=invoice.chi_tiet_phi)
    values.update(changes)
    return values


class MonthlyAutoMaxTests(SimpleTestCase):
    databases = set()

    def test_legacy_drafts_and_manual_edits_are_blocked(self):
        monthly._check_draft_shape(sample_invoice())
        for overrides in (
            {"nguon_dien": "legacy", "tien_dien": Decimal(200000)},
            {"so_nguoi_tinh_nuoc": None}, {"ghi_chu": "manual"},
            {"phi_khac": Decimal(1)}, {"ma_giao_dich": "ABC"},
            {"ngay_thanh_toan": datetime.now(timezone.utc)},
            {"trang_thai": "chua_thanh_toan"}, {"chi_tiet_phi": "Hóa đơn cuối"},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValidationError):
                monthly._check_draft_shape(sample_invoice(**overrides))

    def test_financial_relationship_guard_includes_all_seven_relations(self):
        relations = []
        for name in sorted(monthly.FINANCIAL_RELATIONS):
            model = Mock()
            model._base_manager.filter.return_value.exists.return_value = False
            relations.append(Obj(name=name, auto_created=True, concrete=False, one_to_many=True,
                                 one_to_one=False, related_model=model, field=Obj(attname="hoa_don_id")))
        with patch.object(monthly.HoaDon._meta, "get_fields", return_value=relations):
            monthly._check_no_financial_links(sample_invoice())
            for relation in relations:
                with self.subTest(relation=relation.name):
                    relation.related_model._base_manager.filter.return_value.exists.return_value = True
                    with self.assertRaises(ValidationError):
                        monthly._check_no_financial_links(sample_invoice())
                    relation.related_model._base_manager.filter.return_value.exists.return_value = False

    def test_missing_relationship_metadata_fails_closed(self):
        with patch.object(monthly.HoaDon._meta, "get_fields", return_value=[]):
            with self.assertRaises(ValidationError):
                monthly._check_no_financial_links(sample_invoice())

    def test_preview_never_saves_stale_draft(self):
        invoice = sample_invoice()
        with patch.object(monthly, "_build_values", return_value=(values_from(invoice, tien_nuoc=Decimal(60), so_nguoi_tinh_nuoc=4), invoice.nguoi_chiu_trach_nhiem)), patch.object(monthly, "_audit") as audit:
            row = monthly._evaluate(sample_contract(), [invoice], Obj(pk=1), 2026, 11, False)
        self.assertEqual(row.status, "stale")
        invoice.save.assert_not_called()
        audit.assert_not_called()
        self.assertEqual(invoice.tien_nuoc, Decimal(15))

    def test_sync_updates_only_changed_fields_and_preserves_id(self):
        invoice = sample_invoice()
        with patch.object(monthly, "_build_values", return_value=(values_from(invoice, tien_nuoc=Decimal(60), so_nguoi_tinh_nuoc=4), invoice.nguoi_chiu_trach_nhiem)), patch.object(monthly, "_audit") as audit:
            row = monthly._evaluate(sample_contract(), [invoice], Obj(pk=1), 2026, 11, True)
        self.assertEqual((row.status, invoice.pk, invoice.tien_nuoc, invoice.so_nguoi_tinh_nuoc), ("updated", 20, Decimal(60), 4))
        self.assertEqual(set(invoice.save.call_args.kwargs["update_fields"]), {"tien_nuoc", "so_nguoi_tinh_nuoc", "ngay_cap_nhat"})
        self.assertEqual(audit.call_args.args[2]["tien_nuoc"], "15")

    def test_idempotent_unchanged_draft(self):
        invoice = sample_invoice()
        with patch.object(monthly, "_build_values", return_value=(values_from(invoice), invoice.nguoi_chiu_trach_nhiem)), patch.object(monthly, "_audit") as audit:
            row = monthly._evaluate(sample_contract(), [invoice], Obj(pk=1), 2026, 11, True)
        self.assertEqual(row.status, "ready")
        invoice.save.assert_not_called()
        audit.assert_not_called()

    def test_issued_invoice_is_never_recalculated(self):
        invoice = sample_invoice(trang_thai="da_thanh_toan", ngay_phat_hanh=datetime.now(timezone.utc))
        with patch.object(monthly, "_build_values") as calculation:
            row = monthly._evaluate(sample_contract(), [invoice], Obj(pk=1), 2026, 11, True)
        self.assertEqual(row.status, "issued")
        calculation.assert_not_called()
        invoice.save.assert_not_called()

    def test_create_only_after_apply(self):
        invoice = sample_invoice()
        actor = Obj(pk=1)
        with patch.object(monthly, "_build_values", return_value=(values_from(invoice), invoice.nguoi_chiu_trach_nhiem)), patch.object(monthly.HoaDon.objects, "create", return_value=invoice) as create, patch.object(monthly, "_audit") as audit:
            preview = monthly._evaluate(sample_contract(), [], actor, 2026, 11, False)
            self.assertEqual(preview.status, "missing")
            create.assert_not_called()
            result = monthly._evaluate(sample_contract(), [], actor, 2026, 11, True)
            self.assertEqual(result.status, "created")
            self.assertEqual(create.call_args.kwargs["trang_thai"], "draft")
            self.assertEqual(create.call_args.kwargs["tien_dien"], Decimal(400))
            audit.assert_called_once()

    def test_manual_publication_requires_current_fingerprint(self):
        invoice = sample_invoice()
        fingerprint = monthly.snapshot_fingerprint(invoice)
        monthly._check_web_fingerprint(invoice, fingerprint)
        with self.assertRaises(ValidationError):
            monthly._check_web_fingerprint(invoice, "")
        invoice.tien_nuoc = Decimal(60)
        with self.assertRaises(ValidationError):
            monthly._check_web_fingerprint(invoice, fingerprint)

    def test_legacy_rent_only_path_remains_compatible(self):
        invoice = sample_invoice(nguon_dien="legacy", tien_dien=Decimal(0), tien_nuoc=Decimal(0),
                                 tien_dich_vu=Decimal(0), don_gia_dien=None, kwh_tinh_tien=None,
                                 so_nguoi_tinh_nuoc=None, don_gia_nuoc=None)
        self.assertTrue(monthly._rent_only_legacy(invoice))
        with patch.object(monthly, "_check_no_financial_links") as guard:
            monthly.validate_monthly_snapshot_for_publication(invoice)
            guard.assert_called_once_with(invoice)
        monthly._check_web_fingerprint(invoice, "")
        invoice.tien_dien = Decimal(200000)
        with self.assertRaises(ValidationError):
            monthly.validate_monthly_snapshot_for_publication(invoice)

    def test_changed_plan_cannot_publish(self):
        invoice = sample_invoice(hop_dong=sample_contract())
        with patch.object(monthly, "_load_invoices", return_value=[invoice]), patch.object(monthly, "_build_values", return_value=(values_from(invoice, tien_nuoc=Decimal(60)), invoice.nguoi_chiu_trach_nhiem)):
            with self.assertRaises(ValidationError):
                monthly.validate_monthly_snapshot_for_publication(invoice)

    def test_signed_review_scoped_to_actor_and_period(self):
        actor = Obj(pk=1)
        row = monthly._make_row(sample_contract(), "ready", invoice=sample_invoice())
        with patch.object(monthly.billing, "require_admin"), patch.object(monthly, "period_from_text", return_value=(2026, 11)):
            token = monthly.make_review_token(actor, "2026-11", None, [row])
            with self.assertRaises(ValidationError):
                monthly.publish_reviewed_month(actor=Obj(pk=2), period="2026-11", facility_id=None, token=token)
            with self.assertRaises(ValidationError):
                monthly.publish_reviewed_month(actor=actor, period="2026-11", facility_id=1, token=token)
            with self.assertRaises(ValidationError):
                monthly.publish_reviewed_month(actor=actor, period="2026-11", facility_id=None, token=token + "X")

    def test_one_stale_review_does_not_block_another_ready_review(self):
        actor = Obj(pk=1)
        a, b = sample_invoice(pk=20), sample_invoice(pk=21)
        entries = [monthly._make_row(sample_contract(), "ready", invoice=i) for i in (a, b)]
        a.tien_nuoc = Decimal(60)
        with patch.object(monthly.billing, "require_admin"), patch.object(monthly, "period_from_text", return_value=(2026, 11)), patch.object(monthly.transaction, "atomic", side_effect=lambda: nullcontext()), patch.object(monthly.HoaDon.objects, "values_list") as get_id, patch.object(monthly, "_load_contract", return_value=sample_contract()), patch.object(monthly, "_load_invoices", return_value=[a, b]), patch.object(monthly, "validate_monthly_snapshot_for_publication"), patch.object(monthly.billing, "publish_invoice_draft", return_value=(b, True)) as publish:
            get_id.return_value.get.return_value = 3
            token = monthly.make_review_token(actor, "2026-11", None, entries)
            sent, skipped = monthly.publish_reviewed_month(actor=actor, period="2026-11", facility_id=None, token=token)
        self.assertEqual(sent, 1)
        self.assertEqual(skipped[0][0], 20)
        publish.assert_called_once_with(actor=actor, invoice_id=21)

    def test_prior_unissued_period_blocks_new_automatic_draft(self):
        contract = Obj(ngay_bat_dau=date(2026, 10, 1))
        with patch.object(monthly.billing, "_cac_ky_truoc_ngay_ban_giao", return_value=[date(2026, 10, 1)]):
            with self.assertRaises(ValidationError):
                monthly._check_previous_periods(contract, 2026, 11, [])
            with self.assertRaises(ValidationError):
                monthly._check_previous_periods(contract, 2026, 11, [sample_invoice(thang=10)])
            monthly._check_previous_periods(contract, 2026, 11, [sample_invoice(thang=10, trang_thai="chua_thanh_toan", ngay_phat_hanh=datetime.now(timezone.utc))])

    def test_real_meter_not_invented_for_new_draft(self):
        with patch.object(monthly, "_check_monthly_contract", return_value=Obj(che_do_dien="cong_to_that")), patch.object(monthly, "_check_previous_periods"), patch.object(monthly.billing, "lap_ke_hoach_hoa_don_thang") as plan:
            with self.assertRaises(ValidationError):
                monthly._build_values(sample_contract(), 2026, 11, [], None)
            plan.assert_not_called()

    def test_demo_policy_remains_four_and_deterministic(self):
        from core.dich_vu.hoa_don import lap_ke_hoach_tien_dien, DON_GIA_DIEN_MO_PHONG
        self.assertEqual(DON_GIA_DIEN_MO_PHONG, Decimal(4))
        room = Obj(pk=100, che_do_dien="mo_phong_demo")
        args = dict(room=room, year=2026, month=11, coverage_days=30, period_days=30)
        first = lap_ke_hoach_tien_dien(**args)
        second = lap_ke_hoach_tien_dien(**args)
        self.assertEqual(first, second)
        self.assertEqual(first.don_gia_dien, Decimal(4))
        self.assertEqual(first.tien_dien, first.kwh_tinh_tien * Decimal(4))
        self.assertIsNone(first.chi_so_dien_moi)
