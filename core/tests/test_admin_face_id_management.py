from django.urls import reverse
from django.utils import timezone

from core.dich_vu.dong_y_sinh_trac_hoc import record_consent
from core.dich_vu.yeu_cau_nguoi_o_cung import direct_admit
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile, LichSuRaVao


class AdminFaceIdManagementTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()
        self.resident, _ = direct_admit(
            contract_id=self.contract_obj.pk,
            actor=self.admin,
            idempotency_key="admin-face-list-resident",
            ho_ten="Companion Face",
            cccd="000000008888",
            ngay_vao=self.today,
        )
        self.primary_profile = FaceProfile.objects.create(
            nguoi_thue=self.tenant,
            loai_chu_the="nguoi_thue",
            trang_thai="da_xac_thuc",
            dong_y_du_lieu_khuon_mat=True,
        )
        self.companion_profile = FaceProfile.objects.create(
            danh_tinh_nguoi_o_cung=self.resident.identity,
            nguoi_o_cung=self.resident,
            loai_chu_the="nguoi_o_cung",
            trang_thai="chua_co_anh",
            dong_y_du_lieu_khuon_mat=True,
        )
        record_consent(identity_id=self.resident.identity_id, actor=self.admin)

    def test_admin_only_list_uses_subject_room_and_canonical_consent_presentation(self):
        url = reverse("quan_ly_face_profile")
        self.assertRedirects(self.client.get(url), reverse("dang_nhap"), fetch_redirect_response=False)
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(url), reverse("tai_khoan"), fetch_redirect_response=False)

        self.client.force_login(self.admin)
        response = self.client.get(url)
        self.assertContains(response, "Hồ sơ Face ID")
        self.assertContains(response, "Trang quản trị")
        self.assertContains(response, "Smart Room")
        self.assertNotContains(response, "Ra vào &amp; Face ID")
        self.assertContains(response, self.tenant.ho_ten)
        self.assertContains(response, self.resident.ho_ten)
        self.assertContains(response, f"Phòng {self.room.so_phong}")
        self.assertContains(response, "Đã ghi nhận")
        self.assertContains(response, "Xem chi tiết")
        self.assertNotContains(response, 'data-label="Phòng hiện tại">Xem chi tiết')
        self.assertNotContains(response, reverse("tao_face_profile"))
        self.assertNotContains(response, reverse("trang_xac_thuc_face_id"))

    def test_status_filter_and_clear_filter_keep_the_query_contract(self):
        self.client.force_login(self.admin)
        url = reverse("quan_ly_face_profile")
        response = self.client.get(url, {"trang_thai": "da_xac_thuc"})
        self.assertContains(response, self.tenant.ho_ten)
        self.assertNotContains(response, self.resident.ho_ten)
        self.assertContains(response, "Lọc kết quả")
        self.assertContains(response, "Xóa bộ lọc")
        self.assertContains(response, f'href="{url}"')

    def test_legacy_admin_create_and_terminal_routes_remain_authorized_but_unexposed(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("tao_face_profile")).status_code, 200)
        self.assertEqual(self.client.get(reverse("trang_xac_thuc_face_id")).status_code, 200)

    def test_history_filters_are_read_only_and_management_ctas_are_not_in_header(self):
        allowed = LichSuRaVao.objects.create(
            phong=self.room,
            nguoi_thue=self.tenant,
            loai_su_kien="vao",
            nguon="camera",
            ket_qua="cho_phep",
            thoi_diem=timezone.now(),
        )
        LichSuRaVao.objects.create(
            phong=self.room,
            nguoi_thue=self.tenant,
            loai_su_kien="ra",
            nguon="thu_cong",
            ket_qua="tu_choi",
            thoi_diem=timezone.now(),
        )
        url = reverse("quan_ly_lich_su_ra_vao")
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(url), reverse("tai_khoan"), fetch_redirect_response=False)
        self.client.force_login(self.admin)
        response = self.client.get(url, {"loai": "vao", "ket_qua": "cho_phep"})
        self.assertEqual(list(response.context["ds"]), [allowed])
        self.assertContains(response, "Hướng di chuyển")
        self.assertContains(response, "Kết quả")
        self.assertContains(response, "Cách ghi nhận")
        self.assertContains(response, "Xóa bộ lọc")
        self.assertContains(response, "Xem chi tiết")
        self.assertNotContains(response, reverse("tao_lich_su_ra_vao"))
        self.assertNotContains(response, reverse("trang_xac_thuc_face_id"))
        self.assertContains(response, f'href="{url}"')
        self.assertEqual(LichSuRaVao.objects.count(), 2)

    def test_history_detail_prioritizes_structured_result_and_hides_legacy_delete_request(self):
        history = LichSuRaVao.objects.create(
            phong=self.room,
            nguoi_thue=self.tenant,
            loai_su_kien="vao",
            nguon="camera",
            ket_qua="tu_choi",
            thoi_diem=timezone.now(),
            ghi_chu="Thiết bị chưa xác nhận danh tính.",
        )
        url = reverse("chi_tiet_lich_su_ra_vao", args=[history.pk])
        self.assertRedirects(self.client.get(url), reverse("dang_nhap"), fetch_redirect_response=False)
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(url), reverse("tai_khoan"), fetch_redirect_response=False)
        self.client.force_login(self.admin)
        response = self.client.get(url)
        self.assertContains(response, "Chi tiết lượt ra vào")
        self.assertContains(response, "Lượt ra vào bị từ chối")
        self.assertContains(response, "Thông tin lượt ra vào")
        self.assertContains(response, "Thông tin hệ thống")
        self.assertContains(response, "Thiết bị chưa xác nhận danh tính.")
        self.assertNotContains(response, "Quay lại lịch sử")
        self.assertContains(response, self.tenant.ho_ten)
        self.assertContains(response, self.room.so_phong)
        self.assertNotContains(response, "face_encoding")
        self.assertNotContains(response, "anh_khuon_mat")
        self.assertNotContains(response, "Yêu cầu xóa")
        self.assertNotContains(response, reverse("xu_ly_lich_su_ra_vao", args=[history.pk]))
        history.ket_qua = "cho_phep"
        history.save(update_fields=["ket_qua"])
        response = self.client.get(url)
        self.assertContains(response, "Lượt ra vào được cho phép")
        self.assertContains(response, "Cho phép")

    def test_admin_detail_is_monitoring_and_management_not_enrollment(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("chi_tiet_face_profile", args=[self.primary_profile.pk]))
        self.assertTemplateUsed(response, "core/admin_chi_tiet_face_profile.html")
        self.assertContains(response, "Chi tiết hồ sơ Face ID")
        self.assertContains(response, "Quyền ra vào")
        self.assertContains(response, "Vô hiệu hồ sơ")
        self.assertNotContains(response, "data-smart-camera")
        self.assertNotContains(response, 'name="dong_y_du_lieu_khuon_mat"')

    def test_disabled_profile_presents_terminal_state_without_disable_action(self):
        self.primary_profile.trang_thai = "bi_vo_hieu"
        self.primary_profile.save(update_fields=["trang_thai"])
        self.client.force_login(self.admin)

        response = self.client.get(reverse("chi_tiet_face_profile", args=[self.primary_profile.pk]))

        self.assertContains(response, "không thể được sử dụng tại terminal Face ID")
        self.assertNotContains(response, "data-smart-confirm")
