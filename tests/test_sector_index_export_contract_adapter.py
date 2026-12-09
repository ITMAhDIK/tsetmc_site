from __future__ import annotations

import csv
import gzip
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from sector_index_service.adapters.export_contract_adapter import (
    ExportBundleError,
    inspect_export_bundle,
    stage_export_bundle,
)
from sector_index_service.adapters.sqlite_adapter import load_group_inputs


INS = "1234567890123456"


def write_csv(path: Path, columns: list[str], rows: list[dict[str, str]]) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "dataset": path.parent.name,
        "partition": None,
        "path": path.relative_to(path.parents[1]).as_posix(),
        "row_count": len(rows),
        "unique_key_count": len(rows),
        "duplicate_key_count": 0,
        "columns": columns,
        "sha256": digest,
        "size_bytes": path.stat().st_size,
        "format": "csv.gz",
    }


def make_bundle(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    datasets = []

    universe_columns = [
        "ins_code","symbol","company_name","isin","market","flow","board_code","board_title",
        "instrument_type","eligibility_decision","eligibility_reason","is_eligible_ordinary_equity",
        "sector_code","sector_name","subsector_code","subsector_name","classification_source",
        "classification_source_url","classification_retrieved_at","classification_raw_json",
    ]
    datasets.append(write_csv(root/"universe"/"universe.csv.gz", universe_columns, [{
        "ins_code":INS,"symbol":"نماد","company_name":"شرکت آزمون","isin":"IR123",
        "market":"TSE","flow":"1","board_code":"10","board_title":"تابلوی اصلی",
        "instrument_type":"ordinary_equity","eligibility_decision":"eligible",
        "eligibility_reason":"verified","is_eligible_ordinary_equity":"1",
        "sector_code":"10","sector_name":"گروه آزمون","subsector_code":"101",
        "subsector_name":"زیرگروه آزمون","classification_source":"Instrument/GetInstrumentIdentity",
        "classification_source_url":"https://cdn.tsetmc.com/identity",
        "classification_retrieved_at":"2026-12-01T00:00:00Z","classification_raw_json":"{}",
    }]))

    classification_columns = [
        "ins_code","sector_code","sector_name","subsector_code","subsector_name",
        "source_endpoint","source_url","retrieved_at","raw_json",
    ]
    datasets.append(write_csv(root/"classifications"/"current_classifications.csv.gz", classification_columns, [{
        "ins_code":INS,"sector_code":"10","sector_name":"گروه آزمون",
        "subsector_code":"101","subsector_name":"زیرگروه آزمون",
        "source_endpoint":"Instrument/GetInstrumentIdentity","source_url":"https://cdn.tsetmc.com/identity",
        "retrieved_at":"2026-12-01T00:00:00Z","raw_json":"{}",
    }]))

    unresolved_columns = [
        "ins_code","symbol","company_name","isin","market","instrument_type",
        "eligibility_reason","classification_status",
    ]
    datasets.append(write_csv(root/"unresolved_classification"/"unresolved_classification.csv.gz", unresolved_columns, []))

    price_columns = [
        "ins_code","symbol","isin","date_gregorian","date_jalali","p_closing","p_last","p_first",
        "p_min","p_max","p_yesterday","trades_count","volume","value","is_trading_day",
        "price_basis","data_status","source_endpoint","source_url","retrieved_at",
    ]
    datasets.append(write_csv(root/"prices"/"prices_202612.csv.gz", price_columns, [{
        "ins_code":INS,"symbol":"نماد","isin":"IR123","date_gregorian":"2026-12-01",
        "date_jalali":"1405-09-10","p_closing":"125.5","p_last":"126","p_first":"124",
        "p_min":"123","p_max":"127","p_yesterday":"120","trades_count":"10",
        "volume":"1000","value":"125000","is_trading_day":"1",
        "price_basis":"raw_unadjusted_official_close","data_status":"observed",
        "source_endpoint":"ClosingPrice/GetClosingPriceDailyList",
        "source_url":"https://cdn.tsetmc.com/prices","retrieved_at":"2026-12-01T12:00:00Z",
    }]))

    share_columns = [
        "ins_code","symbol","isin","date_gregorian","total_shares","previous_total_shares",
        "total_shares_change","effective_date","availability_status","observation_basis",
        "data_available","source","source_url","retrieved_at","note",
    ]
    datasets.append(write_csv(root/"shares"/"shares_202612.csv.gz", share_columns, [
        {"ins_code":INS,"symbol":"نماد","isin":"IR123","date_gregorian":"2026-12-01",
         "total_shares":"1000","availability_status":"observed",
         "observation_basis":"dated_instrument_history","data_available":"1",
         "source":"TSETMC Instrument/GetInstrumentHistory","source_url":"https://cdn.tsetmc.com/shares",
         "retrieved_at":"2026-12-01T12:00:00Z"},
        {"ins_code":INS,"symbol":"نماد","isin":"IR123","date_gregorian":"2026-12-02",
         "total_shares":"1100","availability_status":"bracketed_equal_samples",
         "observation_basis":"bracketed_equal_samples","data_available":"1",
         "source":"TSETMC Instrument/GetInstrumentHistory","source_url":"https://cdn.tsetmc.com/shares",
         "retrieved_at":"2026-12-02T12:00:00Z"},
    ]))

    asof_columns = [
        "ins_code","price_date","total_shares","observation_date","age_trading_sessions",
        "observation_basis","availability_status","data_available","source_url","retrieved_at",
    ]
    datasets.append(write_csv(root/"shares_asof"/"shares_asof_202612.csv.gz", asof_columns, [
        {"ins_code":INS,"price_date":"2026-12-01","total_shares":"1000",
         "observation_date":"2026-12-01","age_trading_sessions":"0",
         "observation_basis":"dated_instrument_history","availability_status":"observed_asof",
         "data_available":"1","source_url":"https://cdn.tsetmc.com/shares",
         "retrieved_at":"2026-12-01T12:00:00Z"},
        {"ins_code":INS,"price_date":"2026-12-02","total_shares":"","observation_date":"",
         "age_trading_sessions":"","observation_basis":"","availability_status":"missing_asof",
         "data_available":"0","source_url":"","retrieved_at":""},
    ]))

    action_columns = [
        "ins_code","symbol","date_gregorian","event_date","effective_date","raw_event_type",
        "old_total_shares","new_total_shares","share_change_amount","reported_ratio",
        "source_category","source_endpoint","source_url","verification_status","detail","notes","retrieved_at",
    ]
    datasets.append(write_csv(root/"corporate_actions"/"corporate_actions.csv.gz", action_columns, [{
        "ins_code":INS,"symbol":"نماد","date_gregorian":"2026-12-01","event_date":"2026-12-01",
        "effective_date":"2026-12-01","raw_event_type":"capital_increase",
        "old_total_shares":"1000","new_total_shares":"1100","share_change_amount":"100",
        "reported_ratio":"1.1","source_category":"share_change_feed",
        "source_endpoint":"Instrument/GetInstrumentShareChange","source_url":"https://cdn.tsetmc.com/actions",
        "verification_status":"source_feed","detail":"event economics not known",
        "notes":"raw evidence","retrieved_at":"2026-12-01T12:00:00Z",
    }]))

    adjustment_columns = [
        "ins_code","symbol","date_gregorian","p_closing_adjusted","p_closing_not_adjusted",
        "corporate_type_code","source_url","raw_json","retrieved_at","verification_status",
    ]
    datasets.append(write_csv(root/"price_adjustments"/"price_adjustments.csv.gz", adjustment_columns, [{
        "ins_code":INS,"symbol":"نماد","date_gregorian":"2026-12-01",
        "p_closing_adjusted":"120","p_closing_not_adjusted":"125","corporate_type_code":"3",
        "source_url":"https://cdn.tsetmc.com/adjustments","raw_json":"{}",
        "retrieved_at":"2026-12-01T12:00:00Z","verification_status":"",
    }]))

    dividend_columns = [
        "ins_code","symbol","source_notice_id","title","announcement_date","assembly_date","ex_date",
        "payment_date","dps","source_url","approval_status","verification_status","revision_of","raw_json","retrieved_at",
    ]
    datasets.append(write_csv(root/"dividend_notices"/"dividend_notices.csv.gz", dividend_columns, [{
        "ins_code":INS,"symbol":"نماد","source_notice_id":"notice-1","title":"سود نقدی",
        "announcement_date":"2026-12-01","assembly_date":"","ex_date":"","payment_date":"",
        "dps":"5","source_url":"https://codal.ir/report","approval_status":"unverified",
        "verification_status":"notice_discovered","revision_of":"","raw_json":"{}",
        "retrieved_at":"2026-12-01T12:00:00Z",
    }]))

    gap_columns = [
        "id","ins_code","id_scheme","shareholder_id","date_from","date_to",
        "data_available","reason","endpoint","created_at",
    ]
    datasets.append(write_csv(root/"quality"/"quality.csv.gz", gap_columns, [{
        "id":"1","ins_code":INS,"id_scheme":"","shareholder_id":"","date_from":"2026-12-02",
        "date_to":"2026-12-02","data_available":"0","reason":"not collected",
        "endpoint":"instrument_history","created_at":"2026-12-03T00:00:00Z",
    }]))

    coverage_path = root/"quality"/"coverage.json"
    coverage_path.write_text(json.dumps({
        "source":"collection_coverage","rows":1,"status_counts":{"failed":1},
        "records":[{"ins_code":INS,"endpoint":"instrument_history","request_key":"2026-12-02",
                    "status":"failed","rows":0,"detail":"timeout","updated_at":"2026-12-03T00:00:00Z"}],
    }), encoding="utf-8")
    datasets.append({
        "dataset":"coverage","partition":None,"path":"quality/coverage.json",
        "row_count":1,"unique_key_count":1,"duplicate_key_count":0,"columns":[],
        "sha256":hashlib.sha256(coverage_path.read_bytes()).hexdigest(),
        "size_bytes":coverage_path.stat().st_size,"format":"json",
    })

    reconciliation_path = root/"quality"/"reconciliation.json"
    reconciliation_path.write_text(json.dumps({
        "scope":"synthetic test only",
        "universe_categories":[{"market":"TSE","kind":"ordinary_equity","decision":"eligible","instruments":1}],
        "eligible_ordinary_equity_count":1,
        "eligible_missing_current_sector_code":0,
        "historical_membership_status":"not supplied",
    }), encoding="utf-8")
    datasets.append({
        "dataset":"reconciliation","partition":None,"path":"quality/reconciliation.json",
        "row_count":1,"unique_key_count":1,"duplicate_key_count":0,"columns":[],
        "sha256":hashlib.sha256(reconciliation_path.read_bytes()).hexdigest(),
        "size_bytes":reconciliation_path.stat().st_size,"format":"json",
    })

    manifest = {
        "contract_version":"1.0","export_mode":"full",
        "source_repository_commit":"synthetic-test-only",
        "source_database":{"snapshot_id":"test-snapshot","database_file_name":"snapshot.sqlite",
                           "schema_sha256":"a"*64,"user_version":3,
                           "origin":{"snapshot_type":"scoped_eligible_ordinary_equity",
                                     "source_snapshot_id":"b"*64,"source_schema_sha256":"c"*64,
                                     "source_filename":"tsetmc_holdings.sqlite",
                                     "source_user_version":3,"source_journal_mode":"wal",
                                     "source_wal_growth_bytes":0}},
        "schema_version":3,
        "price_units":"raw TSETMC p_closing native source units",
        "currency":"not independently verified",
        "unit_verification_status":"unverified",
        "instrument_count":1,"eligible_ordinary_equity_count":1,
        "selected_eligible_ordinary_equity_count":1,"datasets":datasets,
        "files":[{"path":d["path"],"sha256":d["sha256"],"size_bytes":d["size_bytes"],"row_count":d["row_count"]} for d in datasets],
    }
    manifest_path=root/"manifest.json"
    manifest_path.write_text(json.dumps(manifest),encoding="utf-8")
    all_checksums=[(d["sha256"],d["path"]) for d in datasets]
    all_checksums.append((hashlib.sha256(manifest_path.read_bytes()).hexdigest(),"manifest.json"))
    (root/"checksums.sha256").write_text(
        "".join(f"{digest}  {relative}\n" for digest,relative in sorted(all_checksums,key=lambda x:x[1])),
        encoding="ascii",
    )
    return root


def test_bundle_validation_and_staging_import_preserve_data_basis(tmp_path):
    bundle=make_bundle(tmp_path/"bundle")
    report=inspect_export_bundle(bundle)
    assert report["valid"] is True
    assert report["dataset_row_counts"]["shares_asof"]==2

    staged=tmp_path/"staging"/"sector_index_staging.sqlite"
    result=stage_export_bundle(bundle,staged)
    assert result["staged"] is True
    assert result["observed_share_rows"]==1
    assert result["missing_asof_share_rows"]==1

    with sqlite3.connect(staged) as con:
        assert con.execute("SELECT COUNT(*) FROM company_daily").fetchone()[0]==1
        share=con.execute("SELECT date,total_company_shares,share_observation_date,age_trading_sessions FROM company_daily").fetchone()
        assert share==("2026-12-01",1000,"2026-12-01",0)
        assert con.execute("SELECT COUNT(*) FROM sector_index_source_share_counts").fetchone()[0]==2
        assert con.execute("SELECT COUNT(*) FROM sector_index_source_share_asof WHERE availability_status='missing_asof'").fetchone()[0]==1
        assert con.execute("SELECT COUNT(*) FROM sector_index_source_corporate_actions").fetchone()[0]==1
        assert con.execute("SELECT COUNT(*) FROM sector_index_source_dividend_notices").fetchone()[0]==1
        assert con.execute("SELECT COUNT(*) FROM instrument_classifications").fetchone()[0]==1
        assert con.execute("SELECT c_sec_val FROM instrument_classifications").fetchone()[0]=="10"
        assert con.execute("SELECT COUNT(*) FROM sector_index_source_unresolved_classification").fetchone()[0]==0
        assert con.execute("SELECT value FROM sector_index_import_meta WHERE key='unit_verification_status'").fetchone()[0]=="unverified"
        assert con.execute("SELECT value FROM sector_index_import_meta WHERE key='price_currency_verified'").fetchone()[0]=="false"
        assert con.execute("SELECT value FROM sector_index_import_meta WHERE key='origin_snapshot_id'").fetchone()[0]=="b"*64
        assert con.execute("SELECT value FROM sector_index_import_meta WHERE key='origin_database_filename'").fetchone()[0]=="tsetmc_holdings.sqlite"
        assert con.execute("SELECT value FROM sector_index_import_meta WHERE key='origin_journal_mode'").fetchone()[0]=="wal"
        tables={row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "corporate_actions" not in tables
        assert "dividends" not in tables
        assert "sector_index_constituents" not in tables
        assert "sector_index_events" not in tables
        integrity=con.execute("PRAGMA integrity_check").fetchone()[0]
        assert integrity=="ok"


def test_staged_export_loads_through_existing_read_adapter(tmp_path):
    bundle=make_bundle(tmp_path/"bundle")
    staged=tmp_path/"staging"/"sector_index_staging.sqlite"
    stage_export_bundle(bundle,staged)

    loaded=load_group_inputs(str(staged),"10")

    assert loaded.group_code=="10"
    assert len(loaded.observations)==1
    assert loaded.observations[0].instrument_id==INS
    assert loaded.observations[0].close==125.5
    assert loaded.observations[0].shares==1000
    assert loaded.membership_basis=="current_snapshot"
    assert loaded.total_return_ready is False
    assert loaded.actions==()
    assert any("current sector snapshot" in warning for warning in loaded.warnings)


def test_checksum_tampering_is_rejected_before_staging(tmp_path):
    bundle=make_bundle(tmp_path/"bundle")
    price=next((bundle/"prices").glob("*.csv.gz"))
    price.write_bytes(price.read_bytes()+b"x")
    with pytest.raises(ExportBundleError,match="checksum"):
        inspect_export_bundle(bundle)
    assert not (tmp_path/"staging.sqlite").exists()


def test_duplicate_logical_price_rows_are_rejected_without_publishing_staging_db(tmp_path):
    bundle=make_bundle(tmp_path/"bundle")
    manifest_path=bundle/"manifest.json"
    manifest=json.loads(manifest_path.read_text(encoding="utf-8"))

    price_item=next(item for item in manifest["datasets"] if item["dataset"]=="prices")
    price_path=bundle/price_item["path"]
    rows=[]
    with gzip.open(price_path,"rt",encoding="utf-8",newline="") as stream:
        reader=csv.DictReader(stream)
        columns=reader.fieldnames
        rows=list(reader)
    rows.append(dict(rows[0]))
    with gzip.open(price_path,"wt",encoding="utf-8",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=columns,lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    digest=hashlib.sha256(price_path.read_bytes()).hexdigest()
    price_item["row_count"]=2
    price_item["unique_key_count"]=2
    price_item["duplicate_key_count"]=0
    price_item["sha256"]=digest
    price_item["size_bytes"]=price_path.stat().st_size
    compact=next(item for item in manifest["files"] if item["path"]==price_item["path"])
    compact.update({"sha256":digest,"size_bytes":price_path.stat().st_size,"row_count":2})
    manifest_path.write_text(json.dumps(manifest),encoding="utf-8")

    checksum_rows=[]
    for item in manifest["datasets"]:
        file_path=bundle/item["path"]
        checksum_rows.append((hashlib.sha256(file_path.read_bytes()).hexdigest(),item["path"]))
    checksum_rows.append((hashlib.sha256(manifest_path.read_bytes()).hexdigest(),"manifest.json"))
    (bundle/"checksums.sha256").write_text(
        "".join(f"{value}  {relative}\n" for value,relative in sorted(checksum_rows,key=lambda pair:pair[1])),
        encoding="ascii",
    )

    target=tmp_path/"staging"/"must-not-exist.sqlite"
    with pytest.raises(ExportBundleError,match="duplicate logical key"):
        stage_export_bundle(bundle,target)
    assert not target.exists()
    assert not list(target.parent.glob(".must-not-exist.sqlite.staging-*"))


def test_rejects_nonfull_bundle_and_existing_staging_target(tmp_path):
    bundle=make_bundle(tmp_path/"bundle")
    manifest_path=bundle/"manifest.json"
    manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["export_mode"]="incremental_delta"
    manifest_path.write_text(json.dumps(manifest),encoding="utf-8")
    # Keep all checksums consistent so the failure is due to mode, not tampering.
    checks=[]
    for line in (bundle/"checksums.sha256").read_text(encoding="ascii").splitlines():
        digest,relative=line.split("  ",1)
        if relative=="manifest.json":
            digest=hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        checks.append((digest,relative))
    (bundle/"checksums.sha256").write_text(
        "".join(f"{d}  {p}\n" for d,p in checks),encoding="ascii"
    )
    target=tmp_path/"staging.sqlite"
    with pytest.raises(ExportBundleError,match="only a full export"):
        stage_export_bundle(bundle,target)
    assert not target.exists()

    target.write_text("keep")
    with pytest.raises(FileExistsError,match="refusing to overwrite"):
        stage_export_bundle(make_bundle(tmp_path/"second_bundle"),target)
    assert target.read_text()=="keep"


def test_bundle_without_scoped_snapshot_origin_is_rejected(tmp_path):
    bundle=make_bundle(tmp_path/"bundle")
    manifest_path=bundle/"manifest.json"
    manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["source_database"].pop("origin")
    manifest_path.write_text(json.dumps(manifest),encoding="utf-8")

    checksum_rows=[]
    for item in manifest["datasets"]:
        file_path=bundle/item["path"]
        checksum_rows.append((hashlib.sha256(file_path.read_bytes()).hexdigest(),item["path"]))
    checksum_rows.append((hashlib.sha256(manifest_path.read_bytes()).hexdigest(),"manifest.json"))
    (bundle/"checksums.sha256").write_text(
        "".join(f"{digest}  {relative}\n" for digest,relative in sorted(checksum_rows,key=lambda pair:pair[1])),
        encoding="ascii",
    )

    target=tmp_path/"staging"/"must-not-exist.sqlite"
    with pytest.raises(ExportBundleError,match="origin is required"):
        stage_export_bundle(bundle,target)
    assert not target.exists()
    assert not list(target.parent.glob(".must-not-exist.sqlite.staging-*"))
