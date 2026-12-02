from datetime import timedelta

from django.urls import reverse

from core.dich_vu.quyen_ra_vao import grant_access
from core.dich_vu.yeu_cau_nguoi_o_cung import direct_admit
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import NhatKyThaoTac, QuyenRaVao


class PermissionEndDateTests(BusinessFixture):
    def test_regrant_does_not_reuse_stale_active_permission(self):
        contract = self.contract(start=self.today - timedelta(days=20))
        right, _ = grant_access(contract_id=contract.pk, tenant_id=self.tenant.pk, source="thu_cong",
            start_date=self.today - timedelta(days=10))
        right.ngay_ket_thuc = self.today - timedelta(days=1)
        right.save(update_fields=["ngay_ket_thuc"])
        new, created = grant_access(contract_id=contract.pk, tenant_id=self.tenant.pk, source="thu_cong")
        self.assertTrue(created)
        self.assertNotEqual(new.pk, right.pk)
        right.refresh_from_db()
        self.assertEqual(right.trang_thai, "het_han")
        self.assertIsNone(right.active_access_key)
        self.assertEqual(QuyenRaVao.objects.filter(active_access_key=new.active_access_key).count(), 1)

    def test_update_date_bounds_and_audit(self):
        contract = self.contract(start=self.today - timedelta(days=20))
        right, _ = grant_access(contract_id=contract.pk, tenant_id=self.tenant.pk, source="thu_cong",
            start_date=self.today - timedelta(days=10))
        self.client.force_login(self.admin)
        url = reverse("xu_ly_quyen_ra_vao", args=[right.pk])
        before = QuyenRaVao.objects.values().get(pk=right.pk)
        logs = NhatKyThaoTac.objects.count()
        for invalid in (self.today - timedelta(days=1), contract.ngay_ket_thuc + timedelta(days=1)):
            self.client.post(url, {"hanh_dong": "cap_nhat", "ngay_ket_thuc": invalid.isoformat(), "ghi_chu": "test"})
            self.assertEqual(QuyenRaVao.objects.values().get(pk=right.pk), before)
            self.assertEqual(NhatKyThaoTac.objects.count(), logs)
        for valid in (self.today, self.today + timedelta(days=10)):
            self.client.post(url, {"hanh_dong": "cap_nhat", "ngay_ket_thuc": valid.isoformat(), "ghi_chu": "test"})
            right.refresh_from_db()
            self.assertEqual(right.ngay_ket_thuc, valid)
            logs += 1
            self.assertEqual(NhatKyThaoTac.objects.count(), logs)

    def test_companion_end_date_cannot_pass_residency(self):
        contract = self.contract()
        resident, _ = direct_admit(contract_id=contract.pk, actor=self.admin, idempotency_key="date-resident",
            ho_ten="Resident", cccd="000000008888", ngay_vao=self.today)
        resident.ngay_ra = self.today + timedelta(days=5)
        resident.save(update_fields=["ngay_ra"])
        right, _ = grant_access(contract_id=contract.pk, resident_id=resident.pk, source="thu_cong")
        before = QuyenRaVao.objects.values().get(pk=right.pk)
        logs = NhatKyThaoTac.objects.count()
        self.client.force_login(self.admin)
        self.client.post(reverse("xu_ly_quyen_ra_vao", args=[right.pk]), {
            "hanh_dong": "cap_nhat", "ngay_ket_thuc": (self.today + timedelta(days=6)).isoformat()})
        self.assertEqual(QuyenRaVao.objects.values().get(pk=right.pk), before)
        self.assertEqual(NhatKyThaoTac.objects.count(), logs)
