from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from core.dich_vu.tra_phong import (
    kiem_tra_dieu_kien_gui,
    tao_yeu_cau_tra_phong,
    tu_choi_yeu_cau_tra_phong,
    xac_nhan_ban_giao_va_tra_phong,
)
from core.dich_vu.luu_tru import (
    du_dieu_kien_dang_ky_face_id,
    lay_hop_dong_luu_tru_hien_tai,
)
from core.dich_vu.phong_cong_khai import dieu_kien_giu_cho_hop_le
from core.models import (
    CoSo,
    DanhTinhNguoiOCung,
    DatPhong,
    FaceProfile,
    HoaDon,
    HopDong,
    NguoiOCungPhong,
    NguoiThue,
    Phong,
    QuyenRaVao,
    ThongBao,
    YeuCauTraPhong,
)


class CheckoutFoundation01CTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("checkout-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("checkout-tenant")
        self.other_user = User.objects.create_user("checkout-other")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Checkout Tenant",
            so_dien_thoai="0900000001",
            cccd="000000000001",
        )
        facility = CoSo.objects.create(
            ten_co_so="Checkout Test",
            dia_chi="Test",
            quan="Test",
        )
        self.room = Phong.objects.create(
            co_so=facility,
            so_phong="CO1",
            gia_thue=Decimal("100"),
            dien_tich=20,
            tien_coc_mac_dinh=Decimal("100"),
            che_do_dien="phi_co_dinh",
            phi_dien_co_dinh=Decimal("0"),
        )
        self.booking = DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=self.room,
            ma_hien_thi="DP-01C-001",
            ngay_nhan_phong=self.today,
            ngay_tra_du_kien=self.today + timedelta(days=30),
            so_thang_thue=1,
            trang_thai="da_duyet",
        )
        self.contract = HopDong.objects.create(
            dat_phong=self.booking,
            so_hop_dong="HD-CHECKOUT-01C",
            ngay_bat_dau=self.today,
            ngay_ket_thuc=self.today + timedelta(days=30),
            tien_thue_thang=Decimal("100"),
            trang_thai="dang_hieu_luc",
        )
        self.tenant_right = QuyenRaVao.objects.create(
            phong=self.room,
            nguoi_thue=self.tenant,
            hop_dong=self.contract,
            nguon_cap="thu_cong",
            loai_quyen="chu_phong",
            trang_thai="hoat_dong",
            ngay_bat_dau=self.today,
            ngay_ket_thuc=self.contract.ngay_ket_thuc,
        )
        self.face_profile = FaceProfile.objects.create(
            nguoi_thue=self.tenant,
            loai_chu_the="nguoi_thue",
            trang_thai="da_xac_thuc",
            dong_y_du_lieu_khuon_mat=True,
            face_encoding="checkout-test-vector",
        )
        identity = DanhTinhNguoiOCung.objects.create(cccd="000000000002")
        self.cotenant = NguoiOCungPhong.objects.create(
            hop_dong=self.contract,
            identity=identity,
            ho_ten="Checkout Cotenant",
            ngay_vao=self.today,
            trang_thai="dang_o",
            da_xac_minh_boi_admin=False,
        )
        self.cotenant_right = QuyenRaVao.objects.create(
            phong=self.room,
            nguoi_o_cung=self.cotenant,
            hop_dong=self.contract,
            nguon_cap="duyet_ghep",
            loai_quyen="nguoi_o_cung",
            trang_thai="hoat_dong",
            ngay_bat_dau=self.today,
            ngay_ket_thuc=self.contract.ngay_ket_thuc,
        )

    def _create_request(self, key="checkout-request"):
        return tao_yeu_cau_tra_phong(
            actor=self.tenant_user,
            contract_id=self.contract.pk,
            ngay_tra_du_kien=self.today,
            idempotency_key=key,
            ghi_chu="Please arrange handover.",
            ngan_hang_nhan="Vietcombank",
            so_tai_khoan_nhan="0123456789",
            chu_tai_khoan_nhan="CHECKOUT TENANT",
        )

    def test_duplicate_request_is_idempotent_and_single_pending(self):
        request, changed = self._create_request("checkout-duplicate-1")
        retry, retry_changed = self._create_request("checkout-duplicate-1")
        pending, pending_changed = self._create_request("checkout-duplicate-2")

        self.assertTrue(changed)
        self.assertFalse(retry_changed)
        self.assertFalse(pending_changed)
        self.assertEqual(request.pk, retry.pk)
        self.assertEqual(request.pk, pending.pk)
        self.assertEqual(
            YeuCauTraPhong.objects.filter(
                hop_dong=self.contract,
                trang_thai="cho_xac_nhan",
            ).count(),
            1,
        )

    def test_tenant_and_admin_authorization_are_enforced(self):
        with self.assertRaises(ValidationError):
            tao_yeu_cau_tra_phong(
                actor=self.other_user,
                contract_id=self.contract.pk,
                ngay_tra_du_kien=self.today,
                idempotency_key="checkout-forbidden-create",
                ngan_hang_nhan="Vietcombank",
                so_tai_khoan_nhan="0123456789",
                chu_tai_khoan_nhan="OTHER TENANT",
            )

        request, _ = self._create_request("checkout-forbidden-confirm")
        with self.assertRaises(ValidationError):
            xac_nhan_ban_giao_va_tra_phong(
                request_id=request.pk,
                actor=self.other_user,
                tinh_trang_ban_giao="san_sang_cho_thue",
            )
        with self.assertRaises(ValidationError):
            tu_choi_yeu_cau_tra_phong(
                request_id=request.pk,
                actor=self.other_user,
                ly_do="No permission",
            )

    def test_completion_is_idempotent_and_closes_dependents_and_access(self):
        request, _ = self._create_request("checkout-complete")
        completed, changed = xac_nhan_ban_giao_va_tra_phong(
            request_id=request.pk,
            actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
            ghi_chu="Keys received.",
        )
        retry, retry_changed = xac_nhan_ban_giao_va_tra_phong(
            request_id=request.pk,
            actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )

        self.assertTrue(changed)
        self.assertFalse(retry_changed)
        self.assertEqual(completed.pk, retry.pk)
        self.contract.refresh_from_db()
        self.booking.refresh_from_db()
        self.room.refresh_from_db()
        self.tenant.refresh_from_db()
        self.cotenant.refresh_from_db()
        self.tenant_right.refresh_from_db()
        self.cotenant_right.refresh_from_db()
        self.face_profile.refresh_from_db()
        self.assertEqual(self.contract.trang_thai, "da_huy")
        self.assertEqual(self.booking.trang_thai, "da_duyet")
        self.assertEqual(self.room.trang_thai, "trong")
        self.assertEqual(self.room.trang_thai_nghiep_vu(), "trong")
        self.assertFalse(
            DatPhong.objects.filter(pk=self.booking.pk)
            .filter(dieu_kien_giu_cho_hop_le())
            .exists()
        )
        self.assertEqual(self.tenant.trang_thai_luu_tru, "da_tra_phong")
        self.assertEqual(self.cotenant.trang_thai, "da_roi")
        self.assertEqual(self.tenant_right.trang_thai, "bi_thu_hoi")
        self.assertEqual(self.cotenant_right.trang_thai, "bi_thu_hoi")
        self.assertEqual(self.face_profile.trang_thai, "da_xac_thuc")
        self.assertFalse(
            du_dieu_kien_dang_ky_face_id(
                self.face_profile,
                self.contract,
            ).du_dieu_kien
        )
        self.assertIsNone(lay_hop_dong_luu_tru_hien_tai(nguoi_thue=self.tenant))
        self.assertFalse(
            kiem_tra_dieu_kien_gui(
                actor=self.tenant_user,
                contract_id=self.contract.pk,
            ).du_dieu_kien
        )
        self.assertEqual(completed.nguon_ket_thuc, "tra_phong_ban_giao")
        self.assertTrue(
            ThongBao.objects.filter(
                nguoi_thue=self.tenant,
                ma_tham_chieu=f"CHECKOUT_REQUEST:{completed.pk}:COMPLETED",
            ).exists()
        )

    def test_debt_is_a_warning_and_invoice_is_not_changed(self):
        previous_month_end = self.today.replace(day=1) - timedelta(days=1)
        previous_month_start = previous_month_end.replace(day=1)
        self.contract.ngay_bat_dau = previous_month_start
        self.contract.save(update_fields=["ngay_bat_dau", "ngay_cap_nhat"])
        invoice = HoaDon.objects.create(
            hop_dong=self.contract,
            thang=previous_month_start.month,
            nam=previous_month_start.year,
            tien_phong=Decimal("250"),
            han_thanh_toan=self.today,
            trang_thai="chua_thanh_toan",
            ngay_phat_hanh=timezone.now(),
        )
        request, _ = self._create_request("checkout-debt")
        completed, changed = xac_nhan_ban_giao_va_tra_phong(
            request_id=request.pk,
            actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )

        self.assertTrue(changed)
        invoice.refresh_from_db()
        self.assertEqual(invoice.trang_thai, "chua_thanh_toan")
        self.assertEqual(invoice.con_no, Decimal("250"))
        expected_total_debt = sum(
            (
                item.con_no
                for item in HoaDon.objects.filter(hop_dong=self.contract)
            ),
            Decimal("0"),
        )
        self.assertEqual(
            completed.kiem_tra_he_thong["luc_hoan_tat"]["tong_con_no"],
            str(expected_total_debt),
        )

    def test_expired_contract_cancels_pending_request_without_recheckout(self):
        self.contract.ngay_ket_thuc = self.today - timedelta(days=1)
        self.contract.save(update_fields=["ngay_ket_thuc", "ngay_cap_nhat"])
        request = YeuCauTraPhong.objects.create(
            hop_dong=self.contract,
            nguoi_thue=self.tenant,
            phong=self.room,
            ngay_tra_du_kien=self.today - timedelta(days=1),
            ma_idempotency="checkout-expired",
        )

        cancelled, changed = xac_nhan_ban_giao_va_tra_phong(
            request_id=request.pk,
            actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )

        self.assertTrue(changed)
        self.assertEqual(cancelled.trang_thai, "da_huy")
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.trang_thai, "da_het_han")

    def test_maintenance_keeps_room_out_of_available_inventory(self):
        request, _ = self._create_request("checkout-maintenance")
        completed, _ = xac_nhan_ban_giao_va_tra_phong(
            request_id=request.pk,
            actor=self.admin,
            tinh_trang_ban_giao="can_bao_tri",
        )

        self.room.refresh_from_db()
        self.assertEqual(completed.trang_thai, "da_hoan_tat")
        self.assertEqual(self.room.trang_thai, "bao_tri")

    def test_maintenance_conflict_rolls_back_checkout(self):
        DatPhong.objects.create(
            nguoi_thue=self.tenant,
            phong=self.room,
            ma_hien_thi="DP-01C-002",
            ngay_nhan_phong=self.today + timedelta(days=1),
            ngay_tra_du_kien=self.today + timedelta(days=31),
            so_thang_thue=1,
            trang_thai="da_duyet",
        )
        request, _ = self._create_request("checkout-maintenance-conflict")

        with self.assertRaises(ValidationError):
            xac_nhan_ban_giao_va_tra_phong(
                request_id=request.pk,
                actor=self.admin,
                tinh_trang_ban_giao="can_bao_tri",
            )

        request.refresh_from_db()
        self.contract.refresh_from_db()
        self.tenant.refresh_from_db()
        self.assertEqual(request.trang_thai, "cho_xac_nhan")
        self.assertEqual(self.contract.trang_thai, "dang_hieu_luc")
        self.assertEqual(self.tenant.trang_thai_luu_tru, "dang_o")
