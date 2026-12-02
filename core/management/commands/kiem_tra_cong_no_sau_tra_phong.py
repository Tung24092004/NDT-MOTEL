"""Read-only reconciliation of settled checkout and outstanding invoice balances."""
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from core.models import HoaDon, QuyetToanCocTraPhong
from core.dich_vu.doi_chieu_cong_no_tra_phong import doi_chieu_cong_no


class Command(BaseCommand):
    help = 'Doi chieu cong no con lai sau tra phong (read only; khong ghi DB).'

    def add_arguments(self, parser):
        parser.add_argument('--request-id', type=int)
        parser.add_argument('--contract-id', type=int)
        parser.add_argument('--limit', type=int, default=100)

    def handle(self, *args, **opts):
        limit = opts['limit']
        if limit < 1 or limit > 500:
            raise CommandError('--limit must be between 1 and 500')
        qs = QuyetToanCocTraPhong.objects.select_related(
            'yeu_cau_tra_phong__hop_dong__dat_phong__phong',
            'yeu_cau_tra_phong__nguoi_thue',
        ).order_by('-pk')
        if opts['request_id'] is not None:
            qs = qs.filter(yeu_cau_tra_phong_id=opts['request_id'])
        if opts['contract_id'] is not None:
            qs = qs.filter(yeu_cau_tra_phong__hop_dong_id=opts['contract_id'])
        count = 0
        review = 0
        for settlement in qs[:limit]:
            count += 1
            checkout = settlement.yeu_cau_tra_phong
            contract = checkout.hop_dong
            invoices = list(HoaDon.objects.filter(
                hop_dong_id=contract.pk,
                nguoi_chiu_trach_nhiem_id=checkout.nguoi_thue_id,
                ngay_phat_hanh__isnull=False,
            ).exclude(trang_thai__in=('draft', 'huy')).order_by('nam','thang','pk'))
            try:
                current_debts = [(invoice, Decimal(str(invoice.con_no))) for invoice in invoices]
                result = doi_chieu_cong_no(settlement, [debt for _, debt in current_debts])
                flags = []
                if checkout.trang_thai != 'da_hoan_tat':
                    flags.append('CHECKOUT_NOT_COMPLETED')
                if result.chenh_lech_snapshot > 0:
                    flags.append('DEBT_INCREASED_SINCE_SETTLEMENT')
                if result.khau_tru_bo_sung > 0:
                    flags.append('EXTRA_DEDUCTION_NOT_AN_INVOICE')
                if any(invoice.trang_thai == 'da_thanh_toan' and debt > 0 for invoice, debt in current_debts):
                    flags.append('PAID_STATUS_WITH_OUTSTANDING')
                if flags:
                    review += 1
                self.stdout.write(
                    f'{"REVIEW" if flags else result.trang_thai} '
                    f'request={checkout.pk} contract={contract.so_hop_dong} '
                    f'room={checkout.phong.so_phong} | '
                    f'snapshot_shortfall={result.so_con_thieu_snapshot} '
                    f'current_invoice_debt={result.so_con_no_hoa_don_hien_tai} '
                    f'additional_not_invoiced={result.khau_tru_bo_sung} '
                    f'current_total_to_track={result.so_can_theo_doi_hien_tai} '
                    f'delta={result.chenh_lech_snapshot} '
                    f'flags={",".join(flags) if flags else "none"}'
                )
                for invoice, due in current_debts:
                    if due > 0:
                        self.stdout.write(
                            f'  INVOICE id={invoice.pk} period={invoice.thang:02d}/{invoice.nam} '
                            f'status={invoice.trang_thai} outstanding={due} '
                            f'payable={"yes" if invoice.trang_thai in ("chua_thanh_toan", "qua_han") else "review"}'
                        )
            except (ValueError, ArithmeticError) as exc:
                review += 1
                self.stdout.write(f'REVIEW request={checkout.pk} contract={contract.so_hop_dong} | {exc}')
        self.stdout.write(f'TOTAL={count} REVIEW={review} | READ ONLY | NO DATABASE WRITES')
