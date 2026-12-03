from collections import defaultdict
from dataclasses import dataclass
from math import isfinite
from ..models.index import IndexVariant,IndexValue
from .market_cap import aggregate_market_cap,instrument_market_cap
from .equal_weight import weighted_return
from .total_return import constituent_return
from .constituent_manager import active_constituents,monthly_rebalance_due
from .divisor_adjustment import adjust_divisor
from .corporate_actions import actions_by_instrument_date,share_unit_ratio

class IndexCalculationError(ValueError): pass
@dataclass(frozen=True)
class PriceObservation:
 date:str; ins_code:str; close:float; shares_outstanding:float; group_code:str=""
 def __post_init__(self):
  if len(self.date)!=10 or self.date[4]!="-" or self.date[7]!="-": raise ValueError("date must be Gregorian YYYY-MM-DD")
  if not self.ins_code or not isfinite(float(self.close)) or not isfinite(float(self.shares_outstanding)): raise ValueError("invalid price observation")
  if self.close<=0 or self.shares_outstanding<=0: raise ValueError("price and shares must be positive")
def _id(group,variant): return f"{group}:{variant.value}"
def calculate_sector_indices(group_code,observations,constituents,actions=(),*,base_date=None,base_value=1000.0):
 """Return four distinct price/total-return and cap/equal-weight series.

 Active constituent prices and dated shares must be present for each observed
 session. Missing values are never forward-filled. The cap-price series is
 aggregate market value divided by a divisor adjusted for membership and
 non-split share changes. Equal weights reset after each month's first close.
 """
 if base_value<=0: raise ValueError("base_value must be positive")
 by_day=defaultdict(dict)
 for row in observations:
  if row.ins_code in by_day[row.date]: raise IndexCalculationError(f"duplicate observation {row.date}/{row.ins_code}")
  by_day[row.date][row.ins_code]=row
 days=sorted(d for d in by_day if base_date is None or d>=base_date)
 if not days: raise IndexCalculationError("no observations in requested range")
 action_map=actions_by_instrument_date(actions)
 variants=list(IndexVariant); output={v:[] for v in variants}
 prev_obs={}; prev_members=(); prev_date=None; divisor=None
 equal_weights={}; prev_cap_weights={}; levels={v:float(base_value) for v in variants}; started=False
 for day in days:
  members=active_constituents(constituents,group_code,day)
  if not members: continue
  daily=by_day[day]; missing=sorted(set(members)-set(daily))
  if missing: raise IndexCalculationError(f"missing active constituent observations on {day}: {','.join(missing)}")
  current={code:daily[code] for code in members}; aggregate=aggregate_market_cap(current.values())
  if not started:
   if base_date and day!=base_date: raise IndexCalculationError(f"base date {base_date} lacks complete observations")
   divisor=aggregate/base_value; equal_weights={c:1/len(current) for c in current}
   prev_cap_weights={c:instrument_market_cap(o) for c,o in current.items()}
   for v in variants: output[v].append(IndexValue(_id(group_code,v),day,base_value,None,divisor if v==IndexVariant.SECTOR_CAP_PRICE else None,aggregate,len(current)))
   prev_obs=current; prev_members=members; prev_date=day; started=True; continue
  pre_event=0.0
  for code in prev_members:
   today=daily.get(code)
   if today is None: raise IndexCalculationError(f"previous constituent {code} lacks effective-date price on {day}")
   # A split/stock dividend changes units, not economic market value. Convert
   # today's price back to old-share units before computing the divisor step.
   ratio=share_unit_ratio(action_map.get((code,day),()))
   pre_event+=today.close*prev_obs[code].shares_outstanding*ratio
  divisor=adjust_divisor(divisor,pre_event,aggregate)
  cap_price=aggregate/divisor
  cap_price_return=cap_price/output[IndexVariant.SECTOR_CAP_PRICE][-1].value-1.0
  price_returns={}; total_returns={}
  for code in prev_members:
   today=daily[code]; acts=action_map.get((code,day),())
   price_returns[code]=constituent_return(prev_obs[code].close,today.close,acts,total_return=False)
   total_returns[code]=constituent_return(prev_obs[code].close,today.close,acts,total_return=True)
  cap_total=weighted_return(total_returns,{c:prev_cap_weights[c] for c in prev_members})
  eq_weights_today={c:equal_weights[c] for c in prev_members if c in equal_weights}
  eq_price=weighted_return({c:price_returns[c] for c in eq_weights_today},eq_weights_today)
  eq_total=weighted_return({c:total_returns[c] for c in eq_weights_today},eq_weights_today)
  levels[IndexVariant.SECTOR_CAP_PRICE]=cap_price
  levels[IndexVariant.SECTOR_CAP_TOTAL_RETURN]*=1+cap_total
  levels[IndexVariant.SECTOR_EQUAL_PRICE]*=1+eq_price
  levels[IndexVariant.SECTOR_EQUAL_TOTAL_RETURN]*=1+eq_total
  # Rebalance after today's close; otherwise remove inactive names and renormalize.
  if monthly_rebalance_due(prev_date,day): equal_weights={c:1/len(current) for c in current}
  else:
   equal_weights={c:w for c,w in equal_weights.items() if c in current}
   total=sum(equal_weights.values())
   if total<=0: equal_weights={c:1/len(current) for c in current}
   else: equal_weights={c:w/total for c,w in equal_weights.items()}
  prev_cap_weights={c:instrument_market_cap(o) for c,o in current.items()}
  for v,r in ((IndexVariant.SECTOR_CAP_PRICE,cap_price_return),(IndexVariant.SECTOR_EQUAL_PRICE,eq_price),(IndexVariant.SECTOR_CAP_TOTAL_RETURN,cap_total),(IndexVariant.SECTOR_EQUAL_TOTAL_RETURN,eq_total)):
   output[v].append(IndexValue(_id(group_code,v),day,levels[v],r,divisor if v==IndexVariant.SECTOR_CAP_PRICE else None,aggregate,len(current)))
  prev_obs=current; prev_members=members; prev_date=day
 if not started: raise IndexCalculationError("no complete base-date constituent set")
 return {_id(group_code,v):output[v] for v in variants}
