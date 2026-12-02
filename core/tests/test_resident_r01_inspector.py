from io import StringIO

from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.dich_vu.kiem_tra_va_cham_danh_tinh import inspect_person_collisions
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import DanhTinhNguoiOCung, FaceProfile, NguoiOCungPhong, NguoiThue


class ResidentR01Tests(BusinessFixture):
    def test_normalized_match_dual_face_and_active_residency(self):
        self.tenant.cccd = "000 000-000 123"
        self.tenant.save(update_fields=["cccd"])
        identity = DanhTinhNguoiOCung.objects.create(cccd="000000000123")
        contract = self.contract(tenant=self.tenant)
        resident = NguoiOCungPhong.objects.create(
            hop_dong=contract, identity=identity, ho_ten="Resident", cccd=identity.cccd,
            ngay_vao=self.today, trang_thai="dang_o", da_xac_minh_boi_admin=True,
        )
        FaceProfile.objects.create(nguoi_thue=self.tenant, loai_chu_the="nguoi_thue")
        FaceProfile.objects.create(danh_tinh_nguoi_o_cung=identity, loai_chu_the="nguoi_o_cung")
        report = inspect_person_collisions()
        self.assertEqual(len(report["candidates"]), 1)
        row = report["candidates"][0]
        self.assertTrue(row["dual_face"])
        self.assertEqual(row["principal"], [(self.tenant.pk, contract.pk, self.room.pk)])
        self.assertEqual(row["cotenant"], [(identity.pk, resident.pk, contract.pk, self.room.pk)])
        output = StringIO()
        call_command("kiem_tra_va_cham_danh_tinh", stdout=output)
        self.assertNotIn("000000000123", output.getvalue())
        self.assertIn("Cross-role active residency candidates: 1", output.getvalue())

    def test_missing_invalid_no_match_and_normalized_duplicates(self):
        DanhTinhNguoiOCung.objects.create(cccd=None)
        invalid = DanhTinhNguoiOCung.objects.create(cccd="000000000999")
        DanhTinhNguoiOCung.objects.filter(pk=invalid.pk).update(cccd="bad")
        self.tenant.cccd = "bad tenant"
        self.tenant.save(update_fields=["cccd"])
        NguoiThue.objects.create(ho_ten="duplicate", so_dien_thoai="1", cccd="000 000-000 002")
        report = inspect_person_collisions()
        self.assertFalse(report["candidates"])
        self.assertIn(("identity", invalid.pk, "invalid"), report["identifiers"])
        self.assertIn(("tenant", self.tenant.pk, "invalid"), report["identifiers"])
        self.assertTrue(any(row[2] == "missing" for row in report["identifiers"]))
        self.assertTrue(any(row[0] == "normalized_duplicate_tenant" for row in report["ambiguous"]))

    def test_command_only_selects(self):
        with CaptureQueriesContext(connection) as queries:
            call_command("kiem_tra_va_cham_danh_tinh", stdout=StringIO())
        self.assertTrue(queries)
        self.assertTrue(all(q["sql"].lstrip().upper().startswith("SELECT ") for q in queries))
