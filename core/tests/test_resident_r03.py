from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, Client
from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse
from django.utils import timezone

from core.dich_vu.yeu_cau_xac_minh_danh_tinh import (
    issue_invitation, resident_registration_context, submit_claim,
)
from core.models import (CoSo, Phong, DatPhong, HopDong, NguoiThue, NguoiOCungPhong,
    DanhTinhNguoiOCung, LoiMoiXacMinhDanhTinh, YeuCauXacMinhDanhTinh,
    LienKetDanhTinhDaXacMinh, FaceProfile, QuyenRaVao, LichSuRaVao, SuKienDongYSinhTracHoc,
    YeuCauNguoiOCung)


class ClaimFixture:
    def setUp(self):
        self.today = timezone.localdate()
        self.owner = User.objects.create_user("r03_owner", password="testpass")
        self.claimant = User.objects.create_user("r03_claimant", password="testpass")
        self.other = User.objects.create_user("r03_other", password="testpass")
        tenant = NguoiThue.objects.create(tai_khoan=self.owner, ho_ten="Owner", so_dien_thoai="1", cccd="000000000101")
        facility = CoSo.objects.create(ten_co_so="R03", dia_chi="Test", quan="Test")
        room = Phong.objects.create(co_so=facility, so_phong="R03", gia_thue=Decimal("100"), dien_tich=20, so_nguoi_toi_da=3, tien_coc_mac_dinh=Decimal("100"))
        booking = DatPhong.objects.create(nguoi_thue=tenant, phong=room, ngay_nhan_phong=self.today, ngay_tra_du_kien=self.today + timedelta(days=30), so_thang_thue=1, trang_thai="da_duyet")
        self.contract = HopDong.objects.create(dat_phong=booking, so_hop_dong="R03-01", ngay_bat_dau=self.today, ngay_ket_thuc=self.today + timedelta(days=30), tien_thue_thang=Decimal("100"), trang_thai="dang_hieu_luc")
        self.identity = DanhTinhNguoiOCung.objects.create(cccd="000000000102")
        self.resident = NguoiOCungPhong.objects.create(hop_dong=self.contract, identity=self.identity, ho_ten="Resident", ngay_vao=self.today, trang_thai="dang_o", da_xac_minh_boi_admin=True)


class ResidentR03Tests(ClaimFixture, TestCase):
    def test_account_link_states_are_clear_on_the_cotenant_page(self):
        client = Client(); client.force_login(self.owner)
        page = client.get(reverse("nguoi_o_cung_cua_toi"))
        self.assertContains(page, "Resident")
        self.assertContains(page, "Đang lưu trú")
        self.assertContains(page, "Chưa có tài khoản")
        self.assertContains(page, "Gửi link tạo tài khoản")
        self.assertNotContains(page, "Mời tạo tài khoản")
        self.assertNotContains(page, "Mã mời")
        self.assertNotContains(page, "24 giờ")

        LienKetDanhTinhDaXacMinh.objects.create(
            user=self.claimant, danh_tinh=self.identity, verified_at=timezone.now(),
            verified_by=self.owner, active_user_key=self.claimant.pk,
            active_identity_key=self.identity.pk,
        )
        linked_page = client.get(reverse("nguoi_o_cung_cua_toi"))
        self.assertContains(linked_page, "Đã có tài khoản")
        self.assertNotContains(linked_page, 'type="submit">Gửi link tạo tài khoản</button>')

        YeuCauNguoiOCung.objects.create(
            hop_dong=self.contract,
            nguoi_yeu_cau=NguoiThue.objects.get(tai_khoan=self.owner),
            identity=self.identity,
            ho_ten="Approved resident",
            cccd="000000000103",
            ngay_vao=self.today,
            trang_thai="da_duyet",
            ma_idempotency="resident-r03-approved-status",
            ngay_xu_ly=timezone.now(),
        )
        activity_page = client.get(reverse("nguoi_o_cung_cua_toi"))
        self.assertContains(activity_page, "Đã duyệt")
        self.assertNotContains(activity_page, "Da duyet")

    def test_issue_endpoint_returns_inline_contract_and_blocks_linked_identity(self):
        issue_url = reverse("tao_ma_xac_minh_danh_tinh", args=[self.resident.pk])
        client = Client(); client.force_login(self.owner)
        response = client.post(issue_url, HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        registration_url = urlsplit(payload["registration_url"])
        self.assertEqual(registration_url.scheme, response.wsgi_request.scheme)
        self.assertEqual(registration_url.netloc, response.wsgi_request.get_host())
        self.assertEqual(registration_url.path, reverse("dang_ky"))
        self.assertNotEqual(registration_url.hostname, "dang-ky")
        self.assertRegex(parse_qs(registration_url.query)["resident_invitation"][0], r"^[A-Za-z0-9_-]{43}$")
        self.assertFalse(FaceProfile.objects.exists())
        self.assertFalse(QuyenRaVao.objects.exists())

        LienKetDanhTinhDaXacMinh.objects.create(
            user=self.claimant, danh_tinh=self.identity, verified_at=timezone.now(),
            verified_by=self.owner, active_user_key=self.claimant.pk,
            active_identity_key=self.identity.pk,
        )
        blocked = client.post(issue_url, HTTP_ACCEPT="application/json")
        self.assertEqual(blocked.status_code, 400)
        self.assertEqual(blocked.json()["ok"], False)

    def test_issue_replacement_and_ownership(self):
        code = issue_invitation(actor=self.owner, residency_id=self.resident.pk)
        invite = LoiMoiXacMinhDanhTinh.objects.get()
        self.assertEqual(invite.token_hash, sha256(code.encode()).hexdigest())
        self.assertNotEqual(invite.token_hash, code)
        self.assertAlmostEqual((invite.expires_at - invite.created_at).total_seconds(), 86400, delta=2)
        replacement = issue_invitation(actor=self.owner, residency_id=self.resident.pk)
        invite.refresh_from_db()
        self.assertIsNotNone(invite.revoked_at)
        self.assertIsNone(invite.consumed_at)
        self.assertNotEqual(code, replacement)
        self.assertIsNone(submit_claim(actor=self.claimant, code=code))
        with self.assertRaises(ValidationError):
            issue_invitation(actor=self.other, residency_id=self.resident.pk)
        for status, verified in (("da_roi", True), ("dang_o", False)):
            self.resident.trang_thai, self.resident.da_xac_minh_boi_admin = status, verified
            self.resident.save()
            with self.assertRaises(ValidationError):
                issue_invitation(actor=self.owner, residency_id=self.resident.pk)
        self.resident.trang_thai, self.resident.da_xac_minh_boi_admin = "dang_o", True
        self.resident.save(update_fields=["trang_thai", "da_xac_minh_boi_admin"])
        self.assertIsNotNone(submit_claim(actor=self.claimant, code=replacement))

    def test_claim_creates_only_canonical_link_and_no_domain_changes(self):
        before = [list(m.objects.values()) for m in (NguoiOCungPhong, NguoiThue, FaceProfile, QuyenRaVao, LichSuRaVao, SuKienDongYSinhTracHoc)]
        code = issue_invitation(actor=self.owner, residency_id=self.resident.pk)
        link = submit_claim(actor=self.claimant, code=code)
        self.assertEqual((link.user_id, link.danh_tinh_id, link.verified_by_id), (self.claimant.pk, self.identity.pk, self.owner.pk))
        invitation = LoiMoiXacMinhDanhTinh.objects.get(token_hash=sha256(code.encode()).hexdigest())
        self.assertIsNotNone(invitation.consumed_at)
        self.assertIsNone(submit_claim(actor=self.claimant, code=code))
        self.assertIsNone(submit_claim(actor=self.other, code=code))
        self.assertEqual(YeuCauXacMinhDanhTinh.objects.count(), 0)
        self.assertEqual(before, [list(m.objects.values()) for m in (NguoiOCungPhong, NguoiThue, FaceProfile, QuyenRaVao, LichSuRaVao, SuKienDongYSinhTracHoc)])
        client = Client(); client.force_login(self.other)
        url = reverse("yeu_cau_xac_minh_danh_tinh")
        response = client.post(url, {"code": code, "identity": self.identity.pk})
        invalid = client.post(url, {"code": "bad"})
        self.assertContains(response, response.context["error"])
        self.assertContains(invalid, invalid.context["error"])
        self.assertEqual(response.status_code, invalid.status_code)
        self.assertNotContains(response, "Resident")

    def test_old_invitation_revocation_ineligible_and_inactive(self):
        code = issue_invitation(actor=self.owner, residency_id=self.resident.pk)
        invitation = LoiMoiXacMinhDanhTinh.objects.get()
        invitation.expires_at = timezone.now() - timedelta(days=2); invitation.save(update_fields=["expires_at"])
        self.assertEqual(resident_registration_context(code=code).pk, self.resident.pk)
        invitation.revoked_at = timezone.now(); invitation.save(update_fields=["revoked_at"])
        self.assertIsNone(submit_claim(actor=self.claimant, code=code))
        code = issue_invitation(actor=self.owner, residency_id=self.resident.pk)
        invitation = LoiMoiXacMinhDanhTinh.objects.get(token_hash=sha256(code.encode()).hexdigest())
        self.claimant.is_active = False; self.claimant.save(update_fields=["is_active"])
        self.assertIsNone(submit_claim(actor=self.claimant, code=code))
        self.claimant.is_active = True; self.claimant.save(update_fields=["is_active"])
        self.resident.da_xac_minh_boi_admin = False; self.resident.save()
        self.assertIsNone(submit_claim(actor=self.claimant, code=code))
        self.resident.da_xac_minh_boi_admin = True; self.resident.save(update_fields=["da_xac_minh_boi_admin"])
        invitation.expires_at = timezone.now() - timedelta(days=2); invitation.save(update_fields=["expires_at"])
        self.assertIsNotNone(submit_claim(actor=self.claimant, code=code))

    def test_verified_and_pending_conflicts(self):
        code = issue_invitation(actor=self.owner, residency_id=self.resident.pk)
        link = LienKetDanhTinhDaXacMinh.objects.create(user=self.claimant, danh_tinh=self.identity, verified_at=timezone.now(), verified_by=self.owner, active_user_key=self.claimant.pk, active_identity_key=self.identity.pk)
        self.assertIsNone(submit_claim(actor=self.other, code=code))
        self.assertIsNone(submit_claim(actor=self.claimant, code=code))
        link.delete()
        second_identity = DanhTinhNguoiOCung.objects.create(cccd="000000000103")
        link = LienKetDanhTinhDaXacMinh.objects.create(user=self.claimant, danh_tinh=second_identity, verified_at=timezone.now(), verified_by=self.owner, active_user_key=self.claimant.pk, active_identity_key=second_identity.pk)
        self.assertIsNone(submit_claim(actor=self.claimant, code=code))
        link.delete()
        self.assertIsNotNone(submit_claim(actor=self.claimant, code=code))
        other_resident = NguoiOCungPhong.objects.create(hop_dong=self.contract, identity=second_identity, ho_ten="Other", ngay_vao=self.today, trang_thai="dang_o", da_xac_minh_boi_admin=True)
        other_code = issue_invitation(actor=self.owner, residency_id=other_resident.pk)
        self.assertIsNone(submit_claim(actor=self.claimant, code=other_code))

    def test_pending_check_rejects_null_and_mismatched_keys(self):
        code = issue_invitation(actor=self.owner, residency_id=self.resident.pk)
        invitation = LoiMoiXacMinhDanhTinh.objects.get(token_hash=sha256(code.encode()).hexdigest())
        for user_key, identity_key in ((None, self.identity.pk), (self.claimant.pk, None),
                                       (self.other.pk, self.identity.pk), (self.claimant.pk, self.identity.pk + 100)):
            with self.assertRaises(IntegrityError), transaction.atomic():
                YeuCauXacMinhDanhTinh.objects.create(claimant=self.claimant, danh_tinh=self.identity, residency=self.resident, invitation=invitation, pending_user_key=user_key, pending_identity_key=identity_key)

    def test_auth_and_csrf(self):
        issue_url = reverse("tao_ma_xac_minh_danh_tinh", args=[self.resident.pk])
        claim_url = reverse("yeu_cau_xac_minh_danh_tinh")
        self.assertEqual(Client().post(issue_url).status_code, 302)
        self.assertEqual(Client().post(claim_url).status_code, 302)
        client = Client(enforce_csrf_checks=True); client.force_login(self.owner)
        self.assertEqual(client.post(issue_url).status_code, 403)
        self.assertEqual(client.post(claim_url, {"code": "bad"}).status_code, 403)


class ResidentR03BrowserTests(ClaimFixture, StaticLiveServerTestCase):
    host = "127.0.0.1"

    def test_desktop_invite_replace_and_claim(self):
        from playwright.sync_api import sync_playwright
        owner_client = Client(); owner_client.force_login(self.owner)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": owner_client.cookies[settings.SESSION_COOKIE_NAME].value, "url": self.live_server_url}])
            page = context.new_page()
            page.add_init_script("""
                Object.defineProperty(navigator, "clipboard", {
                    configurable: true,
                    value: {writeText: function (value) {
                        window.__copiedAccountLink = value;
                        return Promise.resolve();
                    }},
                });
            """)
            console_errors = []
            page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
            page.goto(self.live_server_url + reverse("nguoi_o_cung_cua_toi"), wait_until="networkidle")
            self.assertTrue(page.get_by_text("Chưa có tài khoản", exact=True).is_visible())
            self.assertTrue(page.locator("[data-account-link-result]").is_hidden())
            add_panel = page.locator("#cotenant-add-form")
            add_panel.locator("summary").click()
            self.assertTrue(add_panel.evaluate("node => node.open"))
            page.get_by_role("button", name="Hủy").click()
            self.assertFalse(add_panel.evaluate("node => node.open"))
            page.get_by_role("button", name="Gửi link tạo tài khoản").click()
            page.locator("[data-account-link-result]").wait_for(state="visible")
            self.assertEqual(page.get_by_role("button", name="Gửi link tạo tài khoản").count(), 0)
            self.assertEqual(page.get_by_text("Chưa có tài khoản", exact=True).count(), 0)
            self.assertTrue(page.get_by_text("Link tạo tài khoản đã sẵn sàng").is_visible())
            self.assertTrue(page.get_by_role("button", name="Sao chép link").is_visible())
            self.assertEqual(page.get_by_text("Mã mời").count(), 0)
            self.assertEqual(page.get_by_text("24 giờ").count(), 0)
            page.get_by_role("button", name="Sao chép link").click()
            self.assertTrue(page.get_by_role("button", name="✓ Đã sao chép").is_visible())
            copied_url = page.evaluate("window.__copiedAccountLink")
            parsed_url = urlsplit(copied_url)
            self.assertEqual(parsed_url.scheme, "http")
            self.assertEqual(parsed_url.netloc, urlsplit(self.live_server_url).netloc)
            self.assertEqual(parsed_url.path, reverse("dang_ky"))
            self.assertNotEqual(parsed_url.hostname, "dang-ky")
            self.assertRegex(parse_qs(parsed_url.query)["resident_invitation"][0], r"^[A-Za-z0-9_-]{43}$")
            recipient_context = browser.new_context(viewport={"width": 1440, "height": 900})
            recipient = recipient_context.new_page()
            recipient_response = recipient.goto(copied_url, wait_until="networkidle")
            self.assertEqual(recipient_response.status, 200)
            registration_form = recipient.locator("main form[data-p6i-form]")
            self.assertTrue(registration_form.is_visible())
            for name in ("ho_ten", "so_dien_thoai", "email", "cccd"):
                self.assertEqual(registration_form.locator(f'[name="{name}"]').count(), 0)
            recipient_context.close()
            page.evaluate("window.scrollTo(0, 0)")
            page.screenshot(path=r"D:\NDT_MOTEL\resident-account-ux-01a-desktop.png")
            self.assertEqual(page.url, self.live_server_url + reverse("nguoi_o_cung_cua_toi"))
            page.reload(wait_until="networkidle")
            page.get_by_role("button", name="Gửi link tạo tài khoản").click()
            page.locator("[data-account-link-result]").wait_for(state="visible")
            self.assertTrue(page.get_by_text("Link tạo tài khoản đã sẵn sàng").is_visible())
            self.assertFalse(console_errors)
            self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), page.evaluate("document.documentElement.clientWidth"))
            context.close(); browser.close()

    def test_desktop_linked_resident_hides_invitation_action(self):
        from playwright.sync_api import sync_playwright

        LienKetDanhTinhDaXacMinh.objects.create(
            user=self.claimant, danh_tinh=self.identity, verified_at=timezone.now(),
            verified_by=self.owner, active_user_key=self.claimant.pk,
            active_identity_key=self.identity.pk,
        )
        owner_client = Client(); owner_client.force_login(self.owner)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": owner_client.cookies[settings.SESSION_COOKIE_NAME].value, "url": self.live_server_url}])
            page = context.new_page()
            page.goto(self.live_server_url + reverse("nguoi_o_cung_cua_toi"), wait_until="networkidle")
            self.assertTrue(page.get_by_text("✓ Đã có tài khoản", exact=True).is_visible())
            self.assertEqual(page.get_by_role("button", name="Gửi link tạo tài khoản").count(), 0)
            self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), page.evaluate("document.documentElement.clientWidth"))
            context.close(); browser.close()
