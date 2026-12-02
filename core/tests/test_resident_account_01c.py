from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.yeu_cau_xac_minh_danh_tinh import issue_invitation
from core.models import (
    CoSo, DanhTinhNguoiOCung, DatPhong, FaceProfile, HopDong,
    LienKetDanhTinhDaXacMinh, LoiMoiXacMinhDanhTinh, NguoiOCungPhong,
    NguoiThue, Phong, QuyenRaVao,
)


class ResidentAccount01CTests(TestCase):
    def setUp(self):
        today = timezone.localdate()
        self.owner = User.objects.create_user("r01c-owner", password="testpass")
        tenant = NguoiThue.objects.create(
            tai_khoan=self.owner, ho_ten="Owner", so_dien_thoai="0900000001",
            cccd="000000000301",
        )
        facility = CoSo.objects.create(ten_co_so="R01C", dia_chi="Test", quan="Test")
        room = Phong.objects.create(
            co_so=facility, so_phong="C01", gia_thue=Decimal("100"), dien_tich=20,
            so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"),
        )
        booking = DatPhong.objects.create(
            nguoi_thue=tenant, phong=room, ngay_nhan_phong=today,
            ngay_tra_du_kien=today + timedelta(days=30), so_thang_thue=1,
            trang_thai="da_duyet",
        )
        contract = HopDong.objects.create(
            dat_phong=booking, so_hop_dong="R01C-01", ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"),
            trang_thai="dang_hieu_luc",
        )
        self.identity = DanhTinhNguoiOCung.objects.create(cccd="000000000302")
        self.resident = NguoiOCungPhong.objects.create(
            hop_dong=contract, identity=self.identity, ho_ten="Nguyen Quang Manh",
            ngay_vao=today, trang_thai="dang_o", da_xac_minh_boi_admin=True,
        )

    def invitation_url(self, code):
        return f"{reverse('dang_ky')}?resident_invitation={code}"

    def issue(self):
        return issue_invitation(actor=self.owner, residency_id=self.resident.pk)

    def credentials(self, username="r01c-resident", **extra):
        return {
            "resident_invitation": extra.pop("code"), "username": username,
            "password": extra.pop("password", "Safe-pass-123"),
            "password_confirm": extra.pop("password_confirm", "Safe-pass-123"),
            **extra,
        }

    def test_normal_registration_is_unchanged(self):
        response = self.client.post(reverse("dang_ky"), {
            "username": "r01c-normal", "password": "Safe-pass-123",
            "password_confirm": "Safe-pass-123", "ho_ten": "Normal Tenant",
            "so_dien_thoai": "0900000002", "email": "normal@example.test",
            "cccd": "000000000303",
        })
        self.assertRedirects(response, reverse("dang_nhap"))
        user = User.objects.get(username="r01c-normal")
        self.assertTrue(NguoiThue.objects.filter(tai_khoan=user).exists())

    def test_valid_context_renders_credentials_only(self):
        response = self.client.get(self.invitation_url(self.issue()))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["resident_mode"])
        for field in ("username", "password", "password_confirm"):
            self.assertContains(response, f'name="{field}"')
        for field in ("ho_ten", "so_dien_thoai", "email", "cccd"):
            self.assertNotContains(response, f'id="{field}"')
        self.assertContains(response, "Hồ sơ cư trú của bạn đã được khai báo")

    def test_resident_registration_creates_only_user_and_canonical_link(self):
        code = self.issue()
        before = {
            "tenant": NguoiThue.objects.count(), "identity": DanhTinhNguoiOCung.objects.count(),
            "residency": list(NguoiOCungPhong.objects.values()), "face": FaceProfile.objects.count(),
            "access": QuyenRaVao.objects.count(),
        }
        response = self.client.post(reverse("dang_ky"), self.credentials(code=code))
        self.assertRedirects(response, reverse("dang_nhap"))
        user = User.objects.get(username="r01c-resident")
        link = LienKetDanhTinhDaXacMinh.objects.get(user=user)
        self.assertEqual(link.danh_tinh_id, self.identity.pk)
        self.assertEqual(NguoiThue.objects.count(), before["tenant"])
        self.assertEqual(DanhTinhNguoiOCung.objects.count(), before["identity"])
        self.assertEqual(list(NguoiOCungPhong.objects.values()), before["residency"])
        self.assertEqual(FaceProfile.objects.count(), before["face"])
        self.assertEqual(QuyenRaVao.objects.count(), before["access"])
        self.assertIsNotNone(LoiMoiXacMinhDanhTinh.objects.get().consumed_at)

    def test_invalid_or_consumed_context_creates_no_user_while_old_invitation_remains_valid(self):
        invalid = self.client.post(reverse("dang_ky"), self.credentials(code="x" * 43, username="bad-code"))
        self.assertEqual(invalid.status_code, 400)
        code = self.issue()
        invitation = LoiMoiXacMinhDanhTinh.objects.get(token_hash=__import__("hashlib").sha256(code.encode()).hexdigest())
        invitation.expires_at = timezone.now() - timedelta(days=2); invitation.save(update_fields=["expires_at"])
        old_but_valid = self.client.post(reverse("dang_ky"), self.credentials(code=code, username="old-code"))
        self.assertRedirects(old_but_valid, reverse("dang_nhap"))
        consumed = self.client.post(reverse("dang_ky"), self.credentials(code=code, username="reused-code"))
        self.assertEqual(consumed.status_code, 400)
        self.assertFalse(User.objects.filter(username__in=["bad-code", "reused-code"]).exists())

    def test_consumed_code_duplicate_username_and_password_errors_do_not_create_user(self):
        code = self.issue()
        User.objects.create_user("duplicate-user")
        duplicate = self.client.post(reverse("dang_ky"), self.credentials(code=code, username="duplicate-user"))
        self.assertEqual(duplicate.status_code, 200)
        self.assertContains(duplicate, "Tên đăng nhập đã tồn tại")
        mismatch = self.client.post(reverse("dang_ky"), self.credentials(code=code, username="mismatch-user", password_confirm="other"))
        self.assertEqual(mismatch.status_code, 200)
        self.assertContains(mismatch, "Xác nhận mật khẩu không khớp")
        self.assertFalse(User.objects.filter(username="mismatch-user").exists())
        self.client.post(reverse("dang_ky"), self.credentials(code=code, username="first-user"))
        reused = self.client.post(reverse("dang_ky"), self.credentials(code=code, username="second-user"))
        self.assertEqual(reused.status_code, 400)
        self.assertFalse(User.objects.filter(username="second-user").exists())

    def test_claim_failure_rolls_back_new_user(self):
        code = self.issue()
        conflicting = User.objects.create_user("already-linked")
        LienKetDanhTinhDaXacMinh.objects.create(
            user=conflicting, danh_tinh=self.identity, verified_at=timezone.now(),
            verified_by=self.owner, active_user_key=conflicting.pk,
            active_identity_key=self.identity.pk,
        )
        response = self.client.post(reverse("dang_ky"), self.credentials(code=code, username="rolled-back"))
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(username="rolled-back").exists())
        self.assertIsNone(LoiMoiXacMinhDanhTinh.objects.get().consumed_at)


class ResidentAccount01CBrowserTests(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def setUp(self):
        today = timezone.localdate()
        self.owner = User.objects.create_user("r01c-browser-owner", password="testpass")
        tenant = NguoiThue.objects.create(
            tai_khoan=self.owner, ho_ten="Owner", so_dien_thoai="0900000004",
            cccd="000000000304",
        )
        facility = CoSo.objects.create(ten_co_so="R01CB", dia_chi="Test", quan="Test")
        room = Phong.objects.create(
            co_so=facility, so_phong="P205", gia_thue=Decimal("100"), dien_tich=20,
            so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"),
        )
        booking = DatPhong.objects.create(
            nguoi_thue=tenant, phong=room, ngay_nhan_phong=today,
            ngay_tra_du_kien=today + timedelta(days=30), so_thang_thue=1,
            trang_thai="da_duyet",
        )
        contract = HopDong.objects.create(
            dat_phong=booking, so_hop_dong="R01CB-01", ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=30), tien_thue_thang=Decimal("100"),
            trang_thai="dang_hieu_luc",
        )
        self.identity = DanhTinhNguoiOCung.objects.create(cccd="000000000305")
        self.resident = NguoiOCungPhong.objects.create(
            hop_dong=contract, identity=self.identity, ho_ten="Nguyễn Quang Mạnh",
            ngay_vao=today, trang_thai="dang_o", da_xac_minh_boi_admin=True,
        )

    def test_resident_creates_credentials_and_claims_existing_identity(self):
        from playwright.sync_api import sync_playwright

        code = issue_invitation(actor=self.owner, residency_id=self.resident.pk)
        console_errors = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                headless=True,
            )
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
            response = page.goto(
                f"{self.live_server_url}{reverse('dang_ky')}?resident_invitation={code}",
                wait_until="networkidle",
            )
            self.assertEqual(response.status, 200)
            form = page.locator("main form[data-p6i-form]")
            self.assertTrue(form.is_visible())
            for name in ("ho_ten", "so_dien_thoai", "email", "cccd"):
                self.assertEqual(form.locator(f'[name="{name}"]').count(), 0)
            form.locator('[name="username"]').fill("r01c-browser-resident")
            form.locator('[name="password"]').fill("Safe-pass-123")
            form.locator('[name="password_confirm"]').fill("Safe-pass-123")
            form.get_by_role("button", name="Tạo tài khoản").click()
            page.wait_for_url(f"{self.live_server_url}{reverse('dang_nhap')}")
            reused = page.goto(
                f"{self.live_server_url}{reverse('dang_ky')}?resident_invitation={code}",
                wait_until="networkidle",
            )
            self.assertEqual(reused.status, 400)
            console_errors.clear()
            page.goto(self.live_server_url + reverse("dang_nhap"), wait_until="networkidle")
            login_form = page.locator("main form[data-p6i-form]")
            login_form.locator('[name="username"]').fill("r01c-browser-resident")
            login_form.locator('[name="password"]').fill("Safe-pass-123")
            login_form.get_by_role("button", name="Đăng nhập").click()
            page.wait_for_url(f"{self.live_server_url}{reverse('luu_tru_cua_toi')}")
            self.assertTrue(page.get_by_text("Nguyễn Quang Mạnh").is_visible())
            self.assertTrue(page.get_by_text("P205", exact=True).is_visible())
            self.assertTrue(page.get_by_text("Người ở cùng", exact=True).is_visible())
            self.assertTrue(page.get_by_text("Đang lưu trú").is_visible())
            self.assertFalse(page.get_by_text("Hóa đơn của tôi", exact=True).count())
            self.assertFalse(console_errors)
            principal_context = browser.new_context()
            principal = principal_context.new_page()
            principal.goto(self.live_server_url + reverse("dang_nhap"), wait_until="networkidle")
            principal_form = principal.locator("main form[data-p6i-form]")
            principal_form.locator('[name="username"]').fill(self.owner.username)
            principal_form.locator('[name="password"]').fill("testpass")
            principal_form.get_by_role("button", name="Đăng nhập").click()
            principal.wait_for_url(self.live_server_url + reverse("tai_khoan"))
            principal_context.close()
            browser.close()
        user = User.objects.get(username="r01c-browser-resident")
        self.assertEqual(LienKetDanhTinhDaXacMinh.objects.get(user=user).danh_tinh_id, self.identity.pk)
