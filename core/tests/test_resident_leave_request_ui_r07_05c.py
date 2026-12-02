"""R07-05C UI and authorization wiring for resident leave requests."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.yeu_cau_nguoi_o_cung import create_self_leave_request
from core.models import (
    CoSo, DanhTinhNguoiOCung, DatPhong, HopDong,
    LienKetDanhTinhDaXacMinh, NguoiOCungPhong, NguoiThue, Phong,
    YeuCauRoiLuuTruNguoiOCung,
)


class ResidentLeaveRequestUiR0705CTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("r0705c-admin", is_staff=True)
        self.owner_user = User.objects.create_user("r0705c-owner")
        self.user = User.objects.create_user("r0705c-resident")
        self.other_user = User.objects.create_user("r0705c-other")
        owner = NguoiThue.objects.create(tai_khoan=self.owner_user, ho_ten="Owner",
                                         so_dien_thoai="07051001", cccd="000000070511")
        facility = CoSo.objects.create(ten_co_so="R07-05C", dia_chi="Test", quan="Test")
        self.room = Phong.objects.create(co_so=facility, so_phong="R705C", gia_thue=Decimal("100"),
                                         dien_tich=20, so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"))
        booking = DatPhong.objects.create(nguoi_thue=owner, phong=self.room, ma_hien_thi="DP-R705C",
                                          ngay_nhan_phong=self.today, ngay_tra_du_kien=self.today + timedelta(days=30),
                                          so_thang_thue=1, trang_thai="da_duyet")
        self.contract = HopDong.objects.create(dat_phong=booking, so_hop_dong="HD-R705C",
                                               ngay_bat_dau=self.today, ngay_ket_thuc=self.today + timedelta(days=30),
                                               tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc", cho_phep_ghep=True)
        self.resident = self._resident(self.user, "000000070512", "Own Resident")
        self.other_resident = self._resident(self.other_user, "000000070513", "Other Resident")

    def _resident(self, user, cccd, name):
        identity = DanhTinhNguoiOCung.objects.create(cccd=cccd)
        resident = NguoiOCungPhong.objects.create(hop_dong=self.contract, identity=identity, ho_ten=name,
                                                   ngay_vao=self.today, trang_thai="dang_o", da_xac_minh_boi_admin=True)
        LienKetDanhTinhDaXacMinh.objects.create(user=user, danh_tinh=identity, verified_at=timezone.now(),
                                                 verified_by=self.admin, active_user_key=user.pk,
                                                 active_identity_key=identity.pk)
        return resident

    def test_resident_submit_pending_cancel_and_history_wiring(self):
        self.client.force_login(self.user)
        page = self.client.get(reverse("luu_tru_cua_toi"))
        self.assertContains(page, "Gửi yêu cầu rời lưu trú")
        self.assertContains(page, "không làm bạn rời phòng ngay lập tức")
        created = self.client.post(reverse("tao_yeu_cau_roi_luu_tru_cua_toi"), {"ly_do": "Moving"})
        self.assertRedirects(created, reverse("luu_tru_cua_toi"))
        request = YeuCauRoiLuuTruNguoiOCung.objects.get(nguoi_yeu_cau=self.user)
        pending = self.client.get(reverse("luu_tru_cua_toi"))
        self.assertContains(pending, "đang chờ Admin xác nhận")
        self.assertContains(pending, "Hủy yêu cầu")
        cancelled = self.client.post(reverse("huy_yeu_cau_roi_luu_tru_cua_toi", args=[request.pk]))
        self.assertRedirects(cancelled, reverse("luu_tru_cua_toi"))
        request.refresh_from_db()
        self.assertEqual(request.trang_thai, "da_huy")
        history = self.client.get(reverse("luu_tru_cua_toi"))
        self.assertContains(history, "Đã hủy")

    def test_admin_review_confirm_and_reject_use_existing_services(self):
        request, _ = create_self_leave_request(actor=self.user, idempotency_key="ui-confirm")
        self.client.force_login(self.admin)
        list_response = self.client.get(reverse("quan_ly_yeu_cau_roi_luu_tru"))
        self.assertContains(list_response, "Own Resident")
        self.assertContains(list_response, self.room.so_phong)
        self.assertContains(list_response, "Xác nhận sẽ kết thúc lưu trú")
        confirmed = self.client.post(reverse("xu_ly_yeu_cau_roi_luu_tru", args=[request.pk]), {
            "hanh_dong": "xac_nhan", "ly_do_xu_ly": "Confirmed",
        })
        self.assertRedirects(confirmed, reverse("quan_ly_yeu_cau_roi_luu_tru"))
        request.refresh_from_db()
        self.resident.refresh_from_db()
        self.assertEqual(request.trang_thai, "da_xac_nhan")
        self.assertEqual(self.resident.trang_thai, "da_roi")
        other_request, _ = create_self_leave_request(actor=self.other_user, idempotency_key="ui-reject")
        rejected = self.client.post(reverse("xu_ly_yeu_cau_roi_luu_tru", args=[other_request.pk]), {
            "hanh_dong": "tu_choi", "ly_do_xu_ly": "Rejected",
        })
        self.assertRedirects(rejected, reverse("quan_ly_yeu_cau_roi_luu_tru"))
        other_request.refresh_from_db()
        self.other_resident.refresh_from_db()
        self.assertEqual(other_request.trang_thai, "tu_choi")
        self.assertEqual(self.other_resident.trang_thai, "dang_o")

    def test_authentication_and_role_boundaries_are_enforced(self):
        resident_submit = reverse("tao_yeu_cau_roi_luu_tru_cua_toi")
        admin_list = reverse("quan_ly_yeu_cau_roi_luu_tru")
        self.assertEqual(self.client.post(resident_submit).status_code, 302)
        self.client.force_login(self.owner_user)
        self.assertEqual(self.client.post(resident_submit).status_code, 302)
        self.assertRedirects(self.client.get(admin_list), reverse("tai_khoan"), fetch_redirect_response=False)
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(admin_list), reverse("tai_khoan"), fetch_redirect_response=False)
