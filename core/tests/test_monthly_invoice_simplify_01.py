from datetime import date
from decimal import Decimal

from django.urls import reverse

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import DatPhong, HoaDon, HopDong, NguoiOCungPhong, Phong


class MonthlyInvoiceSimplifyTests(BusinessFixture):
    period = {"thang": "10", "nam": "2026"}

    def setUp(self):
        super().setUp()
        self.room.phi_dien_co_dinh = Decimal("120000")
        self.room.tien_nuoc_moi_khoi = Decimal("15000")
        self.room.phi_dich_vu = Decimal("50000")
        self.room.save(update_fields=["phi_dien_co_dinh", "tien_nuoc_moi_khoi", "phi_dich_vu"])
        self.contract = self.contract(start=date(2026, 1, 1), end=date(2027, 1, 1))
        self.contract.so_nguoi_o = 2
        self.contract.save(update_fields=["so_nguoi_o"])
        NguoiOCungPhong.objects.create(
            hop_dong=self.contract,
            ho_ten="Nguoi o cung lich su",
            cccd="000000009101",
            ngay_vao=date(2026, 1, 1),
            trang_thai="dang_o",
            da_xac_minh_boi_admin=True,
        )
        self.client.force_login(self.admin)

    def data(self, **changes):
        payload = {
            **self.period,
            "action": "confirm_create",
            "co_so": str(self.facility.pk),
            "hop_dong_ids": [str(self.contract.pk)],
        }
        payload.update(changes)
        return payload

    def test_fixed_fee_draft_needs_no_meter_input_and_snapshots_water(self):
        response = self.client.post(reverse("chot_chi_so_dien_hang_loat"), self.data())
        self.assertEqual(response.status_code, 302)
        invoice = HoaDon.objects.get(hop_dong=self.contract, thang=10, nam=2026)
        self.assertEqual(invoice.trang_thai, "draft")
        self.assertEqual(invoice.tien_dien, Decimal("120000"))
        self.assertIsNone(invoice.chi_so_dien_cu)
        self.assertEqual(invoice.tien_nuoc, Decimal("30000"))
        self.assertEqual(invoice.so_nguoi_tinh_nuoc, 2)
        self.assertEqual(invoice.don_gia_nuoc, Decimal("15000"))

    def test_missing_fixed_fee_is_marked_and_not_created(self):
        self.room.phi_dien_co_dinh = None
        self.room.save(update_fields=["phi_dien_co_dinh"])
        response = self.client.get(reverse("chot_chi_so_dien_hang_loat"), self.data())
        row = response.context["hop_dongs"][0]
        self.assertFalse(row.co_the_chot)
        self.assertIn("phí điện", row.ly_do_can_xu_ly.lower())
        self.client.post(reverse("chot_chi_so_dien_hang_loat"), self.data())
        self.assertFalse(HoaDon.objects.filter(hop_dong=self.contract, thang=10, nam=2026).exists())

    def test_partial_period_is_eligible_for_monthly_billing(self):
        self.contract.ngay_bat_dau = date(2026, 10, 10)
        self.contract.save(update_fields=["ngay_bat_dau"])
        response = self.client.get(reverse("chot_chi_so_dien_hang_loat"), self.data())
        row = response.context["hop_dongs"][0]
        self.assertTrue(row.co_the_chot)
        self.assertTrue(row.la_ky_mot_phan)
        self.assertEqual((row.ky_tinh_tu, row.ky_tinh_den, row.so_ngay_tinh), (date(2026, 10, 10), date(2026, 10, 31), 22))
        self.assertEqual(row.tien_phong_du_kien, Decimal("1774194"))

    def test_one_hundred_configured_rooms_create_without_meter_posts(self):
        contract_ids = [self.contract.pk]
        for index in range(2, 101):
            room = Phong.objects.create(
                co_so=self.facility, so_phong=f"BATCH-{index}", gia_thue=Decimal("2000000"),
                dien_tich=Decimal("20"), so_nguoi_toi_da=2,
                phi_dien_co_dinh=Decimal("100000"), tien_nuoc_moi_khoi=Decimal("10000"),
                phi_dich_vu=Decimal("0"),
            )
            booking = DatPhong.objects.create(
                nguoi_thue=self.tenant, phong=room, ngay_nhan_phong=date(2026, 1, 1),
                ngay_tra_du_kien=date(2027, 1, 1), trang_thai="da_duyet",
                ma_hien_thi=f"BATCH-{index}",
            )
            contract = HopDong.objects.create(
                dat_phong=booking, so_hop_dong=f"HD-BATCH-{index}", ngay_bat_dau=date(2026, 1, 1),
                ngay_ket_thuc=date(2027, 1, 1), tien_thue_thang=Decimal("2000000"),
                so_nguoi_o=1, trang_thai="dang_hieu_luc",
            )
            contract_ids.append(contract.pk)
        response = self.client.post(reverse("chot_chi_so_dien_hang_loat"), self.data(hop_dong_ids=contract_ids))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(HoaDon.objects.filter(thang=10, nam=2026, trang_thai="draft").count(), 100)

