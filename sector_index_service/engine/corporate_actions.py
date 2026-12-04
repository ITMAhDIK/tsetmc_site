from __future__ import annotations
from collections import defaultdict
from ..models.corporate_action import CorporateAction, CorporateActionType

def actions_for_date(actions: list[CorporateAction] | tuple[CorporateAction, ...], date: str) -> dict[str, list[CorporateAction]]:
    grouped: dict[str, list[CorporateAction]] = defaultdict(list)
    for action in actions:
        if action.effective_date == date:
            grouped[action.instrument_id].append(action)
    return dict(grouped)

def action_adjustments(actions: list[CorporateAction] | tuple[CorporateAction, ...], date: str, require_verified: bool = True) -> dict[str, tuple[float, float]]:
    """Return (combined share multiplier, cash distribution/share) per instrument.

    Unverified events are rejected by default; callers may explicitly opt into them
    for exploratory runs, but production jobs should require verified source records.
    """
    result: dict[str, tuple[float, float]] = {}
    for symbol, events in actions_for_date(actions, date).items():
        multiplier, cash = 1.0, 0.0
        for event in events:
            if require_verified and not event.verified:
                raise ValueError(f"unverified corporate action for {symbol} on {date}")
            if event.action_type == CorporateActionType.CASH_DIVIDEND:
                cash += event.cash_per_share
            else:
                multiplier *= event.share_multiplier
        result[symbol] = (multiplier, cash)
    return result
