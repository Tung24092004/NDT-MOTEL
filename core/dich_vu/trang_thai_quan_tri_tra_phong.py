"""Read-only overview of checkout readiness across all requests.

Production POST handlers remain the authority and revalidate under locks.
"""
from collections import Counter
from decimal import Decimal
from django.db.models import Sum
from core.models import BuTruCongNoBangCoc, HoaDon, QuyetToanCocTraPhong
from core.dich_vu.tra_phong import danh_gia_kha_nang_xac_nhan_quyet_toan
from core.dich_vu.kiem_toan_tra_phong_toan_he_thong import kiem_tra_quyet_toan

NHAN = {
    'READY': 'Đủ điều kiện sơ bộ',
    'BLOCKED': 'Chưa đủ điều kiện',
    'REVIEW': 'Cần rà soát',
    'AWAITING_REFUND': 'Chờ xác nhận hoàn cọc',
    'OUTSTANDING': 'Còn công nợ sau trả phòng',
    'SETTLED': 'Đã tất toán',
    'CLOSED': 'Yêu cầu đã đóng',
}

def hien_thi_ket_qua(nhom, ly_do=(), so_tien=None, chenhlech=None):
    """Safe view model, separated for regression tests."""
    if nhom not in NHAN:
        nhom, ly_do = 'REVIEW', ('Trạng thái kiểm toán không xác định.',)
    if isinstance(ly_do, str):
        ly_do = (ly_do,) if ly_do else ()
    return {
        'nhom': nhom,
        'nhan': NHAN[nhom],
        'ly_do': tuple(str(x) for x in ly_do if x),
        'so_tien': so_tien,
        'chenhlech': chenhlech,
        'can_kiem_tra': nhom in ('BLOCKED', 'REVIEW'),
        'can_thao_tac': nhom in ('READY', 'BLOCKED', 'REVIEW', 'AWAITING_REFUND', 'OUTSTANDING'),
    }

def kiem_tra_mot_yeu_cau(checkout, settlement=None, allocation=None):
    """A shared read-only calculation; no room or contract ID special cases."""
    if settlement is None and checkout.trang_thai == 'cho_xac_nhan':
        try:
            kq=danh_gia_kha_nang_xac_nhan_quyet_toan(request=checkout)
            if kq.du_dieu_kien:
                return hien_thi_ket_qua('READY')
            return hien_thi_ket_qua('BLOCKED', kq.ly_do_chan)
        except Exception as exc:
            return hien_thi_ket_qua('REVIEW', ('Không thể tính điều kiện trả phòng: '+type(exc).__name__,))
    if settlement is None:
        if checkout.trang_thai == 'da_hoan_tat':
            return hien_thi_ket_qua('REVIEW', ('Đã hoàn tất trả phòng nhưng chưa có quyết toán cọc.',))
        return hien_thi_ket_qua('CLOSED')
    try:
        invoices=HoaDon.objects.filter(
            hop_dong_id=checkout.hop_dong_id,
            nguoi_chiu_trach_nhiem_id=checkout.nguoi_thue_id,
            ngay_phat_hanh__isnull=False,
        ).exclude(trang_thai__in=('draft','huy')).order_by('nam','thang','pk')
        no_hien_tai=sum((i.con_no for i in invoices), Decimal('0'))
        if allocation is None:
            allocation=BuTruCongNoBangCoc.objects.filter(quyet_toan=settlement).aggregate(
                total=Sum('so_tien'))['total'] or Decimal('0')
        kq=kiem_tra_quyet_toan(
            trang_thai_yeu_cau=checkout.trang_thai,
            coc=settlement.tien_coc_thuc_nhan,
            no_chot=settlement.cong_no_chot,
            khau_tru=settlement.khau_tru_bo_sung,
            bu_tru=settlement.tien_bu_tru_cong_no,
            hoan=settlement.tien_hoan,
            con_thieu=settlement.so_con_thieu,
            trang_thai_hoan=settlement.trang_thai_hoan,
            tong_phan_bo=allocation,
            no_hoa_don_hien_tai=no_hien_tai,
            co_ma_hoan=bool(settlement.ma_giao_dich_hoan_tien),
            co_thoi_diem_hoan=bool(settlement.thoi_diem_hoan_tien),
        )
        return hien_thi_ket_qua(kq.nhom, kq.loi, kq.can_theo_doi, kq.chenhlech)
    except Exception as exc:
        return hien_thi_ket_qua('REVIEW', ('Không thể đối chiếu quyết toán: '+type(exc).__name__,))

def kiem_tra_nhieu_yeu_cau(requests):
    """Returns {request_id: view model}, tally; covers arbitrary rooms.

    Fetch settlements and offsets in bulk; never writes any records.
    """
    rows=list(requests)
    ids=[r.pk for r in rows]
    settlements={s.yeu_cau_tra_phong_id:s for s in QuyetToanCocTraPhong.objects.filter(yeu_cau_tra_phong_id__in=ids)}
    totals={r['quyet_toan_id']:r['total'] or Decimal('0') for r in
        BuTruCongNoBangCoc.objects.filter(quyet_toan__in=list(settlements.values()))
        .values('quyet_toan_id').annotate(total=Sum('so_tien'))}
    output={}
    counts=Counter()
    for item in rows:
        settlement=settlements.get(item.pk)
        status=kiem_tra_mot_yeu_cau(item, settlement=settlement,
                                   allocation=totals.get(settlement.pk,Decimal('0')) if settlement else None)
        output[item.pk]=status
        counts[status['nhom']]+=1
    return output, counts
