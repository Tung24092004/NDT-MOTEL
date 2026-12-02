from decimal import Decimal

from django.test import SimpleTestCase

from core.templatetags.bo_loc import nghin_dong


class MoneyDisplay02Tests(SimpleTestCase):
    def test_nghin_dong_keeps_raw_value_conversion_explicit(self):
        self.assertEqual(nghin_dong(2_700_000), "2.700")
        self.assertEqual(nghin_dong(5_641), "5,641")
        self.assertEqual(nghin_dong(476), "0,476")
        self.assertEqual(nghin_dong(Decimal("15")), "0,015")

    def test_invoice_payment_template_keeps_qr_amount_raw_vnd(self):
        with open("templates/core/thanh_toan_hoa_don_cua_toi.html", encoding="utf-8") as template:
            content = template.read()
        self.assertIn('{{ hoa_don.con_no|vnd }} VNĐ', content)
        self.assertIn("Số tiền chuyển khoản (đồng)", content)

    def test_invoice_cost_tables_declare_unit_once(self):
        for template_name in (
            "templates/core/chi_tiet_hoa_don.html",
            "templates/core/chi_tiet_hoa_don_cua_toi.html",
        ):
            with open(template_name, encoding="utf-8") as template:
                content = template.read()
            self.assertIn("Đơn vị: nghìn đồng", content)
            self.assertNotIn("|nghin_dong }} nghìn đồng</td>", content)
            self.assertNotIn("|nghin_dong }} nghìn đồng</strong></div>", content)

    def test_bulk_invoice_preview_uses_thousand_display_but_keeps_raw_data(self):
        with open("templates/core/chot_chi_so_dien_hang_loat.html", encoding="utf-8") as template:
            content = template.read()
        with open("static/js/bulk_meter_close_post_p6.js", encoding="utf-8") as script:
            javascript = script.read()
        self.assertIn("Tổng thanh toán (nghìn đồng)", content)
        self.assertIn('data-estimated-total="{% if item.co_the_chot %}{{ item.tong_phi_co_dinh }}', content)
        self.assertIn("formatVnd(selectedTotal / 1000)", javascript)

