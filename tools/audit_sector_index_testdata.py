#!/usr/bin/env python3
"""Read-only Phase 0 audit of the selected TSETMC workbook repository."""
from __future__ import annotations
import argparse, json
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any
from openpyxl import load_workbook

REQUIRED = {"metadata", "company_history", "holdings_history", "corporate_actions"}
CLASS_SHEETS = ("Eligible_TSE", "Eligible_IFB")

def txt(v: Any) -> str:
    if v is None: return ""
    if isinstance(v, float) and v.is_integer(): return str(int(v))
    return str(v).strip()

def num(v: Any):
    if v is None or v == "": return None
    try: return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError): return None

def day(v: Any):
    if isinstance(v, datetime): return v.date().isoformat()
    if isinstance(v, date): return v.isoformat()
    raw = txt(v)
    try:
        d = date.fromisoformat(raw[:10].replace("/", "-"))
        return d.isoformat() if d.year >= 1600 else None
    except ValueError: return None

def rows(ws):
    it = ws.iter_rows(values_only=True)
    try: head = [txt(x) for x in next(it)]
    except StopIteration: return [], iter(())
    return head, it

def metadata(wb):
    out = {}
    if "metadata" in wb.sheetnames:
        for r in wb["metadata"].iter_rows(values_only=True):
            if len(r) >= 2 and r[0] is not None: out[txt(r[0])] = txt(r[1])
    return out

def classification(root: Path):
    path = root / "instrument_classification.xlsx"
    if not path.is_file(): return {"exists": False, "sheets": {}, "instruments": {}}
    wb = load_workbook(path, read_only=True, data_only=True)
    inst, sheets = {}, {}
    try:
        for sn in CLASS_SHEETS:
            if sn not in wb.sheetnames:
                sheets[sn] = {"exists": False, "rows": 0}; continue
            h, it = rows(wb[sn]); n = 0; decisions = Counter()
            for r in it:
                if not any(x not in (None, "") for x in r): continue
                item = {h[i]: r[i] if i < len(r) else None for i in range(len(h))}
                code = txt(item.get("ins_code"))
                if not code: continue
                n += 1
                decision = txt(item.get("Eligibility decision")) or "UNSPECIFIED"
                decisions[decision] += 1
                inst[code] = {
                    "symbol": txt(item.get("Symbol")), "market": txt(item.get("Market")),
                    "flow": txt(item.get("flow")),
                    "market_group_code": txt(item.get("cgrValCot")),
                    "group_code": txt(item.get("cgrValCot")),  # backward-compatible alias; not an industry code
                    "sheet": sn, "eligibility_decision": decision,
                }
            sheets[sn] = {"exists": True, "headers": h, "rows_with_ins_code": n,
                          "eligibility_decision_counts": dict(sorted(decisions.items()))}
    finally: wb.close()
    return {
        "exists": True, "workbook": path.name, "sheets": sheets,
        "instrument_count": len(inst),
        "group_count": len({v["market_group_code"] for v in inst.values() if v["market_group_code"]}),
        "market_group_count": len({v["market_group_code"] for v in inst.values() if v["market_group_code"]}),
        "group_code_semantics": "cgrValCot is a market/trading group code, not an industry code; use official sector.cSecVal for industry indices.",
        "market_counts": dict(sorted(Counter(v["market"] for v in inst.values()).items())),
        "group_member_counts": dict(sorted(Counter(v["market_group_code"] for v in inst.values() if v["market_group_code"]).items())),
        "market_group_member_counts": dict(sorted(Counter(v["market_group_code"] for v in inst.values() if v["market_group_code"]).items())),
        "instruments": inst,
    }

def scan_workbook(path: Path):
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        meta = metadata(wb)
        out = {"file": path.name, "ins_code": meta.get("ins_code", ""),
               "symbol": meta.get("symbol", path.stem), "sheet_names": list(wb.sheetnames),
               "missing_required_sheets": sorted(REQUIRED - set(wb.sheetnames)),
               "share_dates": [], "share_conflicts": [], "price_dates": [], "price_conflicts": [],
               "corporate_action_rows": 0, "action_types": {}, "action_verification": {},
               "valuation_status_counts": {}}
        if "company_history" in wb.sheetnames:
            h, it = rows(wb["company_history"]); ix = {v:i for i,v in enumerate(h)}; vals = {}
            for r in it:
                if "date_gregorian" not in ix or "total_company_shares" not in ix: continue
                d = day(r[ix["date_gregorian"]] if ix["date_gregorian"] < len(r) else None)
                q = num(r[ix["total_company_shares"]] if ix["total_company_shares"] < len(r) else None)
                if d and q is not None and q > 0: vals.setdefault(d, set()).add(q)
            out["share_dates"] = sorted(vals)
            out["share_conflicts"] = sorted(d for d,v in vals.items() if len(v)>1)
        if "holdings_history" in wb.sheetnames:
            h, it = rows(wb["holdings_history"]); ix = {v:i for i,v in enumerate(h)}
            vals, statuses = {}, Counter()
            for r in it:
                def cell(k):
                    i = ix.get(k)
                    return r[i] if i is not None and i < len(r) else None
                status = txt(cell("valuation_status")) or "MISSING"; statuses[status] += 1
                d, p = day(cell("date_gregorian")), num(cell("price"))
                if d and p is not None and p > 0 and status == "ok": vals.setdefault(d,set()).add(p)
            out["price_dates"] = sorted(vals)
            out["price_conflicts"] = sorted(d for d,v in vals.items() if len(v)>1)
            out["valuation_status_counts"] = dict(sorted(statuses.items()))
        if "corporate_actions" in wb.sheetnames:
            h, it = rows(wb["corporate_actions"]); ix = {v:i for i,v in enumerate(h)}
            types, verification = Counter(), Counter()
            for r in it:
                if not any(x not in (None, "") for x in r): continue
                out["corporate_action_rows"] += 1
                a = ix.get("action_type"); v = ix.get("verification_status")
                types[txt(r[a]) if a is not None and a < len(r) else "MISSING"] += 1
                verification[txt(r[v]) if v is not None and v < len(r) else "MISSING"] += 1
            out["action_types"] = dict(sorted(types.items()))
            out["action_verification"] = dict(sorted(verification.items()))
        return out
    finally: wb.close()

def audit_dataset(root: str | Path, *, minimum_workbooks=1):
    root = Path(root).resolve()
    if not root.is_dir(): raise FileNotFoundError(root)
    files = sorted(p for p in root.glob("*.xlsx") if not p.name.startswith("~$"))
    paths = [p for p in files if p.name != "instrument_classification.xlsx"]
    cls = classification(root); scanned=[]; errors=[]
    for p in paths:
        try: scanned.append(scan_workbook(p))
        except Exception as e: errors.append({"file":p.name,"error":f"{type(e).__name__}: {e}"})
    declared = cls.get("instruments", {}); declared_codes=set(declared)
    by_code={r["ins_code"]:r for r in scanned if r["ins_code"]}
    matched=sorted(declared_codes & set(by_code))
    unmatched=sorted(r["file"] for r in scanned if r["ins_code"] and r["ins_code"] not in declared_codes)
    missing_ids=sorted(r["file"] for r in scanned if not r["ins_code"])
    aligned=[]; pconf=[]; sconf=[]; action_types=Counter(); action_ver=Counter()
    for code in matched:
        r=by_code[code]; common=sorted(set(r["share_dates"]) & set(r["price_dates"]))
        aligned.append({"ins_code":code,"symbol":r["symbol"],
                        "market_group_code":declared[code]["market_group_code"],
                        "group_code":declared[code]["market_group_code"],
                        "aligned_date_count":len(common),"first_aligned_date":common[0] if common else None,
                        "last_aligned_date":common[-1] if common else None,
                        "price_date_count":len(r["price_dates"]),"share_date_count":len(r["share_dates"]),
                        "corporate_action_rows":r["corporate_action_rows"]})
        if r["price_conflicts"]: pconf.append({"ins_code":code,"dates":r["price_conflicts"]})
        if r["share_conflicts"]: sconf.append({"ins_code":code,"dates":r["share_conflicts"]})
        action_types.update(r["action_types"]); action_ver.update(r["action_verification"])
    two=[r for r in aligned if r["aligned_date_count"]>=2]
    all_sheets=sum(not r["missing_required_sheets"] for r in scanned)
    gate=(len(paths)>=minimum_workbooks and len(scanned)==len(paths) and cls.get("exists")
          and bool(matched) and bool(two) and all_sheets==len(paths) and not missing_ids
          and not errors and not pconf and not sconf)
    return {
        "audit_version":2,"scope":"ITMAhDIK/tsetmc-affinity-test-data@main",
        "source_directory":str(root),"read_only":True,"calculator_executed":False,"phase1_started":False,
        "inventory":{"xlsx_count_including_classification":len(files),"instrument_workbook_count":len(paths),
                     "instrument_workbooks_scanned":len(scanned),"workbooks_with_errors":errors,
                     "workbooks_with_all_required_sheets":all_sheets,"workbooks_missing_ins_code":missing_ids},
        "classification":{k:v for k,v in cls.items() if k!="instruments"},
        "reconciliation":{"classified_instrument_count":len(declared_codes),"matched_classified_workbooks":len(matched),
                          "classified_instruments_not_in_selected_workbooks":len(declared_codes-set(by_code)),
                          "selected_workbooks_not_in_eligible_classification":unmatched,
                          "aligned_instruments":len(aligned),"instruments_with_at_least_two_aligned_dates":len(two)},
        "price_and_shares":{"price_source":"holdings_history.price where valuation_status=ok",
                            "shares_source":"company_history.total_company_shares",
                            "price_share_alignment":aligned,"price_conflicts":pconf,"share_conflicts":sconf,
                            "semantics_warning":"Workbook prices are valuation prices, not independently established exchange-wide daily closes.",
                            "shares_warning":"Dated share observations do not prove a complete daily issued-shares ledger."},
        "corporate_actions":{"rows_in_matched_workbooks":sum(r["corporate_action_rows"] for r in scanned if r["ins_code"] in set(matched)),
                             "action_type_counts":dict(sorted(action_types.items())),
                             "verification_status_counts":dict(sorted(action_ver.items())),
                             "automatic_event_taxonomy_approved":False,"cash_dividend_series_confirmed":False,
                             "reason":"Rows are inventoried only; source labels are not mapped to dividend/split/capital-action semantics."},
        "not_present_or_not_proven_by_this_dataset":[
            "effective-dated historical sector membership","complete listing, delisting and suspension history",
            "independent exchange-wide daily closing-price feed","validated cash-dividend-per-share ledger and reinvestment convention",
            "complete daily issued-shares ledger for every selected instrument","official index methodology and benchmark history"],
        "acceptance":{"minimum_workbook_count":minimum_workbooks,
                      "inventory_pass":len(paths)>=minimum_workbooks and len(scanned)==len(paths),
                      "classification_pass":bool(cls.get("exists")) and bool(matched),
                      "aligned_observations_pass":bool(two),
                      "schema_pass":all_sheets==len(paths) and not missing_ids and not errors,
                      "phase0_dataset_gate_pass":bool(gate)},
        "instrument_workbooks":scanned,
    }

def main():
    p=argparse.ArgumentParser(description="Audit selected TSETMC workbook test data.")
    p.add_argument("directory",nargs="?",default=".")
    p.add_argument("--output",default="output/sector_index_phase0_testdata_audit.json")
    p.add_argument("--minimum-workbooks",type=int,default=140)
    a=p.parse_args(); report=audit_dataset(a.directory,minimum_workbooks=a.minimum_workbooks)
    target=Path(a.output); target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"inventory":report["inventory"],"reconciliation":report["reconciliation"],
                      "acceptance":report["acceptance"],"corporate_actions":report["corporate_actions"]},
                     ensure_ascii=False,indent=2))
    if not report["acceptance"]["phase0_dataset_gate_pass"]: raise SystemExit(1)

if __name__=="__main__": main()
