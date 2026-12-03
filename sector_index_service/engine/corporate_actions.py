from collections import defaultdict
from ..models.corporate_action import CorporateActionType
def actions_by_instrument_date(actions):
 result=defaultdict(list)
 for action in actions:
  if not action.verified: raise ValueError(f"unverified corporate action: {action.action_id}")
  result[(action.ins_code,action.effective_date)].append(action)
 return dict(result)
def action_factors(actions):
 ratio=1.0; dividend=0.0
 for action in actions:
  if action.action_type in {CorporateActionType.SHARE_CHANGE,CorporateActionType.STOCK_SPLIT,CorporateActionType.STOCK_DIVIDEND}: ratio*=action.share_ratio_new_over_old
  if action.action_type==CorporateActionType.CASH_DIVIDEND: dividend+=action.cash_dividend_per_share
 return ratio,dividend
