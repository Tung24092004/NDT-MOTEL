from pathlib import Path
from decimal import Decimal
from django.conf import settings
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from core.models import CoSo, Phong

class Full8012RecoverySearchTests(TestCase):
    def setUp(self):
        facility = CoSo.objects.create(ten_co_so="Recovery facility", dia_chi="Da Nang")
        self.room = Phong.objects.create(co_so=facility, so_phong="REC-01", gia_thue=Decimal("2500000"), dien_tich=Decimal("20"), so_nguoi_toi_da=2)

    def test_duration_without_checkin_remains_plain_browse(self):
        response = self.client.get(reverse("danh_sach_phong"), {"gia_max":"3000000", "so_thang_thue":"1", "ngay_nhan_phong":""})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["availability_period"])
        self.assertIsNone(response.context["availability_errors"])
        self.assertContains(response, "REC-01")

class Full8012RecoveryAssetTests(SimpleTestCase):
    def test_auth_modal_has_dedicated_versioned_recovery_assets(self):
        base = (Path(settings.BASE_DIR) / "templates/core/base.html").read_text(encoding="utf-8")
        css = (Path(settings.BASE_DIR) / "static/css/auth-modal-recovery.css").read_text(encoding="utf-8")
        self.assertIn("auth-modal-recovery.css", base)
        self.assertIn("full-8012-recovery-01", base)
        self.assertIn(".ndt-auth-password > button[data-password-toggle]", css)
