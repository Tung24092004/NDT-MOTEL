from datetime import timedelta
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.quyen_ra_vao import grant_access, suspend_access
from core.dich_vu.yeu_cau_nguoi_o_cung import direct_admit
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile, LichSuRaVao, NhatKyThaoTac, QuyenRaVao


class PermissionAdminPresentationTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()
        self.right, _ = grant_access(contract_id=self.contract_obj.pk, tenant_id=self.tenant.pk,
            source="face_id", card_code="PRIVATE-PIN-1234")
        self.list_url = reverse("quan_ly_quyen_ra_vao")
        self.detail_url = reverse("chi_tiet_quyen_ra_vao", args=[self.right.pk])
        self.action_url = reverse("xu_ly_quyen_ra_vao", args=[self.right.pk])
        self.client.force_login(self.admin)

    def test_list_separates_state_and_eligibility_and_handles_legacy_subject(self):
        QuyenRaVao.objects.create(phong=self.room, nguon_cap="legacy_unknown",
            loai_quyen="chu_phong", trang_thai="hoat_dong", ngay_bat_dau=self.today)
        response = self.client.get(self.list_url)
        self.assertContains(response, "Xem chi tiết")
        self.assertContains(response, "Chủ thể chưa xác định")
        self.assertContains(response, "Còn hiệu lực")
        self.assertContains(response, "Không còn hiệu lực")
        self.assertNotContains(response, reverse("trang_xac_thuc_face_id"))
        self.assertNotContains(response, "face_id")
        table = response.content.decode().split("<tbody>", 1)[1].split("</tbody>", 1)[0]
        self.assertNotIn("Người ở cùng", table)

    def test_detail_states_and_privacy(self):
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Tạm khóa")
        self.assertContains(response, "Thu hồi quyền")
        self.assertContains(response, "Tự động sau khi đăng ký Face ID")
        self.assertContains(response, "Chưa có lượt ra vào nào được ghi nhận với quyền này.")
        self.assertContains(response, " data-smart-confirm ", count=2)
        self.assertNotContains(response, "PRIVATE-PIN-1234")
        self.assertNotContains(response, 'name="ma_the"')
        self.assertNotContains(response, "face_id")
        suspend_access(permission_id=self.right.pk)
        response = self.client.get(self.detail_url)
        self.assertContains(response, "Kích hoạt lại")
        self.assertContains(response, "Thu hồi quyền")
        self.assertNotContains(response, ">Tạm khóa</button>")
        for status in ("het_han", "bi_thu_hoi"):
            self.right.trang_thai = status
            self.right.save(update_fields=["trang_thai"])
            response = self.client.get(self.detail_url)
            self.assertNotContains(response, "Kích hoạt lại")
            self.assertNotContains(response, "Thu hồi quyền")

    def test_metadata_update_preserves_card_and_does_not_log_it(self):
        response = self.client.post(self.action_url, {"hanh_dong": "cap_nhat",
            "ngay_ket_thuc": self.contract_obj.ngay_ket_thuc.isoformat(), "ghi_chu": "Ghi chú mới"})
        self.assertRedirects(response, self.detail_url, fetch_redirect_response=False)
        self.right.refresh_from_db()
        self.assertEqual(self.right.ma_the, "PRIVATE-PIN-1234")
        self.assertEqual(self.right.ghi_chu, "Ghi chú mới")
        log = NhatKyThaoTac.objects.order_by("-pk").first()
        self.assertNotIn("PRIVATE-PIN-1234", str(log.du_lieu_cu) + str(log.du_lieu_moi))

    def test_admin_only(self):
        self.client.force_login(self.user)
        for url in (self.list_url, self.detail_url):
            self.assertRedirects(self.client.get(url), reverse("tai_khoan"), fetch_redirect_response=False)

    def test_create_form_derives_subject_role_and_hides_legacy_card_code(self):
        response = self.client.get(reverse("tao_quyen_ra_vao"))
        self.assertContains(response, 'name="nguoi_duoc_cap"')
        self.assertContains(response, "PHẠM VI QUYỀN")
        self.assertContains(response, "THÔNG TIN SẴN SÀNG FACE ID")
        self.assertNotContains(response, 'name="loai_quyen"')
        self.assertNotContains(response, 'name="ma_the"')

    def test_related_actions_and_history_scope(self):
        response = self.client.get(self.detail_url)
        self.assertContains(response, reverse("chi_tiet_hop_dong", args=[self.contract_obj.pk]))
        self.assertNotContains(response, "Xem hồ sơ Face ID")
        profile = FaceProfile.objects.create(nguoi_thue=self.tenant, loai_chu_the="nguoi_thue")
        base = timezone.now()
        for number in range(21):
            LichSuRaVao.objects.create(quyen_ra_vao=self.right, phong=self.room, nguoi_thue=self.tenant,
                loai_su_kien="vao", nguon="thu_cong", ket_qua="cho_phep",
                thoi_diem=base + timedelta(seconds=number))
        unrelated = LichSuRaVao.objects.create(phong=self.room, loai_su_kien="vao", nguon="camera",
            ket_qua="tu_choi", thoi_diem=base + timedelta(days=1))
        response = self.client.get(self.detail_url)
        self.assertContains(response, reverse("chi_tiet_face_profile", args=[profile.pk]))
        self.assertEqual(len(response.context["lich_su"]), 20)
        self.assertNotContains(response, reverse("chi_tiet_lich_su_ra_vao", args=[unrelated.pk]))
        self.assertContains(response, "Lịch sử của quyền")


class PermissionCreateFlowPresentationTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()
        self.url = reverse("tao_quyen_ra_vao")
        self.client.force_login(self.admin)

    def _subjects(self):
        return self.client.get(self.url).context["grant_subjects"]

    def test_initial_and_room_candidate_context(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Chọn phòng trước")
        self.assertContains(response, 'data-permission-subject disabled')
        subjects = self._subjects()
        tenant = next(subject for subject in subjects if subject["value"] == f"tenant:{self.tenant.pk}")
        self.assertEqual(tenant["room_id"], self.room.pk)
        self.assertEqual(tenant["role"], "Người thuê chính")
        self.assertEqual(tenant["start"], self.contract_obj.ngay_bat_dau)
        self.assertEqual(tenant["end"], self.contract_obj.ngay_ket_thuc)

    def test_cotenant_bounds_and_readiness_are_context_only(self):
        resident, _ = direct_admit(contract_id=self.contract_obj.pk, actor=self.admin,
            idempotency_key="permission-create-preview", ho_ten="Resident", cccd="000000009999",
            ngay_vao=self.today)
        resident.ngay_ra = self.today + timedelta(days=4)
        resident.save(update_fields=["ngay_ra"])
        subject = next(item for item in self._subjects() if item["value"] == f"resident:{resident.pk}")
        self.assertEqual(subject["role"], "Người ở cùng")
        self.assertEqual(subject["start"], self.today)
        self.assertEqual(subject["end"], resident.ngay_ra)
        self.assertEqual(subject["face"], "Chưa đăng ký")
        self.assertEqual(subject["consent"], "Chưa ghi nhận")

    def test_active_right_is_not_a_candidate_and_empty_message_explains_why(self):
        grant_access(contract_id=self.contract_obj.pk, tenant_id=self.tenant.pk, source="thu_cong")
        response = self.client.get(self.url)
        self.assertNotIn(f"tenant:{self.tenant.pk}", [item["value"] for item in response.context["grant_subjects"]])
        room = next(item for item in response.context["phong_ds"] if item.pk == self.room.pk)
        self.assertEqual(room.permission_empty_message,
            "Các thành viên đủ điều kiện của phòng đã có quyền ra vào đang hoạt động.")

    def test_static_flow_handles_room_changes_and_empty_state(self):
        with open("static/js/smart_room_p6h.js", encoding="utf-8") as source:
            javascript = source.read()
        self.assertIn("var hasCandidates = false;", javascript)
        self.assertIn("subject.disabled = !roomId || !hasCandidates;", javascript)
        self.assertIn('room.addEventListener("change", syncSubjects);', javascript)
        self.assertIn("start.value = lower;", javascript)
