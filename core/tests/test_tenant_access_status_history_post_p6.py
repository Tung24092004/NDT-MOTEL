from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase
from django.urls import resolve, reverse
from django.utils import timezone

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import (
    CoSo,
    DatPhong,
    FaceProfile,
    HopDong,
    LichSuRaVao,
    NguoiOCungPhong,
    Phong,
    QuyenRaVao,
)
from core.views_smart_room import quyen_va_lich_su_ra_vao_cua_toi


class TenantAccessStatusHistoryContractTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        root = Path(settings.BASE_DIR)
        cls.template = (
            root / "templates/core/quyen_va_lich_su_ra_vao_cua_toi.html"
        ).read_text(encoding="utf-8")
        cls.permission_status = (
            root / "templates/core/partials/tenant_smart_status.html"
        ).read_text(encoding="utf-8")
        cls.permission_component = (
            root / "templates/core/partials/tenant_permission_status.html"
        ).read_text(encoding="utf-8")
        cls.css = (
            root / "static/css/tenant_access_history_post_p6.css"
        ).read_text(encoding="utf-8")
        cls.base = (root / "templates/core/base.html").read_text(encoding="utf-8")
        cls.tenant_base = (
            root / "templates/core/tenant_base.html"
        ).read_text(encoding="utf-8")
        cls.face_detail = (root / "templates/core/tenant_face_detail.html").read_text(encoding="utf-8")
        cls.camera_js = (root / "static/js/smart_room_p6h.js").read_text(encoding="utf-8")

    def test_route_resolves_to_owner_scoped_read_model(self):
        match = resolve(reverse("quyen_va_lich_su_ra_vao_cua_toi"))
        self.assertEqual(match.func, quyen_va_lich_su_ra_vao_cua_toi)
        self.assertEqual(
            reverse("quyen_va_lich_su_ra_vao_cua_toi"),
            "/tai-khoan/quyen-va-lich-su-ra-vao/",
        )

    def test_template_is_read_only_private_and_p5_scoped(self):
        self.assertIn("css/foundation/p5.css", self.template)
        self.assertIn("css/tenant_access_history_post_p6.css", self.template)
        self.assertIn("ndt-tenant-access-read-model", self.template)
        self.assertNotIn('method="post"', self.template.lower())
        self.assertNotIn("face_profile_image", self.template)
        self.assertNotIn("face_profile_media", self.template)
        self.assertNotIn("ma_the", self.template)
        self.assertNotIn("nguoi_o_cung.", self.template)
        self.assertNotIn("chi_tiet_quyen_ra_vao", self.template)
        self.assertNotIn("chi_tiet_lich_su_ra_vao", self.template)

    def test_permission_status_panel_uses_existing_read_only_state_data(self):
        self.assertIn("tenant_permission_status.html", self.permission_status)
        for token in (
            "Quyền ra vào",
            "tenant_smart.effective_rights",
            "tenant_smart.right.get_trang_thai_display",
            "tenant_smart.evaluation.ly_do",
            "Chưa có quyền ra vào được ghi nhận",
            "Quyền truy cập sẽ hiển thị tại đây khi được cấp.",
            "Liên hệ quản lý nếu bạn cần hỗ trợ.",
        ):
            self.assertIn(token, self.permission_component)
        self.assertNotIn('method="post"', self.permission_component.lower())

    def test_assets_and_navigation_are_isolated(self):
        self.assertIn(".ndt-f5.ndt-tenant-access-read-model", self.css)
        self.assertNotIn("!important", self.css)
        self.assertNotIn("url(", self.css)
        route_token = "{% url 'tenant_smart_room_permissions' %}"
        self.assertIn(route_token, self.base)
        self.assertIn('data-panel-id="tenant-smart"', self.base)
        self.assertIn('{% extends "core/base.html" %}', self.tenant_base)
        flyout = self.base.split('data-panel-id="tenant-smart"', 1)[1].split('</section>', 1)[0]
        self.assertIn('<strong>Quyền ra vào</strong>', flyout)
        self.assertNotIn('<strong>Tổng quan</strong>', flyout)
        self.assertNotIn('<strong>Ra vào &amp; Face ID</strong>', flyout)
        self.assertIn('<strong>Face ID</strong>', flyout)
        self.assertIn("{% url 'tenant_smart_room_face_id' %}", flyout)
        self.assertNotIn('của tôi', flyout)

    def test_tenant_camera_contract_preserves_consent_and_payload(self):
        self.assertIn('data-camera-toggle-mode', self.face_detail)
        self.assertIn('data-camera-submit', self.face_detail)
        self.assertIn('face_id_dang_ky', self.face_detail)
        self.assertIn("{% if fp.trang_thai == 'da_xac_thuc' %}", self.face_detail)
        self.assertIn("Chụp và cập nhật ảnh", self.face_detail)
        self.assertIn("Chụp và đăng ký Face ID", self.face_detail)
        self.assertIn('payload.append("image",', self.camera_js)
        self.assertIn('payload.append("dong_y_du_lieu_khuon_mat", "1")', self.camera_js)
        self.assertIn('activeStream.getTracks().forEach', self.camera_js)
        self.assertIn('video.srcObject = null', self.camera_js)


class TenantAccessStatusHistoryIntegrationTests(BusinessFixture):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        booking = DatPhong.objects.create(
            nguoi_thue=cls.tenant,
            phong=cls.room,
            ngay_nhan_phong=cls.today,
            ngay_tra_du_kien=cls.today + timedelta(days=90),
            so_thang_thue=3,
            trang_thai="da_duyet",
        )
        cls.own_contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="ACCESS-OWNER",
            ngay_bat_dau=cls.today,
            ngay_ket_thuc=cls.today + timedelta(days=90),
            tien_thue_thang=Decimal("2500000"),
            trang_thai="dang_hieu_luc",
            cho_phep_ghep=True,
        )
        cls.room.dong_bo_trang_thai()
        cls.own_right = QuyenRaVao.objects.create(
            phong=cls.room,
            nguoi_thue=cls.tenant,
            hop_dong=cls.own_contract,
            nguon_cap="face_id",
            loai_quyen="chu_phong",
            trang_thai="hoat_dong",
            ngay_bat_dau=cls.today,
            ngay_ket_thuc=cls.today + timedelta(days=90),
            ma_the="PRIVATE-PIN-1234",
        )
        cls.own_history = LichSuRaVao.objects.create(
            quyen_ra_vao=cls.own_right,
            phong=cls.room,
            nguoi_thue=cls.tenant,
            loai_su_kien="vao",
            nguon="camera",
            ket_qua="cho_phep",
            thoi_diem=timezone.now(),
            ghi_chu="[CHO PHÉP] OWN-EVENT",
        )
        cls.companion = NguoiOCungPhong.objects.create(
            hop_dong=cls.own_contract,
            ho_ten="PRIVATE COMPANION",
            ngay_vao=cls.today,
            trang_thai="dang_o",
            da_xac_minh_boi_admin=True,
        )
        LichSuRaVao.objects.create(
            phong=cls.room,
            nguoi_o_cung=cls.companion,
            loai_su_kien="vao",
            nguon="camera",
            ket_qua="cho_phep",
            thoi_diem=timezone.now(),
            ghi_chu="[CHO PHÉP] COMPANION-EVENT",
        )
        cls.foreign_facility = CoSo.objects.create(
            ten_co_so="Foreign Facility", dia_chi="Private", quan="Private"
        )
        cls.foreign_room = Phong.objects.create(
            co_so=cls.foreign_facility,
            so_phong="PRIVATE-OTHER",
            gia_thue=Decimal("2600000"),
            dien_tich=24,
            so_nguoi_toi_da=2,
            tien_coc_mac_dinh=Decimal("500000"),
        )
        cls.foreign_history = LichSuRaVao.objects.create(
            phong=cls.foreign_room,
            nguoi_thue=cls.other,
            loai_su_kien="ra",
            nguon="thu_cong",
            ket_qua="khong_xac_dinh",
            thoi_diem=timezone.now(),
            ghi_chu="FOREIGN-EVENT-SECRET",
        )

    @property
    def url(self):
        return reverse("quyen_va_lich_su_ra_vao_cua_toi")

    def test_guest_redirects_and_admin_returns_to_admin_dashboard(self):
        guest = self.client.get(self.url)
        self.assertRedirects(guest, reverse("dang_nhap"), fetch_redirect_response=False)
        self.client.force_login(self.admin)
        admin = self.client.get(self.url)
        self.assertRedirects(admin, reverse("dashboard_admin"), fetch_redirect_response=False)

    def test_endpoint_is_get_only(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(self.url, {}).status_code, 405)

    def test_face_readiness_and_access_are_separate(self):
        self.client.force_login(self.user)
        fp = FaceProfile.objects.create(nguoi_thue=self.tenant, loai_chu_the="nguoi_thue", trang_thai="da_xac_thuc", anh_dai_dien="face_profiles/test.jpg", face_encoding="[" + ", ".join(["0.1"] * 128) + "]", dong_y_du_lieu_khuon_mat=True)
        response = self.client.get(self.url)
        self.assertContains(response, 'Ra vào &amp; Face ID')
        self.assertContains(response, self.room.so_phong)
        self.assertContains(response, self.room.co_so.ten_co_so)
        self.assertContains(response, self.today.strftime('%d/%m/%Y'))
        self.assertContains(response, 'Quyền ra vào')
        self.assertNotContains(response, 'Các quyền ra vào khác')
        self.assertContains(response, 'Lịch sử ra vào')
        self.assertNotContains(response, 'Face ID của tôi')
        self.assertContains(response, "Đang có hiệu lực")
        self.assertContains(response, "Sẵn sàng sử dụng")
        fp.dong_y_du_lieu_khuon_mat = False
        fp.save()
        for url in (self.url, reverse("chi_tiet_face_profile", args=[fp.pk])):
            response = self.client.get(url)
            self.assertContains(response, "Đang có hiệu lực")
            self.assertContains(response, "Cần hoàn tất thiết lập")
            self.assertNotContains(response, "Sẵn sàng sử dụng")
            if url != self.url:
                self.assertContains(response, 'href="' + self.url + '">← Quay lại</a>')
                for label in ("Ảnh nhận diện Face ID", "Phòng hiện tại", "Đồng ý dữ liệu", "Chưa ghi nhận", "Cập nhật", "Hướng dẫn"):
                    self.assertContains(response, label)
                self.assertContains(response, 'data-camera-toggle-mode')
                self.assertContains(response, reverse("face_id_dang_ky", args=[fp.pk]))
                self.assertContains(response, 'data-camera-start')
                self.assertContains(response, 'data-camera-submit')
                self.assertContains(response, 'Bạn cần đồng ý trước khi mở camera hoặc lưu ảnh mới.')
                self.assertContains(response, 'Chụp và cập nhật ảnh')
                self.assertNotContains(response, 'data-camera-stop')
            else:
                self.assertContains(response, 'Hoàn tất thiết lập Face ID')
        fp.trang_thai = "bi_vo_hieu"
        fp.save()
        response = self.client.get(self.url)
        self.assertContains(response, "Không khả dụng")
        self.assertNotContains(response, "Sẵn sàng sử dụng")
        self.assertNotContains(response, "Hoàn tất thiết lập Face ID</a>")

    def test_setup_and_no_current_contract(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, "Chưa đăng ký")
        self.assertContains(response, "Thiết lập Face ID")
        self.assertNotContains(response, 'href="' + reverse("tai_khoan") + '">Quay lại</a>')
        self.own_contract.trang_thai = "da_ket_thuc"
        self.own_contract.save()
        response = self.client.get(self.url)
        self.assertContains(response, "Chưa có hiệu lực")
        self.assertNotContains(response, ">Thiết lập Face ID</a>")

    def test_history_empty_states_and_new_face_wording(self):
        self.client.force_login(self.user)
        filtered = self.client.get(self.url, {"loai": "ra"})
        self.assertContains(filtered, "Không tìm thấy lượt ra vào phù hợp")
        self.assertNotContains(filtered, "Chưa có lịch sử ra vào")
        self.own_history.delete()
        empty = self.client.get(self.url)
        self.assertContains(empty, "Chưa có lịch sử ra vào")
        self.assertNotContains(empty, "Không tìm thấy lượt ra vào phù hợp")
        fp = FaceProfile.objects.create(nguoi_thue=self.tenant, loai_chu_the="nguoi_thue")
        detail = self.client.get(reverse("chi_tiet_face_profile", args=[fp.pk]))
        self.assertContains(detail, "Chụp và đăng ký Face ID")
        self.assertContains(detail, "data-camera-start")
        self.assertNotContains(detail, "Chụp và cập nhật ảnh")

    def test_tenant_sees_only_own_right_and_own_history(self):
        self.client.force_login(self.user)
        before = (
            QuyenRaVao.objects.count(),
            LichSuRaVao.objects.count(),
            self.effects(),
        )
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["tong_quyen"], 1)
        self.assertEqual(response.context["quyen_hieu_luc"], 1)
        self.assertEqual(response.context["tong_lich_su"], 1)
        self.assertNotContains(response, "OWN-EVENT")
        self.assertEqual([event.pk for event in response.context["lich_su"]], [self.own_history.pk])
        self.assertNotContains(response, "COMPANION-EVENT")
        self.assertNotContains(response, "PRIVATE COMPANION")
        self.assertNotContains(response, "FOREIGN-EVENT-SECRET")
        self.assertNotContains(response, "PRIVATE-PIN-1234")
        after = (
            QuyenRaVao.objects.count(),
            LichSuRaVao.objects.count(),
            self.effects(),
        )
        self.assertEqual(before, after)

    def test_foreign_room_filter_discloses_no_foreign_row_or_label(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"phong": self.foreign_room.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["danh_sach_quyen"], [])
        self.assertEqual(response.context["page_obj"].paginator.count, 0)
        self.assertNotContains(response, "Foreign Facility")
        self.assertNotContains(response, "PRIVATE-OTHER")
        self.assertNotContains(response, "FOREIGN-EVENT-SECRET")

    def test_history_filters_preserve_owner_scope_and_query_string(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {
            "loai": "vao",
            "nguon": "camera",
            "tu_ngay": self.today.isoformat(),
            "den_ngay": self.today.isoformat(),
            "trang_thai": "hoat_dong",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].paginator.count, 1)
        self.assertNotContains(response, "OWN-EVENT")
        self.assertEqual([event.pk for event in response.context["lich_su"]], [self.own_history.pk])
        self.assertNotIn("page=", response.context["query_string"])
        self.assertIn("nguon=camera", response.context["query_string"])

    def test_revoked_right_remains_visible_but_is_not_reported_as_effective(self):
        revoked = QuyenRaVao.objects.create(
            phong=self.room,
            nguoi_thue=self.tenant,
            hop_dong=self.own_contract,
            nguon_cap="thu_cong",
            loai_quyen="chu_phong",
            trang_thai="bi_thu_hoi",
            ngay_bat_dau=self.today - timedelta(days=30),
            ngay_ket_thuc=self.today - timedelta(days=1),
        )
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"trang_thai": "bi_thu_hoi"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item.pk for item in response.context["danh_sach_quyen"]], [revoked.pk])
        self.assertFalse(
            response.context["danh_sach_quyen"][0].danh_gia_hieu_luc.du_dieu_kien
        )
        self.assertContains(response, "Bị thu hồi")
        self.assertContains(response, "Không có hiệu lực hiện tại")
        self.assertEqual(response.context["tong_lich_su"], 1)

    def test_history_is_paginated_twenty_per_page(self):
        for index in range(21):
            LichSuRaVao.objects.create(
                quyen_ra_vao=self.own_right,
                phong=self.room,
                nguoi_thue=self.tenant,
                loai_su_kien="ra",
                nguon="thu_cong",
                ket_qua="cho_phep",
                thoi_diem=timezone.now() - timedelta(minutes=index + 1),
                ghi_chu=f"PAGE-EVENT-{index:02d}",
            )
        self.client.force_login(self.user)
        first = self.client.get(self.url)
        second = self.client.get(self.url, {"page": 2})
        self.assertEqual(first.context["page_obj"].paginator.per_page, 20)
        self.assertEqual(first.context["page_obj"].paginator.count, 22)
        self.assertEqual(len(first.context["lich_su"]), 20)
        self.assertEqual(second.context["page_obj"].number, 2)
        self.assertEqual(len(second.context["lich_su"]), 2)

    def test_history_filter_labels_and_rooms_follow_own_history(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertNotContains(response, 'id="access-room"')
        self.assertNotContains(response, 'name="trang_thai"')
        for label in ('Loại lượt', 'Trạng thái lượt', 'Cách ghi nhận', 'Lọc kết quả', 'Xóa bộ lọc'):
            self.assertContains(response, label)
        for label in ('Tất cả phòng của tôi', 'Nguồn ghi nhận', 'Áp dụng bộ lọc', 'Đặt lại'):
            self.assertNotContains(response, label)
        self.assertContains(response, 'ndt-f5-button--secondary" href="' + self.url + '">Xóa bộ lọc</a>')
        other_room = Phong.objects.create(co_so=self.foreign_facility, so_phong='OWN-SECOND', gia_thue=Decimal('2500000'), dien_tich=24, so_nguoi_toi_da=2)
        LichSuRaVao.objects.create(phong=other_room, nguoi_thue=self.tenant, loai_su_kien='ra', nguon='ma_pin', ket_qua='tu_choi', thoi_diem=timezone.now())
        response = self.client.get(self.url, {'phong': other_room.pk, 'nguon': 'ma_pin', 'ket_qua': 'tu_choi'})
        self.assertContains(response, 'id="access-room"')
        self.assertContains(response, 'Tất cả phòng')
        self.assertContains(response, 'OWN-SECOND')
        self.assertEqual(response.context['page_obj'].paginator.count, 1)
        self.assertNotContains(response, 'OWN-EVENT')
        self.assertEqual(self.client.get(self.url).context['page_obj'].paginator.count, 2)

    def test_date_filter_and_pagination_query(self):
        self.client.force_login(self.user)
        for index in range(21):
            LichSuRaVao.objects.create(phong=self.room, nguoi_thue=self.tenant, loai_su_kien='vao', nguon='camera', ket_qua='cho_phep', thoi_diem=timezone.now())
        response = self.client.get(self.url, {'loai': 'vao', 'tu_ngay': self.today.isoformat()})
        self.assertEqual(response.context['page_obj'].paginator.count, 22)
        self.assertContains(response, 'loai=vao')
        self.assertContains(response, 'tu_ngay=' + self.today.isoformat())
        excluded = self.client.get(self.url, {'den_ngay': (self.today - timedelta(days=1)).isoformat()})
        self.assertContains(excluded, 'Không tìm thấy lượt ra vào phù hợp')

    def test_multiple_current_rights_are_not_lost_or_repeated_in_other_rights(self):
        second = QuyenRaVao.objects.create(phong=self.room, nguoi_thue=self.tenant, hop_dong=self.own_contract, nguon_cap='thu_cong', loai_quyen='chu_phong', trang_thai='hoat_dong', ngay_bat_dau=self.today, ngay_ket_thuc=self.today + timedelta(days=60))
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual({right.pk for right in response.context['tenant_smart']['effective_rights']}, {self.own_right.pk, second.pk})
        self.assertEqual(response.context['quyen_khac'], [])
        self.assertNotContains(response, 'Các quyền ra vào khác')

    def test_invalid_filter_values_are_normalized_without_broadening_scope(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {
            "phong": "not-an-id",
            "loai": "unknown",
            "nguon": "unknown",
            "trang_thai": "unknown",
            "tu_ngay": "not-a-date",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["phong_filter"], "")
        self.assertEqual(response.context["loai_filter"], "")
        self.assertEqual(response.context["nguon_filter"], "")
        self.assertEqual(response.context["trang_thai_filter"], "")
        self.assertEqual(response.context["tu_ngay_filter"], "")
        self.assertNotContains(response, "FOREIGN-EVENT-SECRET")

    def test_authenticated_account_without_tenant_record_gets_404(self):
        account = User.objects.create_user("tenant-without-profile")
        self.client.force_login(account)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_existing_admin_access_routes_still_render_for_admin(self):
        self.client.force_login(self.admin)
        for route_name in ("quan_ly_quyen_ra_vao", "quan_ly_lich_su_ra_vao"):
            with self.subTest(route=route_name):
                self.assertEqual(self.client.get(reverse(route_name)).status_code, 200)
