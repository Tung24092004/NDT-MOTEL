"""Approval provisioning regressions; writes require the isolated test database."""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.dich_vu.cap_tai_khoan_nguoi_o_cung import prepare_account_for_residency
from core.dich_vu.phan_giai_danh_tinh_cu_dan import resolve_verified_resident_identity
from core.dich_vu.yeu_cau_nguoi_o_cung import approve_request
from core.models import (
    BaoVeLuuTruHienTai,
    CapTaiKhoanNguoiOCung,
    DanhTinhNguoiOCung,
    LienKetDanhTinhDaXacMinh,
    NguoiOCungPhong,
    PhuLucHopDong,
    ThongBao,
    YeuCauNguoiOCung,
    YeuCauOChung,
)


APPROVAL_PROVISIONING = "core.dich_vu.yeu_cau_nguoi_o_cung.prepare_account_for_residency"


class CotenantAccountProvisioningTests(BusinessFixture):
    def request_obj(self, *, contract=None, key="account-prepare", cccd="000000008701", **values):
        defaults = {
            "hop_dong": contract or self.contract(),
            "nguoi_yeu_cau": self.tenant,
            "ho_ten": "Đặng Văn An",
            "cccd": cccd,
            "ngay_vao": self.today,
            "ma_idempotency": key,
        }
        defaults.update(values)
        if defaults.get("trang_thai") in {"da_duyet", "tu_choi", "da_huy"}:
            defaults.setdefault("ngay_xu_ly", timezone.now())
            defaults.setdefault("nguoi_xu_ly", self.admin)
        return YeuCauNguoiOCung.objects.create(**defaults)

    def approve(self, request):
        approved, changed = approve_request(
            request_id=request.pk, actor=self.admin, expected_revision=request.revision,
        )
        self.assertTrue(changed)
        return approved

    def domain_counts(self):
        return tuple(model.objects.count() for model in (
            User, DanhTinhNguoiOCung, LienKetDanhTinhDaXacMinh,
            CapTaiKhoanNguoiOCung, NguoiOCungPhong, BaoVeLuuTruHienTai,
            PhuLucHopDong, ThongBao,
        ))

    def assert_pending_unchanged(self, request):
        request.refresh_from_db()
        self.assertEqual(
            (request.trang_thai, request.revision, request.identity_id, request.residency_id),
            ("cho_xac_minh", 1, None, None),
        )

    def linked_user(self, request, *, active=True, username="already-linked"):
        identity = DanhTinhNguoiOCung.objects.create(cccd=request.cccd)
        user = User.objects.create_user(username, password="existing-test-password", is_active=active)
        link = LienKetDanhTinhDaXacMinh.objects.create(
            user=user, danh_tinh=identity, verified_at=timezone.now(), verified_by=self.admin,
            active_user_key=user.pk, active_identity_key=identity.pk,
        )
        return user, link

    def test_approval_prepares_one_inactive_account_before_terminal_approval(self):
        request = self.request_obj()
        before_users = User.objects.count()

        def prepare_before_terminal(*, residency, actor):
            request.refresh_from_db()
            self.assertEqual((request.trang_thai, request.revision), ("cho_xac_minh", 1))
            self.assertEqual(residency.cccd, request.cccd)
            return prepare_account_for_residency(residency=residency, actor=actor)

        with patch(APPROVAL_PROVISIONING, side_effect=prepare_before_terminal) as provisioning:
            approved = self.approve(request)
        provisioning.assert_called_once()
        prepared = CapTaiKhoanNguoiOCung.objects.get(residency_id=approved.residency_id)
        self.assertEqual(User.objects.count(), before_users + 1)
        self.assertEqual(CapTaiKhoanNguoiOCung.objects.count(), 1)
        self.assertEqual(LienKetDanhTinhDaXacMinh.objects.count(), 1)
        self.assertEqual(prepared.user_id, prepared.identity_link.user_id)
        self.assertEqual(prepared.identity_link.danh_tinh_id, approved.identity_id)
        self.assertEqual(prepared.identity_link.active_identity_key, approved.identity_id)
        self.assertEqual(prepared.identity_link.active_user_key, prepared.user_id)
        self.assertEqual(prepared.prepared_by_id, self.admin.pk)
        self.assertIsNotNone(prepared.prepared_at)
        self.assertIsNone(prepared.handed_off_by_id)
        self.assertIsNone(prepared.handed_off_at)
        self.assertFalse(prepared.user.is_active)
        self.assertFalse(prepared.user.is_staff)
        self.assertFalse(prepared.user.is_superuser)
        self.assertFalse(prepared.user.has_usable_password())
        self.assertFalse(prepared.user.groups.exists())
        self.assertFalse(prepared.user.user_permissions.exists())
        self.assertIsNone(authenticate(username=prepared.user.username, password="not-issued"))
        self.assertEqual(resolve_verified_resident_identity(prepared.user).ma, "inactive_account")
        self.assertRegex(prepared.user.username, r"^[a-z0-9_]+$")
        self.assertLessEqual(len(prepared.user.username), 23)
        forbidden = {"password", "initial_password", "token", "token_hash", "secret"}
        self.assertTrue(forbidden.isdisjoint(field.name for field in prepared._meta.fields))

    def test_existing_active_and_inactive_users_and_links_are_unchanged(self):
        contract = self.contract()
        for index, active in enumerate((True, False)):
            with self.subTest(active=active):
                request = self.request_obj(
                    contract=contract, key=f"existing-{index}", cccd=f"00000000871{index}",
                )
                user, link = self.linked_user(request, active=active, username=f"existing-{index}")
                before_user = User.objects.filter(pk=user.pk).values().get()
                before_link = LienKetDanhTinhDaXacMinh.objects.filter(pk=link.pk).values().get()
                before_users = User.objects.count()
                approved = self.approve(request)
                self.assertEqual(approved.identity_id, link.danh_tinh_id)
                self.assertEqual(User.objects.count(), before_users)
                self.assertEqual(User.objects.filter(pk=user.pk).values().get(), before_user)
                self.assertEqual(
                    LienKetDanhTinhDaXacMinh.objects.filter(pk=link.pk).values().get(), before_link,
                )
                self.assertFalse(CapTaiKhoanNguoiOCung.objects.exists())

    def test_existing_applicant_source_keeps_its_user_without_provisioning(self):
        request = self.request_obj()
        applicant = User.objects.create_user("source-applicant", is_active=False)
        YeuCauOChung.objects.create(
            nguoi_nop=applicant, hop_dong_muc_tieu=request.hop_dong,
            nguoi_thue_chinh=self.tenant, yeu_cau_chuan=request,
            trang_thai="da_chuyen_admin", nguoi_quyet_dinh=self.user,
            ngay_quyet_dinh=timezone.now(), ma_idempotency="account-source",
        )
        before_user = User.objects.filter(pk=applicant.pk).values().get()
        before_users = User.objects.count()
        approved = self.approve(request)
        link = LienKetDanhTinhDaXacMinh.objects.get(danh_tinh_id=approved.identity_id)
        self.assertEqual(link.user_id, applicant.pk)
        self.assertEqual(User.objects.count(), before_users)
        self.assertEqual(User.objects.filter(pk=applicant.pk).values().get(), before_user)
        self.assertFalse(CapTaiKhoanNguoiOCung.objects.exists())

    def test_repeated_approval_and_service_retry_do_not_duplicate_preparation(self):
        request = self.request_obj()
        approved = self.approve(request)
        prepared = CapTaiKhoanNguoiOCung.objects.get(residency_id=approved.residency_id)
        before = self.domain_counts()
        before_prepared = CapTaiKhoanNguoiOCung.objects.filter(pk=prepared.pk).values().get()
        with patch(APPROVAL_PROVISIONING) as provisioning:
            _, changed = approve_request(request_id=request.pk, actor=self.admin, expected_revision=1)
        self.assertFalse(changed)
        provisioning.assert_not_called()
        with transaction.atomic():
            retried = prepare_account_for_residency(residency=approved.residency, actor=self.admin)
        self.assertEqual(retried.pk, prepared.pk)
        self.assertEqual(self.domain_counts(), before)
        self.assertEqual(
            CapTaiKhoanNguoiOCung.objects.filter(pk=prepared.pk).values().get(), before_prepared,
        )

    def test_username_collision_uses_unique_constraint_and_keeps_transaction_usable(self):
        contract = self.contract()
        first = self.approve(self.request_obj(contract=contract))
        first_user = CapTaiKhoanNguoiOCung.objects.get(residency_id=first.residency_id).user
        second_request = self.request_obj(
            contract=contract, key="same-readable-name", cccd="000000008702",
        )
        attempts = []
        original_save = User.save

        def record_save(user, *args, **kwargs):
            if user.pk is None:
                attempts.append(user.username)
            return original_save(user, *args, **kwargs)

        with patch.object(User, "save", autospec=True, side_effect=record_save):
            second = self.approve(second_request)
        second_user = CapTaiKhoanNguoiOCung.objects.get(residency_id=second.residency_id).user
        self.assertIn(first_user.username, attempts)
        self.assertGreaterEqual(len(attempts), 2)
        self.assertNotEqual(first_user.username, second_user.username)
        self.assertRegex(second_user.username, r"^[a-z0-9_]+$")
        self.assertLessEqual(len(second_user.username), 23)
        self.assertEqual(User.objects.filter(username=second_user.username).count(), 1)
        self.assertEqual(CapTaiKhoanNguoiOCung.objects.count(), 2)

    def test_stale_supplement_rejected_and_capacity_gates_never_provision(self):
        request = self.request_obj()
        before = self.domain_counts()
        with patch(APPROVAL_PROVISIONING) as provisioning:
            _, changed = approve_request(request_id=request.pk, actor=self.admin, expected_revision=9)
            self.assertFalse(changed)
            for state in ("cho_bo_sung", "tu_choi"):
                other = self.request_obj(
                    contract=request.hop_dong, key=state,
                    cccd="000000008720", trang_thai=state,
                )
                _, changed = approve_request(request_id=other.pk, actor=self.admin, expected_revision=1)
                self.assertFalse(changed)
            self.room.so_nguoi_toi_da = 1
            self.room.save(update_fields=["so_nguoi_toi_da", "ngay_cap_nhat"])
            with self.assertRaises(ValidationError):
                self.approve(request)
        provisioning.assert_not_called()
        self.assert_pending_unchanged(request)
        self.assertEqual(self.domain_counts(), before)

    def test_provisioning_failure_after_inserts_rolls_back_the_entire_approval(self):
        request = self.request_obj()
        before = self.domain_counts()
        created = {}

        def fail_after_preparing(*, residency, actor):
            prepared = prepare_account_for_residency(residency=residency, actor=actor)
            created.update(user=prepared.user_id, link=prepared.identity_link_id, prepared=prepared.pk)
            self.assertTrue(CapTaiKhoanNguoiOCung.objects.filter(pk=prepared.pk).exists())
            raise RuntimeError("provisioning failed after inserts")

        with patch(APPROVAL_PROVISIONING, side_effect=fail_after_preparing):
            with self.assertRaisesRegex(RuntimeError, "after inserts"):
                self.approve(request)
        self.assertTrue(created)
        self.assert_pending_unchanged(request)
        self.assertEqual(self.domain_counts(), before)
        self.assertFalse(User.objects.filter(pk=created["user"]).exists())
        self.assertFalse(LienKetDanhTinhDaXacMinh.objects.filter(pk=created["link"]).exists())
        self.assertFalse(CapTaiKhoanNguoiOCung.objects.filter(pk=created["prepared"]).exists())

    def test_later_appendix_failure_also_rolls_back_prepared_account_and_link(self):
        request = self.request_obj()
        before = self.domain_counts()

        def fail_appendix(**kwargs):
            self.assertEqual(CapTaiKhoanNguoiOCung.objects.count(), 1)
            raise RuntimeError("appendix failed after preparation")

        with patch("core.dich_vu.yeu_cau_nguoi_o_cung.ghi_nhan_thay_doi_cu_tru", side_effect=fail_appendix):
            with self.assertRaisesRegex(RuntimeError, "after preparation"):
                self.approve(request)
        self.assert_pending_unchanged(request)
        self.assertEqual(self.domain_counts(), before)

    def test_service_rejects_provisioning_whose_link_belongs_to_another_identity(self):
        approved = self.approve(self.request_obj())
        prepared = CapTaiKhoanNguoiOCung.objects.get(residency_id=approved.residency_id)
        other_identity = DanhTinhNguoiOCung.objects.create(cccd="000000008730")
        LienKetDanhTinhDaXacMinh.objects.filter(pk=prepared.identity_link_id).update(
            danh_tinh=other_identity, active_identity_key=other_identity.pk,
        )
        before = self.domain_counts()
        with transaction.atomic():
            with self.assertRaises(ValidationError):
                prepare_account_for_residency(residency=approved.residency, actor=self.admin)
        self.assertEqual(self.domain_counts(), before)

    def test_service_rejects_provisioning_whose_user_does_not_match_its_link(self):
        approved = self.approve(self.request_obj())
        prepared = CapTaiKhoanNguoiOCung.objects.get(residency_id=approved.residency_id)
        CapTaiKhoanNguoiOCung.objects.filter(pk=prepared.pk).update(user=self.other_user)
        before = self.domain_counts()
        with transaction.atomic():
            with self.assertRaises(ValidationError):
                prepare_account_for_residency(residency=approved.residency, actor=self.admin)
        self.assertEqual(self.domain_counts(), before)

    def test_handoff_null_pair_and_timestamp_constraints_are_enforced_by_database(self):
        approved = self.approve(self.request_obj())
        prepared = CapTaiKhoanNguoiOCung.objects.get(residency_id=approved.residency_id)
        invalid_values = (
            {"handed_off_by": self.admin, "handed_off_at": None},
            {"handed_off_by": None, "handed_off_at": prepared.prepared_at},
            {"handed_off_by": self.admin, "handed_off_at": prepared.prepared_at - timedelta(seconds=1)},
        )
        for values in invalid_values:
            with self.subTest(fields=tuple(values)):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        CapTaiKhoanNguoiOCung.objects.filter(pk=prepared.pk).update(**values)
        prepared.refresh_from_db()
        self.assertIsNone(prepared.handed_off_by_id)
        self.assertIsNone(prepared.handed_off_at)
        CapTaiKhoanNguoiOCung.objects.filter(pk=prepared.pk).update(
            handed_off_by=self.admin, handed_off_at=prepared.prepared_at,
        )
        prepared.refresh_from_db()
        self.assertEqual(prepared.handed_off_by_id, self.admin.pk)
        self.assertEqual(prepared.handed_off_at, prepared.prepared_at)
