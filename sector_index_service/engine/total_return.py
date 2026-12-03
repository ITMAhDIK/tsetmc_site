"""Per-constituent price and gross total-return calculations."""
from decimal import Decimal
from .corporate_actions import share_unit_ratio
from ..models.corporate_action import CorporateActionType


def constituent_return(previous_close, current_close, actions=(), *, total_return, tax_rate=Decimal("0")):
    previous = Decimal(str(previous_close))
    current = Decimal(str(current_close))
    tax = Decimal(str(tax_rate))
    if not previous.is_finite() or not current.is_finite() or previous <= 0 or current <= 0:
        raise ValueError("prices must be finite and positive")
    if not tax.is_finite() or tax < 0 or tax >= 1:
        raise ValueError("tax_rate must be in [0,1)")
    gross_value = current * share_unit_ratio(actions)
    if total_return:
        # Dividend amount is explicitly denominated per share held immediately
        # before the ex-date action; reinvestment occurs at that session's close.
        dividend = sum(
            (Decimal(str(action.cash_dividend_per_share)) for action in actions
             if action.action_type == CorporateActionType.CASH_DIVIDEND),
            Decimal("0"),
        )
        gross_value += dividend * (Decimal("1") - tax)
    result = gross_value / previous - Decimal("1")
    if result < -1:
        raise ValueError("return below -100%")
    return result
