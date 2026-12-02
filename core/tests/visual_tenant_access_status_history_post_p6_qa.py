"""Isolated browser QA for the tenant access status/history read model."""

import json
import os
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from core.models import CoSo, DatPhong, HopDong, LichSuRaVao, NguoiThue, Phong, QuyenRaVao


class TenantAccessStatusHistoryBrowserQA(StaticLiveServerTestCase):
    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict["NAME"] != "test_ndt_motel":
            raise RuntimeError("Browser QA requires isolated test_ndt_motel.")

    def setUp(self):
        today = timezone.localdate()
        self.owner_user = User.objects.create_user("access-owner")
        self.empty_user = User.objects.create_user("access-empty")
        self.admin = User.objects.create_user("access-admin", is_staff=True)
        self.owner = NguoiThue.objects.create(
            tai_khoan=self.owner_user,
            ho_ten="Nguyễn Minh Quyền Truy Cập",
            cccd="000000009801",
            so_dien_thoai="0900009801",
        )
        NguoiThue.objects.create(
            tai_khoan=self.empty_user,
            ho_ten="Người thuê chưa có lịch sử",
            cccd="000000009802",
            so_dien_thoai="0900009802",
        )
        facility = CoSo.objects.create(
            ten_co_so="Cơ sở Tenant Access với tên dài để kiểm tra xuống dòng",
            dia_chi="Dữ liệu kiểm thử cô lập",
            quan="Quận QA",
        )
        self.room = Phong.objects.create(
            co_so=facility,
            so_phong="ACCESS-01",
            gia_thue=Decimal("2500000"),
            dien_tich=Decimal("25"),
            so_nguoi_toi_da=2,
        )
        booking = DatPhong.objects.create(
            nguoi_thue=self.owner,
            phong=self.room,
            ngay_nhan_phong=today,
            ngay_tra_du_kien=today + timedelta(days=90),
            so_thang_thue=3,
            trang_thai="da_duyet",
        )
        contract = HopDong.objects.create(
            dat_phong=booking,
            so_hop_dong="ACCESS-BROWSER-01",
            ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=90),
            tien_thue_thang=Decimal("2500000"),
            trang_thai="dang_hieu_luc",
        )
        self.right = QuyenRaVao.objects.create(
            phong=self.room,
            nguoi_thue=self.owner,
            hop_dong=contract,
            nguon_cap="face_id",
            loai_quyen="chu_phong",
            trang_thai="hoat_dong",
            ngay_bat_dau=today,
            ngay_ket_thuc=today + timedelta(days=90),
            ma_the="BROWSER-PRIVATE-PIN",
        )
        QuyenRaVao.objects.create(
            phong=self.room,
            nguoi_thue=self.owner,
            hop_dong=contract,
            nguon_cap="thu_cong",
            loai_quyen="chu_phong",
            trang_thai="bi_thu_hoi",
            ngay_bat_dau=today - timedelta(days=30),
            ngay_ket_thuc=today - timedelta(days=1),
            ghi_chu="Quyền cũ được giữ để người thuê đối chiếu trạng thái.",
        )
        for index in range(23):
            LichSuRaVao.objects.create(
                quyen_ra_vao=self.right,
                phong=self.room,
                nguoi_thue=self.owner,
                loai_su_kien="vao" if index % 2 == 0 else "ra",
                nguon="camera" if index % 2 == 0 else "thu_cong",
                ket_qua="cho_phep" if index % 2 == 0 else "tu_choi",
                thoi_diem=timezone.now() - timedelta(hours=index),
                ghi_chu=(
                    "[CHO PHÉP] Đã xác thực quyền truy cập của chính người thuê."
                    if index % 2 == 0
                    else "[TỪ CHỐI] Bản ghi kiểm thử lý do dài để xác nhận xuống dòng an toàn."
                ),
            )

    def _cookie(self, user):
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def _output(self):
        relative = os.environ.get(
            "NDT_TENANT_ACCESS_QA_OUTPUT",
            "tenant_access_status_history_post_p6_20261012/after",
        )
        output = Path(settings.BASE_DIR) / "luu_tru" / "kiem_thu" / relative
        output.mkdir(parents=True, exist_ok=True)
        return output

    def test_browser_matrix(self):
        output = self._output()
        route = reverse("quyen_va_lich_su_ra_vao_cua_toi")
        sessions = {
            "owner": self._cookie(self.owner_user),
            "empty": self._cookie(self.empty_user),
            "admin": self._cookie(self.admin),
        }
        states = (
            ("owner_populated", "owner", route, "module"),
            ("owner_no_result", "owner", route + "?loai=vao&nguon=thu_cong", "module"),
            ("owner_page_2", "owner", route + "?page=2", "module"),
            ("other_tenant_empty", "empty", route, "module"),
            ("guest_redirect", None, route, "login"),
            ("admin_redirect", "admin", route, "admin"),
            ("admin_permission_regression", "admin", reverse("quan_ly_quyen_ra_vao"), "admin-smart"),
            ("admin_history_regression", "admin", reverse("quan_ly_lich_su_ra_vao"), "admin-smart"),
        )
        viewports = {"1440": (1440, 900), "390": (390, 844)}
        results = []
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            for name, role, path, expected in states:
                for viewport_name, (width, height) in viewports.items():
                    context = browser.new_context(viewport={"width": width, "height": height})
                    if role:
                        context.add_cookies([{
                            "name": settings.SESSION_COOKIE_NAME,
                            "value": sessions[role],
                            "url": self.live_server_url,
                        }])
                    page = context.new_page()
                    console_errors = []
                    failed_requests = []
                    bad_responses = []
                    page.on(
                        "console",
                        lambda message: console_errors.append(
                            f"{message.type}:{message.text}"
                        ) if message.type == "error" else None,
                    )
                    page.on("pageerror", lambda error: console_errors.append(str(error)))
                    page.on("requestfailed", lambda request: failed_requests.append(request.url))
                    page.on(
                        "response",
                        lambda response: bad_responses.append(
                            f"{response.status}:{response.url}"
                        ) if response.status >= 400 else None,
                    )
                    response = page.goto(self.live_server_url + path, wait_until="networkidle")
                    data = page.evaluate(
                        """expected => {
                            const root = document.querySelector('.ndt-tenant-access-read-model');
                            const scope = root || document;
                            const controls = [...scope.querySelectorAll('a[href], button, input, select')]
                                .filter(el => !el.hidden && getComputedStyle(el).display !== 'none');
                            const first = controls[0];
                            if (first) first.focus();
                            const focus = first ? getComputedStyle(first) : null;
                            const cells = [...scope.querySelectorAll('tbody td')];
                            const bodyText = document.body.innerText;
                            return {
                                expected,
                                rootCount: document.querySelectorAll('.ndt-f5.ndt-tenant-access-read-model').length,
                                adminRootCount: document.querySelectorAll('.ndt-smart-room-management').length,
                                cw: document.documentElement.clientWidth,
                                sw: document.documentElement.scrollWidth,
                                mainHeading: !!scope.querySelector('h1'),
                                unlabeledControls: controls.filter(el => {
                                    if (el.tagName === 'A' || el.tagName === 'BUTTON') return !el.innerText.trim() && !el.getAttribute('aria-label');
                                    return !el.labels || el.labels.length === 0;
                                }).length,
                                smallTargets: controls.filter(el => {
                                    const r = el.getBoundingClientRect();
                                    return r.width > 0 && r.height > 0 && (r.width < 44 || r.height < 44);
                                }).map(el => `${el.tagName}#${el.id}:${Math.round(el.getBoundingClientRect().width)}x${Math.round(el.getBoundingClientRect().height)}`),
                                focusVisible: !first || ((focus.outlineStyle !== 'none' && focus.outlineWidth !== '0px') || focus.boxShadow !== 'none'),
                                cellCount: cells.length,
                                labeledCells: cells.filter(cell => cell.hasAttribute('data-label')).length,
                                brokenImages: [...scope.querySelectorAll('img')].filter(img => img.complete && img.naturalWidth === 0).length,
                                hasPrivatePin: bodyText.includes('BROWSER-PRIVATE-PIN'),
                                hasFaceImage: [...scope.querySelectorAll('img')].some(img => (img.src || '').includes('face-profile')),
                                p5Asset: [...document.styleSheets].some(sheet => (sheet.href || '').includes('/foundation/p5.css')),
                                moduleAsset: [...document.styleSheets].some(sheet => (sheet.href || '').includes('/tenant_access_history_post_p6.css')),
                            };
                        }""",
                        expected,
                    )
                    filename = f"{name}_{viewport_name}.png"
                    page.screenshot(path=str(output / filename), full_page=True)
                    item = {
                        "screen": name,
                        "role": role or "guest",
                        "requested_url": path,
                        "final_url": page.url,
                        "viewport": viewport_name,
                        "status": response.status if response else None,
                        "overflow": data["sw"] > data["cw"],
                        "console_errors": console_errors,
                        "failed_requests": failed_requests,
                        "bad_responses": bad_responses,
                        "root_count": data["rootCount"],
                        "admin_root_count": data["adminRootCount"],
                        "main_heading": data["mainHeading"],
                        "unlabeled_controls": data["unlabeledControls"],
                        "small_targets": data["smallTargets"],
                        "focus_visible": data["focusVisible"],
                        "table_cells": data["cellCount"],
                        "labeled_cells": data["labeledCells"],
                        "broken_images": data["brokenImages"],
                        "has_private_pin": data["hasPrivatePin"],
                        "has_face_image": data["hasFaceImage"],
                        "p5_asset": data["p5Asset"],
                        "module_asset": data["moduleAsset"],
                        "screenshot": filename,
                    }
                    results.append(item)
                    self.assertEqual(item["status"], 200, item)
                    self.assertFalse(item["overflow"], item)
                    self.assertEqual(item["console_errors"], [], item)
                    self.assertEqual(item["failed_requests"], [], item)
                    self.assertEqual(item["bad_responses"], [], item)
                    self.assertEqual(item["broken_images"], 0, item)
                    self.assertTrue(item["main_heading"], item)
                    self.assertFalse(item["has_private_pin"], item)
                    self.assertFalse(item["has_face_image"], item)
                    if expected == "module":
                        self.assertEqual(item["root_count"], 1, item)
                        self.assertTrue(item["p5_asset"], item)
                        self.assertTrue(item["module_asset"], item)
                        self.assertEqual(item["unlabeled_controls"], 0, item)
                        self.assertEqual(item["small_targets"], [], item)
                        self.assertTrue(item["focus_visible"], item)
                        self.assertEqual(item["table_cells"], item["labeled_cells"], item)
                    elif expected == "admin-smart":
                        self.assertEqual(item["admin_root_count"], 1, item)
                    else:
                        self.assertEqual(item["root_count"], 0, item)
                    context.close()
            browser.close()

        (output / "results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self.assertEqual(len(results), 16)
