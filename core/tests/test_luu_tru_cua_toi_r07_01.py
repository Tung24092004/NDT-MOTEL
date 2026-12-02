from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import (
    CoSo, DanhTinhNguoiOCung, DatPhong, HopDong,
    LienKetDanhTinhDaXacMinh, NguoiOCungPhong, NguoiThue, Phong,
)


class VerifiedCotenantMyResidencyR0701Tests(TestCase):
    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("r0701_admin", password="pass", is_staff=True)
        self.owner_user = User.objects.create_user("r0701_owner", password="pass")
        self.resident_user = User.objects.create_user("r0701_resident", password="pass")
        self.inactive_user = User.objects.create_user("r0701_inactive", password="pass")
        self.unrelated_user = User.objects.create_user("r0701_unrelated", password="pass")
        owner = NguoiThue.objects.create(
            tai_khoan=self.owner_user, ho_ten="Principal Resident", so_dien_thoai="1", cccd="000000007701",
        )
        facility = CoSo.objects.create(ten_co_so="R07-01 Residence", dia_chi="Dia chi R07", quan="Test")
        room = Phong.objects.create(
            co_so=facility, so_phong="R701", gia_thue=Decimal("100"), dien_tich=20,
            so_nguoi_toi_da=4, tien_coc_mac_dinh=Decimal("100"),
        )
        booking = DatPhong.objects.create(
            nguoi_thue=owner, phong=room, ma_hien_thi="DP-R0701", ngay_nhan_phong=today,
            ngay_tra_du_kien=today + timedelta(days=30), so_thang_thue=1, trang_thai="da_duyet",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking, so_hop_dong="HD-R0701", ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc",
        )
        self.identity = DanhTinhNguoiOCung.objects.create(cccd="000000007702")
        self.other_identity = DanhTinhNguoiOCung.objects.create(cccd="000000007703")
        self.residency = NguoiOCungPhong.objects.create(
            hop_dong=self.contract, identity=self.identity, ho_ten="Own Verified Resident",
            ngay_vao=today, trang_thai="dang_o", da_xac_minh_boi_admin=True,
        )
        self.other_residency = NguoiOCungPhong.objects.create(
            hop_dong=self.contract, identity=self.other_identity, ho_ten="Other Resident",
            ngay_vao=today, trang_thai="dang_o", da_xac_minh_boi_admin=True,
        )
        self._link(self.resident_user, self.identity)
        self._link(self.inactive_user, DanhTinhNguoiOCung.objects.create(cccd="000000007704"))

    def _link(self, user, identity):
        return LienKetDanhTinhDaXacMinh.objects.create(
            user=user, danh_tinh=identity, verified_at=timezone.now(), verified_by=self.admin,
            active_user_key=user.pk, active_identity_key=identity.pk,
        )

    def test_current_verified_cotenant_sees_only_own_canonical_residency(self):
        self.client.force_login(self.resident_user)
        response = self.client.get(reverse("luu_tru_cua_toi"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Lưu trú của tôi")
        self.assertContains(response, "R701")
        self.assertContains(response, "Own Verified Resident")
        self.assertContains(response, "Đang lưu trú")
        self.assertContains(response, "Vai trò")
        self.assertContains(response, "Người ở cùng")
        self.assertContains(response, "Ngày vào ở")
        self.assertContains(response, self.residency.ngay_vao.strftime("%d/%m/%Y"))
        self.assertNotContains(response, "Other Resident")
        self.assertEqual(response.context["residency"].pk, self.residency.pk)

    def test_no_current_residency_is_a_readable_empty_state_and_entry_redirects(self):
        self.client.force_login(self.inactive_user)
        response = self.client.get(reverse("luu_tru_cua_toi"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Hiện không có nơi ở đang hoạt động.")
        self.assertNotContains(response, "R701")
        self.assertRedirects(self.client.get(reverse("tai_khoan")), reverse("luu_tru_cua_toi"), fetch_redirect_response=False)

    def test_unrelated_user_is_not_authorized_and_anonymous_is_redirected(self):
        self.assertRedirects(self.client.get(reverse("luu_tru_cua_toi")), reverse("dang_nhap") + "?next=" + reverse("luu_tru_cua_toi"), fetch_redirect_response=False)
        self.client.force_login(self.unrelated_user)
        self.assertEqual(self.client.get(reverse("luu_tru_cua_toi")).status_code, 404)

    def test_principal_account_behavior_is_preserved(self):
        self.client.force_login(self.owner_user)
        response = self.client.get(reverse("tai_khoan"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/tai_khoan.html")
        self.assertContains(response, reverse("hop_dong_cua_toi"))

    def test_login_routes_linked_resident_to_safe_residency_landing(self):
        response = self.client.post(reverse("dang_nhap"), {
            "username": self.resident_user.username, "password": "pass",
        })
        self.assertRedirects(response, reverse("luu_tru_cua_toi"), fetch_redirect_response=False)
        self.assertFalse(NguoiThue.objects.filter(tai_khoan=self.resident_user).exists())

    def test_login_preserves_principal_tenant_destination(self):
        response = self.client.post(reverse("dang_nhap"), {
            "username": self.owner_user.username, "password": "pass",
        })
        self.assertRedirects(response, reverse("tai_khoan"), fetch_redirect_response=False)

    def test_verified_cotenant_navigation_is_minimal_and_has_no_principal_dead_links(self):
        self.client.force_login(self.resident_user)
        response = self.client.get(reverse("luu_tru_cua_toi"))
        self.assertTrue(response.context["la_cu_dan_o_cung_da_xac_minh"])
        self.assertContains(response, reverse("luu_tru_cua_toi"))
        self.assertNotContains(response, 'href="' + reverse("hop_dong_cua_toi") + '"')
        self.assertNotContains(response, 'href="' + reverse("hoa_don_cua_toi") + '"')
        self.assertNotContains(response, 'href="' + reverse("tenant_smart_room_face_id") + '"')
