from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404, HttpResponse
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.tra_phong import (
    danh_gia_kha_nang_xac_nhan_quyet_toan,
    tao_yeu_cau_tra_phong,
    tu_choi_yeu_cau_tra_phong,
    xac_nhan_ban_giao_va_tra_phong,
    xac_nhan_da_hoan_tien_coc_tra_phong,
)
from core.dich_vu.chung_tu_thanh_toan import create_for_invoice
from core.private_storage import private_payment_evidence_storage
from core.views_hop_dong import chi_tiet_yeu_cau_tra_phong
from core.views_chung_tu_thanh_toan import xem_anh_chung_tu_thanh_toan
from core.views_hoa_don import chi_tiet_hoa_don_cua_toi, hoa_don_cua_toi
from core.views_thanh_toan import thanh_toan_hoa_don_cua_toi
from core.models import (
    BuTruCongNoBangCoc,
    ChungTuThanhToan,
    CoSo,
    DatPhong,
    HoaDon,
    HopDong,
    NguoiThue,
    Phong,
    QuyetToanCocDatPhong,
    QuyetToanCocTraPhong,
    ThanhToanCocDatPhong,
    ThongBao,
    YeuCauTraPhong,
)


def evidence_upload(name):
    buffer = BytesIO()
    Image.new("RGB", (2, 2), "white").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


class CheckoutDepositSettlementTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("settlement-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("settlement-tenant")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Settlement Tenant",
            so_dien_thoai="0900000901",
            cccd="000000009001",
        )
        facility = CoSo.objects.create(
            ten_co_so="Settlement Test", dia_chi="Test", quan="Test",
        )
        self.room = Phong.objects.create(
            co_so=facility,
            so_phong="ST01",
            gia_thue=Decimal("1000"),
            dien_tich=20,
            tien_coc_mac_dinh=Decimal("1000"),
            phi_dien_co_dinh=Decimal("0"),
            che_do_dien="phi_co_dinh",
            tien_nuoc_moi_khoi=Decimal("0"),
            phi_dich_vu=Decimal("100"),
        )
        self.booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=self.room,
            ma_hien_thi="DP-ST-0001",
            ngay_nhan_phong=self.today,
            ngay_tra_du_kien=self.today + timedelta(days=60),
            so_thang_thue=2,
            tien_coc_du_kien=Decimal("1000"),
            trang_thai="da_duyet",
        )
        self.payment = ThanhToanCocDatPhong.objects.create(
            dat_phong=self.booking,
            so_tien=Decimal("1000"),
            so_tien_thuc_nhan=Decimal("1000"),
            so_lan=1,
            trang_thai="da_xac_nhan",
            nguon_xac_nhan="admin_manual",
            thoi_diem_xac_nhan=timezone.now(),
            thoi_diem_admin_xac_nhan=timezone.now(),
            thoi_diem_thuc_nhan=timezone.now(),
            ma_giao_dich_ngan_hang_xac_nhan="DEP-ST-0001",
            ma_giao_dich_ngan_hang_xac_nhan_chuan="DEP-ST-0001",
            nguoi_xac_nhan=self.admin,
        )
        ChungTuThanhToan.objects.create(
            giao_dich_coc=self.payment,
            nguoi_tai_len=self.tenant_user,
            anh="payment_evidence/settlement-deposit.png",
            mime_type="image/png",
            ma_doi_chieu=self.payment.ma_tham_chieu,
            trang_thai="da_chap_nhan",
            nguoi_xu_ly=self.admin,
            thoi_diem_xu_ly=timezone.now(),
            nguon_chap_nhan="admin",
        )
        self.contract = HopDong.objects.create(
            dat_phong=self.booking,
            so_hop_dong="HD-SETTLEMENT-001",
            ngay_bat_dau=self.today,
            ngay_ket_thuc=self.today + timedelta(days=60),
            tien_coc=Decimal("1000"),
            tien_coc_thuc_nhan=Decimal("1000"),
            tien_thue_thang=Decimal("0"),
            trang_thai="dang_hieu_luc",
        )

    def _request(self, suffix):
        return tao_yeu_cau_tra_phong(
            actor=self.tenant_user,
            contract_id=self.contract.pk,
            ngay_tra_du_kien=self.today,
            idempotency_key=f"settlement-{suffix}",
            ngan_hang_nhan="Vietcombank",
            so_tai_khoan_nhan="0123456789",
            chu_tai_khoan_nhan="SETTLEMENT TENANT",
        )[0]

    def _set_final_amount(self, amount):
        self.room.phi_dich_vu = Decimal(str(amount))
        self.room.save(update_fields=["phi_dich_vu", "ngay_cap_nhat"])

    def _draft_invoice(self, amount):
        return HoaDon.objects.create(
            hop_dong=self.contract,
            thang=self.today.month,
            nam=self.today.year,
            tien_phong=Decimal(str(amount)),
            han_thanh_toan=self.today,
            trang_thai="draft",
        )

    def _complete(self, checkout, **kwargs):
        return xac_nhan_ban_giao_va_tra_phong(
            request_id=checkout.pk,
            actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
            **kwargs,
        )

    def _make_deposit_ocr_confirmed(self):
        ThanhToanCocDatPhong.objects.filter(pk=self.payment.pk).update(
            trang_thai="da_xac_nhan",
            nguon_xac_nhan="ocr_policy",
            thoi_diem_xac_nhan=timezone.now(),
            so_tien_thuc_nhan=self.payment.so_tien,
            thoi_diem_admin_xac_nhan=None,
            thoi_diem_thuc_nhan=None,
            ma_giao_dich_ngan_hang_xac_nhan="",
            ma_giao_dich_ngan_hang_xac_nhan_chuan=None,
            nguoi_xac_nhan=None,
        )
        ChungTuThanhToan.objects.filter(giao_dich_coc=self.payment).update(
            trang_thai="da_chap_nhan",
            ket_qua_ocr="dat",
            nguon_chap_nhan="ocr_policy",
            hash_anh="a" * 64,
            ma_giao_dich_ocr="OCR-CHECKOUT-001",
            thoi_diem_ocr=timezone.now(),
            nguoi_xu_ly=None,
        )
        self.payment.refresh_from_db()

    def _detail_context(self, checkout):
        request = RequestFactory().get(f"/quan-tri/tra-phong/{checkout.pk}/")
        request.user = self.admin
        with patch("core.views_hop_dong.render", return_value=HttpResponse()) as mocked:
            chi_tiet_yeu_cau_tra_phong(request, checkout.pk)
        context = mocked.call_args.args[2]
        context.update({"request": request, "user": self.admin})
        return context

    def test_unreconciled_deposit_is_unknown_and_blocks_confirmation_ui(self):
        checkout = self._request("unreconciled-ui")
        ThanhToanCocDatPhong.objects.filter(pk=self.payment.pk).update(
            trang_thai="chua_thanh_toan",
            so_tien_thuc_nhan=None,
            nguon_xac_nhan="",
            thoi_diem_xac_nhan=None,
            thoi_diem_admin_xac_nhan=None,
            thoi_diem_thuc_nhan=None,
            ma_giao_dich_ngan_hang_xac_nhan_chuan=None,
            nguoi_xac_nhan=None,
        )

        readiness = danh_gia_kha_nang_xac_nhan_quyet_toan(request=checkout)
        self.assertFalse(readiness.du_dieu_kien)
        self.assertFalse(readiness.coc_da_xac_dinh)
        self.assertIn("không có giao dịch thực nhận đã đối soát", " ".join(readiness.ly_do_chan))
        with self.assertRaisesMessage(ValidationError, "không có giao dịch thực nhận"):
            self._complete(checkout)
        checkout.refresh_from_db()
        self.assertEqual(checkout.trang_thai, "cho_xac_nhan")

        context = self._detail_context(checkout)
        html = render_to_string("core/chi_tiet_yeu_cau_tra_phong.html", context)
        self.assertIsNone(context["du_kien_quyet_toan"])
        self.assertFalse(context["co_the_xac_nhan_quyet_toan"])
        self.assertIn(
            "không có giao dịch thực nhận đã đối soát",
            html,
        )
        self.assertIn('disabled aria-disabled="true"', html)
        self.assertFalse(
            QuyetToanCocTraPhong.objects.filter(
                yeu_cau_tra_phong=checkout,
            ).exists()
        )

    def test_admin_uses_request_owned_refund_destination(self):
        checkout = self._request("refund-destination")

        context = self._detail_context(checkout)

        self.assertEqual(
            context["thong_tin_nhan_hoan_tien"],
            {
                "ngan_hang": "Vietcombank",
                "so_tai_khoan": "0123456789",
                "chu_tai_khoan": "SETTLEMENT TENANT",
            },
        )
        html = render_to_string("core/chi_tiet_yeu_cau_tra_phong.html", context)
        self.assertIn("0123456789", html)

    def test_refund_rolls_back_when_legacy_request_has_no_destination(self):
        checkout = self._request("missing-refund-destination")
        checkout.kiem_tra_he_thong.pop("thong_tin_nhan_hoan_tien")
        YeuCauTraPhong.objects.filter(pk=checkout.pk).update(
            kiem_tra_he_thong=checkout.kiem_tra_he_thong,
        )
        self._set_final_amount("100")

        with self.assertRaisesMessage(
            ValidationError,
            "chưa có thông tin tài khoản nhận hoàn tiền",
        ):
            self._complete(checkout)

        checkout.refresh_from_db()
        self.assertEqual(checkout.trang_thai, "cho_xac_nhan")
        self.assertFalse(HoaDon.objects.filter(hop_dong=self.contract).exists())
        self.assertFalse(
            QuyetToanCocTraPhong.objects.filter(
                yeu_cau_tra_phong=checkout,
            ).exists()
        )

    def test_valid_persisted_inputs_leave_confirmation_enabled(self):
        checkout = self._request("ready-ui")
        readiness = danh_gia_kha_nang_xac_nhan_quyet_toan(request=checkout)
        self.assertTrue(readiness.du_dieu_kien)

        context = self._detail_context(checkout)
        html = render_to_string("core/chi_tiet_yeu_cau_tra_phong.html", context)
        self.assertTrue(context["co_the_xac_nhan_quyet_toan"])
        self.assertNotIn('disabled aria-disabled="true"', html)

    def test_valid_ocr_deposit_is_offset_and_repeat_confirmation_is_idempotent(self):
        self._make_deposit_ocr_confirmed()
        self._set_final_amount("300")
        checkout = self._request("ocr-valid")

        self._complete(checkout)
        _, changed = self._complete(checkout)

        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.assertEqual(settlement.tien_coc_thuc_nhan, Decimal("1000"))
        self.assertEqual(settlement.tien_bu_tru_cong_no, Decimal("300"))
        self.assertEqual(settlement.tien_hoan, Decimal("700"))
        self.assertFalse(changed)
        self.assertEqual(BuTruCongNoBangCoc.objects.count(), 1)

    def test_ocr_deposit_missing_required_trace_is_excluded(self):
        self._make_deposit_ocr_confirmed()
        ChungTuThanhToan.objects.filter(giao_dich_coc=self.payment).update(hash_anh=None)
        checkout = self._request("ocr-missing-trace")

        readiness = danh_gia_kha_nang_xac_nhan_quyet_toan(request=checkout)

        self.assertFalse(readiness.du_dieu_kien)
        self.assertFalse(readiness.coc_da_xac_dinh)
        with self.assertRaises(ValidationError):
            self._complete(checkout)

    def test_manual_shortfall_deposit_remains_available(self):
        ThanhToanCocDatPhong.objects.filter(pk=self.payment.pk).update(
            trang_thai="da_doi_soat_thieu",
            so_tien_thuc_nhan=Decimal("600"),
            active_slot=None,
            nguon_xac_nhan="",
            thoi_diem_xac_nhan=None,
        )
        checkout = self._request("manual-shortfall")

        self._complete(checkout)

        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.assertEqual(settlement.tien_coc_thuc_nhan, Decimal("600"))
        self.assertEqual(settlement.tien_bu_tru_cong_no, Decimal("100"))
        self.assertEqual(settlement.tien_hoan, Decimal("500"))

    def test_prior_deposit_refund_reduces_ocr_available_balance(self):
        self._make_deposit_ocr_confirmed()
        QuyetToanCocDatPhong.objects.create(
            giao_dich_coc=self.payment,
            pham_vi="phan_du",
            ket_qua="hoan_tien",
            so_tien=Decimal("250"),
            nguoi_quyet_toan=self.admin,
            ly_do="Prior refund",
            ma_giao_dich_hoan_tien="OCR-PRIOR-REFUND-001",
        )
        checkout = self._request("ocr-prior-refund")

        self._complete(checkout)

        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.assertEqual(settlement.tien_coc_thuc_nhan, Decimal("750"))
        self.assertEqual(settlement.tien_bu_tru_cong_no, Decimal("100"))
        self.assertEqual(settlement.tien_hoan, Decimal("650"))

    def test_get_preview_is_read_only_and_includes_final_invoice(self):
        checkout = self._request("read-only-preview")
        before = (HoaDon.objects.count(), QuyetToanCocTraPhong.objects.count())

        context = self._detail_context(checkout)

        self.assertEqual(
            (HoaDon.objects.count(), QuyetToanCocTraPhong.objects.count()),
            before,
        )
        self.assertEqual(context["cong_no_cu"], Decimal("0"))
        self.assertEqual(context["du_kien_hoa_don_cuoi"].tong_tien, Decimal("100"))
        preview = context["du_kien_quyet_toan"]
        self.assertEqual(preview.cong_no, Decimal("100"))
        self.assertEqual(preview.tien_bu_tru_cong_no, Decimal("100"))
        self.assertEqual(preview.so_con_thieu, Decimal("0"))
        self.assertEqual(preview.tien_hoan, Decimal("900"))

        self._complete(checkout)
        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.assertEqual(settlement.cong_no_chot, preview.cong_no)
        self.assertEqual(settlement.tien_hoan, preview.tien_hoan)

    def test_demo_is_automatic_and_real_meter_never_uses_demo_values(self):
        self.room.che_do_dien = "mo_phong_demo"
        self.room.save(update_fields=["che_do_dien"])
        demo_checkout = self._request("demo-preview")
        demo_context = self._detail_context(demo_checkout)
        self.assertFalse(demo_context["can_nhap_chi_so_dien"])
        self.assertEqual(
            demo_context["du_kien_hoa_don_cuoi"].nguon_dien,
            "mo_phong_demo",
        )
        self.assertIsNotNone(demo_context["du_kien_hoa_don_cuoi"].kwh_tinh_tien)

        self.room.che_do_dien = "cong_to_that"
        self.room.tien_dien_moi_so = Decimal("4")
        self.room.save(update_fields=["che_do_dien", "tien_dien_moi_so"])
        meter_context = self._detail_context(demo_checkout)
        self.assertTrue(meter_context["can_nhap_chi_so_dien"])
        self.assertIsNone(meter_context["du_kien_hoa_don_cuoi"])
        self.assertIn("chỉ số công tơ", meter_context["ly_do_chan_hoa_don_cuoi"])
        with self.assertRaises(ValidationError):
            self._complete(demo_checkout)
        self.assertFalse(HoaDon.objects.filter(hop_dong=self.contract).exists())

        self._complete(
            demo_checkout,
            chi_so_dien_cu="10",
            chi_so_dien_moi="25",
        )
        invoice = HoaDon.objects.get(hop_dong=self.contract)
        self.assertEqual(invoice.nguon_dien, "cong_to_that")
        self.assertEqual(invoice.kwh_tinh_tien, Decimal("15"))
        self.assertEqual(invoice.tien_dien, Decimal("60"))

    def test_unclassified_room_is_blocked_without_fake_totals(self):
        self.room.che_do_dien = "chua_phan_loai"
        self.room.save(update_fields=["che_do_dien"])
        checkout = self._request("legacy-electricity")

        context = self._detail_context(checkout)

        self.assertIsNone(context["du_kien_hoa_don_cuoi"])
        self.assertIsNone(context["du_kien_quyet_toan"])
        self.assertFalse(context["co_the_xac_nhan_quyet_toan"])
        self.assertIn("chưa được phân loại", context["ly_do_chan_hoa_don_cuoi"])
        self.assertFalse(HoaDon.objects.filter(hop_dong=self.contract).exists())

    def test_rejection_requires_reason_and_notifies_tenant(self):
        checkout = self._request("reject")
        with self.assertRaises(ValidationError):
            tu_choi_yeu_cau_tra_phong(
                request_id=checkout.pk, actor=self.admin, ly_do="",
            )
        checkout.refresh_from_db()
        self.assertEqual(checkout.trang_thai, "cho_xac_nhan")

        rejected, changed = tu_choi_yeu_cau_tra_phong(
            request_id=checkout.pk,
            actor=self.admin,
            ly_do="Chưa hoàn tất kiểm kê tài sản",
        )
        self.assertTrue(changed)
        self.assertEqual(rejected.trang_thai, "tu_choi")
        notice = ThongBao.objects.get(
            ma_tham_chieu=f"CHECKOUT_REQUEST:{checkout.pk}:REJECTED",
        )
        self.assertEqual(notice.nguoi_thue, self.tenant)
        self.assertIn("Chưa hoàn tất kiểm kê tài sản", notice.noi_dung)

    def test_missing_published_period_is_a_specific_confirmation_blocker(self):
        checkout = self._request("missing-period-ui")
        first_of_month = self.today.replace(day=1)
        self.contract.ngay_bat_dau = first_of_month - timedelta(days=1)
        self.contract.save(update_fields=["ngay_bat_dau", "ngay_cap_nhat"])
        checkout.hop_dong = self.contract

        readiness = danh_gia_kha_nang_xac_nhan_quyet_toan(request=checkout)
        self.assertFalse(readiness.du_dieu_kien)
        self.assertFalse(readiness.hoa_don_du_dieu_kien)
        previous_month = first_of_month - timedelta(days=1)
        expected_period = previous_month.strftime("%m/%Y")
        reasons = " ".join(readiness.ly_do_chan)
        self.assertIn(expected_period, reasons)
        self.assertIn("chưa có hóa đơn hợp lệ", reasons)
        self.assertIn("cần rà soát trước khi bàn giao", reasons)

    def test_completed_settlement_summary_uses_immutable_snapshot(self):
        checkout = self._request("completed-summary")
        self._complete(checkout)
        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)

        context = self._detail_context(checkout)
        self.assertTrue(context["quyet_toan_da_chot"])
        self.assertEqual(
            context["du_kien_quyet_toan"].tien_hoan,
            settlement.tien_hoan,
        )

    def test_refund_stays_pending_without_transfer_evidence(self):
        checkout = self._request("full-refund")
        self._complete(checkout)
        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.assertEqual(settlement.tien_hoan, Decimal("900"))
        self.assertEqual(settlement.so_con_thieu, Decimal("0"))
        self.assertEqual(settlement.trang_thai_hoan, "cho_hoan_tien")
        self.assertIsNone(settlement.ma_giao_dich_hoan_tien)

    def test_debt_is_offset_without_creating_a_receipt_or_marking_paid(self):
        self._set_final_amount("300")
        checkout = self._request("partial-deduction")
        self._complete(checkout)
        invoice = HoaDon.objects.get(hop_dong=self.contract)
        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        invoice.refresh_from_db()
        self.assertEqual(settlement.tien_hoan, Decimal("700"))
        self.assertEqual(settlement.tien_bu_tru_cong_no, Decimal("300"))
        self.assertEqual(invoice.con_no, Decimal("0"))
        self.assertEqual(invoice.trang_thai, "chua_thanh_toan")
        self.assertFalse(invoice.lich_su_thanh_toan.exists())

    def test_refund_evidence_is_private_and_admin_can_view_it(self):
        other = User.objects.create_user("settlement-other")
        checkout = self._request("refund-private-view")
        self._complete(checkout)
        with patch.object(
            private_payment_evidence_storage,
            "save",
            side_effect=lambda name, content, max_length=None: name,
        ):
            settlement, _ = xac_nhan_da_hoan_tien_coc_tra_phong(
                request_id=checkout.pk,
                actor=self.admin,
                refund_reference="REFUND-PRIVATE-001",
                uploaded_evidence=evidence_upload("refund-private.png"),
            )
        evidence = settlement.chung_tu_hoan_tien
        evidence_url = reverse("anh_chung_tu_thanh_toan", args=[evidence.pk])

        template_source = Path("templates/core/chi_tiet_yeu_cau_tra_phong.html").read_text(encoding="utf-8")
        self.assertIn("quyet_toan.chung_tu_hoan_tien", template_source)
        self.assertIn("{% url 'anh_chung_tu_thanh_toan' chung_tu.id %}", template_source)
        factory = RequestFactory()
        with patch.object(
            private_payment_evidence_storage,
            "open",
            return_value=BytesIO(b"private-refund-evidence"),
        ):
            request = factory.get(evidence_url)
            request.user = self.admin
            response = xem_anh_chung_tu_thanh_toan(request, evidence.pk)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Cache-Control"], "private, no-store")
            self.assertNotIn("private_uploads", str(dict(response.items())))
            b"".join(response.streaming_content)
            response.file_to_stream.close()

        for user in (self.tenant_user, other, AnonymousUser()):
            request = factory.get(evidence_url)
            request.user = user
            with self.assertRaises(Http404):
                xem_anh_chung_tu_thanh_toan(request, evidence.pk)

    def test_fully_offset_invoice_has_no_payment_action_or_attempt(self):
        self._set_final_amount("300")
        checkout = self._request("fully-offset-ui")
        self._complete(checkout)
        invoice = HoaDon.objects.get(hop_dong=self.contract)
        payment_url = reverse("thanh_toan_hoa_don_cua_toi", args=[invoice.pk])
        detail_url = reverse("chi_tiet_hoa_don_cua_toi", args=[invoice.pk])

        factory = RequestFactory()
        list_request = factory.get(reverse("hoa_don_cua_toi"))
        list_request.user = self.tenant_user
        with patch("core.views_hoa_don.render", return_value=HttpResponse()) as mocked_list:
            hoa_don_cua_toi(list_request)
        list_context = mocked_list.call_args.args[2]
        list_context.update({"request": list_request, "user": self.tenant_user})
        list_html = render_to_string("core/hoa_don_cua_toi.html", list_context)

        detail_request = factory.get(detail_url)
        detail_request.user = self.tenant_user
        with patch("core.views_hoa_don.render", return_value=HttpResponse()) as mocked_detail:
            chi_tiet_hoa_don_cua_toi(detail_request, invoice.pk)
        detail_context = mocked_detail.call_args.args[2]
        detail_context.update({"request": detail_request, "user": self.tenant_user})
        detail_html = render_to_string("core/chi_tiet_hoa_don_cua_toi.html", detail_context)

        self.assertIn("Đã cấn trừ đủ", list_html)
        self.assertIn("Đã cấn trừ đủ bằng tiền cọc", detail_html)
        self.assertNotIn(payment_url, list_html)
        self.assertNotIn(payment_url, detail_html)
        self.client.force_login(self.tenant_user)
        self.assertRedirects(
            self.client.get(payment_url), detail_url, fetch_redirect_response=False,
        )
        self.assertRedirects(
            self.client.post(payment_url, {"buoc": "xac_thuc", "phuong_thuc": "chuyen_khoan"}),
            detail_url,
            fetch_redirect_response=False,
        )
        with self.assertRaisesMessage(ValidationError, "không còn công nợ"):
            create_for_invoice(
                actor=self.tenant_user,
                invoice=invoice,
                uploaded=evidence_upload("must-not-save.png"),
            )
        invoice.refresh_from_db()
        self.assertEqual(invoice.trang_thai, "chua_thanh_toan")
        self.assertEqual(invoice.con_no, Decimal("0"))
        self.assertFalse(ChungTuThanhToan.objects.filter(hoa_don=invoice).exists())

    @override_settings(PAYOS_ENABLED=False)
    def test_partially_offset_invoice_uses_only_remaining_balance(self):
        self._set_final_amount("1500")
        checkout = self._request("partially-offset-ui")
        self._complete(checkout)
        invoice = HoaDon.objects.get(hop_dong=self.contract)
        self.assertEqual(invoice.tien_bu_tru_coc, Decimal("1000"))
        self.assertEqual(invoice.con_no, Decimal("500"))

        payment_url = reverse("thanh_toan_hoa_don_cua_toi", args=[invoice.pk])
        from core.models import PayOSPaymentRequest

        before = (
            PayOSPaymentRequest.objects.count(),
            ChungTuThanhToan.objects.count(),
            BuTruCongNoBangCoc.objects.count(),
            invoice.lich_su_thanh_toan.count(),
        )

        self.client.force_login(self.tenant_user)
        response = self.client.get(payment_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "core/tenant/payos_payment.html"
        )
        self.assertEqual(response.context["due"], Decimal("500"))
        self.assertEqual(response.context["invoice"].pk, invoice.pk)
        self.assertFalse(response.context["enabled"])
        self.assertFalse(response.context["can_start"])
        self.assertIsNone(response.context["order"])

        invoice.refresh_from_db()
        self.assertEqual(invoice.con_no, Decimal("500"))
        self.assertEqual(invoice.tien_bu_tru_coc, Decimal("1000"))
        self.assertEqual(
            (
                PayOSPaymentRequest.objects.count(),
                ChungTuThanhToan.objects.count(),
                BuTruCongNoBangCoc.objects.count(),
                invoice.lich_su_thanh_toan.count(),
            ),
            before,
        )

    def test_debt_above_deposit_keeps_the_shortfall_collectible(self):
        self._set_final_amount("1500")
        checkout = self._request("shortfall")
        self._complete(checkout)
        invoice = HoaDon.objects.get(hop_dong=self.contract)
        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.assertEqual(settlement.tien_hoan, Decimal("0"))
        self.assertEqual(settlement.so_con_thieu, Decimal("500"))
        self.assertEqual(settlement.trang_thai_hoan, "khong_phat_sinh")
        self.assertEqual(invoice.con_no, Decimal("500"))
        self.client.force_login(self.tenant_user)
        contract_detail = self.client.get(
            reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.pk]),
        )
        self.assertContains(
            contract_detail,
            reverse("hoa_don_cua_toi"),
        )
        self.assertContains(contract_detail, "500")

    def test_additional_deduction_requires_reason_and_uses_decimal_formula(self):
        checkout = self._request("additional")
        with self.assertRaises(ValidationError):
            self._complete(checkout, khau_tru_bo_sung="200")
        checkout.refresh_from_db()
        self.assertEqual(checkout.trang_thai, "cho_xac_nhan")
        self._complete(
            checkout,
            khau_tru_bo_sung="200",
            ly_do_khau_tru="Hư hỏng bàn giao",
        )
        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.assertEqual(settlement.tong_khau_tru, Decimal("300"))
        self.assertEqual(settlement.khau_tru_bo_sung, Decimal("200"))
        self.assertEqual(settlement.tien_hoan, Decimal("700"))

    def test_refund_is_completed_only_with_real_reference(self):
        checkout = self._request("refund-proof")
        self._complete(checkout)
        settlement, changed = xac_nhan_da_hoan_tien_coc_tra_phong(
            request_id=checkout.pk,
            actor=self.admin,
            refund_reference=" refund-001 ",
            uploaded_evidence=evidence_upload("refund-settlement.png"),
        )
        retry, retry_changed = xac_nhan_da_hoan_tien_coc_tra_phong(
            request_id=checkout.pk,
            actor=self.admin,
            refund_reference="REFUND-001",
        )
        self.assertTrue(changed)
        self.assertFalse(retry_changed)
        self.assertEqual(settlement.trang_thai_hoan, "da_hoan_tien")
        self.assertEqual(retry.pk, settlement.pk)

    def test_duplicate_confirmation_does_not_duplicate_settlement_or_offset(self):
        self._set_final_amount("250")
        checkout = self._request("idempotent")
        self._complete(checkout)
        _, changed = self._complete(checkout)
        self.assertFalse(changed)
        self.assertEqual(QuyetToanCocTraPhong.objects.count(), 1)
        self.assertEqual(BuTruCongNoBangCoc.objects.count(), 1)

    def test_unpublished_same_period_invoice_is_finalized_from_authoritative_prices(self):
        draft = self._draft_invoice("400")
        checkout = self._request("eligible-debt")
        self._complete(checkout)
        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        draft.refresh_from_db()
        self.assertEqual(settlement.cong_no_chot, Decimal("100"))
        self.assertEqual(draft.tong_tien, Decimal("100"))
        self.assertIsNotNone(draft.ngay_phat_hanh)
        self.assertEqual(BuTruCongNoBangCoc.objects.count(), 1)
