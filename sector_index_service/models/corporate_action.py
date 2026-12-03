from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from math import isfinite
from typing import Any


class CorporateActionType(str, Enum):
    SHARE_CHANGE = "share_change"
    STOCK_SPLIT = "stock_split"
    STOCK_DIVIDEND = "stock_dividend"
    CASH_DIVIDEND = "cash_dividend"
    RIGHTS_ISSUE = "rights_issue"


@dataclass(frozen=True)
class CorporateAction:
    action_id: str
    ins_code: str
    effective_date: str
    action_type: CorporateActionType
    share_ratio_new_over_old: float = 1.0
    cash_dividend_per_share: float = 0.0
    verified: bool = True
    source_ref: str | None = None
    rights_value_per_share: float = 0.0

    def __post_init__(self):
        if not self.action_id or not self.ins_code or not self.effective_date:
            raise ValueError("action identity and effective_date are required")
        try:
            date.fromisoformat(self.effective_date)
        except ValueError:
            raise ValueError("effective_date must be Gregorian YYYY-MM-DD") from None
        if not isinstance(self.action_type, CorporateActionType):
            raise ValueError("unsupported corporate action type; normalize and verify the source event first")
        values=(self.share_ratio_new_over_old,self.cash_dividend_per_share,self.rights_value_per_share)
        if any(not isfinite(float(value)) for value in values):
            raise ValueError("corporate-action values must be finite")
        if self.share_ratio_new_over_old<=0 or self.cash_dividend_per_share<0 or self.rights_value_per_share<0:
            raise ValueError("invalid corporate-action values")
        if self.action_type==CorporateActionType.CASH_DIVIDEND and self.cash_dividend_per_share<=0:
            raise ValueError("cash dividend requires a positive amount")
        if self.action_type==CorporateActionType.RIGHTS_ISSUE and self.rights_value_per_share<=0:
            raise ValueError("rights issue requires a positive verified rights value")


class SectorIndexEventType(str, Enum):
    CASH_DIVIDEND="cash_dividend"
    RETAINED_EARNINGS_INCREASE="retained_earnings_increase"
    CASH_CAPITAL_INCREASE="cash_capital_increase"
    RIGHTS_ISSUE="rights_issue"
    STOCK_SPLIT="stock_split"
    REVERSE_SPLIT="reverse_split"
    ISSUED_SHARES_CHANGE="issued_shares_change"
    TRADING_SUSPENSION="trading_suspension"
    TRADING_RESUMPTION="trading_resumption"
    MERGER="merger"
    CONSTITUENT_ADDITION="constituent_addition"
    CONSTITUENT_REMOVAL="constituent_removal"
    SPECIAL_DISTRIBUTION="special_distribution"
    UNKNOWN="unknown"


class EventStatus(str, Enum):
    DETECTED="detected"
    VALIDATED="validated"
    SCHEDULED="scheduled"
    APPLIED="applied"
    REJECTED="rejected"
    INCOMPLETE="incomplete"
    SUPERSEDED="superseded"
    CANCELLED="cancelled"


class DataConfidence(str, Enum):
    VERIFIED="verified"
    SOURCE_CONFIRMED="source_confirmed"
    INFERRED="inferred"
    INCOMPLETE="incomplete"
    UNSUPPORTED="unsupported"


@dataclass(frozen=True)
class SectorIndexEvent:
    event_id: str
    ins_code: str
    event_type: SectorIndexEventType
    effective_date: str | None
    source_id: str
    source_reference: str
    status: EventStatus = EventStatus.DETECTED
    confidence: DataConfidence = DataConfidence.SOURCE_CONFIRMED
    announcement_date: str | None = None
    ex_date: str | None = None
    record_date: str | None = None
    adjustment_factor: str | None = None
    cash_amount: str | None = None
    rights_value: str | None = None
    old_shares: str | None = None
    new_shares: str | None = None
    reference_price: str | None = None
    subscription_price: str | None = None
    successor_ins_code: str | None = None
    source_payload: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not all((self.event_id,self.ins_code,self.source_id,self.source_reference)):
            raise ValueError("event_id, ins_code, source_id and source_reference are required")
        if not isinstance(self.event_type,SectorIndexEventType):
            raise ValueError("invalid event_type")
        if not isinstance(self.status,EventStatus) or not isinstance(self.confidence,DataConfidence):
            raise ValueError("invalid event status or confidence")
        for field_name in ("effective_date","announcement_date","ex_date","record_date"):
            value=getattr(self,field_name)
            if value:
                try: date.fromisoformat(value)
                except ValueError: raise ValueError(f"{field_name} must be Gregorian YYYY-MM-DD") from None
        from decimal import Decimal, InvalidOperation
        for field_name in ("adjustment_factor","cash_amount","rights_value","old_shares","new_shares",
                           "reference_price","subscription_price"):
            value=getattr(self,field_name)
            if value is None: continue
            try: number=Decimal(str(value))
            except InvalidOperation: raise ValueError(f"{field_name} must be numeric") from None
            if not number.is_finite() or number<0:
                raise ValueError(f"{field_name} must be finite and non-negative")
