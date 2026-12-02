"""Pure arithmetic for post-checkout debt oversight, without writes."""
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class KetQuaDoiChieu:
    so_con_thieu_snapshot: Decimal
    so_con_no_hoa_don_hien_tai: Decimal
    khau_tru_bo_sung: Decimal
    so_can_theo_doi_hien_tai: Decimal
    chenh_lech_snapshot: Decimal
    trang_thai: str


def doi_chieu_cong_no(settlement, current_invoice_debts):
    """Separate outstanding invoice debt from non-invoice checkout deductions.

    Snapshot is historical, not a live account balance. The settlement's
    supplementary deduction is NOT an invoice receivable and must remain
    separately labeled so nobody charges the tenant twice.
    """
    debt = sum((Decimal(str(x)) for x in current_invoice_debts), Decimal('0'))
    if debt < 0:
        raise ValueError('Negative outstanding invoice amount')
    extra = Decimal(str(settlement.khau_tru_bo_sung))
    snapshot = Decimal(str(settlement.so_con_thieu))
    if extra < 0 or snapshot < 0:
        raise ValueError('Invalid immutable settlement')
    deposit = Decimal(str(settlement.tien_coc_thuc_nhan))
    historical_debt = Decimal(str(settlement.cong_no_chot))
    offset = Decimal(str(settlement.tien_bu_tru_cong_no))
    if any(x < 0 for x in (deposit, historical_debt, offset)):
        raise ValueError('Invalid financial snapshot')
    expected_offset = min(deposit, historical_debt)
    expected_shortfall = max(historical_debt + extra - deposit, Decimal('0'))
    if offset != expected_offset or snapshot != expected_shortfall:
        raise ValueError('Settlement snapshot inconsistent with formula')
    # Supplementary deductions do not become invoice balances. Once the
    # deposit has been fully used for invoices, those deductions may remain
    # as a separate receivable. Do not present their sum as already invoiced.
    remaining_deposit_after_invoices = max(deposit - historical_debt, Decimal('0'))
    extra_due = max(extra - remaining_deposit_after_invoices, Decimal('0'))
    tracked = debt + extra_due
    difference = tracked - snapshot
    return KetQuaDoiChieu(
        snapshot, debt, extra_due, tracked, difference,
        'DA_TAT_TOAN' if tracked == 0 else 'CON_PHAI_THEO_DOI',
    )
