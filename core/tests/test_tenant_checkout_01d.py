from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import CoSo, DatPhong, HopDong, NguoiThue, Phong, YeuCauTraPhong


class TenantCheckout01DTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.user = User.objects.create_user("checkout-ui-owner", password="test-pass")
        self.other_user = User.objects.create_user("checkout-ui-other", password="test-pass")
        self.tenant = NguoiThue.objects.create(
            tai_khoan=self.user, ho_ten="Tenant UI", so_dien_thoai="0911000001", cccd="091100000001"
        )
        other_tenant = NguoiThue.objects.create(
            tai_khoan=self.other_user, ho_ten="Other UI", so_dien_thoai="0911000002", cccd="091100000002"
        )
        facility = CoSo.objects.create(ten_co_so="Checkout UI", dia_chi="Test", quan="Test")
        room = Phong.objects.create(co_so=facility, so_phong="D01", gia_thue=Decimal("100"), dien_tich=20)
        other_room = Phong.objects.create(co_so=facility, so_phong="D02", gia_thue=Decimal("100"), dien_tich=20)
        self.contract = self._contract(self.tenant, room, "DP-01D-01", "HD-01D-01")
        self.other_contract = self._contract(other_tenant, other_room, "DP-01D-02", "HD-01D-02")
        self.detail_url = reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract.id])
        self.create_url = reverse("gui_yeu_cau_tra_phong_cua_toi", args=[self.contract.id])

    def _contract(self, tenant, room, booking_code, contract_code):
        booking = DatPhong.objects.create(
            nguoi_thue=tenant, phong=room, ma_hien_thi=booking_code,
            ngay_nhan_phong=self.today, ngay_tra_du_kien=self.today + timedelta(days=60),
            so_thang_thue=2, trang_thai="da_duyet",
        )
        return HopDong.objects.create(
            dat_phong=booking, so_hop_dong=contract_code, ngay_bat_dau=self.today,
            ngay_ket_thuc=self.today + timedelta(days=60), tien_thue_thang=Decimal("100"),
            trang_thai="dang_hieu_luc",
        )

    def _login(self):
        self.client.force_login(self.user)

    def _post_payload(self, **overrides):
        payload = {
            "ngay_tra_du_kien": self.today.isoformat(),
            "ghi_chu": "Bàn giao buổi sáng",
            "idempotency_key": uuid4().hex,
            "ngan_hang_nhan": "Vietcombank",
            "so_tai_khoan_nhan": "0123456789",
            "chu_tai_khoan_nhan": "TENANT UI",
        }
        payload.update(overrides)
        return payload

    def test_owner_get_renders_checkout_panel(self):
        self._login()
        response = self.client.get(self.detail_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Yêu cầu trả phòng")
        self.assertContains(response, "Gửi yêu cầu trả phòng")
        self.assertContains(response, 'name="so_tai_khoan_nhan"')
        self.assertRedirects(self.client.get(self.create_url), self.detail_url)

    def test_cross_owner_cannot_view_or_submit(self):
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(self.detail_url).status_code, 404)
        self.assertEqual(self.client.post(self.create_url, self._post_payload()).status_code, 404)
        self.assertFalse(YeuCauTraPhong.objects.exists())

    def test_invalid_date_stays_uncreated(self):
        self._login()
        response = self.client.post(self.create_url, self._post_payload(ngay_tra_du_kien="not-a-date"), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(YeuCauTraPhong.objects.exists())
        self.assertContains(response, "Ngày trả dự kiến không hợp lệ")
        self.assertContains(response, 'class="tenant-checkout__error"')

    def test_post_and_retry_create_only_one_pending_request(self):
        self._login()
        payload = self._post_payload(idempotency_key="tenant-checkout-retry")
        self.client.post(self.create_url, payload)
        self.client.post(self.create_url, payload)
        self.assertEqual(YeuCauTraPhong.objects.filter(hop_dong=self.contract, trang_thai="cho_xac_nhan").count(), 1)
        checkout = YeuCauTraPhong.objects.get(hop_dong=self.contract)
        self.assertEqual(
            checkout.kiem_tra_he_thong["thong_tin_nhan_hoan_tien"],
            {
                "phuong_thuc": "tai_khoan_ngan_hang",
                "ngan_hang": "Vietcombank",
                "so_tai_khoan": "0123456789",
                "chu_tai_khoan": "TENANT UI",
            },
        )
        detail = self.client.get(self.detail_url)
        self.assertContains(detail, "****6789")
        self.assertNotContains(detail, ">0123456789<")

    def test_invalid_refund_account_stays_uncreated(self):
        self._login()
        response = self.client.post(
            self.create_url,
            self._post_payload(so_tai_khoan_nhan="12"),
            follow=True,
        )
        self.assertFalse(YeuCauTraPhong.objects.exists())
        self.assertContains(response, "Số tài khoản nhận tiền phải có 4-34 ký tự")

    def test_pending_request_hides_create_form_and_can_be_cancelled(self):
        self._login()
        request = YeuCauTraPhong.objects.create(
            hop_dong=self.contract, nguoi_thue=self.tenant, phong=self.contract.dat_phong.phong,
            ngay_tra_du_kien=self.today, ma_idempotency="tenant-checkout-pending",
        )
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Đang chờ xác nhận")
        self.assertNotContains(response, 'name="ngay_tra_du_kien"')
        cancel_url = reverse("huy_yeu_cau_tra_phong_cua_toi", args=[self.contract.id, request.id])
        self.client.post(cancel_url)
        request.refresh_from_db()
        self.assertEqual(request.trang_thai, "da_huy")

    def test_completed_request_shows_checked_out_without_create_cta(self):
        self._login()
        YeuCauTraPhong.objects.create(
            hop_dong=self.contract, nguoi_thue=self.tenant, phong=self.contract.dat_phong.phong,
            ngay_tra_du_kien=self.today, ma_idempotency="tenant-checkout-complete",
            trang_thai="da_hoan_tat", nguoi_xu_ly=self.user, ngay_xu_ly=timezone.now(),
            tinh_trang_ban_giao="san_sang_cho_thue", nguon_ket_thuc="tra_phong_ban_giao",
        )
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Đã trả phòng")
        self.assertNotContains(response, "Gửi yêu cầu trả phòng</button>")

