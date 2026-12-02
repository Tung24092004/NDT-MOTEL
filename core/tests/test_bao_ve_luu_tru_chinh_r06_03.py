from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from core.dich_vu.bao_ve_luu_tru_chinh import (
    chiem_bao_ve_luu_tru_chinh, giai_phong_bao_ve_luu_tru_chinh,
)
from core.dich_vu.kich_hoat_hop_dong import activate_accepted_contract
from core.dich_vu.luu_tru import cap_nhat_trang_thai_luu_tru
from core.dich_vu.vong_doi_hop_dong import dong_bo_vong_doi_hop_dong
from core.dich_vu.hop_dong import (
    create_draft_contract, respond_to_contract_review, send_contract_for_tenant_confirmation,
)
from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import BaoVeLuuTruHienTai, DanhTinhNguoiOCung, NguoiOCungPhong, Phong


class PrincipalGuardActivationTests(Phase5BookingFixture):
    def accepted_contract(self):
        booking, payment = self.new_booking()
        payment.trang_thai = "da_xac_nhan"; payment.so_tien_thuc_nhan = payment.so_tien
        payment.thoi_diem_admin_xac_nhan = timezone.now(); payment.nguoi_xac_nhan = self.admin
        payment.save()
        contract, _ = create_draft_contract(actor=self.admin, booking_id=booking.pk)
        version, _ = send_contract_for_tenant_confirmation(actor=self.admin, contract_id=contract.pk)
        self.user.set_password("current-password"); self.user.save(update_fields=["password"])
        respond_to_contract_review(
            actor=self.user, contract_id=contract.pk, version_id=version.pk,
            version_hash=version.ma_bam_sha256, action="chap_thuan", password="current-password",
        )
        return contract, booking

    def test_activation_acquires_new_guard_idempotently(self):
        contract, _ = self.accepted_contract()
        _, created = activate_accepted_contract(actor=self.admin, contract_id=contract.pk)
        guard = BaoVeLuuTruHienTai.objects.get(cccd_key=self.tenant.cccd)
        self.assertTrue(created)
        self.assertEqual(guard.hop_dong_chinh_hien_tai_id, contract.pk)
        _, created = activate_accepted_contract(actor=self.admin, contract_id=contract.pk)
        self.assertFalse(created)
        self.assertEqual(BaoVeLuuTruHienTai.objects.filter(cccd_key=self.tenant.cccd).count(), 1)

    def test_invalid_key_and_downstream_rollback_leave_no_activation_or_guard(self):
        contract, booking = self.accepted_contract()
        type(self.tenant).objects.filter(pk=self.tenant.pk).update(cccd="bad")
        with self.assertRaises(ValidationError):
            activate_accepted_contract(actor=self.admin, contract_id=contract.pk)
        contract.refresh_from_db(); booking.refresh_from_db()
        self.assertEqual(contract.trang_thai, "cho_kich_hoat")
        self.assertEqual(booking.trang_thai, "cho_duyet")
        self.assertFalse(BaoVeLuuTruHienTai.objects.exists())

        type(self.tenant).objects.filter(pk=self.tenant.pk).update(cccd="000000000001")
        with patch.object(Phong, "dong_bo_trang_thai", side_effect=RuntimeError("rollback")):
            with self.assertRaises(RuntimeError):
                activate_accepted_contract(actor=self.admin, contract_id=contract.pk)
        self.assertFalse(BaoVeLuuTruHienTai.objects.exists())


class PrincipalGuardOwnershipTests(BusinessFixture):
    def test_other_principal_or_cotenant_owner_blocks_acquisition(self):
        first = self.contract()
        chiem_bao_ve_luu_tru_chinh(first)
        second = self.contract(tenant=self.tenant)
        with self.assertRaisesMessage(ValidationError, "CCCD nay da co luu tru hien tai khac."):
            chiem_bao_ve_luu_tru_chinh(second)

        BaoVeLuuTruHienTai.objects.filter(cccd_key=self.tenant.cccd).update(
            hop_dong_chinh_hien_tai=None,
        )
        identity = DanhTinhNguoiOCung.objects.create(cccd="000000000009")
        resident = NguoiOCungPhong.objects.create(
            hop_dong=first, identity=identity, ho_ten="Resident", ngay_vao=self.today,
            trang_thai="dang_o", da_xac_minh_boi_admin=True,
        )
        BaoVeLuuTruHienTai.objects.filter(cccd_key=self.tenant.cccd).update(
            residency_o_cung_hien_tai=resident,
        )
        with self.assertRaisesMessage(ValidationError, "CCCD nay da co luu tru hien tai khac."):
            chiem_bao_ve_luu_tru_chinh(first)

    def test_expiry_and_checkout_release_but_retain_guard(self):
        expired = self.contract(start=self.today - timedelta(days=60), end=self.today - timedelta(days=1))
        chiem_bao_ve_luu_tru_chinh(expired)
        dong_bo_vong_doi_hop_dong(expired, today=self.today)
        guard = BaoVeLuuTruHienTai.objects.get(cccd_key=self.tenant.cccd)
        self.assertIsNone(guard.hop_dong_chinh_hien_tai_id)

        current = self.contract()
        chiem_bao_ve_luu_tru_chinh(current)
        cap_nhat_trang_thai_luu_tru(self.tenant, "da_tra_phong", hop_dong=current)
        guard.refresh_from_db()
        self.assertIsNone(guard.hop_dong_chinh_hien_tai_id)
        self.assertEqual(BaoVeLuuTruHienTai.objects.filter(cccd_key=self.tenant.cccd).count(), 1)

    def test_release_is_idempotent_and_never_clears_another_contract(self):
        first = self.contract()
        chiem_bao_ve_luu_tru_chinh(first)
        self.assertTrue(giai_phong_bao_ve_luu_tru_chinh(first))
        self.assertFalse(giai_phong_bao_ve_luu_tru_chinh(first))
        second = self.contract(tenant=self.tenant)
        chiem_bao_ve_luu_tru_chinh(second)
        with self.assertRaisesMessage(ValidationError, "Bao ve CCCD thuoc hop dong chinh khac."):
            giai_phong_bao_ve_luu_tru_chinh(first)
        self.assertEqual(
            BaoVeLuuTruHienTai.objects.get(cccd_key=self.tenant.cccd).hop_dong_chinh_hien_tai_id,
            second.pk,
        )
