from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import PhuLucHopDong, ThongBao, YeuCauGiaHanHopDong
from core.views_gia_han import xu_ly_yeu_cau_gia_han


class TenantContractDetailRenewalBoundaryTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()
        self.detail_url = reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract_obj.pk])
        self.client.force_login(self.user)

    def renewal(self, state="cho_duyet"):
        return YeuCauGiaHanHopDong.objects.create(
            hop_dong=self.contract_obj,
            nguoi_yeu_cau=self.tenant,
            so_thang_gia_han=2,
            ngay_ket_thuc_cu=self.contract_obj.ngay_ket_thuc,
            ngay_ket_thuc_de_xuat=self.contract_obj.ngay_ket_thuc + timedelta(days=61),
            trang_thai=state,
        )

    def test_owner_only_and_pdf_survive_the_redesign(self):
        self.assertEqual(self.client.get(self.detail_url).status_code, 200)
        self.assertContains(
            self.client.get(self.detail_url),
            reverse("xuat_hop_dong_pdf", args=[self.contract_obj.pk]),
        )
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(self.detail_url).status_code, 404)

    def test_detail_has_summary_canonical_cotenant_cta_and_no_embedded_form(self):
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Xuất PDF")
        self.assertNotContains(response, "Quay lại")
        self.assertContains(response, "Quản lý người ở cùng")
        self.assertContains(response, reverse("nguoi_o_cung_cua_toi"))
        self.assertNotContains(response, "cotenant-create-form")
        self.assertNotContains(response, "tao_yeu_cau_nguoi_o_cung_cua_toi")

    def test_renewal_before_and_inside_authoritative_window(self):
        self.contract_obj.ngay_ket_thuc = timezone.localdate() + timedelta(days=31)
        self.contract_obj.save(update_fields=["ngay_ket_thuc"])
        response = self.client.get(self.detail_url)
        self.assertNotContains(response, 'name="so_thang_gia_han"')

        self.contract_obj.ngay_ket_thuc = timezone.localdate() + timedelta(days=30)
        self.contract_obj.save(update_fields=["ngay_ket_thuc"])
        response = self.client.get(self.detail_url)
        self.assertContains(response, 'name="so_thang_gia_han"')
        self.assertContains(response, 'min="1" max="36"')

    def test_pending_and_terminal_renewal_states_render_truthfully(self):
        pending = self.renewal()
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Đang chờ xem xét")
        self.assertContains(response, reverse("huy_yeu_cau_gia_han", args=[pending.pk]))
        self.assertNotContains(response, 'name="so_thang_gia_han"')

        pending.trang_thai = "tu_choi"
        pending.ly_do_tu_choi = "Khong the phe duyet."
        pending.save(update_fields=["trang_thai", "ly_do_tu_choi"])
        self.contract_obj.ngay_ket_thuc = timezone.localdate() + timedelta(days=30)
        self.contract_obj.trang_thai = "sap_het_han"
        self.contract_obj.save(update_fields=["ngay_ket_thuc", "trang_thai"])
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Không được chấp thuận")
        self.assertContains(response, 'name="so_thang_gia_han"')

        pending.trang_thai = "da_duyet"
        pending.save(update_fields=["trang_thai"])
        appendix = PhuLucHopDong.objects.create(
            hop_dong=self.contract_obj, yeu_cau_gia_han=pending, loai="gia_han",
            ma_phu_luc="PL-BOUNDARY", ngay_hieu_luc=pending.ngay_ket_thuc_cu + timedelta(days=1),
            ngay_ket_thuc_cu=pending.ngay_ket_thuc_cu,
            ngay_ket_thuc_moi=pending.ngay_ket_thuc_de_xuat,
        )
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Đã gia hạn")
        self.assertContains(response, reverse("xuat_phu_luc_hop_dong_pdf", args=[appendix.pk]))

    def test_pending_duplicate_is_blocked_and_renewal_notifications_deep_link(self):
        self.contract_obj.ngay_ket_thuc = timezone.localdate() + timedelta(days=30)
        self.contract_obj.save(update_fields=["ngay_ket_thuc"])
        self.client.post(
            reverse("gui_yeu_cau_gia_han", args=[self.contract_obj.pk]),
            {"so_thang_gia_han": "2"},
        )
        self.assertEqual(YeuCauGiaHanHopDong.objects.count(), 1)
        self.assertEqual(ThongBao.objects.get().url_lien_ket, self.detail_url)
        self.client.post(
            reverse("gui_yeu_cau_gia_han", args=[self.contract_obj.pk]),
            {"so_thang_gia_han": "2"},
        )
        self.assertEqual(YeuCauGiaHanHopDong.objects.count(), 1)

        renewal = YeuCauGiaHanHopDong.objects.get()
        self.contract_obj.refresh_from_db()
        approve = self.request(self.admin, {"hanh_dong": "duyet"})
        xu_ly_yeu_cau_gia_han(approve, renewal.pk)
        self.assertTrue(ThongBao.objects.filter(url_lien_ket=self.detail_url).exists())
