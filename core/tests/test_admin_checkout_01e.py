from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.tra_phong import tao_yeu_cau_tra_phong
from core.models import CoSo, DatPhong, HoaDon, HopDong, NguoiThue, Phong, YeuCauTraPhong


class AdminCheckout01ETests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("checkout-admin-ui", password="x", is_staff=True)
        self.tenant_user = User.objects.create_user("checkout-tenant-ui", password="x")
        self.tenant = NguoiThue.objects.create(tai_khoan=self.tenant_user, ho_ten="Tenant", so_dien_thoai="0930000001", cccd="093000000001")
        facility = CoSo.objects.create(ten_co_so="Admin checkout", dia_chi="Test", quan="Test")
        self.room = Phong.objects.create(
            co_so=facility, so_phong="E01", gia_thue=Decimal("100"),
            dien_tich=20, che_do_dien="phi_co_dinh", phi_dien_co_dinh=Decimal("0"),
            tien_nuoc_moi_khoi=Decimal("0"), phi_dich_vu=Decimal("0"),
        )
        booking = DatPhong.objects.create(nguoi_thue=self.tenant, phong=self.room, ma_hien_thi="DP-01E-01", ngay_nhan_phong=self.today, ngay_tra_du_kien=self.today + timedelta(days=60), so_thang_thue=2, trang_thai="da_duyet")
        self.contract = HopDong.objects.create(dat_phong=booking, so_hop_dong="HD-01E-01", ngay_bat_dau=self.today, ngay_ket_thuc=self.today + timedelta(days=60), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")

    def request(self, key="admin-checkout"):
        return tao_yeu_cau_tra_phong(
            actor=self.tenant_user,
            contract_id=self.contract.id,
            ngay_tra_du_kien=self.today,
            idempotency_key=key,
            ngan_hang_nhan="Vietcombank",
            so_tai_khoan_nhan="0123456789",
            chu_tai_khoan_nhan="TENANT",
        )[0]

    def urls(self, checkout):
        return (reverse("chi_tiet_yeu_cau_tra_phong", args=[checkout.id]), reverse("xu_ly_yeu_cau_tra_phong", args=[checkout.id]))

    def test_admin_list_detail_and_non_admin_denied(self):
        checkout = self.request()
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("quan_ly_yeu_cau_tra_phong")), "Yêu cầu trả phòng")
        detail, _ = self.urls(checkout)
        self.assertContains(self.client.get(detail), "Xác nhận bàn giao")
        self.assertContains(self.client.get(detail), "0123456789")
        self.client.force_login(self.tenant_user)
        self.assertEqual(self.client.get(detail).status_code, 403)

    def test_get_is_read_only_and_invalid_input_changes_nothing(self):
        checkout = self.request()
        self.client.force_login(self.admin)
        detail, process = self.urls(checkout)
        self.assertRedirects(self.client.get(process), detail)
        self.client.post(process, {"hanh_dong": "xac_nhan", "tinh_trang_ban_giao": "bad"})
        checkout.refresh_from_db()
        self.assertEqual(checkout.trang_thai, "cho_xac_nhan")

    def test_confirmation_debt_and_retry_preserve_invoice(self):
        checkout = self.request()
        self.client.force_login(self.admin)
        _, process = self.urls(checkout)
        self.client.post(process, {"hanh_dong": "xac_nhan", "tinh_trang_ban_giao": "san_sang_cho_thue"})
        self.client.post(process, {"hanh_dong": "xac_nhan", "tinh_trang_ban_giao": "san_sang_cho_thue"})
        checkout.refresh_from_db()
        invoice = HoaDon.objects.get(hop_dong=self.contract)
        self.assertEqual(checkout.trang_thai, "da_hoan_tat")
        self.assertEqual(invoice.con_no, invoice.tong_tien)
        self.assertEqual(HoaDon.objects.filter(hop_dong=self.contract).count(), 1)
        self.assertEqual(checkout.revision, 2)

    def test_maintenance_choice_keeps_room_in_maintenance(self):
        checkout = self.request("admin-maintenance")
        self.client.force_login(self.admin)
        self.client.post(self.urls(checkout)[1], {"hanh_dong": "xac_nhan", "tinh_trang_ban_giao": "can_bao_tri"})
        self.room.refresh_from_db()
        self.assertEqual(self.room.trang_thai, "bao_tri")

    def test_reject_requires_reason_and_terminal_is_read_only(self):
        checkout = self.request("admin-reject")
        self.client.force_login(self.admin)
        _, process = self.urls(checkout)
        self.client.post(process, {"hanh_dong": "tu_choi", "ly_do": ""})
        checkout.refresh_from_db(); self.assertEqual(checkout.trang_thai, "cho_xac_nhan")
        self.client.post(process, {"hanh_dong": "tu_choi", "ly_do": "Không thể bàn giao hôm nay"})
        checkout.refresh_from_db(); self.assertEqual(checkout.trang_thai, "tu_choi")
        self.client.post(process, {"hanh_dong": "xac_nhan", "tinh_trang_ban_giao": "san_sang_cho_thue"})
        checkout.refresh_from_db(); self.assertEqual(checkout.trang_thai, "tu_choi")

