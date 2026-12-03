"""Verified corporate-action grouping and share-unit factors."""
from collections import defaultdict
from decimal import Decimal
from ..models.corporate_action import CorporateActionType

SUPPORTED_TYPES={CorporateActionType.SHARE_CHANGE,CorporateActionType.STOCK_SPLIT,
                 CorporateActionType.STOCK_DIVIDEND,CorporateActionType.CASH_DIVIDEND,
                 CorporateActionType.RIGHTS_ISSUE}


class UnsupportedCorporateAction(ValueError):
    pass


def actions_by_instrument_date(actions,*,total_return=False):
    result=defaultdict(list); seen=set()
    for action in actions:
        if action.action_id in seen: raise ValueError(f"duplicate corporate action id: {action.action_id}")
        seen.add(action.action_id)
        if not action.verified: raise ValueError(f"unverified corporate action: {action.action_id}")
        if action.action_type not in SUPPORTED_TYPES:
            raise UnsupportedCorporateAction(f"unsupported corporate action {action.action_id}: {action.action_type}")
        if total_return and action.action_type==CorporateActionType.SHARE_CHANGE:
            raise UnsupportedCorporateAction(
                f"share-count-only action {action.action_id} has no verified total-return entitlement")
        if action.action_type==CorporateActionType.RIGHTS_ISSUE and action.rights_value_per_share<=0:
            raise UnsupportedCorporateAction(f"rights issue {action.action_id} has no verified rights value")
        result[(action.ins_code,action.effective_date)].append(action)
    return {key:tuple(sorted(items,key=lambda item:item.action_id)) for key,items in result.items()}


def share_unit_ratio(actions):
    ratio=Decimal("1")
    for action in actions:
        if action.action_type in {CorporateActionType.STOCK_SPLIT,CorporateActionType.STOCK_DIVIDEND}:
            ratio*=Decimal(str(action.share_ratio_new_over_old))
    return ratio
