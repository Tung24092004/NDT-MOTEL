"""Post-release search and public-sidebar presentation contracts."""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path
import re

from django.conf import settings
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import CoSo, Phong


class PostReleaseSearchQueryTests(TestCase):
    def setUp(self):
        facility = CoSo.objects.create(
            ten_co_so="NDT Sơn Trà",
            dia_chi="12 Võ Nguyên Giáp",
            quan="Sơn Trà",
        )
        self.matching_room = Phong.objects.create(
            co_so=facility,
            so_phong="A-101",
            loai_phong="phong_tieu_chuan",
            gia_thue=Decimal("1000000"),
            dien_tich=Decimal("20"),
            so_nguoi_toi_da=2,
        )
        Phong.objects.create(
            co_so=facility,
            so_phong="A-102",
            loai_phong="phong_tieu_chuan",
            gia_thue=Decimal("2500000"),
            dien_tich=Decimal("20"),
            so_nguoi_toi_da=2,
        )

    def test_search_accepts_canonical_price_and_supported_keyword_context(self):
        response = self.client.get(reverse("danh_sach_phong"), {
            "q": "Sơn Trà",
            "gia_max": "1000000",
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual([room.pk for room in response.context["phong"]], [self.matching_room.pk])

    def test_browse_remains_valid_without_date_or_duration(self):
        response = self.client.get(reverse("danh_sach_phong"), {"q": "A-101"})

        self.assertEqual(response.status_code, 200)
        self.assertIn(self.matching_room.pk, [room.pk for room in response.context["phong"]])

    def test_result_wording_distinguishes_browse_from_checked_availability(self):
        browse = self.client.get(reverse("danh_sach_phong"))
        selected_period = self.client.get(reverse("danh_sach_phong"), {
            "ngay_nhan_phong": (timezone.localdate() + timedelta(days=1)).isoformat(),
            "so_thang_thue": "3",
        })

        self.assertContains(browse, "2 phòng được tìm thấy")
        self.assertContains(selected_period, "2 phòng phù hợp với thời gian đã chọn")


class PostReleaseSearchPresentationTests(SimpleTestCase):
    def test_home_uses_clear_search_copy_and_canonical_parameter_names(self):
        home = (Path(settings.BASE_DIR) / "templates/core/home.html").read_text(encoding="utf-8")
        rooms = (Path(settings.BASE_DIR) / "templates/core/danh_sach_phong.html").read_text(encoding="utf-8")
        script = (Path(settings.BASE_DIR) / "static/js/money-input.js").read_text(encoding="utf-8")
        controls = (Path(settings.BASE_DIR) / "static/js/search-controls.js").read_text(encoding="utf-8")

        self.assertIn("Tìm phòng hoặc khu vực", home)
        self.assertIn("Nhập số phòng, cơ sở, khu vực hoặc địa chỉ", home)
        self.assertIn('name="gia_max"', home)
        self.assertIn('name="ngay_nhan_phong"', home)
        self.assertIn('name="so_thang_thue"', home)
        self.assertIn("Tìm phòng phù hợp", home)
        self.assertIn('data-duration-select', home)
        self.assertIn('data-money-input', home)
        self.assertIn('toLocaleString("vi-VN")', script)
        self.assertRegex(
            script,
            r'form\s*\.querySelectorAll\(\s*["\']\.ndt-money-input["\']\s*\)',
        )
        self.assertIn('data-room-search', rooms)
        self.assertIn('data-duration-select', rooms)
        self.assertIn('data-money-input', rooms)
        self.assertIn('autocomplete="off"', rooms)
        self.assertNotIn('<datalist', rooms)
        self.assertIn('months + " tháng"', controls)

    def test_public_sidebar_names_its_room_search_destination(self):
        base = (Path(settings.BASE_DIR) / "templates/core/base.html").read_text(encoding="utf-8")

        self.assertIn('<span class="ndt-side-label">Tìm phòng</span>', base)
        self.assertNotIn('data-panel="public-discovery"', base)
        self.assertIn("{% url 'danh_sach_phong' %}", base)
