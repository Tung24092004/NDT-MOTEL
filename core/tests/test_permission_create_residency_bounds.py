from datetime import timedelta
from unittest.mock import patch

import numpy as np
from django.core.exceptions import ValidationError
from django.test import RequestFactory
from django.urls import reverse

from core.dich_vu.quyen_ra_vao import grant_access
from core.dich_vu.yeu_cau_nguoi_o_cung import direct_admit
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile, QuyenRaVao
from core.quy_tac_nghiep_vu import eligible_permissions
from core.views_smart_room import face_id_xac_thuc


class PermissionCreateResidencyBoundsTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract(
            start=self.today - timedelta(days=10),
            end=self.today + timedelta(days=30),
        )

    def _resident(self, *, entry_offset=-3, exit_offset=None):
        resident, _ = direct_admit(
            contract_id=self.contract_obj.pk,
            actor=self.admin,
            idempotency_key=f"permission-bound-{entry_offset}-{exit_offset}",
            ho_ten="Permission Bound Resident",
            cccd=f"00000000{9000 + abs(entry_offset)}",
            ngay_vao=self.today + timedelta(days=entry_offset),
        )
        if exit_offset is not None:
            resident.ngay_ra = self.today + timedelta(days=exit_offset)
            resident.save(update_fields=["ngay_ra"])
        return resident

    def test_cotenant_period_cannot_start_before_residency_or_end_after_residency(self):
        resident = self._resident(exit_offset=5)
        before = QuyenRaVao.objects.count()

        with self.assertRaises(ValidationError):
            grant_access(
                contract_id=self.contract_obj.pk, resident_id=resident.pk, source="thu_cong",
                start_date=resident.ngay_vao - timedelta(days=1),
                end_date=resident.ngay_ra,
            )
        with self.assertRaises(ValidationError):
            grant_access(
                contract_id=self.contract_obj.pk, resident_id=resident.pk, source="thu_cong",
                start_date=resident.ngay_vao,
                end_date=resident.ngay_ra + timedelta(days=1),
            )

        self.assertEqual(QuyenRaVao.objects.count(), before)

    def test_valid_cotenant_period_is_granted_and_open_residency_uses_contract_end(self):
        bounded = self._resident(exit_offset=5)
        right, created = grant_access(
            contract_id=self.contract_obj.pk, resident_id=bounded.pk, source="thu_cong",
            start_date=bounded.ngay_vao, end_date=bounded.ngay_ra,
        )
        self.assertTrue(created)
        self.assertEqual(right.ngay_ket_thuc, bounded.ngay_ra)

        open_resident, _ = direct_admit(
            contract_id=self.contract_obj.pk, actor=self.admin,
            idempotency_key="permission-bound-open-ended",
            ho_ten="Open End Resident", cccd="000000009955", ngay_vao=self.today,
        )
        open_right, created = grant_access(
            contract_id=self.contract_obj.pk, resident_id=open_resident.pk, source="thu_cong",
        )
        self.assertTrue(created)
        self.assertEqual(open_right.ngay_ket_thuc, self.contract_obj.ngay_ket_thuc)

    def test_tenant_can_receive_entitlement_without_face_profile_but_terminal_denies(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("tao_quyen_ra_vao"), {
            "phong": self.room.pk,
            "nguoi_duoc_cap": f"tenant:{self.tenant.pk}",
            "ngay_bat_dau": self.today.isoformat(),
        })

        self.assertRedirects(response, reverse("quan_ly_quyen_ra_vao"), fetch_redirect_response=False)
        right = QuyenRaVao.objects.get(nguoi_thue=self.tenant)
        self.assertFalse(FaceProfile.objects.filter(nguoi_thue=self.tenant).exists())
        self.assertTrue(eligible_permissions(QuyenRaVao.objects.filter(pk=right.pk)).exists())

        request = RequestFactory().post("/face/verify/", {
            "image": "frame", "phong": self.room.pk, "loai_su_kien": "vao",
        })
        request.user = self.admin
        with patch("core.views_smart_room._face_image_from_base64", return_value=np.full((480, 640, 3), 128, dtype=np.uint8)), patch(
            "core.views_smart_room._face_load_models", return_value=(object(), object())
        ), patch("core.views_smart_room._face_detect", return_value=object()), patch(
            "core.views_smart_room._face_feature", return_value=object()
        ):
            terminal_response = face_id_xac_thuc(request)

        self.assertEqual(terminal_response.status_code, 403)
