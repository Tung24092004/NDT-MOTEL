import calendar
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from PIL import Image
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase
from django.utils import timezone

from core.dich_vu.tra_phong import (
    tao_yeu_cau_tra_phong,
    xac_nhan_ban_giao_va_tra_phong,
    xac_nhan_da_hoan_tien_coc_tra_phong,
)
from core.dich_vu.hoa_don import lap_ke_hoach_hoa_don_cuoi
from core.dich_vu.dieu_chinh_hoa_don import (
    tao_chung_tu_dieu_chinh_giam,
    tong_cong_no_hieu_luc,
)
from core.dich_vu.thanh_toan_hoa_don import settle_verified_invoice_payment
from core.dich_vu.xac_minh_chung_tu_ocr import expected_transfer_amount
from core.views_hoa_don import bao_cao_cong_no, hoa_don_cua_toi
from core.models import (
    BuTruCongNoBangCoc,
    ChungTuDieuChinhHoaDon,
    ChungTuThanhToan,
    CoSo,
    DatPhong,
    HoaDon,
    HopDong,
    LichSuThanhToan,
    NguoiThue,
    Phong,
    QuyetToanCocTraPhong,
    ThanhToanCocDatPhong,
)


def evidence_upload(name="evidence.png", color="white"):
    buffer = BytesIO()
    Image.new("RGB", (2, 2), color).save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


class AutomatedCheckoutTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("auto-checkout-admin", is_staff=True)
        self.user = User.objects.create_user("auto-checkout-tenant")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.user,
            ho_ten="Người thuê tự động",
            so_dien_thoai="0900000991",
            cccd="000000009991",
            trang_thai_luu_tru="dang_o",
        )
        self.facility = CoSo.objects.create(
            ten_co_so="Checkout automation", dia_chi="Test", quan="Test",
        )

    def context(
        self, *, deposit=Decimal("5000000"), actual_deposit=None,
        deposit_status="da_xac_nhan", fixed_electricity=Decimal("0"),
    ):
        actual_deposit = deposit if actual_deposit is None else actual_deposit
        is_confirmed = deposit_status == "da_xac_nhan"
        self.tenant.refresh_from_db()
        if self.tenant.trang_thai_luu_tru != "dang_o":
            self.tenant.trang_thai_luu_tru = "dang_o"
            self.tenant.save(update_fields=["trang_thai_luu_tru", "ngay_cap_nhat"])
        room = Phong.objects.create(
            co_so=self.facility,
            so_phong=f"AUTO-{Phong.objects.count() + 1}",
            gia_thue=Decimal("3000000"),
            dien_tich=20,
            tien_coc_mac_dinh=deposit,
            che_do_dien=(
                "phi_co_dinh" if fixed_electricity is not None else "cong_to_that"
            ),
            phi_dien_co_dinh=fixed_electricity,
            tien_nuoc_moi_khoi=Decimal("10000"),
            phi_dich_vu=Decimal("50000"),
            trang_thai="dang_thue",
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=room,
            ma_hien_thi=f"AUTO-{room.pk}",
            ngay_nhan_phong=self.today.replace(day=1),
            ngay_tra_du_kien=self.today + timedelta(days=60),
            so_thang_thue=2,
            tien_coc_du_kien=deposit,
            gia_thue_thang_tai_thoi_diem_dat=Decimal("3000000"),
            trang_thai="da_duyet",
        )
        payment = ThanhToanCocDatPhong.objects.create(
            dat_phong=booking,
            so_tien=deposit,
            so_tien_thuc_nhan=actual_deposit,
            so_lan=1,
            trang_thai=deposit_status,
            nguon_xac_nhan="admin_manual" if is_confirmed else "",
            thoi_diem_xac_nhan=timezone.now() if is_confirmed else None,
            thoi_diem_admin_xac_nhan=timezone.now(),
            thoi_diem_thuc_nhan=timezone.now(),
            ma_giao_dich_ngan_hang_xac_nhan="DEP-AUTO",
            ma_giao_dich_ngan_hang_xac_nhan_chuan=f"DEP-AUTO-{room.pk}",
            nguoi_xac_nhan=self.admin,
        )
        ChungTuThanhToan.objects.create(
            giao_dich_coc=payment,
            nguoi_tai_len=self.user,
            anh=evidence_upload(f"deposit-{room.pk}.png"),
            mime_type="image/png",
            ma_doi_chieu=payment.ma_tham_chieu,
            trang_thai="da_chap_nhan",
            nguoi_xu_ly=self.admin,
            thoi_diem_xu_ly=timezone.now(),
            nguon_chap_nhan="admin",
        )
        contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong=f"HD-AUTO-{room.pk}",
            ngay_bat_dau=self.today.replace(day=1),
            ngay_ket_thuc=self.today + timedelta(days=60),
            tien_coc=deposit,
            tien_coc_thuc_nhan=actual_deposit,
            tien_thue_thang=Decimal("3000000"),
            trang_thai="dang_hieu_luc",
        )
        checkout, _ = tao_yeu_cau_tra_phong(
            actor=self.user,
            contract_id=contract.pk,
            ngay_tra_du_kien=self.today,
            idempotency_key=f"auto-checkout-{room.pk}",
            ngan_hang_nhan="Vietcombank",
            so_tai_khoan_nhan=f"1000{room.pk:06d}",
            chu_tai_khoan_nhan="NGUOI THUE TU DONG",
        )
        return room, booking, payment, contract, checkout

    def set_final_charge(self, room, contract, amount):
        contract.tien_thue_thang = Decimal("0")
        contract.save(update_fields=["tien_thue_thang", "ngay_cap_nhat"])
        room.phi_dien_co_dinh = Decimal("0")
        room.tien_nuoc_moi_khoi = Decimal("0")
        room.phi_dich_vu = Decimal(str(amount))
        room.save(update_fields=[
            "phi_dien_co_dinh", "tien_nuoc_moi_khoi", "phi_dich_vu",
            "ngay_cap_nhat",
        ])

    def adjusted_invoice_context(self):
        room, booking, _, contract, checkout = self.context(
            deposit=Decimal("3400000"),
        )
        current_start = self.today.replace(day=1)
        previous_end = current_start - timedelta(days=1)
        previous_start = previous_end.replace(day=1)
        booking.ngay_nhan_phong = previous_start
        booking.save(update_fields=["ngay_nhan_phong", "ngay_cap_nhat"])
        contract.ngay_bat_dau = previous_start
        contract.save(update_fields=["ngay_bat_dau", "ngay_cap_nhat"])
        original = HoaDon.objects.create(
            hop_dong=contract,
            thang=previous_start.month,
            nam=previous_start.year,
            tien_phong=Decimal("5315000"),
            han_thanh_toan=previous_end,
            trang_thai="chua_thanh_toan",
            ngay_phat_hanh=timezone.now(),
        )
        self.set_final_charge(room, contract, "1586940")
        xac_nhan_ban_giao_va_tra_phong(
            request_id=checkout.pk,
            actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )
        final_invoice = HoaDon.objects.exclude(pk=original.pk).get(
            hop_dong=contract,
        )
        settlement = QuyetToanCocTraPhong.objects.get(
            yeu_cau_tra_phong=checkout,
        )
        return contract, original, final_invoice, settlement

    def test_one_confirmation_publishes_final_invoice_and_settles_deposit(self):
        room, _, _, contract, checkout = self.context()
        completed, changed = xac_nhan_ban_giao_va_tra_phong(
            request_id=checkout.pk,
            actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )
        self.assertTrue(changed)
        invoice = HoaDon.objects.get(hop_dong=contract)
        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.assertEqual(invoice.trang_thai, "chua_thanh_toan")
        self.assertEqual(timezone.localtime(invoice.ngay_phat_hanh).date(), self.today)
        self.assertEqual(invoice.tien_dien, Decimal("0"))
        self.assertEqual(invoice.tien_nuoc, Decimal("10000"))
        self.assertEqual(invoice.tien_dich_vu, Decimal("50000"))
        self.assertEqual(settlement.cong_no_chot, invoice.tong_tien)
        self.assertEqual(settlement.trang_thai_hoan, "cho_hoan_tien")
        contract.refresh_from_db()
        self.assertEqual(contract.trang_thai, "da_huy")
        retry, retry_changed = xac_nhan_ban_giao_va_tra_phong(
            request_id=completed.pk,
            actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )
        self.assertFalse(retry_changed)
        self.assertEqual(HoaDon.objects.filter(hop_dong=contract).count(), 1)

    def test_metered_final_invoice_requires_valid_actual_readings(self):
        room, _, _, contract, checkout = self.context(fixed_electricity=None)
        room.tien_dien_moi_so = Decimal("4000")
        room.save(update_fields=["tien_dien_moi_so"])
        with self.assertRaises(ValidationError):
            xac_nhan_ban_giao_va_tra_phong(
                request_id=checkout.pk,
                actor=self.admin,
                tinh_trang_ban_giao="san_sang_cho_thue",
            )
        with self.assertRaises(ValidationError):
            xac_nhan_ban_giao_va_tra_phong(
                request_id=checkout.pk,
                actor=self.admin,
                tinh_trang_ban_giao="san_sang_cho_thue",
                chi_so_dien_cu="120",
                chi_so_dien_moi="100",
            )
        self.assertFalse(HoaDon.objects.filter(hop_dong=contract).exists())
        contract.refresh_from_db()
        self.assertEqual(contract.trang_thai, "dang_hieu_luc")
        xac_nhan_ban_giao_va_tra_phong(
            request_id=checkout.pk,
            actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
            chi_so_dien_cu="100",
            chi_so_dien_moi="120",
        )
        self.assertEqual(HoaDon.objects.get(hop_dong=contract).tien_dien, Decimal("80000"))

    def test_missing_electricity_price_blocks_and_rolls_back(self):
        room, _, _, contract, checkout = self.context(fixed_electricity=None)
        room.tien_dien_moi_so = Decimal("0")
        room.save(update_fields=["tien_dien_moi_so", "ngay_cap_nhat"])
        with self.assertRaises(ValidationError):
            xac_nhan_ban_giao_va_tra_phong(
                request_id=checkout.pk, actor=self.admin,
                tinh_trang_ban_giao="san_sang_cho_thue",
                chi_so_dien_cu="100", chi_so_dien_moi="120",
            )
        contract.refresh_from_db()
        checkout.refresh_from_db()
        self.assertEqual(contract.trang_thai, "dang_hieu_luc")
        self.assertEqual(checkout.trang_thai, "cho_xac_nhan")
        self.assertFalse(HoaDon.objects.filter(hop_dong=contract).exists())

    def test_legacy_contract_without_evidenced_deposit_is_blocked(self):
        _, _, payment, contract, checkout = self.context()
        payment.chung_tu.delete()
        payment.trang_thai = "chua_thanh_toan"
        payment.so_tien_thuc_nhan = None
        payment.nguon_xac_nhan = ""
        payment.thoi_diem_xac_nhan = None
        payment.thoi_diem_admin_xac_nhan = None
        payment.thoi_diem_thuc_nhan = None
        payment.ma_giao_dich_ngan_hang_xac_nhan = ""
        payment.ma_giao_dich_ngan_hang_xac_nhan_chuan = None
        payment.nguoi_xac_nhan = None
        payment.save()
        with self.assertRaisesMessage(ValidationError, "không có giao dịch thực nhận"):
            xac_nhan_ban_giao_va_tra_phong(
                request_id=checkout.pk,
                actor=self.admin,
                tinh_trang_ban_giao="san_sang_cho_thue",
            )
        contract.refresh_from_db()
        self.assertEqual(contract.trang_thai, "dang_hieu_luc")
        self.assertFalse(QuyetToanCocTraPhong.objects.exists())

    def test_refund_requires_evidence_and_is_idempotent(self):
        _, _, _, _, checkout = self.context()
        xac_nhan_ban_giao_va_tra_phong(
            request_id=checkout.pk,
            actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )
        with self.assertRaisesMessage(ValidationError, "chứng từ"):
            xac_nhan_da_hoan_tien_coc_tra_phong(
                request_id=checkout.pk,
                actor=self.admin,
                refund_reference="REF-AUTO-1",
            )
        settlement, changed = xac_nhan_da_hoan_tien_coc_tra_phong(
            request_id=checkout.pk,
            actor=self.admin,
            refund_reference="REF-AUTO-1",
            uploaded_evidence=evidence_upload("refund.png"),
        )
        self.assertTrue(changed)
        self.assertEqual(settlement.trang_thai_hoan, "da_hoan_tien")
        self.assertEqual(settlement.chung_tu_hoan_tien.trang_thai, "da_chap_nhan")
        retry, retry_changed = xac_nhan_da_hoan_tien_coc_tra_phong(
            request_id=checkout.pk,
            actor=self.admin,
            refund_reference="REF-AUTO-1",
        )
        self.assertFalse(retry_changed)
        self.assertEqual(retry.pk, settlement.pk)

    def test_zero_short_and_equal_deposit_cases_use_only_actual_evidenced_money(self):
        room, _, _, contract, checkout = self.context(deposit=Decimal("0"))
        self.set_final_charge(room, contract, "100")
        xac_nhan_ban_giao_va_tra_phong(
            request_id=checkout.pk, actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )
        zero = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.assertEqual(zero.tien_coc_thuc_nhan, Decimal("0"))
        self.assertEqual(zero.so_con_thieu, Decimal("100"))

        room, _, _, contract, checkout = self.context(
            deposit=Decimal("1000"), actual_deposit=Decimal("600"),
            deposit_status="da_doi_soat_thieu",
        )
        self.set_final_charge(room, contract, "500")
        xac_nhan_ban_giao_va_tra_phong(
            request_id=checkout.pk, actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )
        short = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.assertEqual(short.tien_coc_thuc_nhan, Decimal("600"))
        self.assertEqual(short.tien_hoan, Decimal("100"))

        room, _, _, contract, checkout = self.context(deposit=Decimal("500"))
        self.set_final_charge(room, contract, "500")
        xac_nhan_ban_giao_va_tra_phong(
            request_id=checkout.pk, actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )
        equal = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.assertEqual(equal.tien_hoan, Decimal("0"))
        self.assertEqual(equal.so_con_thieu, Decimal("0"))

    def test_final_invoice_proration_for_first_middle_and_last_day(self):
        room, _, _, contract, _ = self.context()
        days = calendar.monthrange(self.today.year, self.today.month)[1]
        contract.tien_thue_thang = Decimal(days * 100)
        contract.save(update_fields=["tien_thue_thang", "ngay_cap_nhat"])
        room.tien_nuoc_moi_khoi = Decimal("0")
        room.phi_dich_vu = Decimal("0")
        room.save(update_fields=["tien_nuoc_moi_khoi", "phi_dich_vu", "ngay_cap_nhat"])
        first = self.today.replace(day=1)
        last = self.today.replace(day=days)
        first_plan = lap_ke_hoach_hoa_don_cuoi(contract=contract, handover_date=first)
        middle_plan = lap_ke_hoach_hoa_don_cuoi(contract=contract, handover_date=self.today)
        last_plan = lap_ke_hoach_hoa_don_cuoi(contract=contract, handover_date=last)
        self.assertEqual(first_plan.tien_phong, Decimal("100"))
        self.assertEqual(middle_plan.tien_phong, Decimal(self.today.day * 100))
        self.assertEqual(last_plan.tien_phong, Decimal(days * 100))

    def test_october_28_rent_regression_rounds_to_438710(self):
        room, booking, _, contract, _ = self.context()
        contract.ngay_bat_dau = date(2026, 10, 28)
        contract.ngay_ket_thuc = date(2026, 11, 27)
        contract.tien_thue_thang = Decimal("3400000")
        contract.save(update_fields=[
            "ngay_bat_dau", "ngay_ket_thuc", "tien_thue_thang", "ngay_cap_nhat",
        ])
        booking.ngay_nhan_phong = contract.ngay_bat_dau
        booking.ngay_tra_du_kien = contract.ngay_ket_thuc
        booking.save(update_fields=[
            "ngay_nhan_phong", "ngay_tra_du_kien", "ngay_cap_nhat",
        ])
        room.phi_dien_co_dinh = Decimal("0")
        room.tien_nuoc_moi_khoi = Decimal("0")
        room.phi_dich_vu = Decimal("0")
        room.save(update_fields=[
            "phi_dien_co_dinh", "tien_nuoc_moi_khoi", "phi_dich_vu", "ngay_cap_nhat",
        ])

        plan = lap_ke_hoach_hoa_don_cuoi(
            contract=contract,
            handover_date=date(2026, 10, 31),
        )

        self.assertEqual(plan.so_ngay_tinh, 4)
        self.assertEqual(plan.tong_so_ngay_ky, 31)
        self.assertEqual(plan.tien_phong, Decimal("438710"))

    def test_published_same_period_invoice_blocks_without_mutation(self):
        _, _, _, contract, checkout = self.context()
        HoaDon.objects.create(
            hop_dong=contract, thang=self.today.month, nam=self.today.year,
            tien_phong=Decimal("100"), han_thanh_toan=self.today,
            trang_thai="chua_thanh_toan", ngay_phat_hanh=timezone.now(),
        )
        with self.assertRaises(ValidationError):
            xac_nhan_ban_giao_va_tra_phong(
                request_id=checkout.pk, actor=self.admin,
                tinh_trang_ban_giao="san_sang_cho_thue",
            )
        contract.refresh_from_db()
        checkout.refresh_from_db()
        self.assertEqual(contract.trang_thai, "dang_hieu_luc")
        self.assertEqual(checkout.trang_thai, "cho_xac_nhan")
        self.assertFalse(QuyetToanCocTraPhong.objects.exists())

    def test_same_period_draft_with_pending_evidence_blocks(self):
        _, _, _, contract, checkout = self.context()
        draft = HoaDon.objects.create(
            hop_dong=contract, thang=self.today.month, nam=self.today.year,
            tien_phong=Decimal("100"), han_thanh_toan=self.today,
            trang_thai="draft",
        )
        ChungTuThanhToan.objects.create(
            hoa_don=draft, so_lan=1, nguoi_tai_len=self.user,
            anh=evidence_upload("pending-invoice.png", "blue"),
            mime_type="image/png", ma_doi_chieu="PENDING-INVOICE",
        )
        with self.assertRaises(ValidationError):
            xac_nhan_ban_giao_va_tra_phong(
                request_id=checkout.pk, actor=self.admin,
                tinh_trang_ban_giao="san_sang_cho_thue",
            )
        draft.refresh_from_db()
        self.assertEqual(draft.trang_thai, "draft")
        self.assertFalse(QuyetToanCocTraPhong.objects.exists())

    def test_partially_paid_prior_invoice_is_counted_once(self):
        room, booking, _, contract, checkout = self.context(deposit=Decimal("1000"))
        current_start = self.today.replace(day=1)
        previous_end = current_start - timedelta(days=1)
        previous_start = previous_end.replace(day=1)
        booking.ngay_nhan_phong = previous_start
        booking.save(update_fields=["ngay_nhan_phong", "ngay_cap_nhat"])
        contract.ngay_bat_dau = previous_start
        contract.tien_thue_thang = Decimal("0")
        contract.save(update_fields=["ngay_bat_dau", "tien_thue_thang", "ngay_cap_nhat"])
        prior = HoaDon.objects.create(
            hop_dong=contract, thang=previous_start.month, nam=previous_start.year,
            tien_phong=Decimal("400"), han_thanh_toan=previous_end,
            trang_thai="chua_thanh_toan", ngay_phat_hanh=timezone.now(),
        )
        LichSuThanhToan.objects.create(
            hoa_don=prior, so_tien=Decimal("150"), phuong_thuc="chuyen_khoan",
            ma_giao_dich="PARTIAL-150", nguoi_thuc_hien=self.admin,
        )
        self.set_final_charge(room, contract, "100")
        xac_nhan_ban_giao_va_tra_phong(
            request_id=checkout.pk, actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )
        settlement = QuyetToanCocTraPhong.objects.get(yeu_cau_tra_phong=checkout)
        self.assertEqual(settlement.cong_no_chot, Decimal("350"))
        self.assertEqual(settlement.tien_bu_tru_cong_no, Decimal("350"))
        prior.refresh_from_db()
        self.assertEqual(prior.con_no, Decimal("0"))

    def test_multi_invoice_shortfall_matches_sum_after_single_deposit_offset(self):
        room, booking, _, contract, checkout = self.context(
            deposit=Decimal("3400000"),
        )
        current_start = self.today.replace(day=1)
        previous_end = current_start - timedelta(days=1)
        previous_start = previous_end.replace(day=1)
        booking.ngay_nhan_phong = previous_start
        booking.save(update_fields=["ngay_nhan_phong", "ngay_cap_nhat"])
        contract.ngay_bat_dau = previous_start
        contract.save(update_fields=["ngay_bat_dau", "ngay_cap_nhat"])
        prior = HoaDon.objects.create(
            hop_dong=contract,
            thang=previous_start.month,
            nam=previous_start.year,
            tien_phong=Decimal("5315000"),
            han_thanh_toan=previous_end,
            trang_thai="chua_thanh_toan",
            ngay_phat_hanh=timezone.now(),
        )
        self.set_final_charge(room, contract, "1586940")

        xac_nhan_ban_giao_va_tra_phong(
            request_id=checkout.pk,
            actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )

        settlement = QuyetToanCocTraPhong.objects.get(
            yeu_cau_tra_phong=checkout,
        )
        final_invoice = HoaDon.objects.exclude(pk=prior.pk).get(
            hop_dong=contract,
        )
        prior.refresh_from_db()
        self.assertEqual(settlement.cong_no_chot, Decimal("6901940"))
        self.assertEqual(settlement.tien_bu_tru_cong_no, Decimal("3400000"))
        self.assertEqual(prior.tien_bu_tru_coc, Decimal("3400000"))
        self.assertEqual(prior.con_no, Decimal("1915000"))
        self.assertEqual(final_invoice.con_no, Decimal("1586940"))
        self.assertEqual(
            prior.con_no + final_invoice.con_no,
            settlement.so_con_thieu,
        )
        self.assertEqual(BuTruCongNoBangCoc.objects.count(), 1)

        factory = RequestFactory()
        tenant_request = factory.get("/hoa-don-cua-toi/")
        tenant_request.user = self.user
        admin_request = factory.get("/bao-cao-cong-no/")
        admin_request.user = self.admin
        with patch(
            "core.views_hoa_don.render",
            side_effect=lambda _request, _template, context: context,
        ):
            tenant_context = hoa_don_cua_toi(tenant_request)
            admin_context = bao_cao_cong_no(admin_request)

        self.assertEqual(tenant_context["tong_con_lai"], settlement.so_con_thieu)
        admin_total = sum(
            item.so_tien_con_no
            for item in admin_context["hoa_don"]
            if item.hop_dong_id == contract.pk
        )
        self.assertEqual(admin_total, settlement.so_con_thieu)

    def test_valid_adjustment_preserves_original_invoice_and_settlement(self):
        contract, original, final_invoice, settlement = self.adjusted_invoice_context()
        original_total = original.tong_tien
        original_offset = original.tien_bu_tru_coc
        snapshot_shortfall = settlement.so_con_thieu

        document, created = tao_chung_tu_dieu_chinh_giam(
            invoice_id=original.pk,
            amount="2961290",
            reason="Dieu chinh tien phong tinh thua",
            actor=self.admin,
            reference="ADJ-HD16-202610",
        )

        self.assertTrue(created)
        self.assertEqual(document.so_tien, Decimal("2961290"))
        original.refresh_from_db()
        final_invoice.refresh_from_db()
        settlement.refresh_from_db()
        self.assertEqual(original.tong_tien, original_total)
        self.assertEqual(original.tien_bu_tru_coc, original_offset)
        self.assertEqual(settlement.so_con_thieu, snapshot_shortfall)
        self.assertEqual(original.con_no, Decimal("0"))
        self.assertEqual(final_invoice.con_no, Decimal("540650"))
        self.assertEqual(
            tong_cong_no_hieu_luc(
                contract=contract,
                tenant=self.tenant,
            ),
            Decimal("540650"),
        )

    def test_adjustment_reference_is_idempotent_and_cannot_be_reused(self):
        _, original, _, _ = self.adjusted_invoice_context()
        first, created = tao_chung_tu_dieu_chinh_giam(
            invoice_id=original.pk, amount="100000", reason="Sai don gia",
            actor=self.admin, reference="ADJ-IDEMPOTENT-1",
        )
        retry, retry_created = tao_chung_tu_dieu_chinh_giam(
            invoice_id=original.pk, amount="100000", reason="Sai don gia",
            actor=self.admin, reference="ADJ-IDEMPOTENT-1",
        )
        self.assertTrue(created)
        self.assertFalse(retry_created)
        self.assertEqual(retry.pk, first.pk)
        self.assertEqual(ChungTuDieuChinhHoaDon.objects.count(), 1)
        with self.assertRaises(ValidationError):
            tao_chung_tu_dieu_chinh_giam(
                invoice_id=original.pk, amount="100001", reason="Sai don gia",
                actor=self.admin, reference="ADJ-IDEMPOTENT-1",
            )

    def test_adjustment_cannot_exceed_effective_or_source_obligation(self):
        _, original, _, _ = self.adjusted_invoice_context()
        with self.assertRaises(ValidationError):
            tao_chung_tu_dieu_chinh_giam(
                invoice_id=original.pk, amount="3501941", reason="Qua cong no",
                actor=self.admin, reference="ADJ-OVER-DEBT",
            )
        with self.assertRaises(ValidationError):
            tao_chung_tu_dieu_chinh_giam(
                invoice_id=original.pk, amount="5315001", reason="Qua hoa don",
                actor=self.admin, reference="ADJ-OVER-SOURCE",
            )
        self.assertFalse(ChungTuDieuChinhHoaDon.objects.exists())

    def test_payment_after_adjustment_uses_only_effective_balance(self):
        _, original, final_invoice, _ = self.adjusted_invoice_context()
        tao_chung_tu_dieu_chinh_giam(
            invoice_id=original.pk, amount="2961290",
            reason="Dieu chinh tien phong tinh thua", actor=self.admin,
            reference="ADJ-BEFORE-PAYMENT",
        )
        self.assertEqual(expected_transfer_amount(final_invoice), Decimal("540650"))
        final_invoice.trang_thai = "cho_xac_nhan"
        final_invoice.phuong_thuc = "tien_mat"
        final_invoice.save(update_fields=["trang_thai", "phuong_thuc", "ngay_cap_nhat"])
        result = settle_verified_invoice_payment(
            invoice_id=final_invoice.pk,
            amount="540650",
            actor=self.admin,
        )
        self.assertTrue(result.settled)
        final_invoice.refresh_from_db()
        self.assertEqual(final_invoice.con_no, Decimal("0"))
        self.assertEqual(final_invoice.da_thu, Decimal("540650"))

    def test_adjusted_debt_is_identical_for_tenant_and_admin(self):
        contract, original, _, settlement = self.adjusted_invoice_context()
        tao_chung_tu_dieu_chinh_giam(
            invoice_id=original.pk, amount="2961290",
            reason="Dieu chinh tien phong tinh thua", actor=self.admin,
            reference="ADJ-SYNC-VIEWS",
        )
        factory = RequestFactory()
        tenant_request = factory.get("/hoa-don-cua-toi/")
        tenant_request.user = self.user
        admin_request = factory.get("/bao-cao-cong-no/")
        admin_request.user = self.admin
        with patch(
            "core.views_hoa_don.render",
            side_effect=lambda _request, _template, context: context,
        ):
            tenant_context = hoa_don_cua_toi(tenant_request)
            admin_context = bao_cao_cong_no(admin_request)

        expected = settlement.so_con_thieu - Decimal("2961290")
        self.assertEqual(expected, Decimal("540650"))
        self.assertEqual(tenant_context["tong_con_lai"], expected)
        admin_total = sum(
            item.so_tien_con_no
            for item in admin_context["hoa_don"]
            if item.hop_dong_id == contract.pk
        )
        self.assertEqual(admin_total, expected)

    def test_failure_after_invoice_publish_rolls_back_everything(self):
        _, _, _, contract, checkout = self.context()
        with patch(
            "core.dich_vu.tra_phong._record_checkout_deposit_settlement",
            side_effect=ValidationError("Lá»—i giá»¯a transaction"),
        ):
            with self.assertRaises(ValidationError):
                xac_nhan_ban_giao_va_tra_phong(
                    request_id=checkout.pk, actor=self.admin,
                    tinh_trang_ban_giao="san_sang_cho_thue",
                )
        contract.refresh_from_db()
        checkout.refresh_from_db()
        self.assertEqual(contract.trang_thai, "dang_hieu_luc")
        self.assertEqual(checkout.trang_thai, "cho_xac_nhan")
        self.assertFalse(HoaDon.objects.filter(hop_dong=contract).exists())
        self.assertFalse(QuyetToanCocTraPhong.objects.exists())

    def test_refund_reference_and_image_cannot_be_reused(self):
        _, _, _, _, first_checkout = self.context()
        _, _, _, _, second_checkout = self.context()
        for checkout in (first_checkout, second_checkout):
            xac_nhan_ban_giao_va_tra_phong(
                request_id=checkout.pk, actor=self.admin,
                tinh_trang_ban_giao="san_sang_cho_thue",
            )
        xac_nhan_da_hoan_tien_coc_tra_phong(
            request_id=first_checkout.pk, actor=self.admin,
            refund_reference="REF-UNIQUE-1",
            uploaded_evidence=evidence_upload("refund-one.png", "red"),
        )
        with self.assertRaises(ValidationError):
            xac_nhan_da_hoan_tien_coc_tra_phong(
                request_id=second_checkout.pk, actor=self.admin,
                refund_reference="REF-UNIQUE-1",
                uploaded_evidence=evidence_upload("refund-two.png", "green"),
            )
        with self.assertRaises(ValidationError):
            xac_nhan_da_hoan_tien_coc_tra_phong(
                request_id=second_checkout.pk, actor=self.admin,
                refund_reference="REF-UNIQUE-2",
                uploaded_evidence=evidence_upload("refund-copy.png", "red"),
            )
