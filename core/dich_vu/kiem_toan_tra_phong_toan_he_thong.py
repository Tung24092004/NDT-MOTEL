"""Pure, reusable Phase 4 consistency checks for ANY room/contract.

Never treats a historic snapshot delta as a verified payment. This module
has no ORM imports and never writes financial records.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


def tien(value):
    try:
        x = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError('INVALID_FINANCIAL_VALUE') from exc
    if not x.is_finite() or x < 0:
        raise ValueError('INVALID_FINANCIAL_VALUE')
    return x


@dataclass(frozen=True)
class KetQuaKiemToan:
    nhom: str
    loi: tuple
    can_theo_doi: Decimal
    chenhlech: Decimal


def kiem_tra_quyet_toan(*, trang_thai_yeu_cau, coc, no_chot, khau_tru, bu_tru,
                       hoan, con_thieu, trang_thai_hoan, tong_phan_bo,
                       no_hoa_don_hien_tai, co_ma_hoan=False, co_thoi_diem_hoan=False):
    coc, no_chot, khau_tru, bu_tru, hoan, con_thieu, tong_phan_bo, no_hien_tai = [
        tien(x) for x in (coc, no_chot, khau_tru, bu_tru, hoan, con_thieu,
                         tong_phan_bo, no_hoa_don_hien_tai)
    ]
    loi=[]
    if trang_thai_yeu_cau != 'da_hoan_tat':
        loi.append('SETTLEMENT_WITHOUT_COMPLETED_CHECKOUT')
    if bu_tru != min(coc, no_chot):
        loi.append('INVALID_OFFSET_SNAPSHOT')
    if tong_phan_bo != bu_tru:
        loi.append('OFFSET_ALLOCATION_MISMATCH')
    tong=no_chot+khau_tru
    if hoan != max(coc-tong, Decimal(0)) or con_thieu != max(tong-coc, Decimal(0)):
        loi.append('SETTLEMENT_FORMULA_MISMATCH')
    if hoan == 0:
        if trang_thai_hoan != 'khong_phat_sinh' or co_ma_hoan or co_thoi_diem_hoan:
            loi.append('UNEXPECTED_REFUND_EVIDENCE')
    elif trang_thai_hoan == 'da_hoan_tien':
        if not (co_ma_hoan and co_thoi_diem_hoan):
            loi.append('MISSING_CONFIRMED_REFUND_EVIDENCE')
    elif trang_thai_hoan == 'cho_hoan_tien':
        if co_ma_hoan or co_thoi_diem_hoan:
            loi.append('PREMATURE_REFUND_EVIDENCE')
    else:
        loi.append('INVALID_REFUND_STATUS')
    # Extra deductions not on an invoice must be labeled separately. Deposit
    # remaining after covering invoice snapshot may cover them first.
    no_khac=max(khau_tru-max(coc-no_chot, Decimal(0)),Decimal(0))
    can_theo_doi=no_hien_tai+no_khac
    chenhlech=can_theo_doi-con_thieu
    # Difference is an indication to research, NOT evidence of new payment.
    if chenhlech != 0:
        loi.append('HISTORICAL_SNAPSHOT_DELTA_UNEXPLAINED')
    if loi:
        nhom='REVIEW'
    elif trang_thai_hoan == 'cho_hoan_tien':
        nhom='AWAITING_REFUND'
    elif can_theo_doi > 0:
        nhom='OUTSTANDING'
    else:
        nhom='SETTLED'
    return KetQuaKiemToan(nhom,tuple(loi),can_theo_doi,chenhlech)
