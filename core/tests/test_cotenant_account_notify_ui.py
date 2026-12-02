"""Focused notification and UI tests; writes require isolated test_ndt_motel."""

from pathlib import Path

from django.contrib.auth.models import User
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.yeu_cau_nguoi_o_cung import approve_request
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import (
    CapTaiKhoanNguoiOCung,
    DanhTinhNguoiOCung,
    LienKetDanhTinhDaXacMinh,
    NguoiOCungPhong,
    ThongBao,
    YeuCauNguoiOCung,
)


class CotenantAccountNotifyUITests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()
        self.client.force_login(self.user)

    def approve_resident(self, cccd="000000009301"):
        request = YeuCauNguoiOCung.objects.create(
            hop_dong=self.contract_obj,
            nguoi_yeu_cau=self.tenant,
            ho_ten="Notify UI Resident",
            cccd=cccd,
            ngay_vao=self.today,
            ma_idempotency="notify-ui-" + cccd,
        )
        approved, changed = approve_request(
            request_id=request.pk,
            actor=self.admin,
            expected_revision=request.revision,
        )
        self.assertTrue(changed)
        return approved, approved.residency

    def legacy_resident(self, cccd="000000009302", *, with_proof=False):
        identity = DanhTinhNguoiOCung.objects.create(cccd=cccd)
        resident = NguoiOCungPhong.objects.create(
            hop_dong=self.contract_obj,
            identity=identity,
            ho_ten="Legacy UI Resident",
            cccd=cccd,
            ngay_vao=self.today,
            trang_thai="dang_o",
            da_xac_minh_boi_admin=True,
        )
        if with_proof:
            YeuCauNguoiOCung.objects.create(
                hop_dong=self.contract_obj,
                nguoi_yeu_cau=self.tenant,
                identity=identity,
                residency=resident,
                ho_ten=resident.ho_ten,
                cccd=cccd,
                ngay_vao=self.today,
                ma_idempotency="notify-ui-legacy-" + cccd,
                trang_thai="da_duyet",
                revision=2,
                nguoi_xu_ly=self.admin,
                ngay_xu_ly=timezone.now(),
            )
        return resident

    def workspace(self):
        return self.client.get(reverse("nguoi_o_cung_cua_toi"))

    def test_isolated_database_migration_plan_is_empty(self):
        self.assertEqual(connection.settings_dict["NAME"], "test_ndt_motel")
        executor = MigrationExecutor(connection)
        self.assertEqual(
            executor.migration_plan(executor.loader.graph.leaf_nodes()),
            [],
        )

    def test_approval_notification_targets_exact_residency_anchor(self):
        request, resident = self.approve_resident()
        notice = ThongBao.objects.get(
            nguoi_thue=self.tenant,
            ma_tham_chieu=f"COTENANT_REQUEST:{request.pk}:APPROVED",
        )
        self.assertEqual(
            notice.url_lien_ket,
            f"/tai-khoan/nguoi-o-cung/#nguoi-o-cung-{resident.pk}",
        )

    def test_prepared_account_renders_direct_handover_on_anchored_card(self):
        _request, resident = self.approve_resident()
        response = self.workspace()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'id="nguoi-o-cung-{resident.pk}"')
        self.assertContains(response, "data-account-handover-form")
        self.assertContains(
            response,
            reverse(
                "cap_tai_khoan_nguoi_o_cung",
                args=[self.contract_obj.pk, resident.pk],
            ),
        )
        self.assertNotContains(
            response,
            reverse("tao_ma_xac_minh_danh_tinh", args=[resident.pk]),
        )

    def test_lazy_approved_residency_renders_handover_but_unproved_keeps_invitation(self):
        eligible = self.legacy_resident(with_proof=True)
        response = self.workspace()
        self.assertContains(response, f'id="nguoi-o-cung-{eligible.pk}"')
        self.assertContains(
            response,
            reverse(
                "cap_tai_khoan_nguoi_o_cung",
                args=[self.contract_obj.pk, eligible.pk],
            ),
        )

        eligible.trang_thai = "da_roi"
        eligible.ngay_ra = self.today
        eligible.save(update_fields=["trang_thai", "ngay_ra", "ngay_cap_nhat"])
        unproved = self.legacy_resident("000000009303")
        response = self.workspace()
        self.assertContains(response, f'id="nguoi-o-cung-{unproved.pk}"')
        self.assertNotContains(
            response,
            reverse(
                "cap_tai_khoan_nguoi_o_cung",
                args=[self.contract_obj.pk, unproved.pk],
            ),
        )
        self.assertContains(
            response,
            reverse("tao_ma_xac_minh_danh_tinh", args=[unproved.pk]),
        )

    def test_existing_link_never_renders_handover(self):
        resident = self.legacy_resident(with_proof=True)
        linked_user = User.objects.create_user(
            "notify-ui-existing",
            password="existing-test-password",
            is_active=False,
        )
        LienKetDanhTinhDaXacMinh.objects.create(
            user=linked_user,
            danh_tinh=resident.identity,
            verified_at=timezone.now(),
            verified_by=self.admin,
            active_user_key=linked_user.pk,
            active_identity_key=resident.identity_id,
        )
        response = self.workspace()
        self.assertNotContains(
            response,
            reverse(
                "cap_tai_khoan_nguoi_o_cung",
                args=[self.contract_obj.pk, resident.pk],
            ),
        )
        self.assertContains(response, "Đã có tài khoản")

    def test_success_is_not_rendered_again_after_reload(self):
        _request, resident = self.approve_resident()
        handover = self.client.post(
            reverse(
                "cap_tai_khoan_nguoi_o_cung",
                args=[self.contract_obj.pk, resident.pk],
            )
        )
        self.assertEqual(handover.status_code, 200)
        password = handover.json()["password"]

        response = self.workspace()
        self.assertNotContains(
            response,
            reverse(
                "cap_tai_khoan_nguoi_o_cung",
                args=[self.contract_obj.pk, resident.pk],
            ),
        )
        self.assertNotContains(response, password)
        self.assertContains(response, "Đã có tài khoản")

    def test_script_uses_text_content_without_browser_storage_or_console(self):
        self.approve_resident()
        template = Path("templates/core/tenant_nguoi_o_cung.html").read_text(
            encoding="utf-8"
        )
        handler = template.split(
            '.querySelectorAll("[data-account-handover-form]")', 1
        )[1].split(
            '.querySelectorAll("[data-account-link-form]")', 1
        )[0]
        self.assertIn("username.textContent = payload.username", handler)
        self.assertIn("password.textContent = payload.password", handler)
        self.assertNotIn("localStorage", handler)
        self.assertNotIn("sessionStorage", handler)
        self.assertNotIn("console.", handler)
        self.assertNotIn("username.innerHTML", handler)
        self.assertNotIn("password.innerHTML", handler)

