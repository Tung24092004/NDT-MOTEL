import json
from datetime import timedelta
from unittest.mock import patch

import cv2
import numpy as np
from django.urls import reverse

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile, LichSuRaVao, Phong
from core.views_smart_room import FACE_SFACE_MODEL

DEFAULT_FEATURE = object()


class FaceTerminalDecisionTests(BusinessFixture):
    def setUp(self):
        self.tenant.trang_thai_luu_tru = 'dang_o'
        self.tenant.save(update_fields=['trang_thai_luu_tru'])
        self.contract()
        self.right = self.permission(nguon_cap='thu_cong')
        self.feature = np.ones((1, 128), dtype=np.float32)
        pattern = (np.indices((480, 640)).sum(axis=0) % 2 * 100 + 80).astype(np.uint8)
        self.image = np.repeat(pattern[:, :, None], 3, axis=2)
        self.face = np.array([
            100, 80, 250, 250,
            160, 150, 285, 150, 225, 205, 175, 270, 275, 270, 0.95,
        ], dtype=np.float32)
        self.profile = FaceProfile.objects.create(
            nguoi_thue=self.tenant, loai_chu_the='nguoi_thue',
            trang_thai='da_xac_thuc', dong_y_du_lieu_khuon_mat=True,
            face_encoding=json.dumps(self.feature.flatten().tolist()),
        )
        self.recognizer = cv2.FaceRecognizerSF.create(FACE_SFACE_MODEL, '')
        self.url = reverse('face_id_xac_thuc')
        self.client.force_login(self.admin)

    def terminal(self, *, room=None, score=None, feature=DEFAULT_FEATURE):
        with patch('core.views_smart_room._face_image_from_base64', return_value=self.image), \
             patch('core.views_smart_room._face_load_models', return_value=(object(), self.recognizer)), \
             patch('core.views_smart_room._face_detect', return_value=self.face), \
             patch('core.views_smart_room._face_feature', return_value=self.feature if feature is DEFAULT_FEATURE else feature):
            if score is None:
                return self.client.post(self.url, {'image': 'frame', 'phong': (room or self.room).pk, 'loai_su_kien': 'vao'})
            with patch('core.views_smart_room._face_compare', return_value=score):
                return self.client.post(self.url, {'image': 'frame', 'phong': (room or self.room).pk, 'loai_su_kien': 'vao'})

    def assert_single_log(self, result, *, identified=False, room=None):
        self.assertEqual(LichSuRaVao.objects.count(), 1)
        log = LichSuRaVao.objects.get()
        self.assertEqual((log.nguon, log.ket_qua, log.phong_id, log.loai_su_kien),
                         ('camera', result, (room or self.room).pk, 'vao'))
        self.assertTrue(log.ghi_chu)
        self.assertEqual(log.nguoi_thue_id, self.tenant.pk if identified else None)
        self.assertEqual(log.quyen_ra_vao_id, self.right.pk if result == 'cho_phep' else None)

    def test_grant_and_threshold_boundary(self):
        for score, expected in ((0.362999, 'denied'), (0.363, 'granted')):
            with self.subTest(score=score):
                response = self.terminal(score=score)
                self.assertEqual(response.json()['access'], expected)
                self.assert_single_log('cho_phep' if expected == 'granted' else 'tu_choi', identified=expected == 'granted')
                LichSuRaVao.objects.all().delete()

    def test_denied_when_permission_unavailable_or_wrong_room(self):
        for state in ('tam_khoa', 'bi_thu_hoi', 'het_han'):
            with self.subTest(state=state):
                self.right.trang_thai = state
                self.right.save(update_fields=['trang_thai'])
                self.assertEqual(self.terminal(score=1).json()['access'], 'denied')
                self.assert_single_log('tu_choi')
                LichSuRaVao.objects.all().delete()
        self.right.trang_thai = 'hoat_dong'
        self.right.ngay_ket_thuc = self.today - timedelta(days=1)
        self.right.save(update_fields=['trang_thai', 'ngay_ket_thuc'])
        self.assertEqual(self.terminal(score=1).json()['access'], 'denied')
        self.assert_single_log('tu_choi')
        LichSuRaVao.objects.all().delete()
        other = Phong.objects.create(co_so=self.facility, so_phong='TERMINAL-OTHER', gia_thue=1, dien_tich=1)
        self.assertEqual(self.terminal(room=other, score=1).json()['access'], 'denied')
        self.assert_single_log('tu_choi', room=other)
        LichSuRaVao.objects.all().delete()
        self.right.delete()
        self.assertEqual(self.terminal(score=1).json()['access'], 'denied')
        self.assert_single_log('tu_choi')

    def test_missing_unverified_disabled_or_no_consent_profile_denied(self):
        for status, consent in (('chua_co_anh', True), ('co_anh', True), ('bi_vo_hieu', True), ('da_xac_thuc', False)):
            with self.subTest(status=status, consent=consent):
                self.profile.trang_thai, self.profile.dong_y_du_lieu_khuon_mat = status, consent
                self.profile.save(update_fields=['trang_thai', 'dong_y_du_lieu_khuon_mat'])
                self.assertEqual(self.terminal(score=1).json()['access'], 'denied')
                self.assert_single_log('tu_choi')
                LichSuRaVao.objects.all().delete()
        self.profile.delete()
        self.assertEqual(self.terminal(score=1).json()['access'], 'denied')
        self.assert_single_log('tu_choi')

    def test_invalid_stored_features_are_safely_denied(self):
        cases = (None, 'not-json', '[]', '[1, 2]', '[NaN]' * 1,
                 json.dumps([float('nan')] * 128), json.dumps([float('inf')] * 128),
                 json.dumps([0.0] * 128))
        for encoding in cases:
            with self.subTest(encoding=str(encoding)[:40]):
                self.profile.face_encoding = encoding
                self.profile.save(update_fields=['face_encoding'])
                response = self.terminal()
                self.assertEqual(response.status_code, 403, response.content)
                self.assertEqual(response.json()['access'], 'denied')
                self.assert_single_log('tu_choi')
                LichSuRaVao.objects.all().delete()

    def test_recheck_denies_and_logs_identified_subject(self):
        with patch('core.views_smart_room._quyen_co_hop_dong_hien_tai', return_value=False):
            self.assertEqual(self.terminal(score=1).json()['access'], 'denied')
        self.assert_single_log('tu_choi', identified=True)

    def test_corrupt_candidate_does_not_block_valid_match(self):
        self.other.trang_thai_luu_tru = 'dang_o'
        self.other.save(update_fields=['trang_thai_luu_tru'])
        self.contract(tenant=self.other)
        self.permission(nguoi_thue=self.other, nguon_cap='thu_cong')
        corrupt = FaceProfile.objects.create(
            nguoi_thue=self.other, loai_chu_the='nguoi_thue',
            trang_thai='da_xac_thuc', dong_y_du_lieu_khuon_mat=True,
            face_encoding='[]',
        )
        from core.views_smart_room import _face_compare
        with patch('core.views_smart_room._face_compare', wraps=_face_compare) as compare:
            response = self.terminal()
        self.assertEqual(response.json()['access'], 'granted')
        compare.assert_called_once()
        self.assert_single_log('cho_phep', identified=True)
        corrupt.refresh_from_db()
        self.assertEqual(corrupt.face_encoding, '[]')

    def test_invalid_camera_features_are_denied_before_comparison(self):
        features = (None, np.empty((1, 0), dtype=np.float32),
                    np.ones((1, 127), dtype=np.float32), 'invalid',
                    np.full((1, 128), np.nan, dtype=np.float32),
                    np.full((1, 128), np.inf, dtype=np.float32),
                    np.zeros((1, 128), dtype=np.float32))
        for feature in features:
            with self.subTest(feature=repr(feature)), patch('core.views_smart_room._face_compare') as compare:
                before = set(LichSuRaVao.objects.values_list('pk', flat=True))
                response = self.terminal(feature=feature)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(response.json()['access'], 'denied')
                compare.assert_not_called()
                new_logs = LichSuRaVao.objects.exclude(pk__in=before)
                self.assertEqual(new_logs.count(), 1)
                self.assertEqual(new_logs.get().ket_qua, 'tu_choi')

    def test_camera_validation_and_auth_history(self):
        with patch('core.views_smart_room._face_image_from_base64', return_value=None) as decode:
            self.client.logout()
            self.assertEqual(self.client.post(self.url, {'image': 'frame', 'phong': self.room.pk}).status_code, 401)
            self.client.force_login(self.user)
            self.assertEqual(self.client.post(self.url, {'image': 'frame', 'phong': self.room.pk}).status_code, 403)
            decode.assert_not_called()
            self.assertFalse(LichSuRaVao.objects.exists())
            self.client.force_login(self.admin)
            self.assertEqual(self.client.post(self.url, {'phong': self.room.pk}).status_code, 400)
            self.assertFalse(LichSuRaVao.objects.exists())
            self.assertEqual(self.client.post(self.url, {'image': 'invalid', 'phong': self.room.pk}).status_code, 400)
            self.assert_single_log('tu_choi')
        LichSuRaVao.objects.all().delete()
        with patch('core.views_smart_room._face_image_from_base64', return_value=self.image), \
             patch('core.views_smart_room._face_load_models', return_value=(object(), self.recognizer)), \
             patch('core.views_smart_room._face_detect', return_value=None):
            self.assertEqual(self.client.post(self.url, {'image': 'frame', 'phong': self.room.pk}).status_code, 400)
            self.assert_single_log('tu_choi')
        LichSuRaVao.objects.all().delete()
        with patch('core.views_smart_room._face_image_from_base64', return_value=self.image), \
             patch('core.views_smart_room._face_load_models', return_value=(object(), self.recognizer)), \
             patch('core.views_smart_room._face_detect', side_effect=ValueError('multiple faces')):
            self.assertEqual(self.client.post(self.url, {'image': 'frame', 'phong': self.room.pk}).status_code, 400)
            self.assert_single_log('tu_choi')
