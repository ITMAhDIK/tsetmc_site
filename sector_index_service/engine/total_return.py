"""Per-constituent price and gross total-return calculations."""
from decimal import Decimal
from .corporate_actions import share_unit_ratio
from ..models.corporate_action import CorporateActionType


def constituent_return(previous_close,current_close,actions=(),*,total_return,tax_rate=Decimal("0")):
    previous,current,tax=Decimal(str(previous_close)),Decimal(str(current_close)),Decimal(str(tax_rate))
    if not previous.is_finite() or not current.is_finite() or previous<=0 or current<=0:
        raise ValueError("prices must be finite and positive")
    if not tax.is_finite() or tax<0 or tax>=1: raise ValueError("tax_rate must be in [0,1)")
    wealth=current*share_unit_ratio(actions)
    rights=sum((Decimal(str(a.rights_value_per_share)) for a in actions
                if a.action_type==CorporateActionType.RIGHTS_ISSUE),Decimal("0"))
    wealth+=rights
    if total_return:
        dividends=sum((Decimal(str(a.cash_dividend_per_share)) for a in actions
                       if a.action_type==CorporateActionType.CASH_DIVIDEND),Decimal("0"))
        wealth+=dividends*(Decimal("1")-tax)
    result=wealth/previous-Decimal("1")
    if result<-1: raise ValueError("return below -100%")
    return result
