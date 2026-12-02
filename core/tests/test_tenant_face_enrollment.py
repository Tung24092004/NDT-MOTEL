from datetime import timedelta
from unittest.mock import patch

import numpy as np
from django.urls import reverse
from django.utils import timezone

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile, NhatKyThaoTac, QuyenRaVao, ThongBao
from core.quy_tac_nghiep_vu import eligible_permissions
from core.views_smart_room import _face_feature_from_text


class TenantFaceEnrollmentTests(BusinessFixture):
    def setUp(self):
        self.tenant.trang_thai_luu_tru = 'dang_o'
        self.tenant.save(update_fields=['trang_thai_luu_tru'])
        self.contract_obj = self.contract(end=self.today + timedelta(days=90))
        self.profile = FaceProfile.objects.create(nguoi_thue=self.tenant, loai_chu_the='nguoi_thue')
        self.url = reverse('face_id_dang_ky', args=[self.profile.pk])
        pattern = (np.indices((480, 640)).sum(axis=0) % 2 * 100 + 80).astype(np.uint8)
        self.image = np.repeat(pattern[:, :, None], 3, axis=2)
        self.face = np.array([
            100, 80, 250, 250,
            160, 150, 285, 150, 225, 205, 175, 270, 275, 270, 0.95,
        ], dtype=np.float32)
        self.feature = np.linspace(0.1, 0.9, 128, dtype=np.float32).reshape(1, -1)
        self.client.force_login(self.user)

    def enroll(self, *, face=None, feature=None, image=None, consent=True):
        payload = {'image': 'frame'}
        if consent:
            payload['dong_y_du_lieu_khuon_mat'] = '1'
        with patch('core.views_smart_room._face_image_from_base64', return_value=self.image if image is None else image), \
             patch('core.views_smart_room._face_load_models', return_value=(object(), object())), \
             patch('core.views_smart_room._face_detect', return_value=self.face if face is None else face), \
             patch('core.views_smart_room._face_feature', return_value=self.feature if feature is None else feature):
            return self.client.post(self.url, payload)

    def assert_not_verified(self):
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.trang_thai, 'chua_co_anh')
        self.assertFalse(self.profile.face_encoding)
        self.assertFalse(self.profile.anh_dai_dien)

    def test_success_persists_consent_biometrics_and_side_effects_reuses_manual_right(self):
        right = self.permission(nguon_cap='thu_cong', ngay_ket_thuc=self.today + timedelta(days=20))
        previous_update = self.profile.ngay_cap_nhat
        before = timezone.now()
        response = self.enroll()
        after = timezone.now()
        self.assertEqual(response.status_code, 200, response.content)
        self.profile.refresh_from_db()
        right.refresh_from_db()
        self.assertTrue(self.profile.dong_y_du_lieu_khuon_mat)
        self.assertTrue(before <= self.profile.thoi_diem_dong_y_du_lieu_khuon_mat <= after)
        self.assertGreaterEqual(self.profile.ngay_cap_nhat, previous_update)
        self.assertTrue(self.profile.anh_dai_dien.storage.exists(self.profile.anh_dai_dien.name))
        np.testing.assert_allclose(_face_feature_from_text(self.profile.face_encoding), self.feature)
        self.assertEqual(self.profile.trang_thai, 'da_xac_thuc')
        self.assertTrue(NhatKyThaoTac.objects.filter(doi_tuong='FaceProfile', doi_tuong_id=self.profile.pk, hanh_dong='Đăng ký Face ID').exists())
        self.assertTrue(ThongBao.objects.filter(nguoi_thue=self.tenant, tieu_de='Đăng ký nhận diện sử dụng phòng thành công').exists())
        self.assertEqual(QuyenRaVao.objects.filter(nguoi_thue=self.tenant).count(), 1)
        self.assertEqual(right.ngay_ket_thuc, self.today + timedelta(days=20))
        self.assertEqual(response.json()['quyen_id'], right.pk)
        self.assertTrue(eligible_permissions(QuyenRaVao.objects.filter(pk=right.pk)).exists())

    def test_suspended_and_revoked_rights_are_not_reactivated_or_recreated(self):
        for state in ('tam_khoa', 'bi_thu_hoi'):
            with self.subTest(state=state):
                right = self.permission(nguon_cap='thu_cong', trang_thai=state)
                response = self.enroll()
                self.assertEqual(response.status_code, 200, response.content)
                right.refresh_from_db()
                self.assertEqual(right.trang_thai, state)
                self.assertEqual(QuyenRaVao.objects.filter(nguoi_thue=self.tenant).count(), 1)
                self.assertFalse(eligible_permissions(QuyenRaVao.objects.filter(pk=right.pk)).exists())
                right.delete()

    def test_success_messages_distinguish_registration_and_update(self):
        first = self.enroll()
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(first.json()['message'], 'Đăng ký Face ID thành công. Quyền sử dụng phòng đã được đồng bộ.')
        notice = ThongBao.objects.get(nguoi_thue=self.tenant, tieu_de='Đăng ký nhận diện sử dụng phòng thành công')
        self.assertIn('Face ID của bạn đã được đăng ký cho', notice.noi_dung)

        updated = self.enroll()
        self.assertEqual(updated.status_code, 200, updated.content)
        self.assertEqual(updated.json()['message'], 'Cập nhật ảnh Face ID thành công.')
        notice = ThongBao.objects.get(nguoi_thue=self.tenant, tieu_de='Cập nhật Face ID thành công')
        self.assertEqual(notice.noi_dung, 'Ảnh Face ID của bạn đã được cập nhật thành công.')
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.trang_thai, 'da_xac_thuc')

    def test_missing_consent_rejected_without_biometrics(self):
        response = self.enroll(consent=False)
        self.assertEqual(response.status_code, 400)
        self.assert_not_verified()
        self.assertFalse(self.profile.dong_y_du_lieu_khuon_mat)
        self.assertIsNone(self.profile.thoi_diem_dong_y_du_lieu_khuon_mat)

    def test_invalid_image_rejected(self):
        with patch('core.views_smart_room._face_image_from_base64', return_value=None):
            response = self.client.post(self.url, {'image': 'invalid', 'dong_y_du_lieu_khuon_mat': '1'})
        self.assertEqual(response.status_code, 400)
        self.assert_not_verified()

    def test_no_face_or_multiple_faces_rejected(self):
        with patch('core.views_smart_room._face_image_from_base64', return_value=self.image), \
             patch('core.views_smart_room._face_load_models', return_value=(object(), object())):
            for outcome in (None, ValueError('multiple faces')):
                with self.subTest(outcome=outcome), patch('core.views_smart_room._face_detect', side_effect=outcome if isinstance(outcome, Exception) else None, return_value=None):
                    response = self.client.post(self.url, {'image': 'frame', 'dong_y_du_lieu_khuon_mat': '1'})
                    self.assertEqual(response.status_code, 400)
                    self.assert_not_verified()

    def test_empty_feature_is_rejected(self):
        right = self.permission(nguon_cap='thu_cong', trang_thai='tam_khoa')
        before_right = QuyenRaVao.objects.filter(pk=right.pk).values().get()
        audit_count = NhatKyThaoTac.objects.count()
        notice_count = ThongBao.objects.count()
        invalid_features = (
            None, np.array([[]], dtype=np.float32),
            np.array([[0.0, 0.0]], dtype=np.float32),
            np.array([[np.nan, 1.0]], dtype=np.float32),
            np.array([[np.inf, 1.0]], dtype=np.float32),
            np.array([0.1, 0.2], dtype=np.float32),
            np.array([[0.1], [0.2]], dtype=np.float32),
            np.ones((1, 127), dtype=np.float32),
            np.array([[0.1, 0.2]], dtype=np.float64),
            'invalid',
        )
        for feature in invalid_features:
            with self.subTest(feature=repr(feature)), patch('core.views_smart_room._face_feature', return_value=feature), \
                 patch('core.views_smart_room._face_image_from_base64', return_value=self.image), \
                 patch('core.views_smart_room._face_load_models', return_value=(object(), object())), \
                 patch('core.views_smart_room._face_detect', return_value=self.face):
                response = self.client.post(self.url, {'image': 'frame', 'dong_y_du_lieu_khuon_mat': '1'})
                self.assertEqual(response.status_code, 400)
                self.assert_not_verified()
                self.assertFalse(self.profile.dong_y_du_lieu_khuon_mat)
                self.assertIsNone(self.profile.thoi_diem_dong_y_du_lieu_khuon_mat)
                self.assertEqual(QuyenRaVao.objects.filter(pk=right.pk).values().get(), before_right)
                self.assertEqual(QuyenRaVao.objects.filter(nguoi_thue=self.tenant).count(), 1)
                self.assertEqual(NhatKyThaoTac.objects.count(), audit_count)
                self.assertEqual(ThongBao.objects.count(), notice_count)

    def test_foreign_and_anonymous_users_cannot_enroll(self):
        self.client.force_login(self.other_user)
        self.assertEqual(self.enroll().status_code, 403)
        self.client.logout()
        self.assertEqual(self.enroll().status_code, 401)
        self.assert_not_verified()

    def test_admin_can_enroll_existing_tenant_profile(self):
        self.permission(nguon_cap='thu_cong')
        self.client.force_login(self.admin)
        self.assertEqual(self.enroll().status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.trang_thai, 'da_xac_thuc')
