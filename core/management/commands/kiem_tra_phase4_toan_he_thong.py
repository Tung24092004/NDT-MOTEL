"""Audit ALL rooms, checkouts and settlements safely (read-only by design)."""
from collections import Counter
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db.models import Sum
from core.models import ChungTuDieuChinhHoaDon, LichSuThanhToan
from core.dich_vu.kiem_tra_chenh_lech_quyet_toan import kiem_tra_chenh_lech
from core.models import (Phong, HopDong, HoaDon, YeuCauTraPhong,
                         QuyetToanCocTraPhong, BuTruCongNoBangCoc)
from core.dich_vu.tra_phong import danh_gia_kha_nang_xac_nhan_quyet_toan
from core.dich_vu.kiem_toan_tra_phong_toan_he_thong import kiem_tra_quyet_toan



def _explain_adjustment_delta(request, settlement, invoices, result):
    """Explain only an independently reconstructed adjustment-only delta."""

    if result.loi != ("HISTORICAL_SNAPSHOT_DELTA_UNEXPLAINED",):
        return None

    if result.chenhlech >= 0:
        return None

    cutoff = settlement.ngay_tao

    if cutoff is None:
        return None

    invoices = list(invoices)

    if not invoices:
        return None

    ids = [invoice.pk for invoice in invoices]

    if any(
        invoice.ngay_phat_hanh is None
        or invoice.ngay_phat_hanh > cutoff
        for invoice in invoices
    ):
        return None

    if any(
        invoice.hop_dong_id != request.hop_dong_id
        or invoice.nguoi_chiu_trach_nhiem_id != request.nguoi_thue_id
        for invoice in invoices
    ):
        return None

    # Conservative first version: no receipt-backed cases are inferred.
    # These continue to require independent reconciliation.
    if LichSuThanhToan.objects.filter(hoa_don_id__in=ids).exists():
        return None

    all_adjustments = list(
        ChungTuDieuChinhHoaDon.objects.filter(
            hoa_don_goc_id__in=ids,
        ).order_by("thoi_diem", "pk")
    )

    if not all_adjustments:
        return None

    if any(item.thoi_diem <= cutoff for item in all_adjustments):
        return None

    references = set()
    document_total = Decimal("0")

    for item in all_adjustments:

        reference = str(item.ma_chung_tu or "").strip()
        reason = str(item.ly_do or "").strip()
        amount = Decimal(str(item.so_tien))

        if not reference or not reason:
            return None

        if not item.nguoi_thuc_hien_id:
            return None

        if reference in references:
            return None

        if not amount.is_finite() or amount <= 0:
            return None

        references.add(reference)
        document_total += amount

    historical_invoice_debt = sum(
        (Decimal(str(invoice.con_no_goc)) for invoice in invoices),
        Decimal("0"),
    )

    historical_expected = (
        Decimal(str(settlement.cong_no_chot))
        - Decimal(str(settlement.tien_bu_tru_cong_no))
    )

    if historical_invoice_debt != historical_expected:
        return None

    applied_adjustment = sum(
        (
            Decimal(str(invoice.con_no_goc))
            - Decimal(str(invoice.con_no))
            for invoice in invoices
        ),
        Decimal("0"),
    )

    if applied_adjustment != document_total:
        return None

    explanation = kiem_tra_chenh_lech(
        snapshot=settlement.so_con_thieu,
        current=result.can_theo_doi,
        verified_adjustment=applied_adjustment,
        verified_payment=0,
        evidence_complete=True,
    )

    if explanation.trang_thai != "EXPLAINED_ADJUSTMENT":
        return None

    return explanation


class Command(BaseCommand):
    help = 'Kiem tra Phase 4 tren TAT CA phong va hop dong; KHONG GHI DATABASE.'

    def add_arguments(self, parser):
        parser.add_argument('--only-issues', action='store_true',
                            help='Chi hien cac yeu cau can xu ly hoac doi chieu')
        parser.add_argument('--room', type=str, default=None,
                            help='Chi loc mot phong de debug, mac dinh kiem tra TAT CA')
        parser.add_argument('--max-details', type=int, default=200,
                            help='Gioi han so dong chi tiet; thong ke van tinh toan toan bo')

    def handle(self, *args, **options):
        if not 0 <= options['max_details'] <= 10000:
            raise ValueError('--max-details must be 0..10000')
        phong_qs=Phong.objects.all()
        if options['room']:
            phong_qs=phong_qs.filter(so_phong=options['room'])
        phong_ids=list(phong_qs.values_list('pk',flat=True))
        rooms=len(phong_ids)
        hop_dong_qs=HopDong.objects.filter(dat_phong__phong_id__in=phong_ids)
        contract_ids=list(hop_dong_qs.values_list('pk',flat=True))
        requests=list(YeuCauTraPhong.objects.filter(
            hop_dong_id__in=contract_ids,
        ).select_related('hop_dong','phong','nguoi_thue').order_by('pk'))
        settlements={s.yeu_cau_tra_phong_id:s for s in QuyetToanCocTraPhong.objects.filter(
            yeu_cau_tra_phong_id__in=[r.pk for r in requests]
        )}
        allocation={r['quyet_toan_id']:r['tong'] or Decimal('0') for r in
                    BuTruCongNoBangCoc.objects.filter(quyet_toan__in=settlements.values())
                    .values('quyet_toan_id').annotate(tong=Sum('so_tien'))}
        counted=Counter(); details=0
        for request in requests:
            settlement=settlements.get(request.pk)
            if settlement is None:
                if request.trang_thai=='cho_xac_nhan':
                    try:
                        check=danh_gia_kha_nang_xac_nhan_quyet_toan(request=request)
                        status='READY' if check.du_dieu_kien else 'BLOCKED'
                        description='; '.join(check.ly_do_chan) if check.ly_do_chan else 'Preflight OK'
                    except Exception as exc:
                        status='REVIEW';description='PREVIEW_ERROR:'+type(exc).__name__
                elif request.trang_thai=='da_hoan_tat':
                    status='REVIEW';description='COMPLETED_WITHOUT_SETTLEMENT'
                else:
                    status='CLOSED';description=request.trang_thai
            else:
                # Same eligibility window as the production checkout service.
                invoices=HoaDon.objects.filter(
                    hop_dong_id=request.hop_dong_id,
                    nguoi_chiu_trach_nhiem_id=request.nguoi_thue_id,
                    ngay_phat_hanh__isnull=False,
                ).exclude(trang_thai__in=('draft','huy')).order_by('nam','thang','pk')
                try:
                    # con_no includes existing deposit offsets/adjustment credits.
                    now_debt=sum((i.con_no for i in invoices),Decimal('0'))
                    result=kiem_tra_quyet_toan(
                        trang_thai_yeu_cau=request.trang_thai,
                        coc=settlement.tien_coc_thuc_nhan,
                        no_chot=settlement.cong_no_chot,
                        khau_tru=settlement.khau_tru_bo_sung,
                        bu_tru=settlement.tien_bu_tru_cong_no,
                        hoan=settlement.tien_hoan,
                        con_thieu=settlement.so_con_thieu,
                        trang_thai_hoan=settlement.trang_thai_hoan,
                        tong_phan_bo=allocation.get(settlement.pk,Decimal('0')),
                        no_hoa_don_hien_tai=now_debt,
                        co_ma_hoan=bool(settlement.ma_giao_dich_hoan_tien),
                        co_thoi_diem_hoan=bool(settlement.thoi_diem_hoan_tien),
                    )
                    explanation = _explain_adjustment_delta(
                        request, settlement, invoices, result
                    )
                    flags = result.loi

                    status = result.nhom

                    if explanation is not None:
                        flags = ()
                        status = (
                            "OUTSTANDING"
                            if result.can_theo_doi > 0
                            else "SETTLED"
                        )

                    explanation_label = (
                        explanation.trang_thai
                        if explanation is not None
                        else "none"
                    )

                    description=(f'current_invoice_debt={now_debt} '
                                 f'other_uninvoiced_and_remaining={result.can_theo_doi-now_debt} '
                                 f'track={result.can_theo_doi} '
                                 f'vs_checkout_snapshot={settlement.so_con_thieu} '
                                 f'delta={result.chenhlech} '
                                 f'flags={",".join(flags) if flags else "none"} '
                                 f'explanation={explanation_label}')
                except (ValueError, ArithmeticError) as exc:
                    status='REVIEW';description='AUDIT_ERROR:'+type(exc).__name__
            counted[status]+=1
            if details < options['max_details'] and (not options['only_issues'] or status in ('BLOCKED','REVIEW','AWAITING_REFUND','OUTSTANDING')):
                self.stdout.write(f'{status} request={request.pk} contract={request.hop_dong.so_hop_dong} room={request.phong.so_phong} | {description}')
                details+=1
        no_request_contracts=len(set(contract_ids)-{r.hop_dong_id for r in requests})
        self.stdout.write(f'SCOPE rooms={rooms} contracts={len(contract_ids)} '
                          f'contracts_without_checkout={no_request_contracts} checkout_requests={len(requests)}')
        self.stdout.write('RESULT '+ ' '.join(f'{k}={counted[k]}' for k in
                          ('READY','BLOCKED','REVIEW','AWAITING_REFUND','OUTSTANDING','SETTLED','CLOSED')))
        self.stdout.write(f'DETAILS_SHOWN={details} | ALL MATCHING RECORDS AUDITED | READ ONLY | NO DATABASE WRITES')
