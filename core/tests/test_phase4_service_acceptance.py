"""Checkout service acceptance tests against mocks; NEVER touch the real DB.

This tests the actual orchestrator's paths, not just a reconstructed formula.
No fake scenario is presented as a completed live bank transfer.
"""
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from django.core.exceptions import ValidationError
from core.dich_vu import tra_phong


ACTOR = SimpleNamespace(is_authenticated=True, is_staff=True, is_superuser=False, pk=88)


def fake_context():
    room=SimpleNamespace(pk=6, so_phong='PHONG_TEST', trang_thai='dang_thue', dong_bo_trang_thai=MagicMock(), save=MagicMock())
    contract=SimpleNamespace(pk=44, ngay_ket_thuc=date(2030,12,31),trang_thai='dang_hieu_luc',
                             save=MagicMock())
    request=SimpleNamespace(pk=77, hop_dong_id=44, hop_dong=contract, phong_id=6,
                            phong=room, nguoi_thue=SimpleNamespace(pk=11),
                            trang_thai=tra_phong.CHECKOUT_PENDING,
                            kiem_tra_he_thong={}, revision=1,save=MagicMock())
    invoice=SimpleNamespace(pk=123, tong_tien=Decimal('125'))
    plan=SimpleNamespace(thang=11,nam=2026)
    settlement=SimpleNamespace(pk=888, cong_no_chot=Decimal('125'),
                               tien_bu_tru_cong_no=Decimal('100'),
                               so_con_thieu=Decimal('25'),trang_thai_hoan='khong_phat_sinh',
                               get_trang_thai_hoan_display=lambda:'Không phát sinh')
    return request,contract,room,invoice,plan,settlement


class ServiceAcceptance(unittest.TestCase):
    def prepare(self, *, pending=True):
        req,contract,room,invoice,plan,settlement=fake_context()
        if not pending:req.trang_thai=tra_phong.CHECKOUT_COMPLETED
        ctx=[]
        def enter(target, attr, **kw):
            cm=patch.object(target,attr,**kw);ctx.append(cm);return cm.start()
        self.addCleanup(lambda:[cm.stop() for cm in reversed(ctx)])
        locked=enter(tra_phong,'_locked_request',return_value=req)
        contract_lock=enter(tra_phong,'_locked_contract_context',return_value=contract)
        enter(tra_phong.timezone,'localdate',return_value=date(2026,11,22))
        enter(tra_phong,'kiem_tra_dieu_kien_hoan_tat',return_value=SimpleNamespace(du_dieu_kien=True,ly_do=''))
        deposit=enter(tra_phong,'_validate_checkout_deposit',return_value=None)
        pending_evidence=enter(tra_phong,'_ensure_no_pending_invoice_evidence',return_value=None)
        final=enter(tra_phong,'phat_hanh_hoa_don_cuoi',return_value=(invoice,plan))
        handover=enter(tra_phong,'_handover_primary_tenant',return_value=None)
        record=enter(tra_phong,'_record_checkout_deposit_settlement',return_value=(settlement,True))
        lifecycle=enter(tra_phong,'dong_bo_vong_doi_hop_dong',return_value=None)
        room_qs=enter(tra_phong.Phong,'objects')
        room_qs.select_for_update.return_value.get.return_value=room
        history=enter(tra_phong.LichSuHopDong.objects,'create')
        audit=enter(tra_phong,'_audit')
        notify=enter(tra_phong,'create_notification')
        enter(tra_phong,'_financial_snapshot',return_value={'tong_con_no':'25','trang_thai_coc':'da_xac_nhan'})
        return SimpleNamespace(req=req,contract=contract,room=room,final=final,record=record,
                               lifecycle=lifecycle,notify=notify,history=history,
                               audit=audit,deposit=deposit,pending_evidence=pending_evidence,
                               locked=locked,contract_lock=contract_lock,handover=handover)

    def do_checkout(self, **overrides):
        args=dict(request_id=77,actor=ACTOR,tinh_trang_ban_giao=tra_phong.READY_TO_LET)
        args.update(overrides)
        return tra_phong.xac_nhan_ban_giao_va_tra_phong.__wrapped__(**args)

    def test_handover_completes_all_lifecycle_steps_once(self):
        x=self.prepare()
        result,changed=self.do_checkout()
        self.assertIs(result,x.req)
        self.assertTrue(changed)
        self.assertEqual(x.req.trang_thai,tra_phong.CHECKOUT_COMPLETED)
        self.assertEqual(x.req.revision,2)
        self.assertEqual(x.req.kiem_tra_he_thong['quyet_toan_coc_id'],888)
        self.assertEqual(x.req.kiem_tra_he_thong['hoa_don_cuoi_id'],123)
        self.assertEqual(x.contract.trang_thai,'da_huy')
        x.contract.save.assert_called_once()
        x.room.dong_bo_trang_thai.assert_called_once()
        x.final.assert_called_once()
        x.record.assert_called_once()
        x.lifecycle.assert_called_once()
        x.history.assert_called_once()
        x.notify.assert_called_once()
        x.req.save.assert_called_once()

    def test_completed_request_is_noop_without_new_writes(self):
        x=self.prepare(pending=False)
        result,changed=self.do_checkout()
        self.assertIs(result,x.req)
        self.assertFalse(changed)
        x.contract_lock.assert_not_called()
        x.final.assert_not_called()
        x.record.assert_not_called()
        x.req.save.assert_not_called()
        x.notify.assert_not_called()

    def test_invalid_state_does_not_issue_invoice(self):
        x=self.prepare(); x.req.trang_thai='tu_choi'
        with self.assertRaises(ValidationError):self.do_checkout()
        x.final.assert_not_called();x.record.assert_not_called()

    def test_deposit_validation_blocks_invoice(self):
        x=self.prepare();x.deposit.side_effect=ValidationError('Thiếu chứng từ cọc')
        with self.assertRaises(ValidationError):self.do_checkout()
        x.final.assert_not_called();x.record.assert_not_called()

    def test_pending_payment_evidence_blocks_invoice(self):
        x=self.prepare();x.pending_evidence.side_effect=ValidationError('Chứng từ chờ xử lý')
        with self.assertRaises(ValidationError):self.do_checkout()
        x.final.assert_not_called();x.record.assert_not_called()

    def test_final_invoice_failure_prevents_settlement_and_contract_close(self):
        x=self.prepare();x.final.side_effect=ValidationError('Hóa đơn cuối không hợp lệ')
        with self.assertRaises(ValidationError):self.do_checkout()
        x.record.assert_not_called();x.contract.save.assert_not_called()
        x.history.assert_not_called();x.notify.assert_not_called()

    def test_settlement_failure_prevents_contract_close(self):
        x=self.prepare();x.record.side_effect=ValidationError('Không thể phân bổ cọc')
        with self.assertRaises(ValidationError):self.do_checkout()
        x.contract.save.assert_not_called();x.history.assert_not_called()
        x.notify.assert_not_called()

    def test_refund_reference_must_not_be_used_to_bypass_evidence(self):
        x=self.prepare()
        with self.assertRaises(ValidationError):self.do_checkout(refund_reference='CONFIRMREF123')
        x.final.assert_not_called();x.record.assert_not_called()

    def test_non_admin_never_completes(self):
        x=self.prepare()
        with self.assertRaises(ValidationError):self.do_checkout(actor=SimpleNamespace(is_authenticated=True,is_staff=False,is_superuser=False))
        x.locked.assert_not_called();x.final.assert_not_called()

    def test_maintenance_room_is_marked_only_after_empty(self):
        x=self.prepare();x.room.trang_thai='trong'
        result,changed=self.do_checkout(tinh_trang_ban_giao=tra_phong.MAINTENANCE_REQUIRED)
        self.assertTrue(changed)
        self.assertEqual(x.room.trang_thai,'bao_tri')
        x.room.save.assert_called_once()

    def test_maintenance_cannot_override_occupied_room(self):
        x=self.prepare();x.room.trang_thai='dang_thue'
        with self.assertRaises(ValidationError):self.do_checkout(tinh_trang_ban_giao=tra_phong.MAINTENANCE_REQUIRED)
        x.req.save.assert_not_called()
        x.notify.assert_not_called()

    def test_atomic_wrappers_present(self):
        self.assertTrue(hasattr(tra_phong.xac_nhan_ban_giao_va_tra_phong,'__wrapped__'))
        self.assertTrue(hasattr(tra_phong.xac_nhan_da_hoan_tien_coc_tra_phong,'__wrapped__'))

if __name__=='__main__':unittest.main()
