"""Focused handover tests; all writes require isolated test_ndt_motel."""

import threading
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.db import close_old_connections, connection
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.cap_tai_khoan_nguoi_o_cung import (
    AccountAlreadyHandedOff,
    handover_account_for_residency,
)
from core.dich_vu.yeu_cau_nguoi_o_cung import approve_request
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import (
    CapTaiKhoanNguoiOCung,
    CoSo,
    DanhTinhNguoiOCung,
    DatPhong,
    HopDong,
    LienKetDanhTinhDaXacMinh,
    NguoiOCungPhong,
    NguoiThue,
    Phong,
    YeuCauNguoiOCung,
)


def csrf_failure_for_handover_test(request, reason=""):
    from django.http import HttpResponseForbidden

    return HttpResponseForbidden("csrf rejected")


class CotenantAccountHandoverTests(BusinessFixture):
    def setUp(self):
        self.contract_obj = self.contract()
        self.client.force_login(self.user)

    def url(self, resident, contract=None):
        return reverse(
            "cap_tai_khoan_nguoi_o_cung",
            args=[(contract or self.contract_obj).pk, resident.pk],
        )

    def approved_residency(self, cccd="000000009101"):
        request = YeuCauNguoiOCung.objects.create(
            hop_dong=self.contract_obj,
            nguoi_yeu_cau=self.tenant,
            ho_ten="Handover Resident",
            cccd=cccd,
            ngay_vao=self.today,
            ma_idempotency="handover-" + cccd,
        )
        approved, changed = approve_request(
            request_id=request.pk,
            actor=self.admin,
            expected_revision=1,
        )
        self.assertTrue(changed)
        return approved.residency

    def legacy_approved_residency(self, cccd="000000009102", *, with_proof=True):
        identity = DanhTinhNguoiOCung.objects.create(cccd=cccd)
        resident = NguoiOCungPhong.objects.create(
            hop_dong=self.contract_obj,
            identity=identity,
            ho_ten="Legacy Approved Resident",
            cccd=cccd,
            ngay_vao=self.today,
            trang_thai="dang_o",
            da_xac_minh_boi_admin=True,
        )
        if with_proof:
            YeuCauNguoiOCung.objects.create(
                hop_dong=self.contract_obj,
                nguoi_yeu_cau=self.tenant,
                ho_ten=resident.ho_ten,
                cccd=cccd,
                ngay_vao=self.today,
                ma_idempotency="legacy-" + cccd,
                identity=identity,
                residency=resident,
                trang_thai="da_duyet",
                revision=2,
                nguoi_xu_ly=self.admin,
                ngay_xu_ly=timezone.now(),
            )
        return resident

    def test_prepared_handover_commits_and_returns_credentials_once(self):
        resident = self.approved_residency()
        prepared = CapTaiKhoanNguoiOCung.objects.get(residency=resident)
        response = self.client.post(self.url(resident))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(set(payload), {"ok", "username", "password"})
        self.assertTrue(payload["ok"])
        self.assertEqual(response["Cache-Control"], "no-store, max-age=0")
        self.assertEqual(response["Pragma"], "no-cache")
        prepared.refresh_from_db()
        prepared.user.refresh_from_db()
        self.assertEqual(prepared.handed_off_by_id, self.user.pk)
        self.assertIsNotNone(prepared.handed_off_at)
        self.assertTrue(prepared.user.is_active)
        self.assertTrue(prepared.user.check_password(payload["password"]))
        self.assertIsNotNone(
            authenticate(username=payload["username"], password=payload["password"])
        )
        password_hash = prepared.user.password

        repeated = self.client.post(self.url(resident))
        self.assertEqual(repeated.status_code, 409)
        self.assertEqual(repeated.json(), {"ok": False, "code": "already_handed_off"})
        self.assertNotIn("password", repeated.content.decode())
        prepared.user.refresh_from_db()
        self.assertEqual(prepared.user.password, password_hash)

    def test_lazy_provisioning_requires_real_admin_proof_and_keeps_audit_truthful(self):
        resident = self.legacy_approved_residency()
        self.admin.is_active = False
        self.admin.save(update_fields=["is_active"])
        response = self.client.post(self.url(resident))
        self.assertEqual(response.status_code, 200)
        prepared = CapTaiKhoanNguoiOCung.objects.select_related("identity_link").get(
            residency=resident,
        )
        self.assertEqual(prepared.prepared_by_id, self.user.pk)
        self.assertEqual(prepared.handed_off_by_id, self.user.pk)
        self.assertEqual(prepared.identity_link.verified_by_id, self.admin.pk)

        self.admin.is_active = True
        self.admin.save(update_fields=["is_active"])

        unproved = self.legacy_approved_residency(
            "000000009103",
            with_proof=False,
        )
        denied = self.client.post(self.url(unproved))
        self.assertEqual(denied.status_code, 409)
        self.assertEqual(denied.json(), {"ok": False, "code": "not_eligible"})
        self.assertFalse(CapTaiKhoanNguoiOCung.objects.filter(residency=unproved).exists())
        self.assertFalse(
            LienKetDanhTinhDaXacMinh.objects.filter(danh_tinh=unproved.identity).exists()
        )

    def test_existing_active_or_inactive_link_is_never_changed(self):
        for index, active in enumerate((True, False)):
            with self.subTest(active=active):
                resident = self.legacy_approved_residency(f"00000000911{index}")
                linked = User.objects.create_user(
                    username=f"existing-handover-{index}",
                    password="existing-password",
                    is_active=active,
                )
                link = LienKetDanhTinhDaXacMinh.objects.create(
                    user=linked,
                    danh_tinh=resident.identity,
                    verified_at=timezone.now(),
                    verified_by=self.admin,
                    active_user_key=linked.pk,
                    active_identity_key=resident.identity_id,
                )
                before_user = User.objects.filter(pk=linked.pk).values().get()
                before_link = LienKetDanhTinhDaXacMinh.objects.filter(pk=link.pk).values().get()
                response = self.client.post(self.url(resident))
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json(), {"ok": False, "code": "existing_account"})
                self.assertEqual(User.objects.filter(pk=linked.pk).values().get(), before_user)
                self.assertEqual(
                    LienKetDanhTinhDaXacMinh.objects.filter(pk=link.pk).values().get(),
                    before_link,
                )
                self.assertFalse(CapTaiKhoanNguoiOCung.objects.filter(residency=resident).exists())

    def test_idor_staff_and_ineligible_residency_are_blocked_without_mutation(self):
        resident = self.approved_residency()
        before = CapTaiKhoanNguoiOCung.objects.filter(residency=resident).values().get()
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.post(self.url(resident)).status_code, 404)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.url(resident)).status_code, 404)
        self.client.force_login(self.user)
        resident.trang_thai = "da_roi"
        resident.ngay_ra = self.today
        resident.save(update_fields=["trang_thai", "ngay_ra", "ngay_cap_nhat"])
        self.assertEqual(self.client.post(self.url(resident)).status_code, 409)
        self.assertEqual(
            CapTaiKhoanNguoiOCung.objects.filter(residency=resident).values().get(),
            before,
        )

    def test_endpoint_is_post_only_and_csrf_protected(self):
        resident = self.approved_residency()
        self.assertEqual(self.client.get(self.url(resident)).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        with override_settings(
            CSRF_FAILURE_VIEW=(
                "core.tests.test_cotenant_account_handover."
                "csrf_failure_for_handover_test"
            )
        ):
            self.assertEqual(csrf_client.post(self.url(resident)).status_code, 403)
        prepared = CapTaiKhoanNguoiOCung.objects.get(residency=resident)
        self.assertIsNone(prepared.handed_off_at)
        self.assertFalse(prepared.user.is_active)
        self.assertFalse(prepared.user.has_usable_password())

    def test_failure_after_password_change_rolls_back_entire_handover(self):
        resident = self.approved_residency()
        prepared = CapTaiKhoanNguoiOCung.objects.get(residency=resident)
        before_hash = prepared.user.password
        original_save = CapTaiKhoanNguoiOCung.save

        def fail_handoff(instance, *args, **kwargs):
            if "handed_off_at" in (kwargs.get("update_fields") or ()):
                raise RuntimeError("handover audit failed")
            return original_save(instance, *args, **kwargs)

        with patch.object(CapTaiKhoanNguoiOCung, "save", autospec=True, side_effect=fail_handoff):
            with self.assertRaisesRegex(RuntimeError, "audit failed"):
                self.client.post(self.url(resident))
        prepared.refresh_from_db()
        prepared.user.refresh_from_db()
        self.assertIsNone(prepared.handed_off_at)
        self.assertIsNone(prepared.handed_off_by_id)
        self.assertFalse(prepared.user.is_active)
        self.assertFalse(prepared.user.has_usable_password())
        self.assertEqual(prepared.user.password, before_hash)


class CotenantAccountHandoverRaceTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("These tests require isolated test_ndt_motel.")
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("handover-race-admin", is_staff=True)
        self.tenant_user = User.objects.create_user("handover-race-tenant")
        tenant = NguoiThue.objects.create(
            tai_khoan=self.tenant_user,
            ho_ten="Handover Race Tenant",
            cccd="000000009201",
            so_dien_thoai="0900009201",
        )
        facility = CoSo.objects.create(ten_co_so="Handover Race", dia_chi="Test", quan="Test")
        room = Phong.objects.create(
            co_so=facility,
            so_phong="HANDOVER-RACE",
            gia_thue=Decimal("2500000"),
            dien_tich=Decimal("20"),
            so_nguoi_toi_da=3,
        )
        booking = DatPhong.objects.create(
            nguoi_thue=tenant,
            phong=room,
            ngay_nhan_phong=self.today,
            ngay_tra_du_kien=self.today + timedelta(days=90),
            trang_thai="da_duyet",
        )
        self.contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="HANDOVER-RACE",
            ngay_bat_dau=self.today,
            ngay_ket_thuc=self.today + timedelta(days=90),
            tien_thue_thang=Decimal("2500000"),
            trang_thai="dang_hieu_luc",
        )
        request = YeuCauNguoiOCung.objects.create(
            hop_dong=self.contract,
            nguoi_yeu_cau=tenant,
            ho_ten="Handover Race Resident",
            cccd="000000009202",
            ngay_vao=self.today,
            ma_idempotency="handover-race",
        )
        approved, changed = approve_request(
            request_id=request.pk,
            actor=self.admin,
            expected_revision=1,
        )
        self.assertTrue(changed)
        self.resident_id = approved.residency_id

    def test_competing_handoffs_return_credentials_exactly_once(self):
        barrier = threading.Barrier(2, timeout=10)
        outcomes = []
        outcome_lock = threading.Lock()

        def handover():
            close_old_connections()
            try:
                barrier.wait()
                result = handover_account_for_residency(
                    contract_id=self.contract.pk,
                    residency_id=self.resident_id,
                    actor=User.objects.get(pk=self.tenant_user.pk),
                )
                outcome = ("success", bool(result.username), bool(result.password))
            except AccountAlreadyHandedOff:
                outcome = ("already", False, False)
            finally:
                close_old_connections()
            with outcome_lock:
                outcomes.append(outcome)

        workers = [threading.Thread(target=handover) for _index in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=15)
            self.assertFalse(worker.is_alive(), "handover race timed out")

        self.assertEqual(sorted(item[0] for item in outcomes), ["already", "success"])
        self.assertEqual(sum(item[2] for item in outcomes), 1)
        prepared = CapTaiKhoanNguoiOCung.objects.get(residency_id=self.resident_id)
        self.assertIsNotNone(prepared.handed_off_at)
        self.assertTrue(prepared.user.is_active)
