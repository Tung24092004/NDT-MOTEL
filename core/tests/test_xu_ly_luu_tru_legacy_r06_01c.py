from unittest.mock import patch

from django.utils import timezone

from core.dich_vu.quyen_ra_vao import grant_access
from core.dich_vu.yeu_cau_nguoi_o_cung import (
    DEFAULT_LEAVE_REASON,
    leave_residency,
)
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import (
    BanChupNguoiOCungHopDong,
    FaceProfile,
    NguoiOCungPhong,
    PhuLucHopDong,
    QuyenRaVao,
)


class XuLyLuuTruLegacyR0601CTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()

    def _resident_with_effects(self, name):
        resident = self.resident(self.contract_obj)
        resident.ho_ten = name
        resident.cccd = "000000008888" if name == "Default" else "000000009999"
        resident.da_xac_minh_boi_admin = True
        resident.save()
        right, _ = grant_access(
            contract_id=self.contract_obj.pk,
            resident_id=resident.pk,
            source="thu_cong",
            actor=self.admin,
        )
        face = FaceProfile.objects.create(
            danh_tinh_nguoi_o_cung=resident.identity,
            nguoi_o_cung=resident,
            loai_chu_the="nguoi_o_cung",
            trang_thai="chua_co_anh",
            ghi_chu="keep unchanged",
        )
        return resident, right, face

    def test_default_reason_preserves_existing_leave_record(self):
        resident, right, face = self._resident_with_effects("Default")
        booking_before = (
            self.contract_obj.dat_phong_id,
            self.contract_obj.dat_phong.trang_thai,
        )
        contract_before = (self.contract_obj.trang_thai, self.contract_obj.ngay_ket_thuc)
        room_before = (
            self.contract_obj.dat_phong.phong_id,
            self.contract_obj.dat_phong.phong.trang_thai,
        )
        tenant_before = (
            self.contract_obj.dat_phong.nguoi_thue_id,
            self.contract_obj.dat_phong.nguoi_thue.trang_thai_luu_tru,
        )

        left, changed = leave_residency(
            residency_id=resident.pk, actor=self.admin,
            idempotency_key="r06-01c-default-leave", leave_date=self.today,
        )

        self.assertTrue(changed)
        self.assertEqual(left.trang_thai, "da_roi")
        self.assertEqual(left.ngay_ra, self.today)
        self.assertIsNone(left.active_identity_key)
        appendix = PhuLucHopDong.objects.get(
            ma_phu_luc__startswith=f"PL-LV-{resident.pk}-"
        )
        self.assertEqual(appendix.ly_do, DEFAULT_LEAVE_REASON)
        self.assertEqual(appendix.noi_dung, DEFAULT_LEAVE_REASON)
        snapshot = BanChupNguoiOCungHopDong.objects.get(phu_luc=appendix)
        self.assertEqual(snapshot.ghi_chu, DEFAULT_LEAVE_REASON)
        right.refresh_from_db()
        face.refresh_from_db()
        self.assertEqual(right.trang_thai, "bi_thu_hoi")
        self.assertIsNone(right.active_access_key)
        self.assertEqual(face.trang_thai, "chua_co_anh")
        self.assertEqual(face.ghi_chu, "keep unchanged")
        self.contract_obj.refresh_from_db()
        self.assertEqual(
            (self.contract_obj.dat_phong_id, self.contract_obj.dat_phong.trang_thai),
            booking_before,
        )
        self.assertEqual(
            (self.contract_obj.trang_thai, self.contract_obj.ngay_ket_thuc), contract_before
        )
        self.assertEqual(
            (self.contract_obj.dat_phong.phong_id, self.contract_obj.dat_phong.phong.trang_thai),
            room_before,
        )
        self.assertEqual(
            (
                self.contract_obj.dat_phong.nguoi_thue_id,
                self.contract_obj.dat_phong.nguoi_thue.trang_thai_luu_tru,
            ),
            tenant_before,
        )

    def test_explicit_reason_is_persisted_to_appendix_and_snapshot(self):
        resident, _, _ = self._resident_with_effects("Explicit")
        reason = "Doi soat du lieu luu tru legacy tai thoi diem hien tai."

        leave_residency(
            residency_id=resident.pk, actor=self.admin,
            idempotency_key="r06-01c-explicit-leave", leave_date=timezone.localdate(),
            reason=reason,
        )

        appendix = PhuLucHopDong.objects.get(
            ma_phu_luc__startswith=f"PL-LV-{resident.pk}-"
        )
        snapshot = BanChupNguoiOCungHopDong.objects.get(phu_luc=appendix)
        self.assertEqual(appendix.ly_do, reason)
        self.assertEqual(appendix.noi_dung, reason)
        self.assertEqual(snapshot.ghi_chu, reason)
        self.assertEqual(appendix.nguoi_tao_id, self.admin.pk)
        self.assertEqual(appendix.nguoi_duyet_id, self.admin.pk)

    def test_failure_rolls_back_residency_and_active_access(self):
        resident, right, _ = self._resident_with_effects("Rollback")
        original_key = resident.active_identity_key

        with patch(
            "core.dich_vu.yeu_cau_nguoi_o_cung.ghi_nhan_thay_doi_cu_tru",
            side_effect=RuntimeError("appendix failure"),
        ):
            with self.assertRaises(RuntimeError):
                leave_residency(
                    residency_id=resident.pk, actor=self.admin,
                    idempotency_key="r06-01c-rollback-leave", leave_date=self.today,
                    reason="Doi soat legacy hien tai.",
                )

        resident.refresh_from_db()
        right.refresh_from_db()
        self.assertEqual(resident.trang_thai, "dang_o")
        self.assertIsNone(resident.ngay_ra)
        self.assertEqual(resident.active_identity_key, original_key)
        self.assertEqual(right.trang_thai, "hoat_dong")
        self.assertEqual(QuyenRaVao.objects.filter(nguoi_o_cung=resident).count(), 1)
        self.assertFalse(
            PhuLucHopDong.objects.filter(
                ma_phu_luc__startswith=f"PL-LV-{resident.pk}-"
            ).exists()
        )
