"""Strict source-event normalization boundary to Phase 1 corporate actions."""
from decimal import Decimal
from ..models.corporate_action import (
    CorporateAction, CorporateActionType, DataConfidence, EventStatus,
    SectorIndexEvent, SectorIndexEventType,
)


class EventIncomplete(ValueError):
    pass


class EventUnsupported(ValueError):
    pass


def _required(event,*names):
    missing=[name for name in names if getattr(event,name) in (None,"")]
    if missing: raise EventIncomplete(f"{event.event_id}: missing required fields: {','.join(missing)}")


def _positive(event,name):
    value=Decimal(str(getattr(event,name)))
    if not value.is_finite() or value<=0:
        raise EventIncomplete(f"{event.event_id}: {name} must be positive")
    return value


def normalize_event(event:SectorIndexEvent):
    if event.status not in {EventStatus.VALIDATED,EventStatus.SCHEDULED,EventStatus.APPLIED}:
        raise EventIncomplete(f"{event.event_id}: status {event.status.value} is not calculation-ready")
    if event.confidence not in {DataConfidence.VERIFIED,DataConfidence.SOURCE_CONFIRMED}:
        raise EventIncomplete(f"{event.event_id}: confidence {event.confidence.value} is not calculation-ready")
    kind=event.event_type
    if kind in {SectorIndexEventType.TRADING_SUSPENSION,SectorIndexEventType.TRADING_RESUMPTION,
                SectorIndexEventType.CONSTITUENT_ADDITION,SectorIndexEventType.CONSTITUENT_REMOVAL}:
        _required(event,"effective_date")
        return None
    if kind==SectorIndexEventType.CASH_DIVIDEND:
        _required(event,"ex_date","cash_amount")
        return CorporateAction(
            event.event_id,event.ins_code,event.ex_date,CorporateActionType.CASH_DIVIDEND,
            cash_dividend_per_share=float(_positive(event,"cash_amount")),
            source_ref=event.source_reference)
    if kind==SectorIndexEventType.RETAINED_EARNINGS_INCREASE:
        _required(event,"effective_date","old_shares","new_shares")
        old,new=_positive(event,"old_shares"),_positive(event,"new_shares")
        if new<=old: raise EventIncomplete(f"{event.event_id}: new_shares must exceed old_shares")
        return CorporateAction(
            event.event_id,event.ins_code,event.effective_date,CorporateActionType.STOCK_DIVIDEND,
            share_ratio_new_over_old=float(new/old),source_ref=event.source_reference)
    if kind in {SectorIndexEventType.STOCK_SPLIT,SectorIndexEventType.REVERSE_SPLIT}:
        _required(event,"effective_date","adjustment_factor")
        ratio=_positive(event,"adjustment_factor")
        if kind==SectorIndexEventType.STOCK_SPLIT and ratio<=1:
            raise EventIncomplete(f"{event.event_id}: forward split ratio must exceed one")
        if kind==SectorIndexEventType.REVERSE_SPLIT and ratio>=1:
            raise EventIncomplete(f"{event.event_id}: reverse split ratio must be below one")
        return CorporateAction(
            event.event_id,event.ins_code,event.effective_date,CorporateActionType.STOCK_SPLIT,
            share_ratio_new_over_old=float(ratio),source_ref=event.source_reference)
    if kind in {SectorIndexEventType.CASH_CAPITAL_INCREASE,SectorIndexEventType.RIGHTS_ISSUE}:
        _required(event,"effective_date","old_shares","new_shares","subscription_price","rights_value","reference_price")
        old,new=_positive(event,"old_shares"),_positive(event,"new_shares")
        subscription,reference=_positive(event,"subscription_price"),_positive(event,"reference_price")
        rights=_positive(event,"rights_value")
        if new<=old: raise EventIncomplete(f"{event.event_id}: rights entitlement must increase shares")
        if subscription>reference:
            raise EventIncomplete(f"{event.event_id}: subscription price exceeds reference price")
        # rights_value is the verified fair value of the entitlement per pre-event share.
        return CorporateAction(
            event.event_id,event.ins_code,event.effective_date,CorporateActionType.RIGHTS_ISSUE,
            share_ratio_new_over_old=float(new/old),source_ref=event.source_reference,
            rights_value_per_share=float(rights))
    if kind==SectorIndexEventType.ISSUED_SHARES_CHANGE:
        _required(event,"effective_date","old_shares","new_shares")
        _positive(event,"old_shares"); _positive(event,"new_shares")
        return CorporateAction(
            event.event_id,event.ins_code,event.effective_date,CorporateActionType.SHARE_CHANGE,
            source_ref=event.source_reference)
    raise EventUnsupported(f"{event.event_id}: {kind.value} is not supported by the current methodology")
