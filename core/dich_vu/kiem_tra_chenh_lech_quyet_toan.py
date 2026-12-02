"""Conservative reconciliation of historical checkout debt differences."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class KetQuaChenhLech:
    trang_thai: str
    chenh_lech: Decimal
    giam_co_can_cu: Decimal
    chenh_lech_chua_giai_thich: Decimal


def _money(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("INVALID_FINANCIAL_AMOUNT") from exc

    if not amount.is_finite() or amount < 0:
        raise ValueError("INVALID_FINANCIAL_AMOUNT")

    return amount


def kiem_tra_chenh_lech(
    *,
    snapshot,
    current,
    verified_adjustment=0,
    verified_payment=0,
    evidence_complete=False,
):
    """
    Amounts supplied as verified must be independently reconciled.

    This function does not authenticate documents or payment events.
    It never modifies financial records.
    """
    snapshot = _money(snapshot)
    current = _money(current)
    adjustment = _money(verified_adjustment)
    payment = _money(verified_payment)

    reduction = adjustment + payment
    delta = current - snapshot
    unexplained = delta + reduction

    if delta == 0 and reduction == 0:
        status = "NO_DELTA"

    elif (
        delta < 0
        and evidence_complete is True
        and unexplained == 0
    ):
        if adjustment > 0 and payment > 0:
            status = "EXPLAINED_MIXED"

        elif adjustment > 0:
            status = "EXPLAINED_ADJUSTMENT"

        elif payment > 0:
            status = "EXPLAINED_PAYMENT"

        else:
            status = "REVIEW"

    else:
        status = "REVIEW"

    return KetQuaChenhLech(
        trang_thai=status,
        chenh_lech=delta,
        giam_co_can_cu=reduction,
        chenh_lech_chua_giai_thich=unexplained,
    )
