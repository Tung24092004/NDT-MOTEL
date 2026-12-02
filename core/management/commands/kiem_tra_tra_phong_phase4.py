"""Read-only overview of pending checkouts and deposit settlement state.

Does not open transactions, confirm checkout, issue invoices, settle debt or
refund money. Financial and bank details are not printed.
"""
from django.core.management.base import BaseCommand
from core.models import YeuCauTraPhong
from core.dich_vu.tra_phong import danh_gia_kha_nang_xac_nhan_quyet_toan


class Command(BaseCommand):
    help = "Rà soát giai đoạn 4 ở chế độ chỉ đọc; không ghi database."

    def add_arguments(self, parser):
        parser.add_argument('--request-id', type=int, default=None)
        parser.add_argument('--limit', type=int, default=100)

    def handle(self, *args, **options):
        qs = YeuCauTraPhong.objects.select_related(
            'hop_dong__dat_phong__phong', 'nguoi_thue', 'phong',
        ).order_by('-pk')
        if options['request_id'] is not None:
            qs = qs.filter(pk=options['request_id'])
        limit = options['limit']
        if not (1 <= limit <= 500):
            raise ValueError('--limit phải trong khoảng 1..500')
        seen = 0
        for request in qs[:limit]:
            seen += 1
            settlement = getattr(request, 'quyet_toan_coc_tra_phong', None)
            if settlement:
                status = 'COMPLETED' if request.trang_thai == 'da_hoan_tat' else 'REVIEW'
                info = (
                    f'coc={settlement.tien_coc_thuc_nhan} '
                    f'con_no={settlement.cong_no_chot} '
                    f'bu_tru={settlement.tien_bu_tru_cong_no} '
                    f'hoan={settlement.tien_hoan} '
                    f'con_thieu={settlement.so_con_thieu} '
                    f'trang_thai_hoan={settlement.trang_thai_hoan}'
                )
            elif request.trang_thai == 'cho_xac_nhan':
                try:
                    readiness = danh_gia_kha_nang_xac_nhan_quyet_toan(request=request)
                    status = 'READY' if readiness.du_dieu_kien else 'BLOCKED'
                    info = '; '.join(readiness.ly_do_chan) if readiness.ly_do_chan else 'Đủ điều kiện sơ bộ; kiểm tra lại khi POST'
                except Exception as error:
                    status = 'REVIEW'
                    info = f'Không thể dựng preview: {type(error).__name__}'
            else:
                status = 'CLOSED'
                info = f'trang_thai={request.trang_thai}'
            self.stdout.write(
                f'{status} request={request.pk} '
                f'contract={request.hop_dong.so_hop_dong} '
                f'room={request.phong.so_phong} | {info}'
            )
        self.stdout.write(f'TOTAL={seen} | READ ONLY | NO DATABASE WRITES')
