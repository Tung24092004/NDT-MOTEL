from datetime import timedelta
from decimal import Decimal

from django.urls import reverse

from core.dich_vu.vong_doi_hop_dong import contract_admin_actions, dong_bo_vong_doi_hop_dong
from core.du_lieu_test.du_lieu_test_nghiep_vu import BusinessFixture
from core.models import FaceProfile, HoaDon, LichSuHopDong, LichSuThanhToan, NhatKyThaoTac, YeuCauGiaHanHopDong, PhuLucHopDong
from core.quy_tac_nghiep_vu import eligible_permissions
from core.views_hop_dong import xu_ly_hop_dong
from core.views_gia_han import xu_ly_yeu_cau_gia_han
from django.contrib.messages import get_messages


class ContractLifecycleCompletionTests(BusinessFixture):
    def test_renewal_approval_and_duplicate(self):
        contract = self.contract('sap_het_han', start=self.today-timedelta(days=60), end=self.today+timedelta(days=10))
        right = self.permission(ngay_ket_thuc=contract.ngay_ket_thuc)
        renewal = YeuCauGiaHanHopDong.objects.create(hop_dong=contract, nguoi_yeu_cau=self.tenant,
            so_thang_gia_han=2, ngay_ket_thuc_cu=contract.ngay_ket_thuc,
            ngay_ket_thuc_de_xuat=contract.ngay_ket_thuc+timedelta(days=60))
        _, req = self.post(xu_ly_yeu_cau_gia_han, renewal, {'hanh_dong': 'duyet'}, self.admin)
        renewal.refresh_from_db(); contract.refresh_from_db(); right.refresh_from_db()
        self.assertEqual(renewal.trang_thai, 'da_duyet', [str(x) for x in get_messages(req)])
        self.assertEqual(contract.ngay_ket_thuc, renewal.ngay_ket_thuc_de_xuat)
        self.assertEqual(right.ngay_ket_thuc, renewal.ngay_ket_thuc_de_xuat)
        self.assertEqual(contract.trang_thai, 'dang_hieu_luc')
        self.assertTrue(LichSuHopDong.objects.filter(hop_dong=contract, hanh_dong='gia_han').exists())
        self.assertEqual(PhuLucHopDong.objects.filter(yeu_cau_gia_han=renewal).count(), 1)
        self.post(xu_ly_yeu_cau_gia_han, renewal, {'hanh_dong': 'duyet'}, self.admin)
        self.assertEqual(PhuLucHopDong.objects.filter(yeu_cau_gia_han=renewal).count(), 1)

    def test_renewal_stale_and_expired_are_rejected(self):
        contract = self.contract('sap_het_han', start=self.today-timedelta(days=60), end=self.today+timedelta(days=10))
        renewal = YeuCauGiaHanHopDong.objects.create(hop_dong=contract, nguoi_yeu_cau=self.tenant,
            so_thang_gia_han=2, ngay_ket_thuc_cu=contract.ngay_ket_thuc-timedelta(days=1),
            ngay_ket_thuc_de_xuat=contract.ngay_ket_thuc+timedelta(days=60))
        self.post(xu_ly_yeu_cau_gia_han, renewal, {'hanh_dong': 'duyet'}, self.admin)
        self.assertFalse(PhuLucHopDong.objects.filter(yeu_cau_gia_han=renewal).exists())
        contract.ngay_ket_thuc = self.today-timedelta(days=1)
        contract.save(update_fields=['ngay_ket_thuc'])
        self.post(xu_ly_yeu_cau_gia_han, renewal, {'hanh_dong': 'duyet'}, self.admin)
        renewal.refresh_from_db()
        self.assertEqual(renewal.trang_thai, 'cho_duyet')
        self.assertFalse(PhuLucHopDong.objects.filter(yeu_cau_gia_han=renewal).exists())

    def test_admin_actions_render_for_actual_states(self):
        contract = self.contract('nhap')
        self.client.force_login(self.admin)
        url = reverse('chi_tiet_hop_dong', args=[contract.pk])
        self.assertContains(self.client.get(url), 'value="huy"')
        contract.trang_thai = 'cho_kich_hoat'; contract.save(update_fields=['trang_thai'])
        self.assertNotContains(self.client.get(url), 'value="huy"')
        contract.trang_thai = 'dang_hieu_luc'; contract.save(update_fields=['trang_thai'])
        self.assertContains(self.client.get(url), 'value="cham_dut"')
        contract.trang_thai = 'da_huy'; contract.save(update_fields=['trang_thai'])
        self.assertNotContains(self.client.get(url), 'value="cham_dut"')

    def test_action_matrix_and_legacy_activation(self):
        contract = self.contract('cho_hieu_luc')
        actions = contract_admin_actions(contract)
        self.assertFalse(actions['activate'])
        self.assertFalse(actions['terminate'])
        self.post(xu_ly_hop_dong, contract, {'hanh_dong': 'kich_hoat'}, self.admin)
        dong_bo_vong_doi_hop_dong(contract)
        contract.refresh_from_db()
        self.assertEqual(contract.trang_thai, 'cho_hieu_luc')
        self.assertIsNone(contract.ngay_ky)
        for state, cancel, terminate in [
            ('nhap', True, False), ('cho_nguoi_thue_xac_nhan', True, False),
            ('yeu_cau_chinh_sua', True, False), ('cho_kich_hoat', False, False),
            ('dang_hieu_luc', False, True), ('sap_het_han', False, True),
            ('da_huy', False, False), ('da_het_han', False, False),
        ]:
            contract.trang_thai = state
            actions = contract_admin_actions(contract)
            self.assertEqual((actions['cancel'], actions['terminate']), (cancel, terminate), state)

    def test_termination_requires_reason_and_preserves_handoff_and_history(self):
        contract = self.contract()
        resident = self.resident(contract)
        right = self.permission()
        profile = FaceProfile.objects.create(nguoi_thue=self.tenant, loai_chu_the='nguoi_thue')
        invoice = HoaDon.objects.create(hop_dong=contract, thang=1, nam=2026,
            tien_phong=Decimal('1000'), han_thanh_toan=self.today, trang_thai='chua_thanh_toan')
        receipt = LichSuThanhToan.objects.create(hoa_don=invoice, so_tien=Decimal('100'), phuong_thuc='tien_mat')
        self.post(xu_ly_hop_dong, contract, {'hanh_dong': 'cham_dut'}, self.admin)
        contract.refresh_from_db()
        self.assertEqual(contract.trang_thai, 'dang_hieu_luc')
        self.post(xu_ly_hop_dong, contract, {'hanh_dong': 'cham_dut', 'ly_do_huy': 'Tenant request'}, self.admin)
        contract.refresh_from_db(); resident.refresh_from_db(); right.refresh_from_db(); self.room.refresh_from_db()
        self.assertEqual(contract.trang_thai, 'da_huy')
        self.assertEqual(contract.ly_do_huy, 'Tenant request')
        self.assertEqual(resident.trang_thai, 'da_roi')
        self.assertEqual(right.trang_thai, 'bi_thu_hoi')
        self.assertEqual(self.room.trang_thai, 'trong')
        self.assertTrue(FaceProfile.objects.filter(pk=profile.pk).exists())
        self.assertTrue(HoaDon.objects.filter(pk=invoice.pk).exists())
        self.assertTrue(LichSuThanhToan.objects.filter(pk=receipt.pk).exists())
        self.assertTrue(LichSuHopDong.objects.filter(hop_dong=contract, noi_dung__contains='Tenant request').exists())
        self.assertTrue(NhatKyThaoTac.objects.filter(doi_tuong_id=contract.pk, tieu_de__contains=contract.so_hop_dong).exists())
        effects = self.effects()
        self.post(xu_ly_hop_dong, contract, {'hanh_dong': 'cham_dut', 'ly_do_huy': 'again'}, self.admin)
        self.assertEqual(self.effects(), effects)

    def test_expiry_sync_is_explicit_idempotent_and_access_is_date_bound(self):
        contract = self.contract(end=self.today-timedelta(days=1), start=self.today-timedelta(days=90))
        right = self.permission(ngay_ket_thuc=None)
        self.assertFalse(eligible_permissions(type(right).objects.filter(pk=right.pk)).exists())
        self.assertTrue(contract_admin_actions(contract)['sync_expiry'])
        self.client.force_login(self.admin)
        response = self.client.get(reverse('chi_tiet_hop_dong', args=[contract.pk]))
        self.assertContains(response, 'cap_nhat_trang_thai')
        self.post(xu_ly_hop_dong, contract, {'hanh_dong': 'cap_nhat_trang_thai'}, self.admin)
        contract.refresh_from_db(); right.refresh_from_db()
        self.assertEqual(contract.trang_thai, 'da_het_han')
        self.assertEqual(right.trang_thai, 'het_han')
        effects = self.effects()
        self.post(xu_ly_hop_dong, contract, {'hanh_dong': 'cap_nhat_trang_thai'}, self.admin)
        self.assertEqual(self.effects(), effects)
