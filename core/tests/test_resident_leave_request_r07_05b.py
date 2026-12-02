"""R07-05B service and model tests for resident self-leave requests."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from core.dich_vu.yeu_cau_nguoi_o_cung import (
    cancel_self_leave_request, confirm_self_leave_request,
    create_self_leave_request, reject_self_leave_request,
)
from core.models import (
    CoSo, DanhTinhNguoiOCung, DatPhong, HopDong,
    LienKetDanhTinhDaXacMinh, NguoiOCungPhong, NguoiThue, Phong,
    QuyenRaVao, ThongBao, YeuCauRoiLuuTruNguoiOCung,
)


class ResidentLeaveRequestR0705BTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("r0705b-admin", is_staff=True)
        self.owner_user = User.objects.create_user("r0705b-owner")
        self.user = User.objects.create_user("r0705b-resident")
        self.other_user = User.objects.create_user("r0705b-other")
        self.unrelated = User.objects.create_user("r0705b-unrelated")
        owner = NguoiThue.objects.create(tai_khoan=self.owner_user, ho_ten="Owner",
                                         so_dien_thoai="07050001", cccd="000000070501")
        facility = CoSo.objects.create(ten_co_so="R07-05B", dia_chi="Test", quan="Test")
        room = Phong.objects.create(co_so=facility, so_phong="R705B", gia_thue=Decimal("100"),
                                    dien_tich=20, so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"))
        booking = DatPhong.objects.create(nguoi_thue=owner, phong=room, ma_hien_thi="DP-R705B",
                                          ngay_nhan_phong=self.today, ngay_tra_du_kien=self.today + timedelta(days=30),
                                          so_thang_thue=1, trang_thai="da_duyet")
        self.contract = HopDong.objects.create(dat_phong=booking, so_hop_dong="HD-R705B",
                                               ngay_bat_dau=self.today, ngay_ket_thuc=self.today + timedelta(days=30),
                                               tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc", cho_phep_ghep=True)
        self.resident = self._resident(self.user, "000000070502", "Own resident")
        self.other_resident = self._resident(self.other_user, "000000070503", "Other resident")
        self.right = QuyenRaVao.objects.create(phong=room, nguoi_o_cung=self.resident, hop_dong=self.contract,
                                               nguon_cap="duyet_ghep", loai_quyen="nguoi_o_cung",
                                               trang_thai="hoat_dong", ngay_bat_dau=self.today,
                                               ngay_ket_thuc=self.today + timedelta(days=30))

    def _resident(self, user, cccd, name):
        identity = DanhTinhNguoiOCung.objects.create(cccd=cccd)
        resident = NguoiOCungPhong.objects.create(hop_dong=self.contract, identity=identity, ho_ten=name,
                                                   ngay_vao=self.today, trang_thai="dang_o", da_xac_minh_boi_admin=True)
        LienKetDanhTinhDaXacMinh.objects.create(user=user, danh_tinh=identity, verified_at=timezone.now(),
                                                 verified_by=self.admin, active_user_key=user.pk,
                                                 active_identity_key=identity.pk)
        return resident

    def test_create_is_self_scoped_idempotent_and_notifies_recipient_and_admin(self):
        request, changed = create_self_leave_request(actor=self.user, idempotency_key="leave-create-1", reason="Moving out")
        retry, retry_changed = create_self_leave_request(actor=self.user, idempotency_key="leave-create-1", reason="Ignored")
        pending, pending_changed = create_self_leave_request(actor=self.user, idempotency_key="leave-create-2")
        self.assertTrue(changed)
        self.assertFalse(retry_changed)
        self.assertFalse(pending_changed)
        self.assertEqual(request.pk, retry.pk)
        self.assertEqual(request.pk, pending.pk)
        self.assertEqual(request.residency_id, self.resident.pk)
        self.assertEqual(request.trang_thai, "cho_xac_nhan")
        self.resident.refresh_from_db()
        self.assertEqual(self.resident.trang_thai, "dang_o")
        self.assertTrue(ThongBao.objects.filter(nguoi_nhan_user=self.user, tieu_de__contains="đã được gửi").exists())
        self.assertTrue(ThongBao.objects.filter(nguoi_nhan_user=self.admin, tieu_de__contains="yêu cầu rời").exists())

    def test_pending_key_prevents_a_second_pending_request_for_one_residency(self):
        request, _ = create_self_leave_request(actor=self.user, idempotency_key="leave-pending-1")
        with self.assertRaises(ValidationError):
            YeuCauRoiLuuTruNguoiOCung.objects.create(
                residency=self.resident, nguoi_yeu_cau=self.user,
                ma_idempotency="leave-pending-2",
            )
        self.assertEqual(YeuCauRoiLuuTruNguoiOCung.objects.get(pk=request.pk).pending_residency_key, self.resident.pk)

    def test_cancel_is_owner_only_idempotent_and_does_not_end_residency(self):
        request, _ = create_self_leave_request(actor=self.user, idempotency_key="leave-cancel")
        with self.assertRaises(ValidationError):
            cancel_self_leave_request(request_id=request.pk, actor=self.other_user)
        cancelled, changed = cancel_self_leave_request(request_id=request.pk, actor=self.user)
        retry, retry_changed = cancel_self_leave_request(request_id=request.pk, actor=self.user)
        self.assertTrue(changed)
        self.assertFalse(retry_changed)
        self.assertEqual(cancelled.pk, retry.pk)
        self.assertEqual(cancelled.trang_thai, "da_huy")
        self.resident.refresh_from_db()
        self.assertEqual(self.resident.trang_thai, "dang_o")

    def test_confirm_delegates_to_canonical_leave_and_is_idempotent(self):
        request, _ = create_self_leave_request(actor=self.user, idempotency_key="leave-confirm")
        with self.assertRaises(ValidationError):
            confirm_self_leave_request(request_id=request.pk, actor=self.other_user)
        confirmed, changed = confirm_self_leave_request(request_id=request.pk, actor=self.admin, decision_reason="Verified")
        retry, retry_changed = confirm_self_leave_request(request_id=request.pk, actor=self.admin)
        self.assertTrue(changed)
        self.assertFalse(retry_changed)
        self.assertEqual(confirmed.pk, retry.pk)
        self.assertEqual(confirmed.trang_thai, "da_xac_nhan")
        self.resident.refresh_from_db()
        self.right.refresh_from_db()
        self.assertEqual(self.resident.trang_thai, "da_roi")
        self.assertEqual(self.right.trang_thai, "bi_thu_hoi")
        self.assertTrue(ThongBao.objects.filter(nguoi_nhan_user=self.user, tieu_de__contains="đã được xác nhận").exists())

    def test_reject_is_admin_only_idempotent_and_keeps_residency_active(self):
        request, _ = create_self_leave_request(actor=self.user, idempotency_key="leave-reject")
        rejected, changed = reject_self_leave_request(request_id=request.pk, actor=self.admin, decision_reason="Please contact management")
        retry, retry_changed = reject_self_leave_request(request_id=request.pk, actor=self.admin)
        self.assertTrue(changed)
        self.assertFalse(retry_changed)
        self.assertEqual(rejected.pk, retry.pk)
        self.assertEqual(rejected.trang_thai, "tu_choi")
        self.resident.refresh_from_db()
        self.assertEqual(self.resident.trang_thai, "dang_o")
        with self.assertRaises(ValidationError):
            create_self_leave_request(actor=self.unrelated, idempotency_key="no-r05")
