from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import (
    ChungTuThanhToan,
    DuThuaThanhToanHoaDon,
    HoaDon,
    LichSuThanhToan,
    ThongBao,
)


def refund_evidence(name="refund.png", color="white"):
    buffer = BytesIO()
    Image.new("RGB", (2, 2), color).save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


class InvoiceReceiptLifecycleTests(BusinessFixture):
    def invoice(self, *, amount=2000000, month=None):
        contract = self.contract(start=self.today, end=self.today + timedelta(days=120))
        return HoaDon.objects.create(
            hop_dong=contract, thang=month or self.today.month, nam=self.today.year,
            tien_phong=Decimal(str(amount)), han_thanh_toan=self.today + timedelta(days=5),
            trang_thai="cho_xac_nhan", phuong_thuc="tien_mat",
        )

    def confirm(self, invoice, amount):
        self.client.force_login(self.admin)
        return self.client.post(reverse("xu_ly_hoa_don", args=[invoice.pk]), {
            "hanh_dong": "xac_nhan_thanh_toan", "phuong_thuc": "tien_mat",
            "so_tien_thuc_nhan": str(amount), "ma_giao_dich_thuc_nhan": "",
        })

    def test_exact_receipt_marks_invoice_paid(self):
        invoice = self.invoice()
        self.confirm(invoice, 2000000)
        invoice.refresh_from_db()
        self.assertEqual((invoice.da_thu, invoice.con_no, invoice.trang_thai), (Decimal("2000000"), 0, "da_thanh_toan"))

    def test_void_receipt_without_excess_restores_debt(self):
        invoice = self.invoice()
        self.confirm(invoice, 2000000)
        self.client.post(reverse("xu_ly_hoa_don", args=[invoice.pk]), {"hanh_dong": "huy_thanh_toan"})
        invoice.refresh_from_db()
        self.assertEqual((invoice.da_thu, invoice.con_no), (0, Decimal("2000000")))
        self.assertTrue(LichSuThanhToan.objects.get(hoa_don=invoice).da_vo_hieu)

    def test_partial_then_second_receipt_completes_invoice(self):
        invoice = self.invoice()
        self.confirm(invoice, 1500000)
        invoice.refresh_from_db()
        self.assertEqual((invoice.da_thu, invoice.con_no, invoice.trang_thai), (Decimal("1500000"), Decimal("500000"), "chua_thanh_toan"))
        invoice.trang_thai = "cho_xac_nhan"; invoice.phuong_thuc = "tien_mat"
        invoice.save(update_fields=["trang_thai", "phuong_thuc"])
        self.confirm(invoice, 500000)
        invoice.refresh_from_db()
        self.assertEqual((invoice.da_thu, invoice.con_no, invoice.trang_thai), (Decimal("2000000"), 0, "da_thanh_toan"))
        self.assertEqual(LichSuThanhToan.objects.filter(hoa_don=invoice).count(), 2)

    def test_overpayment_refund_requires_reference_and_evidence(self):
        invoice = self.invoice()
        self.confirm(invoice, 2500000)
        excess = DuThuaThanhToanHoaDon.objects.get(lich_su_thanh_toan__hoa_don=invoice)
        self.assertEqual((excess.so_tien, excess.trang_thai), (Decimal("500000"), "cho_xu_ly"))
        self.client.force_login(self.admin)
        self.client.post(reverse("xu_ly_du_thua_thanh_toan", args=[excess.pk]), {"hanh_dong": "hoan_tien_du"})
        excess.refresh_from_db(); self.assertEqual(excess.trang_thai, "cho_xu_ly")
        self.client.post(reverse("xu_ly_du_thua_thanh_toan", args=[excess.pk]), {"hanh_dong": "hoan_tien_du", "ma_giao_dich_hoan": "REF-001"})
        excess.refresh_from_db(); self.assertEqual(excess.trang_thai, "cho_xu_ly")
        self.client.post(reverse("xu_ly_du_thua_thanh_toan", args=[excess.pk]), {
            "hanh_dong": "hoan_tien_du", "ma_giao_dich_hoan": "REF-001",
            "chung_tu_hoan_tien": refund_evidence(),
        })
        excess.refresh_from_db()
        self.assertEqual((excess.trang_thai, excess.ma_giao_dich_hoan), ("da_hoan_tien", "REF-001"))
        self.assertEqual(excess.chung_tu_hoan_tien.trang_thai, "da_chap_nhan")
        evidence_url = reverse("anh_chung_tu_thanh_toan", args=[excess.chung_tu_hoan_tien.pk])
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(evidence_url).status_code, 404)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(evidence_url).status_code, 200)

    def test_void_invalidates_pending_excess_but_blocks_processed_excess(self):
        invoice = self.invoice()
        self.confirm(invoice, 2500000)
        excess = DuThuaThanhToanHoaDon.objects.get(lich_su_thanh_toan__hoa_don=invoice)
        self.client.post(reverse("xu_ly_hoa_don", args=[invoice.pk]), {"hanh_dong": "huy_thanh_toan"})
        excess.refresh_from_db(); invoice.refresh_from_db()
        self.assertEqual(excess.trang_thai, "da_vo_hieu")
        self.assertEqual(invoice.da_thu, 0)

        blocked = self.invoice(month=(self.today.month % 12) + 1)
        self.confirm(blocked, 2500000)
        processed = DuThuaThanhToanHoaDon.objects.get(lich_su_thanh_toan__hoa_don=blocked)
        processed.trang_thai = "da_hoan_tien"
        processed.ma_giao_dich_hoan = "LEGACY-REFUND"
        processed.save(update_fields=["trang_thai", "ma_giao_dich_hoan"])
        self.client.post(reverse("xu_ly_hoa_don", args=[blocked.pk]), {"hanh_dong": "huy_thanh_toan"})
        blocked.refresh_from_db()
        self.assertEqual(blocked.trang_thai, "da_thanh_toan")
        self.assertFalse(LichSuThanhToan.objects.get(hoa_don=blocked).da_vo_hieu)

    def test_void_latest_of_multiple_receipts_preserves_earlier_payment(self):
        invoice = self.invoice()
        self.confirm(invoice, 1500000)
        invoice.trang_thai = "cho_xac_nhan"; invoice.phuong_thuc = "tien_mat"
        invoice.save(update_fields=["trang_thai", "phuong_thuc"])
        self.confirm(invoice, 500000)
        self.client.post(reverse("xu_ly_hoa_don", args=[invoice.pk]), {"hanh_dong": "huy_thanh_toan"})
        invoice.refresh_from_db()
        self.assertEqual((invoice.da_thu, invoice.con_no), (Decimal("1500000"), Decimal("500000")))
        self.assertEqual(LichSuThanhToan.objects.filter(hoa_don=invoice, da_vo_hieu=True).count(), 1)

    def test_void_is_blocked_after_excess_was_carried_forward(self):
        invoice = self.invoice()
        self.confirm(invoice, 2500000)
        excess = DuThuaThanhToanHoaDon.objects.get(lich_su_thanh_toan__hoa_don=invoice)
        target = HoaDon.objects.create(
            hop_dong=invoice.hop_dong,
            thang=(self.today.month % 12) + 1,
            nam=self.today.year + (self.today.month == 12),
            tien_phong=Decimal("1000000"),
            han_thanh_toan=self.today + timedelta(days=35),
            trang_thai="chua_thanh_toan",
        )
        self.client.post(reverse("xu_ly_du_thua_thanh_toan", args=[excess.pk]), {
            "hanh_dong": "chuyen_du_sang_hoa_don", "hoa_don_nhan_id": target.pk,
        })
        self.client.post(reverse("xu_ly_hoa_don", args=[invoice.pk]), {"hanh_dong": "huy_thanh_toan"})
        invoice.refresh_from_db()
        self.assertEqual(invoice.trang_thai, "da_thanh_toan")
        self.assertFalse(LichSuThanhToan.objects.get(hoa_don=invoice).da_vo_hieu)

    def test_duplicate_refund_evidence_rolls_back_excess_state(self):
        first = self.invoice()
        self.confirm(first, 2500000)
        first_excess = DuThuaThanhToanHoaDon.objects.get(lich_su_thanh_toan__hoa_don=first)
        payload = refund_evidence("first.png", "blue")
        raw = payload.read(); payload.seek(0)
        self.client.post(reverse("xu_ly_du_thua_thanh_toan", args=[first_excess.pk]), {
            "hanh_dong": "hoan_tien_du", "ma_giao_dich_hoan": "REF-FIRST",
            "chung_tu_hoan_tien": payload,
        })
        second = self.invoice(month=(self.today.month % 12) + 1)
        self.confirm(second, 2500000)
        second_excess = DuThuaThanhToanHoaDon.objects.get(lich_su_thanh_toan__hoa_don=second)
        self.client.post(reverse("xu_ly_du_thua_thanh_toan", args=[second_excess.pk]), {
            "hanh_dong": "hoan_tien_du", "ma_giao_dich_hoan": "REF-SECOND",
            "chung_tu_hoan_tien": SimpleUploadedFile("copy.png", raw, content_type="image/png"),
        })
        second_excess.refresh_from_db()
        self.assertEqual(second_excess.trang_thai, "cho_xu_ly")
        self.assertFalse(ChungTuThanhToan.objects.filter(du_thua_hoa_don=second_excess).exists())

    def test_duplicate_refund_reference_rolls_back_new_evidence(self):
        first = self.invoice()
        self.confirm(first, 2500000)
        first_excess = DuThuaThanhToanHoaDon.objects.get(lich_su_thanh_toan__hoa_don=first)
        self.client.post(reverse("xu_ly_du_thua_thanh_toan", args=[first_excess.pk]), {
            "hanh_dong": "hoan_tien_du", "ma_giao_dich_hoan": "REF-SHARED",
            "chung_tu_hoan_tien": refund_evidence("first.png", "green"),
        })
        second = self.invoice(month=(self.today.month % 12) + 1)
        self.confirm(second, 2500000)
        second_excess = DuThuaThanhToanHoaDon.objects.get(lich_su_thanh_toan__hoa_don=second)
        self.client.post(reverse("xu_ly_du_thua_thanh_toan", args=[second_excess.pk]), {
            "hanh_dong": "hoan_tien_du", "ma_giao_dich_hoan": "ref-shared",
            "chung_tu_hoan_tien": refund_evidence("second.png", "red"),
        })
        second_excess.refresh_from_db()
        self.assertEqual(second_excess.trang_thai, "cho_xu_ly")
        self.assertFalse(ChungTuThanhToan.objects.filter(du_thua_hoa_don=second_excess).exists())

    def test_carry_forward_is_explicit_and_reduces_target_balance(self):
        invoice = self.invoice()
        self.confirm(invoice, 2500000)
        excess = DuThuaThanhToanHoaDon.objects.get(lich_su_thanh_toan__hoa_don=invoice)
        target = HoaDon.objects.create(
            hop_dong=invoice.hop_dong, thang=(self.today.month % 12) + 1,
            nam=self.today.year + (self.today.month == 12), tien_phong=Decimal("1000000"),
            han_thanh_toan=self.today + timedelta(days=35), trang_thai="chua_thanh_toan",
        )
        self.client.force_login(self.admin)
        self.client.post(reverse("xu_ly_du_thua_thanh_toan", args=[excess.pk]), {
            "hanh_dong": "chuyen_du_sang_hoa_don", "hoa_don_nhan_id": target.pk,
        })
        excess.refresh_from_db(); target.refresh_from_db()
        self.assertEqual((excess.trang_thai, excess.hoa_don_nhan_id, target.con_no), ("da_chuyen_ky_sau", target.pk, Decimal("500000")))

    def test_tenant_claim_cannot_set_authoritative_actual_receipt(self):
        invoice = self.invoice()
        invoice.trang_thai = "chua_thanh_toan"; invoice.save(update_fields=["trang_thai"])
        self.client.force_login(self.user)
        response = self.client.post(reverse("thanh_toan_hoa_don_cua_toi", args=[invoice.pk]), {
            "buoc": "xac_thuc", "phuong_thuc": "tien_mat", "xac_nhan": "dong_y",
            "so_tien_thuc_nhan": "1",
        })
        self.assertEqual(response.status_code, 302)
        invoice.refresh_from_db()
        self.assertEqual((invoice.trang_thai, invoice.da_thu), ("cho_xac_nhan", 0))

    def test_partial_balance_is_readable_to_tenant_and_admin(self):
        invoice = self.invoice()
        self.client.force_login(self.admin)
        admin_page = self.client.get(reverse("chi_tiet_hoa_don", args=[invoice.pk]))
        self.assertContains(admin_page, "Đã nhận")
        self.assertContains(admin_page, 'name="so_tien_thuc_nhan"')
        self.confirm(invoice, 1500000)
        self.client.force_login(self.user)
        tenant_page = self.client.get(reverse("chi_tiet_hoa_don_cua_toi", args=[invoice.pk]))
        self.assertContains(tenant_page, "Đã thanh toán")
        self.assertContains(tenant_page, "Còn phải thanh toán")

    def test_tenant_list_presents_partial_balance_and_existing_payment_link(self):
        invoice = self.invoice(amount=4565000)
        self.confirm(invoice, 2000)
        self.client.force_login(self.user)

        response = self.client.get(reverse("hoa_don_cua_toi"))

        self.assertContains(response, "Hóa đơn của bạn")
        self.assertContains(response, "Đã thanh toán một phần")
        self.assertContains(response, "4.565.000 VNĐ")
        self.assertContains(response, "2.000 VNĐ")
        self.assertContains(response, "4.563.000 VNĐ")
        self.assertContains(response, reverse("thanh_toan_hoa_don_cua_toi", args=[invoice.pk]))
        self.assertNotContains(response, "Đã xác nhận 2.000 VNĐ.")

    def test_confirmation_notification_links_to_the_tenant_invoice(self):
        invoice = self.invoice()
        self.confirm(invoice, 1500000)
        notice = ThongBao.objects.filter(nguoi_thue=invoice.hop_dong.dat_phong.nguoi_thue).latest("pk")
        self.assertEqual(
            notice.url_lien_ket,
            reverse("chi_tiet_hoa_don_cua_toi", args=[invoice.pk]),
        )

    def test_tenant_cannot_reconcile_receipt(self):
        invoice = self.invoice()
        self.client.force_login(self.user)
        response = self.client.post(reverse("xu_ly_hoa_don", args=[invoice.pk]), {
            "hanh_dong": "xac_nhan_thanh_toan", "phuong_thuc": "tien_mat",
            "so_tien_thuc_nhan": "2000000",
        })
        self.assertEqual(response.status_code, 302)
        invoice.refresh_from_db()
        self.assertEqual((invoice.trang_thai, invoice.da_thu), ("cho_xac_nhan", 0))

    def test_debt_report_uses_remaining_balance_not_invoice_total(self):
        invoice = self.invoice()
        self.confirm(invoice, 1500000)
        self.client.force_login(self.admin)
        response = self.client.get(reverse("bao_cao_cong_no"))
        row = next(item for item in response.context["hoa_don"] if item.pk == invoice.pk)
        self.assertEqual(row.so_tien_con_no, Decimal("500000"))
