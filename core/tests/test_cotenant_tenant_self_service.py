from unittest.mock import patch
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.http import HttpResponseForbidden
from django.http import Http404
from django.test import Client, RequestFactory
from django.test import override_settings
from django.urls import reverse

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.dich_vu.yeu_cau_nguoi_o_cung import reject_request, request_supplement
from core.models import DanhTinhNguoiOCung, NguoiOCungPhong, NguoiThue, PhuLucHopDong, YeuCauNguoiOCung
from core.views_hop_dong import tao_yeu_cau_nguoi_o_cung_cua_toi


def csrf_failure_for_cotenant_test(request, reason=""):
    return HttpResponseForbidden("csrf rejected")


class CoTenantTenantSelfServiceTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()
        self.detail_url = reverse("chi_tiet_hop_dong_cua_toi", args=[self.contract_obj.pk])
        self.workspace_url = reverse("nguoi_o_cung_cua_toi")
        self.create_url = reverse("tao_yeu_cau_nguoi_o_cung_cua_toi", args=[self.contract_obj.pk])
        self.client.force_login(self.user)

    def payload(self, key="tenant-ui-key", **extra):
        data = {
            "idempotency_key": key, "ho_ten": "Tenant Candidate",
            "cccd": "000000001111", "ngay_vao": self.today.isoformat(),
            "ngay_sinh": "", "gioi_tinh": "", "so_dien_thoai": "", "quan_he": "Ban be",
        }
        data.update(extra)
        return data

    def request_obj(self, state="cho_xac_minh", revision=1):
        return YeuCauNguoiOCung.objects.create(
            hop_dong=self.contract_obj, nguoi_yeu_cau=self.tenant,
            ho_ten="Existing Candidate", cccd="000000001112", ngay_vao=self.today,
            ma_idempotency=f"manual-{state}-{revision}", trang_thai=state,
            revision=revision,
        )

    def test_workspace_shows_canonical_request_actions(self):
        pending = self.request_obj()
        supplement = self.request_obj("cho_bo_sung", 2)
        source = Path(settings.BASE_DIR, "templates/core/tenant_nguoi_o_cung.html").read_text(encoding="utf-8")
        self.assertIn("Thêm người ở cùng", source)
        self.assertIn("gui_lai_yeu_cau_nguoi_o_cung_cua_toi", source)
        self.assertIn("huy_yeu_cau_nguoi_o_cung_cua_toi", source)
        self.assertIn("ndt-f5-panel", source)

    def test_workspace_separates_current_and_departed_residencies(self):
        current_identity = DanhTinhNguoiOCung.objects.create(cccd="000000001222")
        NguoiOCungPhong.objects.create(
            hop_dong=self.contract_obj, identity=current_identity, ho_ten="Current Resident",
            cccd=current_identity.cccd, ngay_vao=self.today, trang_thai="dang_o",
            da_xac_minh_boi_admin=True,
        )
        departed_identity = DanhTinhNguoiOCung.objects.create(cccd="000000001223")
        NguoiOCungPhong.objects.create(
            hop_dong=self.contract_obj, identity=departed_identity, ho_ten="Departed Resident",
            cccd=departed_identity.cccd, ngay_vao=self.today, ngay_ra=self.today,
            trang_thai="da_roi", da_xac_minh_boi_admin=True,
        )
        response = self.client.get(self.workspace_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/tenant_nguoi_o_cung.html")
        self.assertEqual([item.ho_ten for item in response.context["nguoi_o_cung_hien_tai"]], ["Current Resident"])
        self.assertEqual([item.ho_ten for item in response.context["nguoi_o_cung_da_roi"]], ["Departed Resident"])
        self.assertEqual(response.context["so_nguoi_dang_luu_tru"], 2)
        self.assertEqual(response.context["so_cho_con_lai"], self.room.so_nguoi_toi_da - 2)

    def test_workspace_hides_empty_history_and_shows_capacity_notice(self):
        self.room.so_nguoi_toi_da = 1
        self.room.save(update_fields=["so_nguoi_toi_da"])
        response = self.client.get(self.workspace_url)
        self.assertContains(response, "Phòng hiện đã đủ sức chứa.")
        self.assertNotContains(response, "Lịch sử cư trú")
        self.assertNotContains(response, "Lịch sử yêu cầu")
        self.assertNotContains(response, '<details class="cotenant-add"')

    def test_create_is_prg_idempotent_and_never_creates_residency_before_approval(self):
        response = self.client.post(self.create_url, self.payload())
        self.assertEqual((response.status_code, response["Location"]), (302, self.workspace_url))
        request = YeuCauNguoiOCung.objects.get()
        self.assertEqual(request.trang_thai, "cho_xac_minh")
        self.assertEqual(request.nguoi_yeu_cau_id, self.tenant.pk)
        self.assertFalse(NguoiOCungPhong.objects.exists())
        self.assertFalse(PhuLucHopDong.objects.exists())
        self.client.post(self.create_url, self.payload())
        self.assertEqual(YeuCauNguoiOCung.objects.count(), 1)

    def test_invalid_form_is_prg_and_creates_nothing(self):
        response = self.client.post(self.create_url, self.payload(cccd=""))
        self.assertEqual((response.status_code, response["Location"]), (302, f"{self.workspace_url}?add=1"))
        self.assertFalse(YeuCauNguoiOCung.objects.exists())

    def test_csrf_and_other_tenant_are_blocked(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        with override_settings(CSRF_FAILURE_VIEW="core.tests.test_cotenant_tenant_self_service.csrf_failure_for_cotenant_test"):
            self.assertEqual(csrf_client.post(self.create_url, self.payload()).status_code, 403)
        other_contract = self.contract(tenant=self.other)
        self.client.force_login(self.other_user)
        denied_request = RequestFactory().post(self.create_url, self.payload())
        denied_request.user = self.other_user
        with self.assertRaises(Http404):
            tao_yeu_cau_nguoi_o_cung_cua_toi(denied_request, self.contract_obj.pk)
        self.assertEqual(self.client.post(reverse("tao_yeu_cau_nguoi_o_cung_cua_toi", args=[other_contract.pk]), self.payload(key="other-owner")).status_code, 302)

    def test_cancel_and_stale_revision_have_expected_zero_write_behavior(self):
        request = self.request_obj()
        cancel_url = reverse("huy_yeu_cau_nguoi_o_cung_cua_toi", args=[request.pk])
        response = self.client.post(cancel_url, {"expected_revision": 1})
        self.assertEqual((response.status_code, response["Location"]), (302, self.workspace_url))
        request.refresh_from_db()
        self.assertEqual((request.trang_thai, request.revision), ("da_huy", 2))
        before = (request.trang_thai, request.revision)
        self.client.post(cancel_url, {"expected_revision": 1})
        request.refresh_from_db()
        self.assertEqual((request.trang_thai, request.revision), before)

    def test_supplement_edits_are_persisted_only_through_resubmit_service(self):
        request = self.request_obj()
        request_supplement(request_id=request.pk, actor=self.admin, expected_revision=1, reason="Bo sung CCCD")
        request.refresh_from_db()
        resubmit_url = reverse("gui_lai_yeu_cau_nguoi_o_cung_cua_toi", args=[request.pk])
        response = self.client.post(resubmit_url, self.payload(
            key="ignored", ho_ten="Corrected Candidate", cccd="000000001113", expected_revision=request.revision,
        ))
        self.assertEqual((response.status_code, response["Location"]), (302, self.workspace_url))
        request.refresh_from_db()
        self.assertEqual((request.trang_thai, request.ho_ten, request.cccd), ("cho_xac_minh", "Corrected Candidate", "000000001113"))
        self.assertFalse(NguoiOCungPhong.objects.exists())
        self.assertFalse(PhuLucHopDong.objects.exists())

    def test_terminal_request_is_read_only_and_rejected_can_create_new_request(self):
        request = self.request_obj()
        reject_request(request_id=request.pk, actor=self.admin, expected_revision=1, reason="Tu choi")
        request.refresh_from_db()
        resubmit_url = reverse("gui_lai_yeu_cau_nguoi_o_cung_cua_toi", args=[request.pk])
        self.client.post(resubmit_url, self.payload(expected_revision=request.revision))
        request.refresh_from_db()
        self.assertEqual(request.trang_thai, "tu_choi")
        self.client.post(self.create_url, self.payload(key="new-after-reject", cccd="000000001114"))
        self.assertEqual(YeuCauNguoiOCung.objects.count(), 2)

    def test_former_contract_and_service_failure_are_safe(self):
        self.contract_obj.trang_thai = "da_het_han"
        self.contract_obj.save(update_fields=["trang_thai", "ngay_cap_nhat"])
        self.client.post(self.create_url, self.payload())
        self.assertFalse(YeuCauNguoiOCung.objects.exists())
        self.contract_obj.trang_thai = "dang_hieu_luc"
        self.contract_obj.save(update_fields=["trang_thai", "ngay_cap_nhat"])
        with patch("core.views_hop_dong.create_request", side_effect=ValidationError("Domain rejected")):
            response = self.client.post(self.create_url, self.payload(key="service-error"))
        self.assertEqual((response.status_code, response["Location"]), (302, f"{self.workspace_url}?add=1"))
        self.assertFalse(YeuCauNguoiOCung.objects.exists())


class CoTenantLegacyCutoverTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()
        self.entry_url = reverse("nguoi_o_cung_cua_toi")
        self.client.force_login(self.user)

    def test_navigation_and_one_current_contract_render_the_dedicated_workspace(self):
        response = self.client.get(self.entry_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/tenant_nguoi_o_cung.html")
        navigation = Path(settings.BASE_DIR, "templates/core/base.html").read_text(encoding="utf-8")
        self.assertIn("nguoi_o_cung_cua_toi", navigation)
        self.assertNotIn("href=\"{% url 'yeu_cau_ghep_cua_toi' %}\"", navigation)
        canonical_detail = Path(settings.BASE_DIR, "templates/core/chi_tiet_hop_dong_cua_toi.html").read_text(encoding="utf-8")
        self.assertIn("nguoi_o_cung_cua_toi", canonical_detail)
        self.assertNotIn("tao_yeu_cau_nguoi_o_cung_cua_toi", canonical_detail)

    def test_no_current_contract_is_unavailable(self):
        self.contract_obj.trang_thai = "da_het_han"
        self.contract_obj.save(update_fields=["trang_thai", "ngay_cap_nhat"])
        response = self.client.get(self.entry_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/tenant_nguoi_o_cung_unavailable.html")
        self.assertFalse(response.context["ambiguous"])

    def test_multiple_current_contracts_fail_closed_as_ambiguous(self):
        self.contract()
        response = self.client.get(self.entry_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/tenant_nguoi_o_cung_unavailable.html")
        self.assertTrue(response.context["ambiguous"])

    def test_legacy_creation_endpoints_are_closed_without_writes(self):
        create_url = reverse("dang_ky_ghep_phong", args=[self.room.pk])
        toggle_url = reverse("bat_tat_cho_phep_ghep", args=[self.contract_obj.pk])
        before = YeuCauNguoiOCung.objects.count()
        legacy_before = self.contract_obj.cho_phep_ghep
        self.assertEqual(self.client.post(create_url).status_code, 302)
        self.assertEqual(self.client.post(toggle_url).status_code, 302)
        self.contract_obj.refresh_from_db()
        self.assertEqual(YeuCauNguoiOCung.objects.count(), before)
        self.assertEqual(self.contract_obj.cho_phep_ghep, legacy_before)

    def test_legacy_history_is_read_only_and_owner_scoped(self):
        legacy = self.sharing_request(self.contract_obj)
        history = self.client.get(reverse("yeu_cau_ghep_cua_toi"))
        self.assertEqual(history.status_code, 200)
        self.assertContains(history, legacy.ho_ten)
        detail = self.client.get(reverse("chi_tiet_yeu_cau_ghep", args=[legacy.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertNotContains(detail, "name=\"hanh_dong\"")
        self.assertNotContains(detail, "bat_tat_cho_phep_ghep")
        unrelated_user = User.objects.create_user("unrelated-tenant")
        NguoiThue.objects.create(
            tai_khoan=unrelated_user,
            ho_ten="Unrelated Tenant",
            so_dien_thoai="0900000003",
            cccd="000000000003",
        )
        self.client.force_login(unrelated_user)
        self.assertEqual(self.client.get(reverse("chi_tiet_yeu_cau_ghep", args=[legacy.pk])).status_code, 302)
