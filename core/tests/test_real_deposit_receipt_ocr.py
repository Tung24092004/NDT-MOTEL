from django.test import SimpleTestCase

from core.dich_vu.ocr_chung_tu_thanh_toan import (
    ReceiptFacts,
    _facts_from_text,
    _merge_facts,
    matches_expected_payment_reference,
    normalize_payment_reference,
)


class RealDepositReceiptOcrTests(SimpleTestCase):
    def test_momo_5100_receipt_without_ocr_currency_glyph(self):
        facts = _facts_from_text("""
            Giao dich thanh cong Chia se
            5.100
            Khong tinh vao chi tieu
            20:20 - 21/11/2026 - Ma giao dich: #158052825807
            Tu
            Nghiem Dinh Tung
            "COC P405 TEE7MSEE01"
            Toi
            NGHIEM DINH TUNG
            Techcombank - 19075135295011
            Giao dich duoc xu ly chi trong 1,6 giay
            Gop 5d/luot quet QR ngan hang
            46.832.956/300.000.000d
        """)
        self.assertTrue(facts.completed)
        self.assertEqual(facts.amount, 5100)
        self.assertEqual(facts.payment_reference, "COC P405 TEE7MSEE01")
        self.assertEqual(facts.transaction_reference, "158052825807")

    def test_momo_primary_amount_formats_and_real_mismatch(self):
        for displayed, expected in (
            ("5.100đ", 5100),
            ("5.100 VNĐ", 5100),
            ("5,100 VND", 5100),
            ("5100", 5100),
            ("5.200đ", 5200),
        ):
            with self.subTest(displayed=displayed):
                facts = _facts_from_text(
                    "GIAO DICH THANH CONG\n"
                    f"{displayed}\n"
                    "TIN NHAN: COC P405 TEE7MSEE01\n"
                    "MA GIAO DICH: 158052825807\n"
                )
                self.assertEqual(facts.amount, expected)

    def test_vietnamese_success_receipt_extracts_policy_facts(self):
        facts = _facts_from_text("""
            Ket qua giao dich
            Giao dich thanh ceng
            4.900d
            Thdi gian giao dich 00:01 - 29/10/2026
            Ma tham chi�u 6302MOMOM2YAGIJE
            Ma giao dich 153990763421
            Lieu da tdi 5.000.000d?
        """)
        self.assertTrue(facts.completed)
        self.assertEqual(facts.amount, 4900)
        self.assertEqual(facts.payment_reference, "6302MOMOM2YAGIJE")
        self.assertEqual(facts.transaction_reference, "153990763421")

    def test_momo_message_label_and_harmless_reference_formatting_are_preserved(self):
        facts = _facts_from_text("""
            Giao dich thanh cong
            4.900d
            Tin nhan ndt ym7x-jww604
            Ma giao dich 154127227302
        """)
        self.assertTrue(facts.completed)
        self.assertEqual(facts.amount, 4900)
        self.assertEqual(normalize_payment_reference(facts.payment_reference), "NDTYM7XJWW604")
        self.assertEqual(facts.transaction_reference, "154127227302")

    def test_different_reference_is_not_a_normalization_match(self):
        self.assertNotEqual(
            normalize_payment_reference("NDT YM7XJWW605"),
            normalize_payment_reference("NDT YM7XJWW604"),
        )

    def test_momo_zero_read_as_letter_o_matches_only_the_expected_reference(self):
        facts = _facts_from_text("""
            Chi tiet giao dich
            Trang thai Thanh cong
            Ma giao dich 157514493189
            So tien 3.400d
            Tin nhan NDT ZWA83YPNO2
        """)
        self.assertEqual(facts.amount, 3400)
        self.assertEqual(facts.transaction_reference, "157514493189")
        self.assertTrue(
            matches_expected_payment_reference(
                facts.payment_reference, "NDT ZWA83YPN02",
            )
        )
        self.assertFalse(
            matches_expected_payment_reference(
                facts.payment_reference, "NDT ZWA83YPN03",
            )
        )

    def test_reference_recovery_is_bounded_and_directional(self):
        self.assertFalse(matches_expected_payment_reference("NDT ABCDOI", "NDT ABCD01"))
        self.assertFalse(matches_expected_payment_reference("NDT ABCD0", "NDT ABCDO"))

    def test_shared_parser_still_extracts_invoice_receipt(self):
        reference = "THANH TOAN HOA DON NDT MOTEL PHONG P205 12 2026 HD21"
        facts = _facts_from_text(
            "GIAO DICH THANH CONG\n"
            "SO TIEN: 10.000 VND\n"
            f"NOI DUNG: {reference}\n"
            "MA GIAO DICH: TXN-2026-0021\n"
        )
        self.assertTrue(facts.completed)
        self.assertEqual(facts.amount, 10000)
        self.assertEqual(facts.payment_reference, reference)
        self.assertEqual(facts.transaction_reference, "TXN-2026-0021")

    def test_supplemental_read_fills_missing_fact_but_fails_closed_on_conflict(self):
        primary = ReceiptFacts(3400, "NDT ZWA83YPNO2", None, True)
        supplemental = ReceiptFacts(3400, "NDT-ZWA83YPNO2", "157514493189", True)
        merged = _merge_facts(primary, supplemental)
        self.assertEqual(merged.transaction_reference, "157514493189")
        self.assertEqual(merged.payment_reference, primary.payment_reference)

        conflicting = _merge_facts(
            primary,
            ReceiptFacts(3500, "NDT OTHER", "157514493189", True),
        )
        self.assertIsNone(conflicting.amount)
        self.assertIsNone(conflicting.payment_reference)
