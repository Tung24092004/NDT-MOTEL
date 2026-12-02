from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase
from django.urls import resolve, reverse

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.dich_vu.hoa_don import due_date_for_period
from core.models import (
    DatPhong,
    HoaDon,
    HopDong,
    NguoiOCungPhong,
    NguoiThue,
    NhatKyThaoTac,
    Phong,
    ThongBao,
)
from core.views_hoa_don import chot_chi_so_dien_hang_loat, _kwh_dien_mo_phong


class BulkMeterCloseSourceContractTests(SimpleTestCase):
    def source(self, relative_path):
        return (Path(settings.BASE_DIR) / relative_path).read_text(encoding="utf-8")

    def test_route_entry_point_and_assets_are_present(self):
        url = reverse("chot_chi_so_dien_hang_loat")
        self.assertEqual(url, "/quan-ly-hoa-don/chot-chi-so-hang-loat/")
        self.assertIs(resolve(url).func, chot_chi_so_dien_hang_loat)
        invoice_list = self.source("templates/core/quan_ly_hoa_don.html")
        self.assertIn("{% url 'chot_chi_so_dien_hang_loat' %}", invoice_list)

    def test_template_and_css_are_p5_scoped(self):
        template = self.source("templates/core/chot_chi_so_dien_hang_loat.html")
        self.assertIn("ndt-f5 ndt-invoice-management ndt-bulk-meter-close", template)
        self.assertIn("css/foundation/p5.css", template)
        self.assertIn("css/bulk_meter_close_post_p6.css", template)
        self.assertIn("js/bulk_meter_close_post_p6.js", template)
        self.assertIn("{% csrf_token %}", template)
        self.assertIn('<input type="hidden" name="action" value="confirm_create">', template)
        self.assertNotIn('<button class="ndt-f5-button ndt-f5-button--primary" type="submit" name="action"', template)
        self.assertNotIn('name="action" value="preview"', template)
        self.assertIn("Tạo 0 bản nháp", template)
        self.assertNotIn("<style", template.lower())
        css = self.source("static/css/bulk_meter_close_post_p6.css")
        self.assertIn(".ndt-f5.ndt-bulk-meter-close", css)
        self.assertNotIn("!important", css)


class BulkMeterCloseRequestTests(BusinessFixture):
    target_month = 10
    target_year = 2026

    def setUp(self):
        self.room.che_do_dien = "mo_phong_demo"
        self.room.phi_dien_co_dinh = Decimal("150000")
        self.room.tien_nuoc_moi_khoi = Decimal("15000")
        self.room.phi_dich_vu = Decimal("100000")
        self.room.save(update_fields=[
            "che_do_dien", "phi_dien_co_dinh", "tien_nuoc_moi_khoi", "phi_dich_vu"
        ])
        self.contract_one = self.contract(
            start=date(2026, 1, 1),
            end=date(2027, 1, 31),
        )
        self.contract_one.so_nguoi_o = 2
        self.contract_one.save(update_fields=["so_nguoi_o"])
        NguoiOCungPhong.objects.create(
            hop_dong=self.contract_one,
            ho_ten="Bulk historical occupant",
            cccd="000000005099",
            ngay_vao=date(2026, 1, 1),
            trang_thai="dang_o",
            da_xac_minh_boi_admin=True,
        )
        self.previous = HoaDon.objects.create(
            hop_dong=self.contract_one,
            thang=9,
            nam=2026,
            tien_phong=Decimal("2500000"),
            tien_dien=Decimal("350000"),
            chi_so_dien_cu=Decimal("0"),
            chi_so_dien_moi=Decimal("100"),
            don_gia_dien=Decimal("3500"),
            han_thanh_toan=date(2026, 9, 20),
        )

        self.second_user = User.objects.create_user("bulk-meter-tenant")
        self.second_tenant = NguoiThue.objects.create(
            tai_khoan=self.second_user,
            ho_ten="Bulk Meter Tenant",
            so_dien_thoai="0900005006",
            cccd="000000005006",
        )
        self.second_room = Phong.objects.create(
            co_so=self.facility,
            so_phong="BULK-2",
            gia_thue=Decimal("3000000"),
            dien_tich=Decimal("30"),
            so_nguoi_toi_da=2,
            phi_dien_co_dinh=Decimal("80000"),
            che_do_dien="mo_phong_demo",
            tien_nuoc_moi_khoi=Decimal("20000"),
            phi_dich_vu=Decimal("50000"),
            tien_coc_mac_dinh=Decimal("600000"),
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.second_tenant,
            phong=self.second_room,
            ngay_nhan_phong=date(2026, 1, 1),
            ngay_tra_du_kien=date(2027, 1, 31),
            so_thang_thue=12,
            trang_thai="da_duyet",
        )
        self.contract_two = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="HD-BULK-2",
            ngay_bat_dau=date(2026, 1, 1),
            ngay_ket_thuc=date(2027, 1, 31),
            tien_thue_thang=Decimal("3000000"),
            so_nguoi_o=1,
            trang_thai="dang_hieu_luc",
        )

    def url(self):
        return reverse("chot_chi_so_dien_hang_loat")

    def payload(self, **changes):
        payload = {
            "action": "preview",
            "co_so": str(self.facility.pk),
            "thang": str(self.target_month),
            "nam": str(self.target_year),
            "hop_dong_ids": [str(self.contract_one.pk), str(self.contract_two.pk)],
        }
        payload.update(changes)
        return payload

    def login_admin(self):
        self.client.force_login(self.admin)

    def target_invoices(self):
        return HoaDon.objects.filter(thang=self.target_month, nam=self.target_year)

    def test_access_is_admin_only(self):
        self.assertEqual(self.client.get(self.url()).status_code, 302)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url()).status_code, 302)
        self.login_admin()
        self.assertEqual(self.client.get(self.url(), {
            "thang": self.target_month,
            "nam": self.target_year,
        }).status_code, 200)

    def test_get_is_read_only_and_exposes_continuity_hint(self):
        self.login_admin()
        before = list(HoaDon.objects.order_by("pk").values_list(
            "pk", "trang_thai", "ngay_cap_nhat"
        ))
        response = self.client.get(self.url(), {
            "thang": self.target_month,
            "nam": self.target_year,
        })
        self.assertEqual(response.status_code, 200)
        rows = {item.pk: item for item in response.context["hop_dongs"]}
        self.assertEqual(rows[self.contract_one.pk].chi_so_dien_cu_goi_y, Decimal("100"))
        self.assertTrue(rows[self.contract_one.pk].co_the_chot)
        self.assertTrue(rows[self.contract_two.pk].co_the_chot)
        self.assertEqual(
            list(HoaDon.objects.order_by("pk").values_list("pk", "trang_thai", "ngay_cap_nhat")),
            before,
        )

    def test_preview_is_read_only_and_uses_stable_simulated_electricity(self):
        self.login_admin()
        response = self.client.post(self.url(), self.payload())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["xem_truoc"])
        self.assertEqual(self.target_invoices().count(), 0)
        plan = {item["hop_dong"].pk: item for item in response.context["ke_hoach_xem_truoc"]}
        self.assertEqual(len(plan), 2)
        kwh = _kwh_dien_mo_phong(self.room.pk, self.target_month, self.target_year)
        self.assertEqual(plan[self.contract_one.pk]["kwh_dien"], kwh)
        self.assertEqual(plan[self.contract_one.pk]["tien_dien"], kwh * Decimal("4"))
        self.assertEqual(plan[self.contract_one.pk]["tien_nuoc"], Decimal("30000"))
        self.assertEqual(
            plan[self.contract_one.pk]["tong_tien"],
            Decimal("2500000") + (kwh * Decimal("4")) + Decimal("30000") + Decimal("100000"),
        )
        self.assertEqual(ThongBao.objects.filter(loai="thanh_toan").count(), 0)

    def test_due_dates_are_calculated_per_contract_not_taken_from_posted_value(self):
        self.contract_one.ngay_thanh_toan_hang_thang = 3
        self.contract_one.save(update_fields=["ngay_thanh_toan_hang_thang"])
        self.contract_two.ngay_thanh_toan_hang_thang = 18
        self.contract_two.save(update_fields=["ngay_thanh_toan_hang_thang"])
        self.login_admin()

        response = self.client.post(self.url(), self.payload(action="confirm_create"))
        self.assertEqual(response.status_code, 302)

        first = self.target_invoices().get(hop_dong=self.contract_one)
        second = self.target_invoices().get(hop_dong=self.contract_two)
        self.assertEqual(first.han_thanh_toan, date(2026, 11, 3))
        self.assertEqual(second.han_thanh_toan, date(2026, 11, 18))

    def test_unselected_contract_is_not_created(self):
        self.login_admin()
        payload = self.payload()
        payload["hop_dong_ids"] = [str(self.contract_one.pk)]
        payload["action"] = "confirm_create"
        response = self.client.post(self.url(), payload)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.target_invoices().filter(hop_dong=self.contract_one).exists())
        self.assertFalse(self.target_invoices().filter(hop_dong=self.contract_two).exists())

    def test_created_draft_is_hidden_from_its_tenant(self):
        self.login_admin()
        response = self.client.post(
            self.url(),
            self.payload(action="confirm_create", hop_dong_ids=[str(self.contract_one.pk)]),
        )
        self.assertEqual(response.status_code, 302)
        invoice = self.target_invoices().get(hop_dong=self.contract_one)
        self.assertEqual(invoice.trang_thai, "draft")
        self.assertIsNone(invoice.ngay_phat_hanh)
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse("hoa_don_cua_toi")), f"HĐ-{invoice.pk}")

    def test_existing_draft_still_uses_the_legacy_publish_endpoint(self):
        draft = HoaDon.objects.create(
            hop_dong=self.contract_one, thang=8, nam=2026,
            tien_phong=Decimal("2500000"), tien_dien=Decimal("0"),
            tien_nuoc=Decimal("0"), tien_dich_vu=Decimal("0"), phi_khac=Decimal("0"),
            han_thanh_toan=due_date_for_period(self.contract_one, date(2026, 8, 1)),
            trang_thai="draft",
        )
        self.login_admin()
        response = self.client.post(
            reverse("phat_hanh_hoa_don_hang_loat"), {"hoa_don_ids": [str(draft.pk)]},
        )
        self.assertEqual(response.status_code, 302)
        draft.refresh_from_db()
        self.assertEqual(draft.trang_thai, "chua_thanh_toan")

    def test_missing_fixed_fee_does_not_block_simulated_electricity(self):
        self.second_room.phi_dien_co_dinh = None
        self.second_room.save(update_fields=["phi_dien_co_dinh"])
        self.login_admin()
        response = self.client.post(
            self.url(),
            self.payload(action="confirm_create"),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.target_invoices().count(), 2)

    def test_simulated_kwh_is_stable_and_preserves_previous_reading(self):
        first = _kwh_dien_mo_phong(self.room.pk, self.target_month, self.target_year)
        second = _kwh_dien_mo_phong(self.room.pk, self.target_month, self.target_year)
        self.assertEqual(first, second)
        self.assertGreaterEqual(first, Decimal("50"))
        self.assertLessEqual(first, Decimal("150"))

        self.login_admin()
        response = self.client.post(
            self.url(),
            self.payload(action="confirm_create", hop_dong_ids=[str(self.contract_one.pk)]),
        )
        self.assertEqual(response.status_code, 302)
        invoice = self.target_invoices().get(hop_dong=self.contract_one)
        self.assertIsNone(invoice.chi_so_dien_cu)
        self.assertIsNone(invoice.chi_so_dien_moi)
        self.assertEqual(invoice.kwh_tinh_tien, first)
        self.assertEqual(invoice.nguon_dien, "mo_phong_demo")
        self.assertEqual(invoice.don_gia_dien, Decimal("4"))
        self.assertEqual(invoice.tien_dien, first * Decimal("4"))
        self.assertEqual(invoice.tien_phong, Decimal("2500000"))
        self.assertEqual(invoice.tien_nuoc, Decimal("30000"))
        self.assertEqual(invoice.tien_dich_vu, Decimal("100000"))
        self.assertEqual(
            invoice.tong_tien,
            invoice.tien_phong + invoice.tien_dien + invoice.tien_nuoc + invoice.tien_dich_vu + invoice.phi_khac,
        )
        self.previous.refresh_from_db()
        self.assertEqual(self.previous.chi_so_dien_moi, Decimal("100"))

    def test_stale_duplicate_rolls_back_entire_batch(self):
        HoaDon.objects.create(
            hop_dong=self.contract_two,
            thang=self.target_month,
            nam=self.target_year,
            tien_phong=Decimal("1"),
            han_thanh_toan=date(2026, 10, 20),
        )
        self.login_admin()
        response = self.client.post(self.url(), self.payload(action="confirm_create"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.target_invoices().count(), 1)
        self.assertFalse(self.target_invoices().filter(hop_dong=self.contract_one).exists())

    def test_later_invoice_blocks_backdated_close(self):
        HoaDon.objects.create(
            hop_dong=self.contract_two,
            thang=11,
            nam=2026,
            tien_phong=Decimal("1"),
            han_thanh_toan=date(2026, 11, 20),
        )
        self.login_admin()
        response = self.client.get(self.url(), {"thang": 10, "nam": 2026})
        row = next(item for item in response.context["hop_dongs"] if item.pk == self.contract_two.pk)
        self.assertTrue(row.co_hoa_don_sau)
        self.assertFalse(row.co_the_chot)

        response = self.client.post(self.url(), self.payload(action="confirm_create"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.target_invoices().count(), 0)

    def test_contract_outside_period_cannot_be_submitted(self):
        self.contract_two.ngay_bat_dau = date(2026, 11, 1)
        self.contract_two.save(update_fields=["ngay_bat_dau"])
        self.login_admin()
        response = self.client.post(self.url(), self.payload(action="confirm_create"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.target_invoices().count(), 0)

    def test_initial_partial_period_prorates_rent_and_keeps_other_charges(self):
        self.contract_two.ngay_bat_dau = date(2026, 10, 10)
        self.contract_two.save(update_fields=["ngay_bat_dau"])
        self.login_admin()

        response = self.client.get(self.url(), {"co_so": self.facility.pk, "thang": 10, "nam": 2026})
        row = next(item for item in response.context["hop_dongs"] if item.pk == self.contract_two.pk)
        self.assertTrue(row.co_the_chot)
        self.assertTrue(row.la_ky_mot_phan)
        self.assertEqual((row.ky_tinh_tu, row.ky_tinh_den, row.so_ngay_tinh), (date(2026, 10, 10), date(2026, 10, 31), 22))
        self.assertEqual(row.tien_phong_du_kien, Decimal("2129032"))

        response = self.client.post(self.url(), self.payload(
            action="confirm_create", hop_dong_ids=[str(self.contract_two.pk)],
        ))
        self.assertEqual(response.status_code, 302)
        invoice = self.target_invoices().get(hop_dong=self.contract_two)
        self.assertEqual(invoice.tien_phong, Decimal("2129032"))
        full_month_kwh = _kwh_dien_mo_phong(self.second_room.pk, 10, 2026)
        exact_kwh = full_month_kwh * Decimal("22") / Decimal("31")
        self.assertEqual(
            invoice.kwh_tinh_tien,
            exact_kwh.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP),
        )
        self.assertEqual(
            invoice.tien_dien,
            (exact_kwh * Decimal("4")).quantize(Decimal("1"), rounding=ROUND_HALF_UP),
        )
        self.assertEqual(invoice.tien_nuoc, Decimal("20000"))
        self.assertEqual(invoice.tien_dich_vu, Decimal("50000"))
        self.assertIn("10/10/2026-31/10/2026 (22/31 ngày)", invoice.chi_tiet_phi)

    def test_final_partial_period_prorates_rent_inclusively(self):
        self.contract_two.ngay_bat_dau = date(2026, 9, 30)
        self.contract_two.ngay_ket_thuc = date(2026, 12, 29)
        self.contract_two.save(update_fields=["ngay_bat_dau", "ngay_ket_thuc"])
        self.login_admin()
        payload = self.payload(
            action="confirm_create",
            thang="12",
            nam="2026",
            hop_dong_ids=[str(self.contract_two.pk)],
        )

        response = self.client.post(self.url(), payload)
        self.assertEqual(response.status_code, 302)
        invoice = HoaDon.objects.get(hop_dong=self.contract_two, thang=12, nam=2026)
        self.assertEqual(invoice.tien_phong, Decimal("2806452"))
        self.assertIn("01/12/2026-29/12/2026 (29/31 ngày)", invoice.chi_tiet_phi)

    def test_no_invoice_is_created_for_non_overlapping_partial_contract(self):
        self.contract_two.ngay_bat_dau = date(2027, 1, 1)
        self.contract_two.ngay_ket_thuc = date(2027, 3, 31)
        self.contract_two.save(update_fields=["ngay_bat_dau", "ngay_ket_thuc"])
        self.login_admin()
        response = self.client.post(
            self.url(),
            self.payload(action="confirm_create", hop_dong_ids=[str(self.contract_two.pk)]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.target_invoices().filter(hop_dong=self.contract_two).exists())

    def test_invalid_period_fails_closed_without_writes(self):
        self.login_admin()
        before_invoices = HoaDon.objects.count()
        before_notifications = ThongBao.objects.count()
        before_audits = NhatKyThaoTac.objects.count()
        response = self.client.post(self.url(), self.payload(thang="13"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["thang"], "13")
        self.assertEqual(response.context["hop_dongs"], [])
        self.assertEqual(HoaDon.objects.count(), before_invoices)
        self.assertEqual(ThongBao.objects.count(), before_notifications)
        self.assertEqual(NhatKyThaoTac.objects.count(), before_audits)
        self.assertEqual(self.target_invoices().count(), 0)
        self.assertEqual(ThongBao.objects.filter(loai="thanh_toan").count(), 0)
