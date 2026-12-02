import json
from datetime import timedelta

from django.urls import reverse

from core.dich_vu.dong_y_sinh_trac_hoc import record_consent, withdraw_consent
from core.dich_vu.yeu_cau_nguoi_o_cung import direct_admit
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile, LichSuRaVao, Phong, QuyenRaVao


class AccessReadinessTests(BusinessFixture):
    def setUp(self):
        self.tenant.trang_thai_luu_tru = "dang_o"
        self.tenant.save(update_fields=["trang_thai_luu_tru"])
        self.contract_obj = self.contract()
        self.url = reverse("smart_access_control")
        self.client.force_login(self.admin)

    def check(self, person=None, role="nguoi_thue", room=None):
        return self.client.post(self.url, {
            "phong": (room or self.room).pk, "chu_the": role,
            "nguoi_id": (person or self.tenant).pk,
        })

    def test_auth_and_subject_validation(self):
        self.assertContains(self.client.get(self.url), "Kiểm tra khả năng ra vào")
        self.assertContains(self.check(role="invalid"), "Vui lòng chọn phòng")
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(self.url), reverse("tai_khoan"), fetch_redirect_response=False)
        self.assertRedirects(self.check(), reverse("tai_khoan"), fetch_redirect_response=False)
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), reverse("dang_nhap"), fetch_redirect_response=False)

    def test_tenant_ready_is_read_only_and_does_not_claim_recognition(self):
        right = self.permission()
        profile = FaceProfile.objects.create(nguoi_thue=self.tenant, loai_chu_the="nguoi_thue",
            trang_thai="da_xac_thuc", dong_y_du_lieu_khuon_mat=True, face_encoding=json.dumps([0.1] * 128))
        rights_before = list(QuyenRaVao.objects.values())
        profiles_before = list(FaceProfile.objects.values())
        count = LichSuRaVao.objects.count()
        response = self.check()
        self.assertTrue(response.context["ket_qua"]["ready"])
        self.assertContains(response, "Đủ điều kiện để sử dụng Face ID")
        self.assertNotContains(response, "Nhận diện khuôn mặt hợp lệ")
        self.assertNotContains(response, "ACCESS GRANTED")
        self.assertNotContains(response, profile.face_encoding)
        self.assertContains(response, reverse("chi_tiet_quyen_ra_vao", args=[right.pk]))
        self.assertContains(response, reverse("chi_tiet_face_profile", args=[profile.pk]))
        self.assertEqual(LichSuRaVao.objects.count(), count)
        self.assertEqual(list(QuyenRaVao.objects.values()), rights_before)
        self.assertEqual(list(FaceProfile.objects.values()), profiles_before)

    def test_missing_permission_face_consent_and_wrong_room(self):
        response = self.check()
        self.assertFalse(response.context["ket_qua"]["ready"])
        self.assertContains(response, "Chưa có quyền ra vào phòng này.")
        self.assertContains(response, "Chưa có hồ sơ Face ID.")
        profile = FaceProfile.objects.create(nguoi_thue=self.tenant, loai_chu_the="nguoi_thue",
            trang_thai="co_anh", dong_y_du_lieu_khuon_mat=False)
        self.permission(ngay_bat_dau=self.today + timedelta(days=1))
        response = self.check()
        self.assertContains(response, "Quyền ra vào chưa bắt đầu có hiệu lực.")
        self.assertContains(response, "Hồ sơ Face ID chưa được xác thực")
        self.assertContains(response, "Chưa ghi nhận đầy đủ đồng ý")
        other_room = Phong.objects.create(co_so=self.facility, so_phong="OTHER", gia_thue=1,
                                          dien_tich=1, so_nguoi_toi_da=1, tien_coc_mac_dinh=1)
        response = self.check(room=other_room)
        self.assertFalse(response.context["ket_qua"]["conditions"][3]["ok"])
        profile.trang_thai = "da_xac_thuc"
        profile.save(update_fields=["trang_thai"])
        self.assertContains(self.check(), "chưa có dữ liệu đăng ký hợp lệ")

    def test_tenant_and_admin_validate_historical_encodings_without_writes(self):
        self.permission()
        profile = FaceProfile.objects.create(
            nguoi_thue=self.tenant, loai_chu_the="nguoi_thue",
            trang_thai="da_xac_thuc", anh_dai_dien="face_profiles/test.jpg",
            dong_y_du_lieu_khuon_mat=True,
        )
        cases = {
            "valid": (json.dumps([0.1] * 128), True),
            "missing": (None, False),
            "malformed": ("not json", False),
            "empty": ("[]", False),
            "wrong dimension": (json.dumps([0.1] * 127), False),
            "non-numeric": (json.dumps(["invalid"] * 128), False),
            "nan": (json.dumps([float("nan")] + [0.1] * 127), False),
            "infinity": (json.dumps([float("inf")] + [0.1] * 127), False),
            "zero": (json.dumps([0.0] * 128), False),
        }
        for name, (encoding, expected) in cases.items():
            with self.subTest(name=name):
                profile.face_encoding = encoding
                profile.save(update_fields=["face_encoding"])
                profiles_before = list(FaceProfile.objects.values())
                rights_before = list(QuyenRaVao.objects.values())
                history_before = list(LichSuRaVao.objects.values())
                self.client.force_login(self.admin)
                result = self.check().context["ket_qua"]
                self.assertEqual(result["conditions"][1]["ok"], expected)
                self.assertEqual(result["ready"], expected)
                self.client.force_login(self.user)
                response = self.client.get(reverse("quyen_va_lich_su_ra_vao_cua_toi"))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["tenant_smart"]["face_status"] == "Sẵn sàng sử dụng", expected)
                self.assertEqual(list(FaceProfile.objects.values()), profiles_before)
                self.assertEqual(list(QuyenRaVao.objects.values()), rights_before)
                self.assertEqual(list(LichSuRaVao.objects.values()), history_before)

    def test_companion_identity_and_consent_events(self):
        resident, _ = direct_admit(contract_id=self.contract_obj.pk, actor=self.admin,
            idempotency_key="readiness-resident", ho_ten="Resident", cccd="000000008888",
            ngay_vao=self.today)
        self.permission(nguoi_thue=None, nguoi_o_cung=resident, loai_quyen="nguoi_o_cung")
        FaceProfile.objects.create(danh_tinh_nguoi_o_cung=resident.identity,
            nguoi_o_cung=resident, loai_chu_the="nguoi_o_cung", trang_thai="da_xac_thuc",
            dong_y_du_lieu_khuon_mat=True, face_encoding=json.dumps([0.1] * 128))
        count = LichSuRaVao.objects.count()
        self.assertFalse(self.check(resident, "nguoi_o_cung").context["ket_qua"]["ready"])
        record_consent(identity_id=resident.identity_id, actor=self.admin)
        response = self.check(resident, "nguoi_o_cung")
        self.assertTrue(response.context["ket_qua"]["ready"])
        self.assertContains(response, "Người ở cùng")
        withdraw_consent(identity_id=resident.identity_id, actor=self.admin)
        self.assertFalse(self.check(resident, "nguoi_o_cung").context["ket_qua"]["ready"])
        self.assertEqual(LichSuRaVao.objects.count(), count)
