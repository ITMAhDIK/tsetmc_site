from __future__ import annotations
from dataclasses import dataclass
from enum import Enum

class CorporateActionType(str, Enum):
    CASH_DIVIDEND = "cash_dividend"
    STOCK_SPLIT = "stock_split"
    BONUS_ISSUE = "bonus_issue"
    CAPITAL_INCREASE = "capital_increase"
    RIGHTS_ISSUE = "rights_issue"
    SHARE_COUNT_CHANGE = "share_count_change"
    PRICE_ADJUSTMENT = "price_adjustment"

@dataclass(frozen=True)
class CorporateAction:
    instrument_id: str
    effective_date: str
    action_type: CorporateActionType
    share_multiplier: float = 1.0
    cash_per_share: float = 0.0
    verified: bool = False
    source: str | None = None
    reference: str | None = None

    def __post_init__(self) -> None:
        if self.share_multiplier <= 0:
            raise ValueError("share_multiplier must be positive")
        if self.cash_per_share < 0:
            raise ValueError("cash_per_share cannot be negative")
        if self.action_type == CorporateActionType.CASH_DIVIDEND and self.cash_per_share <= 0:
            raise ValueError("cash dividend requires positive cash_per_share")
