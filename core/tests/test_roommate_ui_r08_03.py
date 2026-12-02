"""Focused R08 UI/auth wiring against the canonical service path."""
from django.test import Client, RequestFactory
from django.urls import reverse

from core.dich_vu.phan_giai_danh_tinh_cu_dan import resolve_current_cotenant_residency
from core.dich_vu.luu_tru import du_dieu_kien_dang_ky_face_id
from core.dich_vu.yeu_cau_nguoi_o_cung import approve_request
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile, NguoiOCungPhong, QuyenRaVao, YeuCauNguoiOCung, YeuCauOChung
from core.quy_tac_nghiep_vu import eligible_permissions
from core.bo_xu_ly_bo_cuc import thong_bao_header
from core.views_smart_room import (
    _co_the_hoan_tat_dang_ky_face,
    _smart_room_hop_dong_hop_le_cua_face_profile,
)


class RoommateUiR0803Tests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()
        self.client = Client()

    def test_applicant_principal_admin_canonical_path_reaches_resident_area(self):
        self.client.force_login(self.other_user)
        response = self.client.post(reverse("gui_yeu_cau_o_chung", args=[self.contract_obj.pk]))
        self.assertEqual(response.status_code, 302)
        item = YeuCauOChung.objects.get()
        self.assertEqual(item.trang_thai, "cho_chu_phong")
        self.client.force_login(self.user)
        response = self.client.post(reverse("xu_ly_yeu_cau_o_chung", args=[item.pk]), {
            "action": "accept", "expected_revision": item.revision,
        })
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.trang_thai, "da_chuyen_admin")
        canonical = YeuCauNguoiOCung.objects.get(pk=item.yeu_cau_chuan_id)
        self.assertFalse(NguoiOCungPhong.objects.exists())
        approve_request(request_id=canonical.pk, actor=self.admin, expected_revision=canonical.revision)
        self.assertTrue(NguoiOCungPhong.objects.exists())
        self.assertTrue(resolve_current_cotenant_residency(self.other_user).thanh_cong)

        # Applicant retains a historical NguoiThue profile, but the current
        # role must now resolve from the approved co-tenant residency.
        self.client.force_login(self.other_user)
        layout_request = RequestFactory().get("/")
        layout_request.user = self.other_user
        layout = thong_bao_header(layout_request)
        self.assertTrue(layout["la_cu_dan_o_cung_da_xac_minh"])
        self.assertTrue(layout["la_cu_dan_o_cung_dang_luu_tru"])

        old_contract_entry = self.client.get(reverse("hop_dong_cua_toi"))
        self.assertRedirects(
            old_contract_entry,
            reverse("luu_tru_cua_toi"),
            fetch_redirect_response=False,
        )
        old_face_entry = self.client.get(reverse("tenant_smart_room_face_id"))
        self.assertRedirects(
            old_face_entry,
            reverse("resident_smart_room_face_id"),
            fetch_redirect_response=False,
        )

        resident_face_entry = self.client.get(reverse("resident_smart_room_face_id"))
        self.assertEqual(resident_face_entry.status_code, 302)
        profile = FaceProfile.objects.get(
            danh_tinh_nguoi_o_cung=resolve_current_cotenant_residency(
                self.other_user
            ).danh_tinh
        )
        current_contract = _smart_room_hop_dong_hop_le_cua_face_profile(profile)
        self.assertEqual(current_contract.pk, self.contract_obj.pk)
        face_condition = du_dieu_kien_dang_ky_face_id(profile, current_contract)
        self.assertTrue(
            _co_the_hoan_tat_dang_ky_face(face_condition, current_contract)
        )

        old_permission_entry = self.client.get(reverse("tenant_smart_room_permissions"))
        self.assertRedirects(
            old_permission_entry,
            reverse("resident_smart_room_permissions"),
            fetch_redirect_response=False,
        )
        residency = resolve_current_cotenant_residency(self.other_user).residency
        self.assertEqual(
            eligible_permissions(
                QuyenRaVao.objects.filter(nguoi_o_cung=residency)
            ).count(),
            1,
        )

    def test_principal_decline_is_isolated_and_legacy_admin_list_denies_tenant(self):
        self.client.force_login(self.other_user)
        self.client.post(reverse("gui_yeu_cau_o_chung", args=[self.contract_obj.pk]))
        item = YeuCauOChung.objects.get()
        self.client.force_login(self.user)
        self.client.post(reverse("xu_ly_yeu_cau_o_chung", args=[item.pk]), {
            "action": "decline", "expected_revision": item.revision, "reason": "Không phù hợp",
        })
        item.refresh_from_db()
        self.assertEqual(item.trang_thai, "tu_choi")
        self.assertFalse(YeuCauNguoiOCung.objects.exists())
        response = self.client.get(reverse("quan_ly_yeu_cau_ghep"), follow=False)
        self.assertRedirects(response, reverse("tai_khoan"), fetch_redirect_response=False)
