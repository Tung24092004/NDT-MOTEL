from django.core.exceptions import ValidationError
from django.urls import reverse

from core.dich_vu.quyen_ra_vao import grant_access, revoke_access, restore_access, suspend_access
from core.dich_vu.dong_y_sinh_trac_hoc import record_consent
from core.dich_vu.luu_tru import du_dieu_kien_dang_ky_face_id
from core.dich_vu.yeu_cau_nguoi_o_cung import direct_admit, leave_residency
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile, LichSuRaVao, NhatKyThaoTac, QuyenRaVao
from core.quy_tac_nghiep_vu import eligible_permissions
from core.views_smart_room import _smart_room_dong_bo_quyen_sau_dang_ky


class PermissionTransitionSafetyTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()
        self.right, _ = grant_access(contract_id=self.contract_obj.pk, tenant_id=self.tenant.pk, source="thu_cong")

    def test_suspend_restore_and_regrant(self):
        key = self.right.active_access_key
        right, changed = suspend_access(permission_id=self.right.pk)
        self.assertTrue(changed)
        self.assertEqual(right.active_access_key, key)
        self.assertFalse(eligible_permissions(QuyenRaVao.objects.filter(pk=right.pk)).exists())
        self.assertFalse(suspend_access(permission_id=right.pk)[1])
        with self.assertRaises(ValidationError):
            grant_access(contract_id=self.contract_obj.pk, tenant_id=self.tenant.pk, source="thu_cong")
        self.assertTrue(restore_access(permission_id=right.pk)[1])
        self.assertTrue(eligible_permissions(QuyenRaVao.objects.filter(pk=right.pk)).exists())
        same, created = grant_access(contract_id=self.contract_obj.pk, tenant_id=self.tenant.pk, source="thu_cong")
        self.assertEqual(same.pk, right.pk)
        self.assertFalse(created)
        self.assertEqual(QuyenRaVao.objects.filter(nguoi_thue=self.tenant).count(), 1)

    def test_invalid_contract_and_closed_states_cannot_restore(self):
        suspend_access(permission_id=self.right.pk)
        self.contract_obj.trang_thai = "da_huy"
        self.contract_obj.save(update_fields=["trang_thai"])
        with self.assertRaises(ValidationError):
            restore_access(permission_id=self.right.pk)
        self.right.refresh_from_db()
        self.assertEqual(self.right.trang_thai, "tam_khoa")
        for status in ("bi_thu_hoi", "het_han"):
            self.right.trang_thai = status
            self.right.save(update_fields=["trang_thai"])
            with self.assertRaises(ValidationError):
                restore_access(permission_id=self.right.pk)

    def test_companion_bootstrap_and_residency_guard(self):
        resident, _ = direct_admit(contract_id=self.contract_obj.pk, actor=self.admin,
            idempotency_key="transition-resident", ho_ten="Resident", cccd="000000008888",
            ngay_vao=self.today)
        self.client.force_login(self.admin)
        url = reverse("tao_quyen_ra_vao")
        response = self.client.post(url, {"phong": self.room.pk,
            "nguoi_duoc_cap": f"resident:{resident.pk}", "ngay_bat_dau": self.today.isoformat()})
        self.assertRedirects(response, reverse("quan_ly_quyen_ra_vao"), fetch_redirect_response=False)
        right = QuyenRaVao.objects.get(nguoi_o_cung=resident)
        self.assertFalse(FaceProfile.objects.filter(danh_tinh_nguoi_o_cung=resident.identity).exists())
        self.assertTrue(eligible_permissions(QuyenRaVao.objects.filter(pk=right.pk)).exists())
        profile = FaceProfile.objects.create(danh_tinh_nguoi_o_cung=resident.identity,
            nguoi_o_cung=resident, loai_chu_the="nguoi_o_cung")
        self.assertFalse(du_dieu_kien_dang_ky_face_id(profile).du_dieu_kien)
        record_consent(identity_id=resident.identity_id, actor=self.admin)
        self.assertTrue(du_dieu_kien_dang_ky_face_id(profile).du_dieu_kien)
        synced, created = _smart_room_dong_bo_quyen_sau_dang_ky(profile, self.contract_obj, self.request(self.admin))
        self.assertFalse(created)
        self.assertEqual(synced.pk, right.pk)
        resident.da_xac_minh_boi_admin = False
        resident.save(update_fields=["da_xac_minh_boi_admin"])
        with self.assertRaises(ValidationError):
            grant_access(contract_id=self.contract_obj.pk, resident_id=resident.pk, source="thu_cong")
        resident.da_xac_minh_boi_admin = True
        resident.save(update_fields=["da_xac_minh_boi_admin"])
        suspend_access(permission_id=right.pk)
        leave_residency(residency_id=resident.pk, actor=self.admin, idempotency_key="transition-leave")
        with self.assertRaises(ValidationError):
            restore_access(permission_id=right.pk)
        with self.assertRaises(ValidationError):
            grant_access(contract_id=self.contract_obj.pk, resident_id=resident.pk, source="thu_cong")

    def test_view_auth_and_audit_only_on_transition(self):
        url = reverse("xu_ly_quyen_ra_vao", args=[self.right.pk])
        self.client.force_login(self.user)
        self.assertRedirects(self.client.post(url, {"hanh_dong": "tam_khoa"}), reverse("tai_khoan"), fetch_redirect_response=False)
        self.client.force_login(self.admin)
        before = NhatKyThaoTac.objects.count()
        history = LichSuRaVao.objects.count()
        self.client.post(url, {"hanh_dong": "tam_khoa"})
        self.client.post(url, {"hanh_dong": "tam_khoa"})
        self.assertEqual(NhatKyThaoTac.objects.count(), before + 1)
        self.client.post(url, {"hanh_dong": "hoat_dong"})
        self.assertEqual(NhatKyThaoTac.objects.count(), before + 2)
        self.assertEqual(LichSuRaVao.objects.count(), history)
        self.right.refresh_from_db()
        self.assertEqual(self.right.trang_thai, "hoat_dong")
