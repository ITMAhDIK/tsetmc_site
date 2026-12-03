from __future__ import annotations
import hashlib
from pathlib import Path
from openpyxl import Workbook, load_workbook
from tools.audit_sector_index_testdata import audit_dataset

def make_workbook(path: Path):
    wb=Workbook()
    ws=wb.active; ws.title="metadata"
    ws.append(["key","value"]); ws.append(["ins_code","INS-1"]); ws.append(["symbol","TEST"])
    ws=wb.create_sheet("company_history")
    ws.append(["symbol","date_gregorian","total_company_shares"])
    ws.append(["TEST","2026-01-01",1000]); ws.append(["TEST","2026-01-02",1000])
    ws=wb.create_sheet("holdings_history")
    ws.append(["symbol","date_gregorian","price","valuation_status"])
    ws.append(["TEST","2026-01-01",100,"ok"]); ws.append(["TEST","2026-01-02",105,"ok"])
    ws=wb.create_sheet("corporate_actions")
    ws.append(["symbol","event_date","action_type","verification_status"])
    ws.append(["TEST","2026-01-02","capital_change","unverified"])
    wb.save(path); wb.close()

def make_classification(path: Path):
    wb=Workbook(); headers=["ins_code","Symbol","Market","flow","cgrValCot","Eligibility decision"]
    ws=wb.active; ws.title="Eligible_TSE"
    ws.append(headers); ws.append(["INS-1","TEST","TSE","1","27","eligible"])
    wb.create_sheet("Eligible_IFB").append(headers)
    wb.save(path); wb.close()

def test_phase0_audits_selected_workbooks_read_only_without_calculator(tmp_path):
    make_classification(tmp_path/"instrument_classification.xlsx")
    source=tmp_path/"TEST.xlsx"; make_workbook(source)
    before=hashlib.sha256(source.read_bytes()).hexdigest()
    report=audit_dataset(tmp_path,minimum_workbooks=1)
    assert hashlib.sha256(source.read_bytes()).hexdigest()==before
    assert report["calculator_executed"] is False
    assert report["phase1_started"] is False
    assert report["reconciliation"]["matched_classified_workbooks"]==1
    assert report["reconciliation"]["instruments_with_at_least_two_aligned_dates"]==1
    assert report["acceptance"]["phase0_dataset_gate_pass"] is True
    assert report["corporate_actions"]["automatic_event_taxonomy_approved"] is False
    assert report["corporate_actions"]["cash_dividend_series_confirmed"] is False

def test_phase0_fails_closed_on_conflicting_prices(tmp_path):
    make_classification(tmp_path/"instrument_classification.xlsx")
    source=tmp_path/"TEST.xlsx"; make_workbook(source)
    wb=load_workbook(source); wb["holdings_history"].append(["TEST","2026-01-02",999,"ok"])
    wb.save(source); wb.close()
    report=audit_dataset(tmp_path,minimum_workbooks=1)
    assert report["price_and_shares"]["price_conflicts"]==[{"ins_code":"INS-1","dates":["2026-01-02"]}]
    assert report["acceptance"]["phase0_dataset_gate_pass"] is False

def test_phase0_does_not_infer_missing_history_from_workbook_names(tmp_path):
    make_classification(tmp_path/"instrument_classification.xlsx")
    make_workbook(tmp_path/"TEST.xlsx")
    report=audit_dataset(tmp_path,minimum_workbooks=1)
    assert report["corporate_actions"]["automatic_event_taxonomy_approved"] is False
    assert "effective-dated historical sector membership" in report["not_present_or_not_proven_by_this_dataset"]
