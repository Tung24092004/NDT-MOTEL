"""Business regression tests. ORM mutations run only in Django's test database."""
from datetime import timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from unittest.mock import patch

from PIL import Image
from django.contrib.auth.models import AnonymousUser, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError
from django.contrib.messages import get_messages
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.management import call_command
from django.db import connection, IntegrityError, transaction
from django.test import TestCase, RequestFactory
from django.urls import reverse, resolve, NoReverseMatch
from django.utils import timezone

from core.du_lieu_test import tap_hop_views as views
from core.models import (
    CoSo, Phong, NguoiThue, DatPhong, HopDong, NguoiOCungPhong,
    YeuCauGhepNguoi, HoaDon, LichSuThanhToan, QuyenRaVao, FaceProfile,
    LichSuRaVao, ThongBao, NhatKyThaoTac, LichSuHopDong, ChinhSachHoTro,
)


from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from django.test import override_settings
from core.dich_vu.hoa_don import create_invoice_draft, publish_invoice_drafts
from core.dich_vu.ocr_chung_tu_thanh_toan import ReceiptFacts
from core.models import ClaimGiaoDichNganHang


def evidence_upload():
    payload = BytesIO()
    Image.new('RGB', (8, 8), 'white').save(payload, format='PNG')
    return SimpleUploadedFile('receipt.png', payload.getvalue(), content_type='image/png')

class InvoiceTests(BusinessFixture):
    def invoice(self, due_date=None):
        return HoaDon.objects.create(hop_dong=self.contract(),thang=9,nam=2026,
            tien_phong=Decimal('2500000'),tien_dien=Decimal('100000'),tien_nuoc=Decimal('50000'),
            tien_dich_vu=Decimal('25000'),phi_khac=Decimal('10000'),han_thanh_toan=due_date or self.today)

    def invoice_for_contract(self, hop_dong, month, status='chua_thanh_toan', due_date=None):
        return HoaDon.objects.create(
            hop_dong=hop_dong, thang=month, nam=2026,
            tien_phong=Decimal('2500000'), trang_thai=status,
            han_thanh_toan=due_date or self.today,
        )

    def test_decimal_total_and_unique_period(self):
        invoice=self.invoice();self.assertEqual(invoice.tong_tien,Decimal('2685000'))
        with self.assertRaises(IntegrityError),transaction.atomic():
            HoaDon.objects.create(hop_dong=invoice.hop_dong,thang=9,nam=2026,han_thanh_toan=self.today)

    def test_payment_double_submit(self):
        invoice = self.invoice()
        data = self.cash_confirmation(invoice)
        self.post(views.xu_ly_hoa_don,invoice,data,self.admin)
        invoice.refresh_from_db();self.assertEqual(invoice.trang_thai,'da_thanh_toan')
        self.assertIsNotNone(invoice.ngay_thanh_toan);self.assertTrue(invoice.ma_giao_dich)
        self.assertEqual(LichSuThanhToan.objects.get().so_tien,invoice.tong_tien)
        effects=self.effects();self.post(views.xu_ly_hoa_don,invoice,data,self.admin)
        self.assertEqual(self.effects(),effects)

    def cash_confirmation(self, invoice):
        invoice.trang_thai = 'cho_xac_nhan'
        invoice.phuong_thuc = 'tien_mat'
        invoice.save(update_fields=['trang_thai', 'phuong_thuc'])
        return {
            'hanh_dong': 'xac_nhan_thanh_toan',
            'so_tien_thuc_nhan': str(int(invoice.con_no)),
            'ma_giao_dich_thuc_nhan': 'AUDIT-CASH-RECEIPT',
        }

    @override_settings(DEBUG=False)
    def test_tenant_payment_double_submit(self):
        invoice=self.invoice()
        reference = f"NDTMOTEL-HD{invoice.pk}-0926"
        bank_reference = "AUDIT-INVOICE-BANK-01"
        data={'buoc':'xac_thuc','phuong_thuc':'chuyen_khoan','xac_nhan':'dong_y',
              'anh_chung_tu': evidence_upload()}
        facts = ReceiptFacts(int(invoice.con_no), reference, bank_reference, True)
        with patch("core.dich_vu.xac_minh_chung_tu_ocr.read_receipt", return_value=facts):
            self.post(views.thanh_toan_hoa_don_cua_toi,invoice,data)
        invoice.refresh_from_db();self.assertEqual(invoice.trang_thai,'cho_xac_nhan')
        self.assertIsNone(invoice.ngay_thanh_toan)
        self.assertIsNone(invoice.nguoi_xac_nhan)
        self.assertEqual(invoice.ma_giao_dich, '')
        self.assertFalse(LichSuThanhToan.objects.exists())
        self.assertFalse(ClaimGiaoDichNganHang.objects.exists())
        attempt = invoice.chung_tu_thanh_toan.get()
        self.assertEqual(attempt.trang_thai, 'cho_doi_soat')
        self.assertTrue(ThongBao.objects.filter(
            nguoi_nhan_user=self.admin,
            ma_tham_chieu=f"INVOICE:{invoice.pk}:OCR_REVIEW:{attempt.pk}:{self.admin.pk}",
        ).exists())
        effects = self.effects()
        self.post(views.thanh_toan_hoa_don_cua_toi, invoice, {**data, 'anh_chung_tu': evidence_upload()})
        self.assertEqual(self.effects(),effects)
        self.assertEqual(invoice.chung_tu_thanh_toan.count(), 1)
        # Only the guarded admin action records settlement.
        confirmation = {
            'hanh_dong': 'xac_nhan_thanh_toan', 'attempt_id': str(attempt.pk),
            'so_tien_thuc_nhan': str(int(invoice.con_no)), 'ma_giao_dich_thuc_nhan': bank_reference,
        }
        self.post(views.xu_ly_hoa_don, invoice, confirmation, self.user)
        invoice.refresh_from_db()
        self.assertEqual(invoice.trang_thai, 'cho_xac_nhan')
        self.assertEqual(self.effects(), effects)
        self.post(views.xu_ly_hoa_don, invoice, confirmation, self.admin)
        invoice.refresh_from_db()
        self.assertEqual(invoice.trang_thai, 'da_thanh_toan')
        self.assertIsNotNone(invoice.ngay_thanh_toan)
        self.assertEqual(invoice.nguoi_xac_nhan, self.admin)
        self.assertTrue(invoice.ma_giao_dich)
        self.assertEqual(LichSuThanhToan.objects.get().so_tien, invoice.tong_tien)
        self.assertGreater(ThongBao.objects.count(), effects[0])
        self.assertEqual(ClaimGiaoDichNganHang.objects.filter(ma_giao_dich_chuan=bank_reference).count(), 1)
        attempt.refresh_from_db()
        self.assertEqual(attempt.trang_thai, 'da_chap_nhan')
        effects = self.effects()
        self.post(views.xu_ly_hoa_don, invoice, confirmation, self.admin)
        self.assertEqual(self.effects(), effects)
        self.assertEqual(ClaimGiaoDichNganHang.objects.filter(ma_giao_dich_chuan=bank_reference).count(), 1)

    def test_other_tenant_cannot_pay_invoice(self):
        invoice=self.invoice();effects=self.effects()
        from django.http import Http404
        try:
            self.post(views.thanh_toan_hoa_don_cua_toi,invoice,
                {'buoc':'xac_thuc','phuong_thuc':'chuyen_khoan','xac_nhan':'dong_y'},self.other_user)
        except Http404:
            pass
        invoice.refresh_from_db();self.assertEqual(invoice.trang_thai,'chua_thanh_toan')
        self.assertEqual(self.effects(),effects)

    def test_create_invoice_double_submit(self):
        month = self.today.replace(day=1)
        contract = self.contract(start=month, end=self.today + timedelta(days=95))
        draft_args = dict(actor=self.admin, contract_id=contract.pk, year=month.year, month=month.month)
        draft = create_invoice_draft(**draft_args)
        self.assertEqual(draft.trang_thai, 'draft')
        with self.assertRaises(ValidationError):
            create_invoice_draft(**draft_args)
        self.assertEqual(HoaDon.objects.filter(hop_dong=contract).count(), 1)
        publish_args = dict(actor=self.admin, invoice_ids=[draft.pk])
        self.assertEqual([invoice.pk for invoice in publish_invoice_drafts(**publish_args)], [draft.pk])
        draft.refresh_from_db()
        self.assertEqual(draft.trang_thai, 'chua_thanh_toan')
        self.assertIsNotNone(draft.ngay_phat_hanh)
        effects = self.effects()
        with self.assertRaises(ValidationError):
            publish_invoice_drafts(**publish_args)
        self.assertEqual(self.effects(), effects)
        self.assertEqual(ThongBao.objects.filter(ma_tham_chieu=f'INVOICE:{draft.pk}:PUBLISHED').count(), 1)

    def test_payment_reversal_double_submit(self):
        invoice=self.invoice()
        self.post(views.xu_ly_hoa_don,invoice,self.cash_confirmation(invoice),self.admin)
        invoice.refresh_from_db()
        self.assertEqual(invoice.trang_thai, 'da_thanh_toan')
        receipt = LichSuThanhToan.objects.get(hoa_don=invoice, da_vo_hieu=False)
        self.post(views.xu_ly_hoa_don,invoice,{'hanh_dong':'huy_thanh_toan'},self.admin)
        invoice.refresh_from_db();self.assertEqual(invoice.trang_thai,'chua_thanh_toan')
        self.assertIsNone(invoice.ngay_thanh_toan);self.assertEqual(invoice.ma_giao_dich,'')
        receipt.refresh_from_db()
        self.assertTrue(receipt.da_vo_hieu)
        self.assertEqual(invoice.con_no, invoice.tong_tien)
        effects=self.effects();self.post(views.xu_ly_hoa_don,invoice,{'hanh_dong':'huy_thanh_toan'},self.admin)
        self.assertEqual(self.effects(),effects)

    def test_admin_invoice_filter_accepts_pending_confirmation(self):
        pending = self.invoice()
        pending.trang_thai = 'cho_xac_nhan'
        pending.save(update_fields=['trang_thai'])
        paid = HoaDon.objects.create(hop_dong=pending.hop_dong, thang=10, nam=2026,
            trang_thai='da_thanh_toan', han_thanh_toan=self.today)
        self.client.force_login(self.admin)
        response = self.client.get(reverse('quan_ly_hoa_don'), {'trang_thai':'cho_xac_nhan'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['trang_thai'], 'cho_xac_nhan')
        self.assertEqual(list(response.context['hoa_don']), [pending])
        self.assertContains(response, 'Chờ xác nhận')
        self.assertNotContains(response, f'HĐ-{paid.id}')

    def test_legacy_admin_payment_route_is_not_available(self):
        self.assertFalse(hasattr(views, 'thanh_toan_hoa_don'))
        with self.assertRaises(NoReverseMatch):
            reverse('thanh_toan_hoa_don', args=[1])

    def test_overdue_service_updates_only_past_unpaid_invoices(self):
        hd = self.contract()
        past = self.today - timedelta(days=1)
        future = self.today + timedelta(days=1)
        past_unpaid = self.invoice_for_contract(hd, 1, 'chua_thanh_toan', past)
        future_unpaid = self.invoice_for_contract(hd, 2, 'chua_thanh_toan', future)
        pending = self.invoice_for_contract(hd, 3, 'cho_xac_nhan', past)
        paid = self.invoice_for_contract(hd, 4, 'da_thanh_toan', past)
        cancelled = self.invoice_for_contract(hd, 5, 'huy', past)
        already_overdue = self.invoice_for_contract(hd, 6, 'qua_han', past)

        from core.quy_tac_nghiep_vu import dong_bo_hoa_don_qua_han

        self.assertEqual(dong_bo_hoa_don_qua_han(today=self.today), 1)

        past_unpaid.refresh_from_db()
        future_unpaid.refresh_from_db()
        pending.refresh_from_db()
        paid.refresh_from_db()
        cancelled.refresh_from_db()
        already_overdue.refresh_from_db()

        self.assertEqual(past_unpaid.trang_thai, 'qua_han')
        self.assertEqual(future_unpaid.trang_thai, 'chua_thanh_toan')
        self.assertEqual(pending.trang_thai, 'cho_xac_nhan')
        self.assertEqual(paid.trang_thai, 'da_thanh_toan')
        self.assertEqual(cancelled.trang_thai, 'huy')
        self.assertEqual(already_overdue.trang_thai, 'qua_han')
        self.assertEqual(dong_bo_hoa_don_qua_han(today=self.today), 0)

    def test_overdue_command_is_idempotent(self):
        hd = self.contract()
        invoice = self.invoice_for_contract(
            hd, 1, 'chua_thanh_toan', self.today - timedelta(days=1)
        )

        output = StringIO()
        call_command('dong_bo_hoa_don_qua_han', stdout=output, stderr=StringIO())
        invoice.refresh_from_db()
        self.assertEqual(invoice.trang_thai, 'qua_han')
        self.assertIn('1', output.getvalue())

        output = StringIO()
        call_command('dong_bo_hoa_don_qua_han', stdout=output, stderr=StringIO())
        self.assertIn('0', output.getvalue())

    def test_admin_invoice_list_get_does_not_mutate_overdue_status(self):
        invoice = self.invoice(self.today - timedelta(days=1))
        self.client.force_login(self.admin)

        response = self.client.get(reverse('quan_ly_hoa_don'))
        invoice.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(invoice.trang_thai, 'chua_thanh_toan')

    def test_admin_invoice_detail_get_does_not_mutate_overdue_status(self):
        invoice = self.invoice(self.today - timedelta(days=1))
        self.client.force_login(self.admin)

        response = self.client.get(reverse('chi_tiet_hoa_don', args=[invoice.pk]))
        invoice.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(invoice.trang_thai, 'chua_thanh_toan')

    def test_tenant_invoice_list_get_does_not_mutate_overdue_status(self):
        invoice = self.invoice(self.today - timedelta(days=1))
        self.client.force_login(self.user)

        response = self.client.get(reverse('hoa_don_cua_toi'))
        invoice.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(invoice.trang_thai, 'chua_thanh_toan')

    def test_tenant_invoice_detail_get_does_not_mutate_overdue_status(self):
        invoice = self.invoice(self.today - timedelta(days=1))
        self.client.force_login(self.user)

        response = self.client.get(reverse('chi_tiet_hoa_don_cua_toi', args=[invoice.pk]))
        invoice.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(invoice.trang_thai, 'chua_thanh_toan')

    def test_tenant_payment_get_does_not_mutate_overdue_status(self):
        invoice = self.invoice(self.today - timedelta(days=1))
        self.client.force_login(self.user)

        response = self.client.get(reverse('thanh_toan_hoa_don_cua_toi', args=[invoice.pk]))
        invoice.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(invoice.trang_thai, 'chua_thanh_toan')
