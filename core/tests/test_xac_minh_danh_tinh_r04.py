from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.xet_duyet_xac_minh_danh_tinh import approve_claim, reject_claim
from core.dich_vu.yeu_cau_xac_minh_danh_tinh import issue_invitation, submit_claim
from core.models import (
    CoSo, DanhTinhNguoiOCung, DatPhong, FaceProfile, HopDong,
    LienKetDanhTinhDaXacMinh, LoiMoiXacMinhDanhTinh, NguoiOCungPhong, NguoiThue, Phong,
    QuyenRaVao, YeuCauXacMinhDanhTinh,
)


class IdentityClaimR04Tests(TestCase):
    def setUp(self):
        today = timezone.localdate()
        self.admin = User.objects.create_user("r04_admin", password="pass", is_staff=True)
        self.owner = User.objects.create_user("r04_owner", password="pass")
        self.claimant = User.objects.create_user("r04_claimant", password="pass", email="claim@example.test")
        self.tenant = NguoiThue.objects.create(tai_khoan=self.owner, ho_ten="Owner", so_dien_thoai="1", cccd="000000000201")
        facility = CoSo.objects.create(ten_co_so="R04", dia_chi="Test", quan="Test")
        self.room = Phong.objects.create(co_so=facility, so_phong="R04", gia_thue=Decimal("100"), dien_tich=20, so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"))
        booking = DatPhong.objects.create(nguoi_thue=self.tenant, phong=self.room, ngay_nhan_phong=today, ngay_tra_du_kien=today + timedelta(days=30), so_thang_thue=1, trang_thai="da_duyet")
        self.contract = HopDong.objects.create(dat_phong=booking, so_hop_dong="R04-01", ngay_bat_dau=today, ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")
        self.identity = DanhTinhNguoiOCung.objects.create(cccd="000000000202")
        self.resident = NguoiOCungPhong.objects.create(hop_dong=self.contract, identity=self.identity, ho_ten="Candidate", ngay_vao=today, trang_thai="dang_o", da_xac_minh_boi_admin=True)

    def claim(self, claimant=None):
        code = issue_invitation(actor=self.owner, residency_id=self.resident.pk)
        claimant = claimant or self.claimant
        invitation = LoiMoiXacMinhDanhTinh.objects.get(
            token_hash=__import__("hashlib").sha256(code.encode()).hexdigest(),
        )
        invitation.consumed_at = timezone.now()
        invitation.save(update_fields=["consumed_at"])
        return YeuCauXacMinhDanhTinh.objects.create(
            claimant=claimant, danh_tinh=self.identity, residency=self.resident,
            invitation=invitation, pending_user_key=claimant.pk,
            pending_identity_key=self.identity.pk,
        )

    def approve(self, claim):
        return approve_claim(claim_id=claim.pk, actor=self.admin, confirmed=True, decision_reason="Da doi chieu giay to goc truc tiep.")

    def test_approve_creates_only_verified_link_and_terminal_claim(self):
        claim = self.claim(); before = (NguoiOCungPhong.objects.count(), QuyenRaVao.objects.count(), FaceProfile.objects.count())
        result = self.approve(claim); result.refresh_from_db()
        self.assertEqual(result.status, "approved")
        self.assertEqual((result.reviewed_by_id, result.pending_user_key, result.pending_identity_key), (self.admin.pk, None, None))
        link = LienKetDanhTinhDaXacMinh.objects.get()
        self.assertEqual((link.user_id, link.danh_tinh_id, link.verified_by_id), (self.claimant.pk, self.identity.pk, self.admin.pk))
        self.assertEqual(before, (NguoiOCungPhong.objects.count(), QuyenRaVao.objects.count(), FaceProfile.objects.count()))

    def test_confirmation_and_note_are_required(self):
        claim = self.claim()
        with self.assertRaises(ValidationError): approve_claim(claim_id=claim.pk, actor=self.admin, confirmed=False, decision_reason="note")
        with self.assertRaises(ValidationError): approve_claim(claim_id=claim.pk, actor=self.admin, confirmed=True, decision_reason="")
        self.assertEqual(YeuCauXacMinhDanhTinh.objects.get(pk=claim.pk).status, "pending")

    def test_reject_is_terminal_releases_keys_and_allows_new_claim(self):
        claim = self.claim(); reject_claim(claim_id=claim.pk, actor=self.admin, decision_reason="Khong du doi chieu truc tiep.")
        claim.refresh_from_db()
        self.assertEqual((claim.status, claim.pending_user_key, claim.pending_identity_key), ("rejected", None, None))
        self.assertFalse(LienKetDanhTinhDaXacMinh.objects.exists())
        fresh = self.claim()
        self.assertNotEqual(fresh.pk, claim.pk)

    def test_inactive_and_active_link_fail_closed(self):
        claim = self.claim(); self.claimant.is_active = False; self.claimant.save(update_fields=["is_active"])
        with self.assertRaises(ValidationError): self.approve(claim)
        self.claimant.is_active = True; self.claimant.save(update_fields=["is_active"])
        LienKetDanhTinhDaXacMinh.objects.create(user=self.claimant, danh_tinh=self.identity, verified_at=timezone.now(), verified_by=self.admin, active_user_key=self.claimant.pk, active_identity_key=self.identity.pk)
        with self.assertRaises(ValidationError): self.approve(claim)

    def test_current_principal_conflicts_fail_closed(self):
        claim = self.claim()
        claimant_tenant = NguoiThue.objects.create(tai_khoan=self.claimant, ho_ten="Claimant", so_dien_thoai="2", cccd="000000000203")
        booking = DatPhong.objects.create(nguoi_thue=claimant_tenant, phong=self.room, ma_hien_thi="DP-R04-02", ngay_nhan_phong=timezone.localdate(), ngay_tra_du_kien=timezone.localdate() + timedelta(days=2), so_thang_thue=1, trang_thai="da_duyet")
        HopDong.objects.create(dat_phong=booking, so_hop_dong="R04-02", ngay_bat_dau=timezone.localdate(), ngay_ket_thuc=timezone.localdate() + timedelta(days=2), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")
        with self.assertRaises(ValidationError): self.approve(claim)

    def test_candidate_principal_collision_fails_closed(self):
        claim = self.claim()
        other_user = User.objects.create_user("r04_collision", password="pass")
        candidate_tenant = NguoiThue.objects.create(tai_khoan=other_user, ho_ten="Collision", so_dien_thoai="3", cccd=self.identity.cccd)
        booking = DatPhong.objects.create(nguoi_thue=candidate_tenant, phong=self.room, ma_hien_thi="DP-R04-03", ngay_nhan_phong=timezone.localdate(), ngay_tra_du_kien=timezone.localdate() + timedelta(days=2), so_thang_thue=1, trang_thai="da_duyet")
        HopDong.objects.create(dat_phong=booking, so_hop_dong="R04-03", ngay_bat_dau=timezone.localdate(), ngay_ket_thuc=timezone.localdate() + timedelta(days=2), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")
        with self.assertRaises(ValidationError): self.approve(claim)

    def test_terminal_constraint_rejects_malformed_state(self):
        claim = self.claim()
        with self.assertRaises(IntegrityError), transaction.atomic():
            YeuCauXacMinhDanhTinh.objects.filter(pk=claim.pk).update(status="approved", pending_user_key=None, pending_identity_key=None)

    def test_non_admin_and_idor_are_denied(self):
        claim = self.claim()
        with self.assertRaises(PermissionDenied): self.approve_claim_as_owner(claim)
        client = Client(); client.force_login(self.claimant)
        self.assertEqual(client.get(reverse("chi_tiet_xac_minh_danh_tinh", args=[claim.pk])).status_code, 302)

    def test_admin_decision_post_and_claimant_terminal_visibility(self):
        claim = self.claim(); admin_client = Client(); admin_client.force_login(self.admin)
        response = admin_client.post(reverse("xu_ly_xac_minh_danh_tinh", args=[claim.pk, "approve"]), {
            "manual_identity_confirmed": "yes", "decision_reason": "Da doi chieu giay to goc truc tiep.",
        })
        self.assertEqual(response.status_code, 302)
        claimant_client = Client(); claimant_client.force_login(self.claimant)
        response = claimant_client.get(reverse("yeu_cau_xac_minh_danh_tinh"))
        self.assertContains(response, "Da doi chieu giay to goc truc tiep.")

    def approve_claim_as_owner(self, claim):
        return approve_claim(claim_id=claim.pk, actor=self.owner, confirmed=True, decision_reason="note")
