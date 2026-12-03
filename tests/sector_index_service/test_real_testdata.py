"""Read-only integration using the focused TSETMC workbook repository."""
import os
from pathlib import Path
import pytest
DATA=os.getenv("SECTOR_INDEX_TEST_DATA_DIR")
pytestmark=pytest.mark.skipif(not DATA,reason="focused test-data checkout is not configured")
def number(x):
 if x is None or x=="":return None
 try:return float(str(x).replace(",","").strip())
 except (ValueError,TypeError):return None
def ident(x):
 if x is None:return ""
 if isinstance(x,float) and x.is_integer():return str(int(x))
 return str(x).strip()
def test_real_workbook_builds_all_four_series_from_aligned_close_and_shares():
 openpyxl=pytest.importorskip("openpyxl")
 from sector_index_service.engine.index_calculator import PriceObservation,calculate_sector_indices
 from sector_index_service.models.constituent import Constituent
 root=Path(DATA); cls=openpyxl.load_workbook(root/"instrument_classification.xlsx",read_only=True,data_only=True);eligible={}
 for name in ("Eligible_TSE","Eligible_IFB"):
  if name not in cls.sheetnames:continue
  it=cls[name].iter_rows(values_only=True);headers=[str(x).strip() if x is not None else "" for x in next(it)]
  for row in it:
   item=dict(zip(headers,row));code=ident(item.get("ins_code"));group=ident(item.get("cgrValCot"))
   if code and group:eligible[code]=group
 cls.close();candidate=None
 for path in sorted(root.glob("*.xlsx")):
  if path.name=="instrument_classification.xlsx":continue
  wb=openpyxl.load_workbook(path,read_only=True,data_only=True)
  try:
   if not {"metadata","company_history","holdings_history","corporate_actions"}.issubset(wb.sheetnames):continue
   mit=wb["metadata"].iter_rows(min_row=2,values_only=True);meta={str(r[0]).strip():r[1] for r in mit if r and r[0] is not None}
   code=ident(meta.get("ins_code"));group=eligible.get(code)
   if not group:continue
   ws=wb["company_history"].iter_rows(values_only=True);heads=[str(x).strip() if x is not None else "" for x in next(ws)];shares={}
   for row in ws:
    x=dict(zip(heads,row));day=str(x.get("date_gregorian") or "")[:10];n=number(x.get("total_company_shares"))
    if day and n and n>0:shares[day]=n
   ws=wb["holdings_history"].iter_rows(values_only=True);heads=[str(x).strip() if x is not None else "" for x in next(ws)];prices={}
   for row in ws:
    x=dict(zip(heads,row));day=str(x.get("date_gregorian") or "")[:10];p=number(x.get("price"))
    if day and p and p>0 and str(x.get("valuation_status") or "")=="ok":
     old=prices.setdefault(day,p)
     if abs(old-p)>max(.01,abs(old)*1e-8):raise AssertionError(f"conflicting closes for {code} at {day}")
   # Corporate-action source rows are inventoried, not auto-labelled: the
   # workbook metadata says its source does not distinguish splits/bonus/capital events.
   action_ws=wb["corporate_actions"].iter_rows(values_only=True);next(action_ws)
   raw_actions=sum(1 for row in action_ws if row and any(v not in (None,"") for v in row))
   common=sorted(set(shares)&set(prices))
   if len(common)>=2:
    observations=[PriceObservation(d,code,prices[d],shares[d],group) for d in common]
    candidate=(code,group,observations,raw_actions);break
  finally:wb.close()
 assert candidate,"No eligible workbook has two valid same-date close/share observations"
 code,group,observations,raw_actions=candidate
 series=calculate_sector_indices(group,observations,[Constituent(code,group,observations[0].date)],base_date=observations[0].date)
 assert len(series)==4 and all(len(v)>=2 and v[0].value==1000 for v in series.values())
 assert all(all(x.value>0 for x in v) for v in series.values())
 assert raw_actions>=0
