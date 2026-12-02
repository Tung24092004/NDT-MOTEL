import json
from unittest.mock import patch

import numpy as np
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.dong_y_sinh_trac_hoc import record_consent
from core.dich_vu.yeu_cau_nguoi_o_cung import direct_admit
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile, LichSuRaVao, NhatKyThaoTac, QuyenRaVao
from core.quy_tac_nghiep_vu import eligible_permissions
from core.views_smart_room import face_id_xac_thuc


class FaceProfileDisableDecouplingTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()
        self.client.force_login(self.admin)

    def _right(self, *, source, tenant=None, resident=None):
        return QuyenRaVao.objects.create(
            hop_dong=self.contract_obj,
            phong=self.room,
            nguon_cap=source,
            loai_quyen="chu_phong" if tenant else "nguoi_o_cung",
            trang_thai="hoat_dong",
            ngay_bat_dau=self.today,
            ngay_ket_thuc=self.contract_obj.ngay_ket_thuc,
            nguoi_thue=tenant,
            nguoi_o_cung=resident,
        )

    def _disable(self, profile):
        return self.client.post(
            reverse("xu_ly_face_profile", args=[profile.pk]),
            {"hanh_dong": "xoa"},
        )

    def test_disable_preserves_manual_tenant_permission_and_history(self):
        profile = FaceProfile.objects.create(
            nguoi_thue=self.tenant,
            loai_chu_the="nguoi_thue",
            trang_thai="da_xac_thuc",
            dong_y_du_lieu_khuon_mat=True,
            face_encoding="[0.1, 0.2]",
        )
        right = self._right(source="thu_cong", tenant=self.tenant)
        history = LichSuRaVao.objects.create(
            quyen_ra_vao=right,
            phong=self.room,
            nguoi_thue=self.tenant,
            loai_su_kien="vao",
            nguon="thu_cong",
            ket_qua="cho_phep",
            thoi_diem=timezone.now(),
        )

        response = self._disable(profile)

        self.assertRedirects(response, reverse("chi_tiet_face_profile", args=[profile.pk]))
        profile.refresh_from_db()
        right.refresh_from_db()
        self.assertEqual(profile.trang_thai, "bi_vo_hieu")
        self.assertEqual(right.trang_thai, "hoat_dong")
        self.assertTrue(LichSuRaVao.objects.filter(pk=history.pk).exists())

    def test_disable_preserves_cotenant_approved_permission(self):
        resident, _ = direct_admit(
            contract_id=self.contract_obj.pk,
            actor=self.admin,
            idempotency_key="face-disable-decoupling-resident",
            ho_ten="Disable Decoupling Resident",
            cccd="000000009991",
            ngay_vao=self.today,
        )
        record_consent(identity_id=resident.identity_id, actor=self.admin)
        profile = FaceProfile.objects.create(
            danh_tinh_nguoi_o_cung=resident.identity,
            nguoi_o_cung=resident,
            loai_chu_the="nguoi_o_cung",
            trang_thai="da_xac_thuc",
            dong_y_du_lieu_khuon_mat=True,
            face_encoding="[0.1, 0.2]",
        )
        right = self._right(source="duyet_ghep", resident=resident)

        self._disable(profile)

        profile.refresh_from_db()
        right.refresh_from_db()
        self.assertEqual(profile.trang_thai, "bi_vo_hieu")
        self.assertEqual(right.trang_thai, "hoat_dong")

    def test_disabled_profile_is_denied_by_terminal_while_permission_remains_eligible(self):
        profile = FaceProfile.objects.create(
            nguoi_thue=self.tenant,
            loai_chu_the="nguoi_thue",
            trang_thai="da_xac_thuc",
            dong_y_du_lieu_khuon_mat=True,
            face_encoding="[0.1, 0.2]",
        )
        right = self._right(source="thu_cong", tenant=self.tenant)
        self._disable(profile)

        request = RequestFactory().post("/face/verify/", {
            "image": "frame",
            "phong": self.room.pk,
            "loai_su_kien": "vao",
        })
        request.user = self.admin
        with patch("core.views_smart_room._face_image_from_base64", return_value=np.full((480, 640, 3), 128, dtype=np.uint8)), patch(
            "core.views_smart_room._face_load_models", return_value=(object(), object())
        ), patch("core.views_smart_room._face_detect", return_value=object()), patch(
            "core.views_smart_room._face_feature", return_value=np.ones((1, 128), dtype=np.float32)
        ):
            response = face_id_xac_thuc(request)

        right.refresh_from_db()
        self.assertEqual(response.status_code, 403)
        self.assertIn("Không có Face ID đã xác thực", json.loads(response.content)["message"])
        self.assertEqual(right.trang_thai, "hoat_dong")
        self.assertTrue(eligible_permissions(QuyenRaVao.objects.filter(pk=right.pk)).exists())

    def test_disable_retry_is_idempotent_and_audited_once(self):
        profile = FaceProfile.objects.create(
            nguoi_thue=self.tenant,
            loai_chu_the="nguoi_thue",
            trang_thai="da_xac_thuc",
            dong_y_du_lieu_khuon_mat=True,
            face_encoding="[0.1, 0.2]",
        )

        self._disable(profile)
        self._disable(profile)

        audit_rows = NhatKyThaoTac.objects.filter(
            doi_tuong="FaceProfile", doi_tuong_id=profile.pk, hanh_dong="Vô hiệu",
        )
        self.assertEqual(audit_rows.count(), 1)
