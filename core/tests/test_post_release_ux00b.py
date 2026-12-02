"""Approved public information architecture contracts."""

from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class PublicInformationArchitectureTests(SimpleTestCase):
    def setUp(self):
        self.root = Path(settings.BASE_DIR)
        self.base = (self.root / "templates/core/base.html").read_text(encoding="utf-8")
        self.home = (self.root / "templates/core/home.html").read_text(encoding="utf-8")
        self.help = (self.root / "templates/core/trung_tam_tro_giup.html").read_text(encoding="utf-8")
        self.guide = (self.root / "templates/core/huong_dan_thue_phong.html").read_text(encoding="utf-8")
        self.support = (self.root / "templates/core/partials/support_panel.html").read_text(encoding="utf-8")

    def test_public_sidebar_is_limited_to_home_rooms_and_help(self):
        self.assertIn("Trang chủ", self.base)
        self.assertIn("Tìm phòng", self.base)
        self.assertIn("Trung tâm trợ giúp", self.base)
        self.assertNotIn("{% url 'home' %}#contact", self.base)
        self.assertNotIn('id="ndtPublicDiscoveryFlyout"', self.base)

    def test_help_owns_approved_categories_and_neutral_contact_fallback(self):
        for heading in (
            "BẮT ĐẦU THUÊ PHÒNG", "Đặt phòng và tiền cọc", "Hợp đồng",
            "Thanh toán và hóa đơn", "Trong thời gian lưu trú", "Ra vào và Face ID",
            "Tài khoản", "LIÊN HỆ HỖ TRỢ",
        ):
            self.assertIn(heading, self.help)
        self.assertIn("Thông tin liên hệ trực tiếp hiện chưa có", self.help)
        self.assertNotIn("#contact", self.help)

    def test_guide_represents_the_canonical_activation_boundary(self):
        for stage in (
            "Tìm phòng phù hợp", "Gửi yêu cầu đặt phòng", "Gửi thông tin tiền cọc",
            "Chờ xác nhận tiền cọc", "Xem dự thảo hợp đồng",
            "Kiểm tra và xác nhận hợp đồng", "Hợp đồng được kích hoạt",
            "Nhận phòng và bắt đầu lưu trú",
        ):
            self.assertIn(stage, self.guide)
        self.assertIn("chưa phải là thuê phòng thành công", self.guide)
        self.assertIn("chưa tự làm hợp đồng có hiệu lực", self.guide)

    def test_home_shortcuts_are_not_numbered_and_support_is_compact(self):
        self.assertNotIn('<span>01</span>Tìm phòng', self.home)
        self.assertNotIn('<span>05</span>Thông tin phòng', self.home)
        self.assertIn("Ra vào &amp; Face ID", self.home)
        self.assertIn("Mở Trung tâm trợ giúp", self.support)
        self.assertNotIn("ndt-support-topics", self.support)
        self.assertNotIn("#contact", self.support)
