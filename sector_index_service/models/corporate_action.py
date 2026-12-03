from dataclasses import dataclass
from datetime import date
from enum import Enum
from math import isfinite
class CorporateActionType(str,Enum):
 SHARE_CHANGE="share_change"; STOCK_SPLIT="stock_split"; STOCK_DIVIDEND="stock_dividend"; CASH_DIVIDEND="cash_dividend"
@dataclass(frozen=True)
class CorporateAction:
 action_id:str; ins_code:str; effective_date:str; action_type:CorporateActionType; share_ratio_new_over_old:float=1.0; cash_dividend_per_share:float=0.0; verified:bool=True; source_ref:str|None=None
 def __post_init__(self):
  if not self.action_id or not self.ins_code or not self.effective_date: raise ValueError("action identity and effective_date are required")
  try:date.fromisoformat(self.effective_date)
  except ValueError:raise ValueError("effective_date must be Gregorian YYYY-MM-DD") from None
  if not isinstance(self.action_type,CorporateActionType): raise ValueError("unsupported corporate action type; normalize and verify the source event first")
  if not isfinite(float(self.share_ratio_new_over_old)) or not isfinite(float(self.cash_dividend_per_share)): raise ValueError("corporate-action values must be finite")
  if self.share_ratio_new_over_old<=0 or self.cash_dividend_per_share<0: raise ValueError("invalid corporate-action values")
  if self.action_type==CorporateActionType.CASH_DIVIDEND and self.cash_dividend_per_share<=0: raise ValueError("cash dividend requires a positive amount")
