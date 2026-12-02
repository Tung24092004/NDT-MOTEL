from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import AnonymousUser, User
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from core.dich_vu.phan_giai_danh_tinh_cu_dan import (
    resolve_current_cotenant_residency, resolve_verified_resident_identity,
)
from core.models import (
    CoSo, DanhTinhNguoiOCung, DatPhong, FaceProfile, HopDong,
    LienKetDanhTinhDaXacMinh, LoiMoiXacMinhDanhTinh, NguoiOCungPhong,
    NguoiThue, Phong, QuyenRaVao, YeuCauXacMinhDanhTinh,
)


class ResidentIdentityResolverR05Tests(TestCase):
    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("r05_admin", password="pass", is_staff=True)
        self.user = User.objects.create_user("r05_user", password="pass")
        self.owner = User.objects.create_user("r05_owner", password="pass")
        owner = NguoiThue.objects.create(tai_khoan=self.owner, ho_ten="Owner", so_dien_thoai="1", cccd="000000000301")
        facility = CoSo.objects.create(ten_co_so="R05", dia_chi="Test", quan="Test")
        self.room = Phong.objects.create(co_so=facility, so_phong="R05", gia_thue=Decimal("100"), dien_tich=20, so_nguoi_toi_da=4, tien_coc_mac_dinh=Decimal("100"))
        booking = DatPhong.objects.create(nguoi_thue=owner, phong=self.room, ngay_nhan_phong=today, ngay_tra_du_kien=today + timedelta(days=30), so_thang_thue=1, trang_thai="da_duyet")
        self.contract = HopDong.objects.create(dat_phong=booking, so_hop_dong="R05-01", ngay_bat_dau=today, ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")
        self.identity = DanhTinhNguoiOCung.objects.create(cccd="000000000302")

    def link(self):
        return LienKetDanhTinhDaXacMinh.objects.create(user=self.user, danh_tinh=self.identity, verified_at=timezone.now(), verified_by=self.admin, active_user_key=self.user.pk, active_identity_key=self.identity.pk)

    def resident(self, **changes):
        values = dict(hop_dong=self.contract, identity=self.identity, ho_ten="Resident", ngay_vao=timezone.localdate(), trang_thai="dang_o", da_xac_minh_boi_admin=True)
        values.update(changes)
        return NguoiOCungPhong.objects.create(**values)

    def test_identity_active_missing_revoked_and_inactive(self):
        self.assertEqual(resolve_verified_resident_identity(self.user).ma, "no_verified_identity")
        link = self.link(); self.assertEqual(resolve_verified_resident_identity(self.user).ma, "ok")
        link.revoked_at = timezone.now(); link.revoked_by = self.admin; link.revocation_reason = "revoked"; link.active_user_key = None; link.active_identity_key = None; link.save()
        self.assertEqual(resolve_verified_resident_identity(self.user).ma, "no_verified_identity")
        self.user.is_active = False
        self.assertEqual(resolve_verified_resident_identity(self.user).ma, "inactive_account")
        self.assertEqual(resolve_verified_resident_identity(AnonymousUser()).ma, "inactive_account")

    def test_identity_requires_r02_not_tenant_or_claim_data(self):
        NguoiThue.objects.create(tai_khoan=self.user, ho_ten="User", so_dien_thoai="2", cccd="000000000303")
        self.assertEqual(resolve_verified_resident_identity(self.user).ma, "no_verified_identity")

    def test_pending_and_rejected_claims_do_not_substitute_for_r02(self):
        stay = self.resident()
        invitation = LoiMoiXacMinhDanhTinh.objects.create(residency=stay, created_by=self.owner, expires_at=timezone.now() + timedelta(hours=1), token_hash="a" * 64, consumed_at=timezone.now())
        claim = YeuCauXacMinhDanhTinh.objects.create(claimant=self.user, danh_tinh=self.identity, residency=stay, invitation=invitation, pending_user_key=self.user.pk, pending_identity_key=self.identity.pk)
        self.assertEqual(resolve_verified_resident_identity(self.user).ma, "no_verified_identity")
        claim.status = "rejected"; claim.reviewed_at = timezone.now(); claim.reviewed_by = self.admin; claim.decision_reason = "Khong du doi chieu."; claim.pending_user_key = None; claim.pending_identity_key = None; claim.save()
        self.assertEqual(resolve_verified_resident_identity(self.user).ma, "no_verified_identity")

    def test_malformed_active_link_fails_closed(self):
        link = self.link()
        with connection.cursor() as cursor:
            cursor.execute("SET SESSION check_constraint_checks=0")
            cursor.execute("UPDATE core_lienketdanhtinhdaxacminh SET active_identity_key = NULL WHERE id = %s", [link.pk])
            cursor.execute("SET SESSION check_constraint_checks=1")
        self.assertEqual(resolve_verified_resident_identity(self.user).ma, "inconsistent_identity_state")

    def test_residency_exactly_one_or_none_or_stale(self):
        self.link(); self.assertEqual(resolve_current_cotenant_residency(self.user).ma, "no_current_cotenant_residency")
        stay = self.resident(); result = resolve_current_cotenant_residency(self.user)
        self.assertEqual((result.ma, result.residency.pk), ("ok", stay.pk))
        NguoiOCungPhong.objects.filter(pk=stay.pk).update(da_xac_minh_boi_admin=False)
        self.assertEqual(resolve_current_cotenant_residency(self.user).ma, "ambiguous_or_inconsistent_residency")

    def test_multiple_current_and_principal_conflict_fail_closed(self):
        self.link(); first = self.resident()
        second = self.resident(trang_thai="da_roi")
        NguoiOCungPhong.objects.filter(pk=second.pk).update(trang_thai="dang_o", active_identity_key=None)
        self.assertEqual(resolve_current_cotenant_residency(self.user).ma, "ambiguous_or_inconsistent_residency")
        NguoiOCungPhong.objects.filter(pk=second.pk).update(trang_thai="da_roi")
        tenant = NguoiThue.objects.create(tai_khoan=self.user, ho_ten="User", so_dien_thoai="2", cccd="000000000303")
        booking = DatPhong.objects.create(nguoi_thue=tenant, phong=self.room, ma_hien_thi="DP-R05-02", ngay_nhan_phong=timezone.localdate(), ngay_tra_du_kien=timezone.localdate() + timedelta(days=2), so_thang_thue=1, trang_thai="da_duyet")
        HopDong.objects.create(dat_phong=booking, so_hop_dong="R05-02", ngay_bat_dau=timezone.localdate(), ngay_ket_thuc=timezone.localdate() + timedelta(days=2), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")
        self.assertEqual(resolve_current_cotenant_residency(self.user).ma, "ambiguous_or_inconsistent_residency")
        self.assertEqual(resolve_verified_resident_identity(self.user).danh_tinh_id if hasattr(resolve_verified_resident_identity(self.user), 'danh_tinh_id') else resolve_verified_resident_identity(self.user).danh_tinh.pk, self.identity.pk)

    def test_resolvers_have_no_domain_side_effects(self):
        self.link(); self.resident()
        before = (NguoiOCungPhong.objects.count(), QuyenRaVao.objects.count(), FaceProfile.objects.count())
        resolve_verified_resident_identity(self.user); resolve_current_cotenant_residency(self.user)
        self.assertEqual(before, (NguoiOCungPhong.objects.count(), QuyenRaVao.objects.count(), FaceProfile.objects.count()))
