from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils import timezone

from core.dich_vu.hop_dong import create_draft_contract, respond_to_contract_review, send_contract_for_tenant_confirmation
from core.dich_vu.kich_hoat_hop_dong import activate_accepted_contract
from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture
from core.models import (
    BaoVeLuuTruHienTai, CoSo, DanhTinhNguoiOCung, DatPhong, HopDong,
    LienKetDanhTinhDaXacMinh, NguoiOCungPhong, Phong,
)


class VerifiedIdentityPrincipalActivationTests(Phase5BookingFixture):
    def accepted_contract(self):
        booking, payment = self.new_booking()
        payment.trang_thai = "da_xac_nhan"; payment.so_tien_thuc_nhan = payment.so_tien
        payment.thoi_diem_admin_xac_nhan = timezone.now(); payment.nguoi_xac_nhan = self.admin; payment.save()
        contract, _ = create_draft_contract(actor=self.admin, booking_id=booking.pk)
        version, _ = send_contract_for_tenant_confirmation(actor=self.admin, contract_id=contract.pk)
        self.user.set_password("current-password"); self.user.save(update_fields=["password"])
        respond_to_contract_review(actor=self.user, contract_id=contract.pk, version_id=version.pk,
            version_hash=version.ma_bam_sha256, action="chap_thuan", password="current-password")
        return contract, booking

    def active_cotenant_link(self, *, revoked=False, left=False):
        today = timezone.localdate()
        facility = CoSo.objects.create(ten_co_so="R06-05A", dia_chi="Test", quan="Test")
        suffix = CoSo.objects.filter(ten_co_so="R06-05A").count()
        room = Phong.objects.create(co_so=facility, so_phong=f"R65{suffix}", gia_thue=Decimal("100"), dien_tich=20, so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"))
        booking = DatPhong.objects.create(nguoi_thue=self.other, phong=room, ma_hien_thi=f"DP-R65{suffix}", ngay_nhan_phong=today, ngay_tra_du_kien=today + timedelta(days=30), so_thang_thue=1, trang_thai="da_duyet")
        contract = HopDong.objects.create(dat_phong=booking, so_hop_dong=f"R65{suffix}", ngay_bat_dau=today, ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")
        identity = DanhTinhNguoiOCung.objects.create(cccd=f"0000000075{suffix:02d}")
        resident = NguoiOCungPhong.objects.create(hop_dong=contract, identity=identity, ho_ten="Verified co", ngay_vao=today, trang_thai="da_roi" if left else "dang_o", ngay_ra=today if left else None, da_xac_minh_boi_admin=True)
        LienKetDanhTinhDaXacMinh.objects.create(
            user=self.user, danh_tinh=identity, verified_at=timezone.now(), verified_by=self.admin,
            revoked_at=timezone.now() if revoked else None, revoked_by=self.admin if revoked else None,
            revocation_reason="test" if revoked else "", active_user_key=None if revoked else self.user.pk,
            active_identity_key=None if revoked else identity.pk,
        )
        return resident

    def test_active_verified_cotenant_blocks_activation_without_guard_write(self):
        contract, booking = self.accepted_contract(); self.active_cotenant_link()
        with self.assertRaisesMessage(ValidationError, "Danh tinh da xac minh dang co luu tru o cung hien tai."):
            activate_accepted_contract(actor=self.admin, contract_id=contract.pk)
        contract.refresh_from_db(); booking.refresh_from_db()
        self.assertEqual((contract.trang_thai, booking.trang_thai), ("cho_kich_hoat", "cho_duyet"))
        self.assertFalse(BaoVeLuuTruHienTai.objects.filter(hop_dong_chinh_hien_tai=contract).exists())

    def test_no_link_revoked_link_and_departed_identity_allow_activation(self):
        contract, _ = self.accepted_contract()
        activate_accepted_contract(actor=self.admin, contract_id=contract.pk)
        contract.refresh_from_db(); self.assertIn(contract.trang_thai, ("dang_hieu_luc", "sap_het_han"))

        # The additional cases exercise the same hook directly on otherwise-valid
        # activation context; neither has an eligible active co-tenant stay.
        self.active_cotenant_link(revoked=True)
        contract2 = HopDong.objects.get(pk=contract.pk)
        from core.dich_vu.bao_ve_luu_tru_chinh import kiem_tra_lien_ket_danh_tinh_khi_kich_hoat_chinh
        kiem_tra_lien_ket_danh_tinh_khi_kich_hoat_chinh(contract2)
        self.active_cotenant_link(left=True)
        kiem_tra_lien_ket_danh_tinh_khi_kich_hoat_chinh(contract2)
