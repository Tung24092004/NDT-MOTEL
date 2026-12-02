from unittest.mock import patch
from threading import Barrier, Thread
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import close_old_connections
from django.test import TransactionTestCase
from django.utils import timezone

from core.dich_vu.bao_ve_luu_tru_chinh import chiem_bao_ve_luu_tru_chinh
from core.dich_vu.bao_ve_luu_tru_nguoi_o_cung import (
    chiem_bao_ve_luu_tru_nguoi_o_cung, giai_phong_bao_ve_luu_tru_nguoi_o_cung,
)
from core.dich_vu.yeu_cau_nguoi_o_cung import (
    approve_request, close_active_residencies_for_contract, direct_admit,
    leave_residency, return_as_new_residency,
)
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import (
    BaoVeLuuTruHienTai, CoSo, DanhTinhNguoiOCung, DatPhong, HopDong,
    NguoiOCungPhong, NguoiThue, Phong, YeuCauNguoiOCung,
)


class CoTenantGuardIntegrationTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()

    def admit(self, cccd="000000007101", key="direct"):
        return direct_admit(
            contract_id=self.contract_obj.pk, actor=self.admin, idempotency_key=key,
            ho_ten="Candidate", cccd=cccd, ngay_vao=self.today,
        )

    def test_approve_and_direct_admit_acquire_guard(self):
        request = YeuCauNguoiOCung.objects.create(
            hop_dong=self.contract_obj, nguoi_yeu_cau=self.tenant, ho_ten="Approved",
            cccd="000000007100", ngay_vao=self.today, ma_idempotency="approve",
        )
        approved, changed = approve_request(
            request_id=request.pk, actor=self.admin, expected_revision=request.revision,
        )
        self.assertTrue(changed)
        self.assertEqual(
            BaoVeLuuTruHienTai.objects.get(cccd_key="000000007100").residency_o_cung_hien_tai_id,
            approved.residency_id,
        )
        resident, created = self.admit("000000007101", "direct")
        self.assertTrue(created)
        self.assertEqual(
            BaoVeLuuTruHienTai.objects.get(cccd_key="000000007101").residency_o_cung_hien_tai_id,
            resident.pk,
        )
        retry, created = self.admit("000000007101", "direct")
        self.assertFalse(created); self.assertEqual(retry.pk, resident.pk)

    def test_return_acquires_and_leave_and_contract_close_release_retaining_guard(self):
        resident, _ = self.admit("000000007102", "seed")
        leave_residency(residency_id=resident.pk, actor=self.admin, idempotency_key="leave")
        guard = BaoVeLuuTruHienTai.objects.get(cccd_key="000000007102")
        self.assertIsNone(guard.residency_o_cung_hien_tai_id)
        returned, created = return_as_new_residency(
            residency_id=resident.pk, actor=self.admin, idempotency_key="return",
        )
        self.assertTrue(created); guard.refresh_from_db()
        self.assertEqual(guard.residency_o_cung_hien_tai_id, returned.pk)
        close_active_residencies_for_contract(
            contract=self.contract_obj, leave_date=self.today,
            access_status="bi_thu_hoi", access_source="test",
        )
        guard.refresh_from_db()
        self.assertIsNone(guard.residency_o_cung_hien_tai_id)
        self.assertTrue(BaoVeLuuTruHienTai.objects.filter(pk=guard.pk).exists())

    def test_guard_conflicts_and_failed_acquisition_roll_back_admission(self):
        resident, _ = self.admit("000000007103", "owner")
        duplicate = NguoiOCungPhong.objects.create(
            hop_dong=self.contract_obj, identity=resident.identity, ho_ten="Duplicate",
            ngay_vao=self.today, trang_thai="da_roi",
        )
        duplicate.trang_thai = "dang_o"
        NguoiOCungPhong.objects.filter(pk=duplicate.pk).update(trang_thai="dang_o", active_identity_key=None)
        with self.assertRaisesMessage(ValidationError, "CCCD nay da co luu tru hien tai khac."):
            chiem_bao_ve_luu_tru_nguoi_o_cung(duplicate)
        NguoiOCungPhong.objects.filter(pk=duplicate.pk).update(
            trang_thai="da_roi", active_identity_key=None,
        )

        identity = DanhTinhNguoiOCung.objects.create(cccd="000000007104")
        principal_candidate = NguoiOCungPhong.objects.create(
            hop_dong=self.contract_obj, identity=identity, ho_ten="Principal collision",
            ngay_vao=self.today, trang_thai="da_roi",
        )
        type(self.tenant).objects.filter(pk=self.tenant.pk).update(cccd="000000007104")
        self.tenant.refresh_from_db()
        chiem_bao_ve_luu_tru_chinh(self.contract_obj)
        with self.assertRaisesMessage(ValidationError, "CCCD nay da co luu tru hien tai khac."):
            chiem_bao_ve_luu_tru_nguoi_o_cung(principal_candidate)

        with patch("core.dich_vu.bao_ve_luu_tru_nguoi_o_cung.chiem_bao_ve_luu_tru_nguoi_o_cung", side_effect=ValidationError("blocked")):
            with self.assertRaisesMessage(ValidationError, "blocked"):
                self.admit("000000007105", "rollback")
        self.assertFalse(NguoiOCungPhong.objects.filter(identity__cccd="000000007105").exists())

    def test_invalid_key_and_wrong_release_fail_closed(self):
        with self.assertRaises(ValidationError):
            self.admit("bad", "bad-key")
        self.assertFalse(BaoVeLuuTruHienTai.objects.exists())
        first, _ = self.admit("000000007106", "first")
        leave_residency(residency_id=first.pk, actor=self.admin, idempotency_key="leave-first")
        second, _ = return_as_new_residency(residency_id=first.pk, actor=self.admin, idempotency_key="return-second")
        with self.assertRaisesMessage(ValidationError, "Bao ve CCCD thuoc residency nguoi o cung khac."):
            giai_phong_bao_ve_luu_tru_nguoi_o_cung(first)
        self.assertEqual(
            BaoVeLuuTruHienTai.objects.get(cccd_key="000000007106").residency_o_cung_hien_tai_id,
            second.pk,
        )


class PrincipalCoTenantGuardRaceTests(TransactionTestCase):
    def setUp(self):
        today = timezone.localdate()
        user = User.objects.create_user("r0604-race")
        tenant = NguoiThue.objects.create(
            tai_khoan=user, ho_ten="Race tenant", so_dien_thoai="1", cccd="000000007201",
        )
        facility = CoSo.objects.create(ten_co_so="R06-04 race", dia_chi="Test", quan="Test")
        room = Phong.objects.create(
            co_so=facility, so_phong="R604", gia_thue=Decimal("100"), dien_tich=20,
            so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"),
        )
        booking = DatPhong.objects.create(
            nguoi_thue=tenant, phong=room, ma_hien_thi="DP-R604",
            ngay_nhan_phong=today, ngay_tra_du_kien=today, so_thang_thue=1,
            trang_thai="da_duyet",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking, so_hop_dong="R06-04-RACE", ngay_bat_dau=today,
            ngay_ket_thuc=today, tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc",
        )
        identity = DanhTinhNguoiOCung.objects.create(cccd=tenant.cccd)
        self.resident = NguoiOCungPhong.objects.create(
            hop_dong=self.contract, identity=identity, ho_ten="Race co-tenant",
            ngay_vao=today, trang_thai="da_roi",
        )

    def test_cross_role_guard_race_has_one_owner(self):
        barrier, outcomes = Barrier(2), []

        def run(operation, label):
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                operation()
                outcomes.append(label)
            except ValidationError:
                outcomes.append("blocked")
            finally:
                close_old_connections()

        threads = [
            Thread(target=run, args=(lambda: chiem_bao_ve_luu_tru_chinh(HopDong.objects.get(pk=self.contract.pk)), "principal")),
            Thread(target=run, args=(lambda: chiem_bao_ve_luu_tru_nguoi_o_cung(NguoiOCungPhong.objects.get(pk=self.resident.pk)), "cotenant")),
        ]
        for thread in threads: thread.start()
        for thread in threads:
            thread.join(timeout=15); self.assertFalse(thread.is_alive())
        self.assertEqual(sorted(outcomes), ["blocked", "cotenant"] if "cotenant" in outcomes else ["blocked", "principal"])
        guard = BaoVeLuuTruHienTai.objects.get(cccd_key="000000007201")
        self.assertEqual(
            int(guard.hop_dong_chinh_hien_tai_id is not None) + int(guard.residency_o_cung_hien_tai_id is not None),
            1,
        )
