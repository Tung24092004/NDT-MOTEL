from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from PIL import Image
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from core.dich_vu.tra_phong import (
    tao_yeu_cau_tra_phong,
    xac_nhan_ban_giao_va_tra_phong,
)
from core.models import (
    ChuyenGiaoNguoiThueChinh,
    ChungTuThanhToan,
    CoSo,
    DanhTinhNguoiOCung,
    DatPhong,
    FaceProfile,
    HoaDon,
    HopDong,
    LienKetDanhTinhDaXacMinh,
    NguoiOCungPhong,
    NguoiThue,
    Phong,
    QuyenRaVao,
    QuyetToanCocTraPhong,
    ThanhToanCocDatPhong,
)


def evidence_upload(name):
    buffer = BytesIO()
    Image.new("RGB", (2, 2), "white").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


class PrimaryTenantHandoverTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.admin = User.objects.create_user("handover-admin", is_staff=True)
        self.old_user = User.objects.create_user("handover-old")
        self.old_tenant = NguoiThue.objects.create(
            tai_khoan=self.old_user, ho_ten="A", so_dien_thoai="0900000001",
            cccd="000000000101",
        )
        facility = CoSo.objects.create(ten_co_so="Handover", dia_chi="Test", quan="Test")
        self.room = Phong.objects.create(
            co_so=facility, so_phong="P205", gia_thue=Decimal("3000000"),
            dien_tich=20, tien_coc_mac_dinh=Decimal("3000000"),
            che_do_dien="phi_co_dinh",
            phi_dien_co_dinh=Decimal("0"),
            tien_nuoc_moi_khoi=Decimal("0"),
            phi_dich_vu=Decimal("0"),
        )
        self.booking = DatPhong.objects.create(
            nguoi_thue=self.old_tenant, phong=self.room, ma_hien_thi="DP-HO-001",
            ngay_nhan_phong=self.today.replace(day=1),
            ngay_tra_du_kien=self.today + timedelta(days=90),
            so_thang_thue=4, tien_coc_du_kien=Decimal("3000000"),
            trang_thai="da_duyet",
        )
        self.payment = ThanhToanCocDatPhong.objects.create(
            dat_phong=self.booking,
            so_tien=Decimal("3000000"),
            so_tien_thuc_nhan=Decimal("3000000"),
            so_lan=1,
            trang_thai="da_xac_nhan",
            nguon_xac_nhan="admin_manual",
            thoi_diem_xac_nhan=timezone.now(),
            thoi_diem_admin_xac_nhan=timezone.now(),
            thoi_diem_thuc_nhan=timezone.now(),
            ma_giao_dich_ngan_hang_xac_nhan="DEP-HANDOVER-001",
            ma_giao_dich_ngan_hang_xac_nhan_chuan="DEP-HANDOVER-001",
            nguoi_xac_nhan=self.admin,
        )
        ChungTuThanhToan.objects.create(
            giao_dich_coc=self.payment,
            nguoi_tai_len=self.old_user,
            anh=evidence_upload("handover-deposit.png"),
            mime_type="image/png",
            ma_doi_chieu=self.payment.ma_tham_chieu,
            trang_thai="da_chap_nhan",
            nguoi_xu_ly=self.admin,
            thoi_diem_xu_ly=timezone.now(),
            nguon_chap_nhan="admin",
        )
        self.contract = HopDong.objects.create(
            dat_phong=self.booking, so_hop_dong="HD-HANDOVER-001",
            ngay_bat_dau=self.booking.ngay_nhan_phong,
            ngay_ket_thuc=self.booking.ngay_tra_du_kien,
            tien_thue_thang=Decimal("3000000"), tien_coc=Decimal("3000000"),
            tien_coc_thuc_nhan=Decimal("3000000"), trang_thai="dang_hieu_luc",
        )
        self.old_right = QuyenRaVao.objects.create(
            phong=self.room, nguoi_thue=self.old_tenant, hop_dong=self.contract,
            nguon_cap="thu_cong", loai_quyen="chu_phong", trang_thai="hoat_dong",
            ngay_bat_dau=self.contract.ngay_bat_dau,
            ngay_ket_thuc=self.contract.ngay_ket_thuc,
        )
        self.b = self._resident("B", "000000000102", self.today - timedelta(days=10))
        self.c = self._resident("C", "000000000103", self.today - timedelta(days=5))

    def _resident(self, name, cccd, joined):
        user = User.objects.create_user(f"handover-{name.lower()}")
        identity = DanhTinhNguoiOCung.objects.create(cccd=cccd)
        link = LienKetDanhTinhDaXacMinh.objects.create(
            user=user, danh_tinh=identity, verified_at=timezone.now(),
            verified_by=self.admin, active_user_key=user.pk, active_identity_key=identity.pk,
        )
        tenant = NguoiThue.objects.create(
            tai_khoan=user, ho_ten=name, so_dien_thoai=f"09000000{len(name)}2", cccd=cccd,
            trang_thai_luu_tru="da_tra_phong",
        )
        resident = NguoiOCungPhong.objects.create(
            hop_dong=self.contract, identity=identity, ho_ten=name, cccd=cccd,
            ngay_vao=joined, trang_thai="dang_o", da_xac_minh_boi_admin=True,
        )
        right = QuyenRaVao.objects.create(
            phong=self.room, nguoi_o_cung=resident, hop_dong=self.contract,
            nguon_cap="duyet_ghep", loai_quyen="nguoi_o_cung", trang_thai="hoat_dong",
            ngay_bat_dau=joined, ngay_ket_thuc=self.contract.ngay_ket_thuc,
        )
        return {"user": user, "identity": identity, "link": link, "tenant": tenant,
                "resident": resident, "right": right}

    def _request(self, key="primary-handover"):
        request, _ = tao_yeu_cau_tra_phong(
            actor=self.old_user, contract_id=self.contract.pk,
            ngay_tra_du_kien=self.today, idempotency_key=key,
            ngan_hang_nhan="Test Bank",
            so_tai_khoan_nhan="0123456789",
            chu_tai_khoan_nhan="HANDOVER OLD TENANT",
        )
        return request

    def test_earliest_resident_becomes_primary_and_retry_is_idempotent(self):
        FaceProfile.objects.create(
            danh_tinh_nguoi_o_cung=self.b["identity"], loai_chu_the="nguoi_o_cung",
            dong_y_du_lieu_khuon_mat=True,
        )
        request = self._request()
        completed, changed = xac_nhan_ban_giao_va_tra_phong(
            request_id=request.pk, actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )
        retry, retry_changed = xac_nhan_ban_giao_va_tra_phong(
            request_id=request.pk, actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )
        current_invoice = HoaDon.objects.get(
            hop_dong=self.contract, thang=self.today.month, nam=self.today.year,
        )

        self.assertTrue(changed)
        self.assertFalse(retry_changed)
        self.assertEqual(completed.pk, retry.pk)
        self.booking.refresh_from_db()
        self.contract.refresh_from_db()
        self.room.refresh_from_db()
        self.b["resident"].refresh_from_db()
        self.c["resident"].refresh_from_db()
        self.old_right.refresh_from_db()
        self.b["right"].refresh_from_db()
        current_invoice.refresh_from_db()
        self.assertEqual(self.booking.nguoi_thue_id, self.b["tenant"].pk)
        self.assertEqual(self.contract.trang_thai, "dang_hieu_luc")
        self.assertEqual(self.room.trang_thai, "dang_thue")
        self.assertEqual(self.b["resident"].trang_thai, "da_roi")
        self.assertEqual(self.c["resident"].trang_thai, "dang_o")
        self.assertEqual(self.old_right.trang_thai, "bi_thu_hoi")
        self.assertEqual(self.b["right"].trang_thai, "bi_thu_hoi")
        self.assertTrue(QuyenRaVao.objects.filter(
            hop_dong=self.contract,
            nguoi_thue=self.b["tenant"],
            loai_quyen="chu_phong",
            trang_thai="hoat_dong",
        ).exists())
        self.assertTrue(FaceProfile.objects.filter(
            nguoi_thue=self.b["tenant"], loai_chu_the="nguoi_thue",
        ).exists())
        self.assertEqual(current_invoice.nguoi_chiu_trach_nhiem_id, self.old_tenant.pk)
        self.assertEqual(current_invoice.con_no, current_invoice.tong_tien)
        self.assertEqual(ChuyenGiaoNguoiThueChinh.objects.count(), 1)
        self.assertFalse(QuyetToanCocTraPhong.objects.exists())
        handover = ChuyenGiaoNguoiThueChinh.objects.get()
        self.assertEqual(handover.tien_coc_chuyen_quyen, Decimal("3000000"))
        self.assertEqual(handover.nguoi_thue_moi_id, self.b["tenant"].pk)
        next_period = handover.ngay_hieu_luc_tai_chinh
        next_invoice = HoaDon.objects.create(
            hop_dong=self.contract, thang=next_period.month, nam=next_period.year,
            tien_phong=Decimal("3000000"), han_thanh_toan=next_period,
        )
        self.assertEqual(next_invoice.nguoi_chiu_trach_nhiem_id, self.b["tenant"].pk)

    def test_single_remaining_resident_is_selected(self):
        self.b["resident"].trang_thai = "da_roi"
        self.b["resident"].ngay_ra = self.today
        self.b["resident"].save()
        request = self._request("single-successor")
        xac_nhan_ban_giao_va_tra_phong(
            request_id=request.pk, actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.nguoi_thue_id, self.c["tenant"].pk)

    def test_missing_successor_tenant_profile_rolls_back(self):
        earlier_user = User.objects.create_user("handover-invalid")
        identity = DanhTinhNguoiOCung.objects.create(cccd="000000000104")
        LienKetDanhTinhDaXacMinh.objects.create(
            user=earlier_user, danh_tinh=identity, verified_at=timezone.now(),
            verified_by=self.admin, active_user_key=earlier_user.pk,
            active_identity_key=identity.pk,
        )
        NguoiOCungPhong.objects.create(
            hop_dong=self.contract, identity=identity, ho_ten="Invalid",
            cccd=identity.cccd, ngay_vao=self.today - timedelta(days=15),
            trang_thai="dang_o", da_xac_minh_boi_admin=True,
        )
        request = self._request("invalid-successor")
        with self.assertRaises(ValidationError):
            xac_nhan_ban_giao_va_tra_phong(
                request_id=request.pk, actor=self.admin,
                tinh_trang_ban_giao="san_sang_cho_thue",
            )
        self.booking.refresh_from_db()
        request.refresh_from_db()
        self.assertEqual(self.booking.nguoi_thue_id, self.old_tenant.pk)
        self.assertEqual(request.trang_thai, "cho_xac_nhan")
        self.assertFalse(ChuyenGiaoNguoiThueChinh.objects.exists())

    def test_no_remaining_resident_uses_existing_checkout(self):
        for item in (self.b, self.c):
            item["resident"].trang_thai = "da_roi"
            item["resident"].ngay_ra = self.today
            item["resident"].save()
        request = self._request("no-successor")
        xac_nhan_ban_giao_va_tra_phong(
            request_id=request.pk, actor=self.admin,
            tinh_trang_ban_giao="san_sang_cho_thue",
        )
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.trang_thai, "da_huy")
        self.assertFalse(ChuyenGiaoNguoiThueChinh.objects.exists())
