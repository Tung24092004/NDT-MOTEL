"""R08-02 service-only consent bridge; no HTTP or browser coverage."""
from django.core.exceptions import ValidationError

from core.dich_vu.yeu_cau_o_chung import (
    accept_roommate_request, decline_roommate_request, submit_roommate_request,
)
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile, NguoiOCungPhong, QuyenRaVao, YeuCauNguoiOCung, YeuCauOChung


class RoommateRequestFoundationR0802Tests(BusinessFixture):
    def submit(self, contract, key="r08-submit"):
        return submit_roommate_request(
            actor=self.other_user, target_contract_id=contract.pk, idempotency_key=key,
        )

    def test_submit_is_idempotent_and_creates_no_residency(self):
        contract = self.contract()
        first, created = self.submit(contract)
        second, retried = self.submit(contract)
        self.assertTrue(created)
        self.assertFalse(retried)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(first.trang_thai, "cho_chu_phong")
        self.assertEqual(YeuCauOChung.objects.count(), 1)
        self.assertFalse(NguoiOCungPhong.objects.exists())

    def test_principal_decline_releases_pair_and_notifies_applicant(self):
        request, _ = self.submit(self.contract())
        declined, changed = decline_roommate_request(
            request_id=request.pk, actor=self.user, expected_revision=1, reason="Khong phu hop",
        )
        self.assertTrue(changed)
        self.assertEqual((declined.trang_thai, declined.pending_applicant_key), ("tu_choi", None))
        retry, created = self.submit(request.hop_dong_muc_tieu, "r08-resubmit")
        self.assertTrue(created)
        self.assertNotEqual(retry.pk, request.pk)

    def test_accept_hands_off_exactly_one_canonical_request_without_effects(self):
        request, _ = self.submit(self.contract())
        before = (NguoiOCungPhong.objects.count(), FaceProfile.objects.count(), QuyenRaVao.objects.count())
        handed, changed = accept_roommate_request(
            request_id=request.pk, actor=self.user, expected_revision=1,
        )
        self.assertTrue(changed)
        self.assertEqual(handed.trang_thai, "da_chuyen_admin")
        self.assertEqual(YeuCauNguoiOCung.objects.filter(pk=handed.yeu_cau_chuan_id).count(), 1)
        self.assertEqual(before, (NguoiOCungPhong.objects.count(), FaceProfile.objects.count(), QuyenRaVao.objects.count()))
        again, changed_again = accept_roommate_request(
            request_id=request.pk, actor=self.user, expected_revision=1,
        )
        self.assertFalse(changed_again)
        self.assertEqual(again.yeu_cau_chuan_id, handed.yeu_cau_chuan_id)
        self.assertEqual(YeuCauNguoiOCung.objects.count(), 1)

    def test_applicant_cannot_target_own_active_tenancy_or_apply_while_resident(self):
        own = self.contract(tenant=self.other)
        with self.assertRaises(ValidationError):
            submit_roommate_request(actor=self.other_user, target_contract_id=own.pk, idempotency_key="own")
        target = self.contract()
        active_for_applicant = self.contract(tenant=self.other)
        with self.assertRaises(ValidationError):
            self.submit(target, "active")
