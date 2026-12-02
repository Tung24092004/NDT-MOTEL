"""R07-04B verified co-tenant notification inbox isolation."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import (
    CoSo, DanhTinhNguoiOCung, DatPhong, HopDong,
    LienKetDanhTinhDaXacMinh, NguoiOCungPhong, NguoiThue, Phong, ThongBao,
)
from core.dich_vu.thong_bao import create_notification


class ResidentNotificationsR0704BTests(TestCase):
    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("r0704b-admin", is_staff=True)
        self.owner_user = User.objects.create_user("r0704b-owner")
        self.user = User.objects.create_user("r0704b-resident")
        self.other_user = User.objects.create_user("r0704b-other")
        self.unrelated = User.objects.create_user("r0704b-unrelated")
        self.owner = NguoiThue.objects.create(tai_khoan=self.owner_user, ho_ten="Owner",
                                               so_dien_thoai="07040001", cccd="000000070401")
        facility = CoSo.objects.create(ten_co_so="R07-04B", dia_chi="Test", quan="Test")
        room = Phong.objects.create(co_so=facility, so_phong="R704B", gia_thue=Decimal("100"),
                                    dien_tich=20, so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"))
        booking = DatPhong.objects.create(nguoi_thue=self.owner, phong=room, ma_hien_thi="DP-R704B",
                                          ngay_nhan_phong=today, ngay_tra_du_kien=today + timedelta(days=30),
                                          so_thang_thue=1, trang_thai="da_duyet")
        contract = HopDong.objects.create(dat_phong=booking, so_hop_dong="HD-R704B", ngay_bat_dau=today,
                                          ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"),
                                          trang_thai="dang_hieu_luc", cho_phep_ghep=True)
        self._resident(contract, self.user, "000000070402", "Own resident")
        self._resident(contract, self.other_user, "000000070403", "Other resident")
        self.own_notice, _ = create_notification(
            recipient=self.user, reference="R07-04B:OWN", notice_type="he_thong",
            title="OWN NOTICE", text="Own body", url="/hop-dong-cua-toi/999/",
        )
        self.other_notice = ThongBao.objects.create(nguoi_nhan_user=self.other_user, loai="he_thong",
                                                     tieu_de="OTHER NOTICE", noi_dung="Other body")
        self.principal_notice = ThongBao.objects.create(nguoi_thue=self.owner, loai="hop_dong",
                                                         tieu_de="PRINCIPAL NOTICE", noi_dung="Principal body")

    def _resident(self, contract, user, cccd, name):
        identity = DanhTinhNguoiOCung.objects.create(cccd=cccd)
        NguoiOCungPhong.objects.create(hop_dong=contract, identity=identity, ho_ten=name,
                                       ngay_vao=timezone.localdate(), trang_thai="dang_o",
                                       da_xac_minh_boi_admin=True)
        LienKetDanhTinhDaXacMinh.objects.create(
            user=user, danh_tinh=identity, verified_at=timezone.now(), verified_by=self.admin,
            active_user_key=user.pk, active_identity_key=identity.pk,
        )

    def test_list_count_header_and_detail_are_account_scoped(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("resident_thong_bao_cua_toi"))
        self.assertContains(response, "OWN NOTICE")
        self.assertNotContains(response, "OTHER NOTICE")
        self.assertNotContains(response, "PRINCIPAL NOTICE")
        self.assertContains(response, reverse("resident_thong_bao_cua_toi"))
        self.assertContains(response, reverse("resident_kiem_tra_thong_bao_moi"))
        self.assertNotContains(response, reverse("kiem_tra_thong_bao_cua_toi_moi"))
        self.assertEqual(response.context["so_thong_bao_cu_dan_chua_doc"], 1)
        payload = self.client.get(reverse("resident_kiem_tra_thong_bao_moi")).json()
        self.assertEqual(payload["so_chua_doc"], 1)
        self.assertEqual([item["id"] for item in payload["items"]], [self.own_notice.pk])
        detail = self.client.get(reverse("resident_chi_tiet_thong_bao_cua_toi", args=[self.own_notice.pk]))
        self.assertEqual(detail.status_code, 200)
        self.own_notice.refresh_from_db()
        self.assertTrue(self.own_notice.da_doc)

    def test_cross_user_detail_is_hidden_and_never_marks_the_foreign_notice_read(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("resident_chi_tiet_thong_bao_cua_toi", args=[self.other_notice.pk]))
        self.assertEqual(response.status_code, 404)
        self.other_notice.refresh_from_db()
        self.assertFalse(self.other_notice.da_doc)
        self.assertEqual(self.client.get(reverse("resident_chi_tiet_thong_bao_cua_toi", args=[self.principal_notice.pk])).status_code, 404)

    def test_unsafe_principal_cta_is_not_rendered(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("resident_chi_tiet_thong_bao_cua_toi", args=[self.own_notice.pk]))
        self.assertNotContains(response, self.own_notice.url_lien_ket)
        self.assertNotContains(response, "Mở nội dung liên quan")
        self.assertNotContains(response, reverse("hop_dong_cua_toi"))

    def test_anonymous_unrelated_and_admin_fail_closed_while_principal_flow_is_preserved(self):
        routes = ("resident_thong_bao_cua_toi", "resident_kiem_tra_thong_bao_moi")
        for route in routes:
            url = reverse(route)
            self.client.logout()
            self.assertRedirects(self.client.get(url), reverse("dang_nhap") + "?next=" + url,
                                 fetch_redirect_response=False)
            self.client.force_login(self.unrelated)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.client.force_login(self.admin)
            admin_response = self.client.get(url)
            if route == "resident_kiem_tra_thong_bao_moi":
                self.assertEqual(admin_response.json(), {"so_chua_doc": 0, "items": []})
            else:
                self.assertRedirects(admin_response, reverse("dashboard_admin"), fetch_redirect_response=False)
        self.client.force_login(self.owner_user)
        response = self.client.get(reverse("thong_bao_cua_toi"))
        self.assertContains(response, "PRINCIPAL NOTICE")
        self.assertNotContains(response, "OWN NOTICE")
