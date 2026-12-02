"""R07-03B: verified co-tenants can read only their own access data."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import (
    CoSo, DanhTinhNguoiOCung, DatPhong, HopDong,
    LichSuRaVao, LienKetDanhTinhDaXacMinh, NguoiOCungPhong,
    NguoiThue, Phong, QuyenRaVao,
)


class VerifiedCotenantAccessR0703BTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("r0703b-admin", is_staff=True)
        self.owner_user = User.objects.create_user("r0703b-owner")
        self.resident_user = User.objects.create_user("r0703b-resident")
        self.other_resident_user = User.objects.create_user("r0703b-other")
        self.unverified_user = User.objects.create_user("r0703b-unverified")
        self.owner = NguoiThue.objects.create(
            tai_khoan=self.owner_user, ho_ten="Principal Owner",
            so_dien_thoai="07030001", cccd="000000070301",
        )
        facility = CoSo.objects.create(ten_co_so="R07-03B Facility", dia_chi="Test", quan="Test")
        self.room = Phong.objects.create(
            co_so=facility, so_phong="R703B", gia_thue=Decimal("100"),
            dien_tich=20, so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"),
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.owner, phong=self.room, ma_hien_thi="DP-R703B",
            ngay_nhan_phong=self.today, ngay_tra_du_kien=self.today + timedelta(days=30),
            so_thang_thue=1, trang_thai="da_duyet",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking, so_hop_dong="HD-R703B", ngay_bat_dau=self.today,
            ngay_ket_thuc=self.today + timedelta(days=30), tien_thue_thang=Decimal("100"),
            trang_thai="dang_hieu_luc", cho_phep_ghep=True,
        )
        self.identity = DanhTinhNguoiOCung.objects.create(cccd="000000070302")
        other_identity = DanhTinhNguoiOCung.objects.create(cccd="000000070303")
        self.residency = NguoiOCungPhong.objects.create(
            hop_dong=self.contract, identity=self.identity, ho_ten="Own Resident",
            ngay_vao=self.today, trang_thai="dang_o", da_xac_minh_boi_admin=True,
        )
        self.other_residency = NguoiOCungPhong.objects.create(
            hop_dong=self.contract, identity=other_identity, ho_ten="Other Resident",
            ngay_vao=self.today, trang_thai="dang_o", da_xac_minh_boi_admin=True,
        )
        self._link(self.resident_user, self.identity)
        self._link(self.other_resident_user, other_identity)
        self.own_right = QuyenRaVao.objects.create(
            phong=self.room, nguoi_o_cung=self.residency, hop_dong=self.contract,
            nguon_cap="duyet_ghep", loai_quyen="nguoi_o_cung", trang_thai="hoat_dong",
            ngay_bat_dau=self.today, ngay_ket_thuc=self.today + timedelta(days=30),
        )
        self.other_right = QuyenRaVao.objects.create(
            phong=self.room, nguoi_o_cung=self.other_residency, hop_dong=self.contract,
            nguon_cap="duyet_ghep", loai_quyen="nguoi_o_cung", trang_thai="hoat_dong",
            ngay_bat_dau=self.today, ngay_ket_thuc=self.today + timedelta(days=30),
        )
        self.own_event = LichSuRaVao.objects.create(
            quyen_ra_vao=self.own_right, phong=self.room, nguoi_o_cung=self.residency,
            loai_su_kien="vao", nguon="camera", ket_qua="cho_phep",
            thoi_diem=timezone.now(), ghi_chu="OWN-RESIDENT-SECRET",
        )
        LichSuRaVao.objects.create(
            quyen_ra_vao=self.other_right, phong=self.room, nguoi_o_cung=self.other_residency,
            loai_su_kien="ra", nguon="ma_pin", ket_qua="tu_choi",
            thoi_diem=timezone.now(), ghi_chu="OTHER-RESIDENT-SECRET",
        )

    def _link(self, user, identity):
        return LienKetDanhTinhDaXacMinh.objects.create(
            user=user, danh_tinh=identity, verified_at=timezone.now(), verified_by=self.admin,
            active_user_key=user.pk, active_identity_key=identity.pk,
        )

    def test_status_and_history_use_only_the_r05_resolved_residency(self):
        self.client.force_login(self.resident_user)
        status = self.client.get(reverse("resident_smart_room_permissions"), {
            "resident_id": self.other_residency.pk,
        })
        history = self.client.get(reverse("resident_smart_room_history"), {
            "resident_id": self.other_residency.pk,
        })
        self.assertEqual(status.status_code, 200)
        self.assertEqual([right.pk for right in status.context["effective_rights"]], [self.own_right.pk])
        self.assertNotContains(status, "Other Resident")
        self.assertEqual(history.status_code, 200)
        self.assertEqual([event.pk for event in history.context["page_obj"]], [self.own_event.pk])
        self.assertNotContains(history, "OTHER-RESIDENT-SECRET")
        self.assertNotContains(history, "Other Resident")

    def test_access_routes_require_verified_current_residency_and_preserve_principal_flow(self):
        for route in ("resident_smart_room_permissions", "resident_smart_room_history"):
            url = reverse(route)
            self.client.logout()
            self.assertRedirects(self.client.get(url), reverse("dang_nhap"),
                                 fetch_redirect_response=False)
            self.client.force_login(self.unverified_user)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.client.force_login(self.admin)
            self.assertRedirects(self.client.get(url), reverse("dashboard_admin"),
                                 fetch_redirect_response=False)
        self.client.force_login(self.owner_user)
        self.assertEqual(self.client.get(reverse("quyen_va_lich_su_ra_vao_cua_toi")).status_code, 200)

    def test_navigation_exposes_resident_access_links_without_principal_links(self):
        self.client.force_login(self.resident_user)
        response = self.client.get(reverse("resident_smart_room_permissions"))
        self.assertContains(response, reverse("resident_smart_room_permissions"))
        self.assertContains(response, reverse("resident_smart_room_history"))
        self.assertNotContains(response, 'href="' + reverse("hop_dong_cua_toi") + '"')
        self.assertNotContains(response, 'href="' + reverse("tenant_smart_room_permissions") + '"')
