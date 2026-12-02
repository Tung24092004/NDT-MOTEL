from datetime import date, datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils import timezone

from core.dich_vu.phu_luc_hop_dong import so_nguoi_tinh_nuoc_ky
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import (
    BanChupNguoiOCungHopDong,
    ChuyenGiaoNguoiThueChinh,
    NguoiOCungPhong,
    NguoiThue,
    YeuCauTraPhong,
)


class ResidencyWaterHistoryTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract(
            start=date(2026, 11, 1),
            end=date(2027, 1, 31),
        )

    def add_residency(self, cccd, start, end=None, name="Nguoi o cung"):
        return NguoiOCungPhong.objects.create(
            hop_dong=self.contract_obj,
            ho_ten=name,
            cccd=cccd,
            ngay_vao=start,
            ngay_ra=end,
            trang_thai="da_roi" if end else "dang_o",
            da_xac_minh_boi_admin=True,
        )

    def test_full_partial_leave_and_return_stays_are_counted_by_month(self):
        self.add_residency("000000000003", date(2026, 11, 1))
        self.add_residency(
            "000000000004", date(2026, 11, 15), date(2026, 11, 20)
        )
        self.add_residency("000000000004", date(2027, 1, 10))

        self.assertEqual(so_nguoi_tinh_nuoc_ky(self.contract_obj, 11, 2026), 3)
        self.assertEqual(so_nguoi_tinh_nuoc_ky(self.contract_obj, 12, 2026), 2)
        self.assertEqual(so_nguoi_tinh_nuoc_ky(self.contract_obj, 1, 2027), 3)

    def test_same_person_multiple_stays_in_month_is_counted_once(self):
        self.add_residency(
            "000000000003", date(2026, 11, 2), date(2026, 11, 5)
        )
        self.add_residency(
            "000000000003", date(2026, 11, 25), date(2026, 11, 28)
        )

        self.assertEqual(so_nguoi_tinh_nuoc_ky(self.contract_obj, 11, 2026), 2)

    def test_last_day_stay_counts_only_intersecting_month(self):
        self.add_residency(
            "000000000003", date(2026, 11, 30), date(2026, 11, 30)
        )

        self.assertEqual(so_nguoi_tinh_nuoc_ky(self.contract_obj, 11, 2026), 2)
        self.assertEqual(so_nguoi_tinh_nuoc_ky(self.contract_obj, 12, 2026), 1)

    def test_contract_boundaries_clip_the_billing_period(self):
        self.contract_obj.ngay_bat_dau = date(2026, 11, 15)
        self.contract_obj.ngay_ket_thuc = date(2026, 12, 10)
        self.contract_obj.save(update_fields=("ngay_bat_dau", "ngay_ket_thuc"))

        self.assertEqual(so_nguoi_tinh_nuoc_ky(self.contract_obj, 10, 2026), 0)
        self.assertEqual(so_nguoi_tinh_nuoc_ky(self.contract_obj, 11, 2026), 1)
        self.assertEqual(so_nguoi_tinh_nuoc_ky(self.contract_obj, 12, 2026), 1)
        self.assertEqual(so_nguoi_tinh_nuoc_ky(self.contract_obj, 1, 2027), 0)

    def test_primary_handover_counts_actual_people_without_double_counting_successor(self):
        successor = NguoiThue.objects.create(
            ho_ten="Nguoi ke nhiem",
            so_dien_thoai="0900000003",
            cccd="000000000003",
        )
        successor_stay = self.add_residency(
            successor.cccd,
            date(2026, 11, 1),
            date(2026, 11, 20),
            name=successor.ho_ten,
        )
        request = YeuCauTraPhong.objects.create(
            hop_dong=self.contract_obj,
            nguoi_thue=self.tenant,
            phong=self.room,
            ngay_tra_du_kien=date(2026, 11, 20),
            ma_idempotency="water-history-handover",
        )
        ChuyenGiaoNguoiThueChinh.objects.create(
            hop_dong=self.contract_obj,
            yeu_cau_tra_phong=request,
            nguoi_thue_cu=self.tenant,
            nguoi_thue_moi=successor,
            luu_tru_ke_nhiem=successor_stay,
            tien_coc_chuyen_quyen=Decimal("0"),
            thoi_diem_chuyen_giao=timezone.make_aware(
                datetime(2026, 11, 20, 12, 0)
            ),
            ngay_hieu_luc_tai_chinh=date(2026, 12, 1),
            nguoi_xac_nhan=self.admin,
        )
        self.contract_obj.dat_phong.nguoi_thue = successor
        self.contract_obj.dat_phong.save(update_fields=("nguoi_thue",))

        self.assertEqual(so_nguoi_tinh_nuoc_ky(self.contract_obj, 11, 2026), 2)
        self.assertEqual(so_nguoi_tinh_nuoc_ky(self.contract_obj, 12, 2026), 1)

    def test_missing_identity_fails_closed(self):
        self.add_residency("", date(2026, 11, 1), date(2026, 11, 2))
        with self.assertRaises(ValidationError):
            so_nguoi_tinh_nuoc_ky(self.contract_obj, 11, 2026)

    def test_reopened_closed_history_fails_closed(self):
        reopened = self.add_residency("000000000004", date(2026, 11, 1))
        BanChupNguoiOCungHopDong.objects.create(
            hop_dong=self.contract_obj,
            nguoi_o_cung=reopened,
            ho_ten=reopened.ho_ten,
            cccd=reopened.cccd,
            loai_su_kien="roi_sau_ky",
            ngay_hieu_luc=date(2026, 11, 10),
            nguon="ho_so_nguoi_o_cung",
        )

        with self.assertRaises(ValidationError):
            so_nguoi_tinh_nuoc_ky(self.contract_obj, 11, 2026)
