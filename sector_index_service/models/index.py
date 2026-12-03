from dataclasses import dataclass
from datetime import date
from enum import Enum
class IndexVariant(str,Enum):
 SECTOR_CAP_PRICE="sector_cap_price"
 SECTOR_EQUAL_PRICE="sector_equal_price"
 SECTOR_CAP_TOTAL_RETURN="sector_cap_total_return"
 SECTOR_EQUAL_TOTAL_RETURN="sector_equal_total_return"
@dataclass(frozen=True)
class IndexDefinition:
 index_id:str; group_code:str; variant:IndexVariant; base_value:float=1000.0; base_date:str|None=None; rebalance_frequency:str="monthly"; methodology_version:str="1.0"
 def __post_init__(self):
  if not self.index_id.strip() or not self.group_code.strip() or self.base_value<=0: raise ValueError("invalid index definition")
  if not isinstance(self.variant,IndexVariant): raise ValueError("unsupported index variant")
  if self.base_date:
   try:date.fromisoformat(self.base_date)
   except ValueError:raise ValueError("base_date must be Gregorian YYYY-MM-DD") from None
  if self.rebalance_frequency!="monthly": raise ValueError("only monthly rebalance is supported")
@dataclass(frozen=True)
class IndexValue:
 index_id:str; date:str; value:float; daily_return:float|None; divisor:float|None; aggregate_market_value:float|None; constituent_count:int; quality_status:str="valid"
