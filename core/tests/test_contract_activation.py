"""CONTRACT-02C activation boundary tests."""
import threading
from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import close_old_connections, connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from unittest import skipUnless

from core.dich_vu.hop_dong import create_draft_contract, respond_to_contract_review, send_contract_for_tenant_confirmation
from core.dich_vu.kich_hoat_hop_dong import activate_accepted_contract
from core.du_lieu_test.du_lieu_test_dat_phong import Phase5BookingFixture
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import CoSo, FaceProfile, HoaDon, HopDong, LichSuHopDong, NhatKyThaoTac, PhanHoiHopDong, PhienBanHopDong, Phong, QuyenRaVao, ThongBao
from core.dich_vu.luu_tru import queryset_hop_dong_luu_tru_hien_tai


class ContractActivationTests(Phase5BookingFixture):
    def accepted_contract(self):
        booking, payment = self.new_booking(people=1)
        payment.trang_thai = "da_xac_nhan"
        payment.so_tien_thuc_nhan = payment.so_tien
        payment.thoi_diem_admin_xac_nhan = timezone.now()
        payment.nguon_xac_nhan = "admin_manual"
        payment.thoi_diem_xac_nhan = payment.thoi_diem_admin_xac_nhan
        payment.thoi_diem_thuc_nhan = payment.thoi_diem_admin_xac_nhan
        payment.ma_giao_dich_ngan_hang_xac_nhan = f"ACTIVATION-TEST-{payment.pk}"
        payment.ma_giao_dich_ngan_hang_xac_nhan_chuan = f"ACTIVATION-TEST-{payment.pk}"
        payment.nguoi_xac_nhan = self.admin
        payment.save()
        contract, _ = create_draft_contract(actor=self.admin, booking_id=booking.pk)
        version, _ = send_contract_for_tenant_confirmation(actor=self.admin, contract_id=contract.pk)
        self.user.set_password("current-password")
        self.user.save(update_fields=["password"])
        with patch("core.dich_vu.kich_hoat_hop_dong.activate_accepted_contract") as auto_activate:
            respond_to_contract_review(actor=self.user, contract_id=contract.pk, version_id=version.pk,
                version_hash=version.ma_bam_sha256, action="chap_thuan", password="current-password")
            auto_activate.assert_called_once()
        contract.refresh_from_db()
        self.assertEqual(contract.trang_thai, "cho_kich_hoat")
        self.assertIsNone(contract.ngay_ky)
        return contract, version, booking, payment


    def test_tenant_acceptance_really_activates_contract(self):
        booking, payment = self.new_booking(people=1)

        payment.trang_thai = "da_xac_nhan"
        payment.so_tien_thuc_nhan = payment.so_tien
        payment.nguon_xac_nhan = "admin_manual"
        payment.thoi_diem_xac_nhan = timezone.now()
        payment.thoi_diem_admin_xac_nhan = payment.thoi_diem_xac_nhan
        payment.thoi_diem_thuc_nhan = payment.thoi_diem_xac_nhan
        payment.nguoi_xac_nhan = self.admin
        payment.ma_giao_dich_ngan_hang_xac_nhan = f"AUTO-ACTIVATE-{payment.pk}"
        payment.ma_giao_dich_ngan_hang_xac_nhan_chuan = f"AUTO-ACTIVATE-{payment.pk}"
        payment.save()

        contract, _ = create_draft_contract(
            actor=self.admin, booking_id=booking.pk
        )
        version, _ = send_contract_for_tenant_confirmation(
            actor=self.admin, contract_id=contract.pk
        )

        self.user.set_password("current-password")
        self.user.save(update_fields=["password"])

        before = (
            HoaDon.objects.count(),
            FaceProfile.objects.count(),
            QuyenRaVao.objects.count(),
        )

        respond_to_contract_review(
            actor=self.user,
            contract_id=contract.pk,
            version_id=version.pk,
            version_hash=version.ma_bam_sha256,
            action="chap_thuan",
            password="current-password",
        )

        contract.refresh_from_db()
        booking.refresh_from_db()
        self.room.refresh_from_db()

        self.assertIn(
            contract.trang_thai,
            ("dang_hieu_luc", "sap_het_han"),
        )
        self.assertIsNotNone(contract.ngay_ky)
        self.assertEqual(booking.trang_thai, "da_duyet")
        self.assertEqual(self.room.trang_thai, "dang_thue")

        self.assertEqual(
            LichSuHopDong.objects.filter(
                hop_dong=contract,
                hanh_dong="kich_hoat",
            ).count(),
            1,
        )

        self.assertEqual(
            (
                HoaDon.objects.count(),
                FaceProfile.objects.count(),
                QuyenRaVao.objects.count(),
            ),
            before,
        )


    def activate_url(self, contract):
        return reverse("kich_hoat_hop_dong", args=[contract.pk])

    def test_permissions_http_and_ui(self):
        contract, version, _, _ = self.accepted_contract()
        url = self.activate_url(contract)
        self.assertEqual(Client().post(url).status_code, 302)
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(self.client.get(url).status_code, 405)
        csrf = Client(enforce_csrf_checks=True); csrf.force_login(self.admin)
        self.assertEqual(csrf.post(url).status_code, 403)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("chi_tiet_hop_dong", args=[contract.pk]))
        self.assertContains(page, "Sẵn sàng kích hoạt hợp đồng")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'class="contract-next-action contract-next-action--ready"')
        self.assertContains(page, f'<form method="post" action="{url}">')
        self.assertContains(page, 'name="csrfmiddlewaretoken"')
        
        contract.refresh_from_db()
        version.refresh_from_db()
        self.assertEqual(contract.trang_thai, "cho_kich_hoat")
        self.assertIsNone(contract.ngay_ky)
        self.assertRegex(version.ma_bam_sha256, r"^[0-9a-f]{64}$")
        accepted_response = PhanHoiHopDong.objects.get(phien_ban=version)
        self.assertEqual(
            accepted_response.ma_bam_phien_ban,
            version.ma_bam_sha256,
        )
        self.assertFalse(
            LichSuHopDong.objects.filter(
                hop_dong=contract, hanh_dong="kich_hoat"
            ).exists()
        )
        self.assertContains(page, "Kích hoạt hợp đồng")

    def test_success_is_idempotent_and_has_only_contract_side_effects(self):
        contract, version, booking, _ = self.accepted_contract()
        self.client.force_login(self.admin)
        before = (QuyenRaVao.objects.count(), FaceProfile.objects.count(), HoaDon.objects.count())
        self.client.post(self.activate_url(contract))
        contract.refresh_from_db(); booking.refresh_from_db(); self.room.refresh_from_db()
        self.assertIn(contract.trang_thai, ("dang_hieu_luc", "sap_het_han"))
        self.assertIsNotNone(contract.ngay_ky)
        self.assertEqual(booking.trang_thai, "da_duyet")
        self.assertEqual(self.room.trang_thai, "dang_thue")
        self.assertEqual(LichSuHopDong.objects.filter(hop_dong=contract, hanh_dong="kich_hoat").count(), 1)
        self.assertEqual(NhatKyThaoTac.objects.filter(doi_tuong="HopDong", doi_tuong_id=contract.pk, hanh_dong="kich_hoat").count(), 1)
        self.assertEqual(ThongBao.objects.filter(ma_tham_chieu=f"CONTRACT:{contract.pk}:ACTIVATED").count(), 1)
        self.assertEqual((QuyenRaVao.objects.count(), FaceProfile.objects.count(), HoaDon.objects.count()), before)
        original = (version.du_lieu, version.ma_bam_sha256, PhanHoiHopDong.objects.get(phien_ban=version).ma_bam_phien_ban, contract.ngay_ky)
        self.client.post(self.activate_url(contract))
        contract.refresh_from_db(); version.refresh_from_db()
        self.assertEqual(contract.ngay_ky, original[3])
        self.assertEqual((version.du_lieu, version.ma_bam_sha256, PhanHoiHopDong.objects.get(phien_ban=version).ma_bam_phien_ban), original[:3])
        self.assertEqual(LichSuHopDong.objects.filter(hop_dong=contract, hanh_dong="kich_hoat").count(), 1)

    def test_rejects_review_proof_and_date_failures_without_mutation(self):
        contract, version, _, _ = self.accepted_contract()
        response = PhanHoiHopDong.objects.get(phien_ban=version)
        PhanHoiHopDong.objects.filter(pk=response.pk).update(ma_bam_phien_ban="0" * 64)
        with self.assertRaises(ValidationError): activate_accepted_contract(actor=self.admin, contract_id=contract.pk)
        contract.refresh_from_db(); self.assertEqual(contract.trang_thai, "cho_kich_hoat"); self.assertIsNone(contract.ngay_ky)
        PhanHoiHopDong.objects.filter(pk=response.pk).update(ma_bam_phien_ban=version.ma_bam_sha256)
        contract.ngay_bat_dau = timezone.localdate() + timedelta(days=1)
        contract.save(update_fields=["ngay_bat_dau", "ngay_cap_nhat"])
        with self.assertRaises(ValidationError): activate_accepted_contract(actor=self.admin, contract_id=contract.pk)
        contract.refresh_from_db(); self.assertEqual(contract.trang_thai, "cho_kich_hoat"); self.assertIsNone(contract.ngay_ky)

    def test_rejects_invalid_deposit_room_conflict_and_legacy_hole(self):
        contract, _, booking, payment = self.accepted_contract()
        fields = (
            "trang_thai", "so_tien_thuc_nhan",
            "nguon_xac_nhan", "thoi_diem_xac_nhan",
            "thoi_diem_admin_xac_nhan", "thoi_diem_thuc_nhan",
            "nguoi_xac_nhan_id", "active_slot",
            "ma_giao_dich_ngan_hang_xac_nhan",
            "ma_giao_dich_ngan_hang_xac_nhan_chuan",
        )
        original_payment = {field: getattr(payment, field) for field in fields}
        type(payment).objects.filter(pk=payment.pk).update(
            trang_thai="tu_choi",
            so_tien_thuc_nhan=None,
            nguon_xac_nhan="",
            thoi_diem_xac_nhan=None,
            thoi_diem_admin_xac_nhan=None,
            thoi_diem_thuc_nhan=None,
            nguoi_xac_nhan_id=None,
            active_slot=None,
            ma_giao_dich_ngan_hang_xac_nhan="",
            ma_giao_dich_ngan_hang_xac_nhan_chuan=None,
        )
        with self.assertRaises(ValidationError):
            activate_accepted_contract(actor=self.admin, contract_id=contract.pk)
        contract.refresh_from_db()
        self.assertEqual(contract.trang_thai, "cho_kich_hoat")
        self.assertIsNone(contract.ngay_ky)
        type(payment).objects.filter(pk=payment.pk).update(**original_payment)
        payment.refresh_from_db()
        other = self.contract(tenant=self.other)
        with self.assertRaises(ValidationError): activate_accepted_contract(actor=self.admin, contract_id=contract.pk)
        other.trang_thai = "da_huy"; other.save(update_fields=["trang_thai"])
        self.client.force_login(self.admin)
        self.client.post(reverse("xu_ly_hop_dong", args=[contract.pk]), {"hanh_dong": "kich_hoat"})
        contract.refresh_from_db(); booking.refresh_from_db()
        self.assertEqual(contract.trang_thai, "cho_kich_hoat")
        self.assertIsNone(contract.ngay_ky)
        self.assertEqual(booking.trang_thai, "cho_duyet")

    def test_rollback_after_downstream_failure(self):
        contract, _, booking, _ = self.accepted_contract()
        with patch("core.dich_vu.kich_hoat_hop_dong.Phong.dong_bo_trang_thai", side_effect=RuntimeError("forced")):
            with self.assertRaises(RuntimeError):
                activate_accepted_contract(actor=self.admin, contract_id=contract.pk)
        contract.refresh_from_db(); booking.refresh_from_db()
        self.assertEqual(contract.trang_thai, "cho_kich_hoat")
        self.assertIsNone(contract.ngay_ky)
        self.assertEqual(booking.trang_thai, "cho_duyet")
        self.assertFalse(LichSuHopDong.objects.filter(hop_dong=contract, hanh_dong="kich_hoat").exists())


class ContractActivationConcurrencyTests(TransactionTestCase):
    def setUp(self):
        BusinessFixture.setUpTestData.__func__(type(self))
        booking, payment = Phase5BookingFixture.new_booking(self, people=1)
        payment.trang_thai = "da_xac_nhan"; payment.so_tien_thuc_nhan = payment.so_tien
        payment.thoi_diem_admin_xac_nhan = timezone.now()
        payment.nguon_xac_nhan = "admin_manual"
        payment.thoi_diem_xac_nhan = payment.thoi_diem_admin_xac_nhan
        payment.thoi_diem_thuc_nhan = payment.thoi_diem_admin_xac_nhan
        payment.ma_giao_dich_ngan_hang_xac_nhan = f"ACTIVATION-TEST-{payment.pk}"
        payment.ma_giao_dich_ngan_hang_xac_nhan_chuan = f"ACTIVATION-TEST-{payment.pk}"
        payment.nguoi_xac_nhan = self.admin
        payment.save()
        self.contract, _ = create_draft_contract(actor=self.admin, booking_id=booking.pk)
        self.version, _ = send_contract_for_tenant_confirmation(actor=self.admin, contract_id=self.contract.pk)
        self.user.set_password("current-password"); self.user.save(update_fields=["password"])
        with patch("core.dich_vu.kich_hoat_hop_dong.activate_accepted_contract") as auto_activate:
            respond_to_contract_review(actor=self.user, contract_id=self.contract.pk, version_id=self.version.pk,
                version_hash=self.version.ma_bam_sha256, action="chap_thuan", password="current-password")
            auto_activate.assert_called_once()

    def test_two_admins_create_one_activation_side_effect_set(self):
        barrier = threading.Barrier(2, timeout=10); outcomes = []; outcome_lock = threading.Lock()
        connections.close_all()
        def worker():
            close_old_connections()
            try:
                actor = type(self.admin).objects.get(pk=self.admin.pk); barrier.wait()
                _, created = activate_accepted_contract(actor=actor, contract_id=self.contract.pk)
                outcome = ("ok", created)
            except Exception as error:
                outcome = ("error", type(error).__name__)
            finally:
                close_old_connections()
            with outcome_lock: outcomes.append(outcome)
        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads: thread.start()
        for thread in threads:
            thread.join(timeout=15); self.assertFalse(thread.is_alive(), "activation race timed out")
        close_old_connections()
        self.assertEqual(sorted(outcomes), [("ok", False), ("ok", True)], outcomes)
        self.contract.refresh_from_db()
        self.assertEqual(LichSuHopDong.objects.filter(hop_dong=self.contract, hanh_dong="kich_hoat").count(), 1)
        self.assertEqual(NhatKyThaoTac.objects.filter(doi_tuong_id=self.contract.pk, hanh_dong="kich_hoat").count(), 1)
        self.assertEqual(ThongBao.objects.filter(ma_tham_chieu=f"CONTRACT:{self.contract.pk}:ACTIVATED").count(), 1)

    def second_accepted_contract(self):
        facility = CoSo.objects.create(ten_co_so='Second Facility', dia_chi='Test', quan='Test')
        self.room = Phong.objects.create(co_so=facility, so_phong='AUDIT-2',
            gia_thue=self.room.gia_thue, dien_tich=25, so_nguoi_toi_da=3,
            tien_coc_mac_dinh=self.room.tien_coc_mac_dinh)
        booking, payment = Phase5BookingFixture.new_booking(self, people=1)
        payment.trang_thai = 'da_xac_nhan'; payment.so_tien_thuc_nhan = payment.so_tien
        payment.thoi_diem_admin_xac_nhan = timezone.now()
        payment.nguon_xac_nhan = "admin_manual"
        payment.thoi_diem_xac_nhan = payment.thoi_diem_admin_xac_nhan
        payment.thoi_diem_thuc_nhan = payment.thoi_diem_admin_xac_nhan
        payment.ma_giao_dich_ngan_hang_xac_nhan = f"ACTIVATION-TEST-{payment.pk}"
        payment.ma_giao_dich_ngan_hang_xac_nhan_chuan = f"ACTIVATION-TEST-{payment.pk}"
        payment.nguoi_xac_nhan = self.admin
        payment.save()
        contract, _ = create_draft_contract(actor=self.admin, booking_id=booking.pk)
        version, _ = send_contract_for_tenant_confirmation(actor=self.admin, contract_id=contract.pk)
        with patch("core.dich_vu.kich_hoat_hop_dong.activate_accepted_contract") as auto_activate:
            respond_to_contract_review(actor=self.user, contract_id=contract.pk, version_id=version.pk,
                version_hash=version.ma_bam_sha256, action='chap_thuan', password='current-password')
            auto_activate.assert_called_once()
        contract.refresh_from_db()
        self.assertEqual(contract.trang_thai, "cho_kich_hoat")
        self.assertIsNone(contract.ngay_ky)
        return contract

    def assert_one_current_and_consistent(self, contracts):
        for contract in contracts:
            contract.refresh_from_db()
            contract.dat_phong.refresh_from_db()
            contract.dat_phong.phong.refresh_from_db()
        active = [c for c in contracts if c.trang_thai == 'dang_hieu_luc']
        pending = [c for c in contracts if c.trang_thai == 'cho_kich_hoat']
        self.assertEqual((len(active), len(pending)), (1, 1))
        self.assertEqual(queryset_hop_dong_luu_tru_hien_tai(nguoi_thue=self.tenant).count(), 1)
        self.assertEqual(active[0].dat_phong.trang_thai, 'da_duyet')
        self.assertEqual(active[0].dat_phong.phong.trang_thai, 'dang_thue')
        self.assertIsNotNone(active[0].ngay_ky)
        self.assertEqual(pending[0].dat_phong.trang_thai, 'cho_duyet')
        self.assertNotEqual(pending[0].dat_phong.phong.trang_thai, 'dang_thue')
        self.assertIsNone(pending[0].ngay_ky)

    def test_sequential_same_tenant_different_room_is_rejected(self):
        second = self.second_accepted_contract()
        activate_accepted_contract(actor=self.admin, contract_id=self.contract.pk)
        with self.assertRaisesMessage(ValidationError, 'Người thuê đang có hợp đồng lưu trú hiện tại khác.'):
            activate_accepted_contract(actor=self.admin, contract_id=second.pk)
        self.assert_one_current_and_consistent((self.contract, second))

    @skipUnless(connections['default'].vendor == 'mysql', 'Requires MySQL row locking')
    def test_concurrent_same_tenant_different_rooms_serializes(self):
        second = self.second_accepted_contract()
        first_locked = threading.Event(); release = threading.Event()
        second_started = threading.Event(); second_finished = threading.Event()
        outcomes = {}; original_sync = Phong.dong_bo_trang_thai
        def pause_first(room):
            if room.pk == self.contract.dat_phong.phong_id:
                first_locked.set()
                if not release.wait(10):
                    raise RuntimeError('Timed out waiting to release activation')
            return original_sync(room)
        def worker(contract_id, name):
            close_old_connections()
            try:
                actor = type(self.admin).objects.get(pk=self.admin.pk)
                if name == 'second': second_started.set()
                _, created = activate_accepted_contract(actor=actor, contract_id=contract_id)
                outcomes[name] = ('ok', created)
            except Exception as error:
                outcomes[name] = ('error', type(error).__name__, str(error))
            finally:
                close_old_connections()
                if name == 'second': second_finished.set()
        connections.close_all()
        with patch.object(Phong, 'dong_bo_trang_thai', pause_first):
            first = threading.Thread(target=worker, args=(self.contract.pk, 'first'))
            other = threading.Thread(target=worker, args=(second.pk, 'second'))
            first.start()
            try:
                self.assertTrue(first_locked.wait(10), outcomes)
                other.start()
                self.assertTrue(second_started.wait(10))
                self.assertFalse(second_finished.wait(0.5), outcomes)
            finally:
                release.set()
                first.join(15)
                if other.ident: other.join(15)
            self.assertFalse(first.is_alive())
            self.assertFalse(other.is_alive())
        self.assertEqual(outcomes.get('first'), ('ok', True), outcomes)
        self.assertEqual(outcomes.get('second', ())[:2], ('error', 'ValidationError'), outcomes)
        self.assertIn('Người thuê đang có hợp đồng lưu trú hiện tại khác.', outcomes['second'][2])
        self.assert_one_current_and_consistent((self.contract, second))
