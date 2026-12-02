from unittest.mock import patch

import numpy as np
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.dong_y_sinh_trac_hoc import record_consent
from core.dich_vu.quyen_ra_vao import grant_access
from core.dich_vu.yeu_cau_nguoi_o_cung import direct_admit
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile, LienKetDanhTinhDaXacMinh, QuyenRaVao, SuKienDongYSinhTracHoc


class CotenantFaceIdSelfServiceTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()
        self.resident, _ = direct_admit(
            contract_id=self.contract_obj.pk, actor=self.admin,
            idempotency_key="r07-02b-resident", ho_ten="Verified Resident",
            cccd="000000009701", ngay_vao=self.today,
        )
        self.resident_user = User.objects.create_user("r07-02b-resident")
        LienKetDanhTinhDaXacMinh.objects.create(
            user=self.resident_user, danh_tinh=self.resident.identity,
            verified_at=timezone.now(), verified_by=self.admin,
            active_user_key=self.resident_user.pk,
            active_identity_key=self.resident.identity.pk,
        )
        self.client.force_login(self.resident_user)
        self.entry_url = reverse("resident_smart_room_face_id")
        pattern = (np.indices((480, 640)).sum(axis=0) % 2 * 100 + 80).astype(np.uint8)
        self.image = np.repeat(pattern[:, :, None], 3, axis=2)
        self.face = np.array([
            100, 80, 250, 250,
            160, 150, 285, 150, 225, 205, 175, 270, 275, 270, 0.95,
        ], dtype=np.float32)
        self.feature = np.linspace(0.1, 0.9, 128, dtype=np.float32).reshape(1, -1)

    def profile(self):
        return FaceProfile.objects.get(danh_tinh_nguoi_o_cung=self.resident.identity)

    def enroll(self, profile, *, consent=True):
        with patch("core.views_smart_room._face_image_from_base64", return_value=self.image), patch(
            "core.views_smart_room._face_load_models", return_value=(object(), object())
        ), patch("core.views_smart_room._face_detect", return_value=self.face), patch(
            "core.views_smart_room._face_feature", return_value=self.feature
        ):
            payload = {"image": "frame"}
            if consent:
                payload["dong_y_du_lieu_khuon_mat"] = "1"
            return self.client.post(reverse("face_id_dang_ky", args=[profile.pk]), payload)

    def test_verified_cotenant_sees_only_own_face_status(self):
        response = self.client.get(self.entry_url)
        self.assertRedirects(response, reverse("chi_tiet_face_profile", args=[self.profile().pk]))
        response = self.client.get(response.url)
        self.assertContains(response, "Verified Resident")
        self.assertContains(response, "Face ID")
        self.assertNotContains(response, "admin_recorded_consent")

    def test_cotenant_cannot_access_another_profile_or_enroll_it(self):
        other, _ = direct_admit(
            contract_id=self.contract_obj.pk, actor=self.admin,
            idempotency_key="r07-02b-other", ho_ten="Other Resident",
            cccd="000000009702", ngay_vao=self.today,
        )
        other_profile = FaceProfile.objects.create(
            danh_tinh_nguoi_o_cung=other.identity, nguoi_o_cung=other,
            loai_chu_the="nguoi_o_cung",
            anh_dai_dien=ContentFile(b"not-an-image", name="other-face.jpg"),
        )
        self.assertEqual(self.client.get(reverse("chi_tiet_face_profile", args=[other_profile.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("face_profile_image", args=[other_profile.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("face_id_dang_ky", args=[other_profile.pk]), {"image": "frame"}).status_code, 403)

    def test_self_consent_allows_own_enrollment_without_access_entitlement(self):
        self.client.get(self.entry_url)
        profile = self.profile()
        response = self.enroll(profile)
        self.assertEqual(response.status_code, 200, response.content)
        profile.refresh_from_db()
        self.assertEqual(profile.trang_thai, "da_xac_thuc")
        self.assertTrue(profile.dong_y_du_lieu_khuon_mat)
        self.assertTrue(SuKienDongYSinhTracHoc.objects.filter(
            danh_tinh=self.resident.identity, su_kien="dong_y", nguoi_ghi_nhan=self.resident_user,
        ).exists())
        self.assertEqual(QuyenRaVao.objects.count(), 0)
        self.assertIsNone(response.json()["quyen_id"])

    def test_enrollment_does_not_modify_an_existing_access_permission(self):
        record_consent(identity_id=self.resident.identity_id, actor=self.admin)
        right = grant_access(
            contract_id=self.contract_obj.pk, resident_id=self.resident.pk,
            source="thu_cong", actor=self.admin,
        )[0]
        before = QuyenRaVao.objects.filter(pk=right.pk).values().get()
        self.client.get(self.entry_url)
        response = self.enroll(self.profile())
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(QuyenRaVao.objects.filter(pk=right.pk).values().get(), before)
        self.assertEqual(QuyenRaVao.objects.count(), 1)
        self.assertIsNone(response.json()["quyen_id"])

    def test_missing_self_consent_blocks_enrollment(self):
        self.client.get(self.entry_url)
        profile = self.profile()
        response = self.enroll(profile, consent=False)
        self.assertEqual(response.status_code, 400)
        profile.refresh_from_db()
        self.assertEqual(profile.trang_thai, "chua_co_anh")
        self.assertFalse(profile.face_encoding)
        self.assertFalse(profile.dong_y_du_lieu_khuon_mat)

    def test_principal_face_entry_remains_available(self):
        self.tenant.trang_thai_luu_tru = "dang_o"
        self.tenant.save(update_fields=["trang_thai_luu_tru"])
        principal_profile = FaceProfile.objects.create(
            nguoi_thue=self.tenant, loai_chu_the="nguoi_thue"
        )
        self.client.force_login(self.user)
        response = self.client.get(reverse("tenant_smart_room_face_id"))
        self.assertRedirects(response, reverse("chi_tiet_face_profile", args=[principal_profile.pk]))
