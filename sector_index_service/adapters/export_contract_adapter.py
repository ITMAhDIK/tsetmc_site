"""Validate and stage the versioned TSETMC Sector Index Export bundle.

The importer never targets the operational Site Sidecar. The caller must provide a
new, explicit staging SQLite path; an existing file is never replaced.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

CONTRACT_VERSION = "1.0"
INS_CODE_RE = re.compile(r"^\d{14,17}$")
DATE_FIELDS = {
    "date_gregorian", "date", "date_from", "date_to", "effective_date",
    "event_date", "announcement_date", "assembly_date", "ex_date",
    "payment_date", "price_date", "observation_date", "valid_from", "valid_to",
}
NUMERIC_FIELDS = {
    "p_closing", "p_last", "p_first", "p_min", "p_max", "p_yesterday",
    "volume", "value", "reported_ratio", "dps", "p_closing_adjusted",
    "p_closing_not_adjusted", "total_shares", "previous_total_shares",
    "total_shares_change", "old_total_shares", "new_total_shares",
    "share_change_amount", "age_trading_sessions", "trades_count",
    "is_trading_day", "flow",
}
EXPECTED_DATASETS = {
    "universe", "classifications", "unresolved_classification", "prices",
    "shares", "shares_asof", "corporate_actions", "price_adjustments",
    "dividend_notices", "quality", "coverage", "reconciliation",
}


class ExportBundleError(ValueError):
    """The export bundle is incomplete, inconsistent or unsafe."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_child(root: Path, relative: str) -> Path:
    candidate = (root / relative).resolve()
    if root not in candidate.parents:
        raise ExportBundleError(f"unsafe bundle path: {relative}")
    return candidate


def _iso(value: str, field: str) -> None:
    if not value:
        return
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ExportBundleError(f"{field} must be Gregorian ISO YYYY-MM-DD: {value!r}") from exc


def _number(value: str, field: str) -> Decimal | None:
    if value == "":
        return None
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise ExportBundleError(f"{field} is not a valid decimal: {value!r}") from exc
    if not result.is_finite():
        raise ExportBundleError(f"{field} must be finite")
    return result


def _validate_row(dataset: str, row: dict[str, str], line: int) -> None:
    ins_code = row.get("ins_code", "")
    if dataset not in {"coverage", "reconciliation"}:
        if not INS_CODE_RE.fullmatch(ins_code):
            raise ExportBundleError(f"{dataset} row {line}: invalid ins_code {ins_code!r}")
    for field in DATE_FIELDS:
        if field in row and row[field]:
            _iso(row[field], f"{dataset}.{field} row {line}")
    for field in NUMERIC_FIELDS:
        if field in row:
            _number(row[field], f"{dataset}.{field} row {line}")

    if dataset == "shares":
        status = row.get("availability_status", "")
        basis = row.get("observation_basis", "")
        available = row.get("data_available", "").strip().lower() in {"1", "true", "yes"}
        total = _number(row.get("total_shares", ""), "shares.total_shares")
        if status == "observed":
            if basis != "dated_instrument_history" or not available or total is None or total <= 0:
                raise ExportBundleError(
                    f"shares row {line}: observed requires a positive dated_instrument_history value"
                )
        elif status == "bracketed_equal_samples":
            if basis != "bracketed_equal_samples":
                raise ExportBundleError(
                    f"shares row {line}: sampled status must preserve bracketed_equal_samples basis"
                )
        elif status not in {"unavailable", "unknown", "missing_not_collected"}:
            raise ExportBundleError(f"shares row {line}: unsupported availability status {status!r}")
    elif dataset == "shares_asof":
        status = row.get("availability_status", "")
        total = _number(row.get("total_shares", ""), "shares_asof.total_shares")
        age = _number(row.get("age_trading_sessions", ""), "shares_asof.age_trading_sessions")
        if status == "observed_asof":
            if row.get("observation_basis") != "dated_instrument_history" or not row.get("observation_date"):
                raise ExportBundleError(f"shares_asof row {line}: observed_asof requires its dated source observation")
            if total is None or total <= 0 or age is None or age < 0 or age != age.to_integral_value():
                raise ExportBundleError(f"shares_asof row {line}: observed_asof requires positive shares and a non-negative integer age")
        elif status == "missing_asof":
            if total is not None or row.get("observation_date"):
                raise ExportBundleError(f"shares_asof row {line}: missing_asof must not contain a share value or source date")
        else:
            raise ExportBundleError(f"shares_asof row {line}: unsupported status {status!r}")
    elif dataset == "prices":
        close = _number(row.get("p_closing", ""), "prices.p_closing")
        if close is not None and close <= 0:
            raise ExportBundleError(f"prices row {line}: p_closing must be positive when present")


def _load_manifest(root: Path) -> tuple[dict[str, Any], dict[str, str]]:
    manifest_path = root / "manifest.json"
    checksum_path = root / "checksums.sha256"
    if not manifest_path.is_file() or not checksum_path.is_file():
        raise ExportBundleError("manifest.json and checksums.sha256 are required")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ExportBundleError("manifest.json is unreadable or invalid JSON") from exc
    if manifest.get("contract_version") != CONTRACT_VERSION:
        raise ExportBundleError(
            f"unsupported contract version: {manifest.get('contract_version')!r}"
        )
    if not manifest.get("source_database", {}).get("schema_sha256"):
        raise ExportBundleError("manifest source_database.schema_sha256 is required")
    if manifest.get("source_database", {}).get("user_version") is None:
        raise ExportBundleError("manifest source_database.user_version is required")
    if not manifest.get("price_units") or not manifest.get("currency") or not manifest.get("unit_verification_status"):
        raise ExportBundleError("manifest must state price_units, currency, and unit_verification_status")
    if manifest.get("unit_verification_status") not in {"verified", "unverified"}:
        raise ExportBundleError("unsupported unit_verification_status")
    origin = manifest.get("source_database", {}).get("origin")
    if origin is None:
        raise ExportBundleError(
            "manifest source_database.origin is required; export must originate from the scoped snapshot helper"
        )
    if origin is not None:
        if not isinstance(origin, dict):
            raise ExportBundleError("manifest source_database.origin must be an object")
        for field in ("source_snapshot_id", "source_schema_sha256", "snapshot_type", "source_filename"):
            if not origin.get(field):
                raise ExportBundleError(f"manifest source_database.origin.{field} is required")
        if not re.fullmatch(r"[0-9a-f]{64}", str(origin["source_snapshot_id"])):
            raise ExportBundleError("manifest origin source_snapshot_id must be a SHA-256 token")
        if not re.fullmatch(r"[0-9a-f]{64}", str(origin["source_schema_sha256"])):
            raise ExportBundleError("manifest origin source_schema_sha256 must be a SHA-256 digest")
        if origin["snapshot_type"] != "scoped_eligible_ordinary_equity":
            raise ExportBundleError("unsupported scoped snapshot type in manifest origin")
    records = manifest.get("datasets")
    if not isinstance(records, list):
        raise ExportBundleError("manifest.datasets must be an array")
    names = {str(item.get("dataset")) for item in records if isinstance(item, dict)}
    missing = EXPECTED_DATASETS - names
    if missing:
        raise ExportBundleError(f"manifest is missing datasets: {sorted(missing)}")
    checksums: dict[str, str] = {}
    for line in checksum_path.read_text(encoding="ascii").splitlines():
        if not line.strip():
            continue
        try:
            digest, relative = line.split("  ", 1)
        except ValueError as exc:
            raise ExportBundleError(f"invalid checksum entry: {line!r}") from exc
        if relative in checksums:
            raise ExportBundleError(f"duplicate checksum entry: {relative}")
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ExportBundleError(f"invalid SHA-256 digest for {relative}")
        checksums[relative] = digest
    if checksums.get("manifest.json") != _sha256(manifest_path):
        raise ExportBundleError("manifest.json checksum mismatch")
    for item in records:
        if int(item.get("row_count", -1)) < 0:
            raise ExportBundleError(f"invalid row_count for dataset {item.get('dataset')!r}")
        if int(item.get("unique_key_count", -1)) != int(item.get("row_count", -2)):
            raise ExportBundleError(f"unique-key count mismatch for dataset {item.get('dataset')!r}")
        if int(item.get("duplicate_key_count", -1)) != 0:
            raise ExportBundleError(f"duplicate logical keys reported for dataset {item.get('dataset')!r}")
        relative = str(item.get("path") or "")
        path = _safe_child(root, relative)
        expected = str(item.get("sha256") or "")
        if checksums.get(relative) != expected:
            raise ExportBundleError(f"manifest/checksum disagreement for {relative}")
        if not path.is_file() or _sha256(path) != expected:
            raise ExportBundleError(f"file checksum mismatch or missing file: {relative}")
        if int(item.get("size_bytes", -1)) != path.stat().st_size:
            raise ExportBundleError(f"file size mismatch: {relative}")
    declared_files = {str(item.get("path")) for item in records}
    checksum_files = set(checksums) - {"manifest.json"}
    if declared_files != checksum_files:
        raise ExportBundleError("checksums.sha256 and manifest.datasets contain different file sets")
    compact_files = manifest.get("files", [])
    compact_by_path = {str(item.get("path")): item for item in compact_files}
    if set(compact_by_path) != declared_files:
        raise ExportBundleError("manifest.files and manifest.datasets contain different file sets")
    for item in records:
        compact = compact_by_path[item["path"]]
        if compact.get("sha256") != item.get("sha256"):
            raise ExportBundleError(f"manifest file digest mismatch for {item['path']}")
    return manifest, checksums


def inspect_export_bundle(bundle_dir: str | Path) -> dict[str, Any]:
    root = Path(bundle_dir).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"export bundle directory does not exist: {root}")
    manifest, checksums = _load_manifest(root)
    dataset_counts: dict[str, int] = {}
    file_count = 0
    for item in manifest["datasets"]:
        dataset = str(item["dataset"])
        path = _safe_child(root, str(item["path"]))
        expected_columns = item.get("columns")
        if item.get("format", "csv.gz") == "json":
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ExportBundleError(f"invalid JSON dataset: {item['path']}") from exc
            if dataset == "coverage":
                actual_count = len(payload.get("records", []))
            elif dataset == "reconciliation":
                actual_count = len(payload.get("universe_categories", []))
            else:
                actual_count = int(item.get("row_count", 0))
        else:
            actual_count = 0
            try:
                with gzip.open(path, "rt", encoding="utf-8", newline="") as stream:
                    reader = csv.DictReader(stream)
                    if reader.fieldnames != expected_columns:
                        raise ExportBundleError(
                            f"column schema mismatch in {item['path']}: "
                            f"{reader.fieldnames!r} != {expected_columns!r}"
                        )
                    for line, row in enumerate(reader, start=2):
                        _validate_row(dataset, row, line)
                        actual_count += 1
            except (OSError, UnicodeDecodeError, csv.Error) as exc:
                raise ExportBundleError(f"cannot parse CSV dataset {item['path']}") from exc
        if actual_count != int(item.get("row_count", -1)):
            raise ExportBundleError(
                f"row count mismatch for {item['path']}: {actual_count} != {item.get('row_count')}"
            )
        dataset_counts[dataset] = dataset_counts.get(dataset, 0) + actual_count
        file_count += 1
    if dataset_counts.get("universe") != int(manifest.get("instrument_count", -1)):
        raise ExportBundleError("instrument_count does not match the universe export")
    return {
        "valid": True,
        "contract_version": CONTRACT_VERSION,
        "snapshot_id": manifest.get("source_database", {}).get("snapshot_id"),
        "files_checked": len(checksums),
        "dataset_file_count": file_count,
        "dataset_row_counts": dataset_counts,
        "eligible_ordinary_equity_count": manifest.get("eligible_ordinary_equity_count"),
        "selected_eligible_ordinary_equity_count": manifest.get("selected_eligible_ordinary_equity_count"),
        "price_units": manifest.get("price_units"),
        "currency": manifest.get("currency"),
        "unit_verification_status": manifest.get("unit_verification_status"),
    }


def _create_staging_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
    PRAGMA foreign_keys=ON;
    CREATE TABLE companies (
        ins_code TEXT PRIMARY KEY, symbol TEXT, name TEXT, cisin TEXT,
        total_shares_current INTEGER
    );
    CREATE TABLE equity_universe (
        ins_code TEXT PRIMARY KEY, symbol TEXT, name TEXT, cisin TEXT,
        market TEXT NOT NULL, kind TEXT NOT NULL, decision TEXT NOT NULL,
        flow INTEGER, flow_title TEXT, cgr_val_cot TEXT, cgr_val_cot_title TEXT,
        classification_reason TEXT, cSecVal TEXT, lSecVal TEXT,
        cSoSecVal TEXT, lSoSecVal TEXT
    );
    CREATE INDEX idx_staging_equity_group ON equity_universe(cSecVal);
    CREATE TABLE instrument_classifications (
        ins_code TEXT PRIMARY KEY, c_sec_val TEXT, l_sec_val TEXT,
        c_so_sec_val TEXT, l_so_sec_val TEXT, source_endpoint TEXT,
        source_url TEXT, raw_json TEXT, retrieved_at TEXT
    );
    CREATE TABLE trading_days (
        ins_code TEXT NOT NULL, date TEXT NOT NULL, jalali_date TEXT,
        is_trading_day INTEGER, p_closing TEXT, p_last TEXT, p_first TEXT,
        p_min TEXT, p_max TEXT, p_yesterday TEXT, trades_count INTEGER,
        volume TEXT, value TEXT, source_url TEXT, retrieved_at TEXT,
        PRIMARY KEY(ins_code,date)
    );
    CREATE INDEX idx_staging_trading_days_date ON trading_days(date,ins_code);
    CREATE TABLE company_daily (
        ins_code TEXT NOT NULL, date TEXT NOT NULL, total_company_shares INTEGER,
        total_shares_basis TEXT NOT NULL, share_observation_date TEXT NOT NULL,
        age_trading_sessions INTEGER NOT NULL, PRIMARY KEY(ins_code,date)
    );
    CREATE TABLE sector_index_source_share_asof (
        ins_code TEXT NOT NULL, price_date TEXT NOT NULL, total_shares TEXT,
        observation_date TEXT, age_trading_sessions TEXT, observation_basis TEXT,
        availability_status TEXT NOT NULL, data_available TEXT, source_url TEXT,
        retrieved_at TEXT, PRIMARY KEY(ins_code,price_date)
    );
    CREATE TABLE sector_index_source_share_counts (
        ins_code TEXT NOT NULL, date TEXT NOT NULL, total_shares TEXT,
        previous_total_shares TEXT, total_shares_change TEXT, effective_date TEXT,
        availability_status TEXT, observation_basis TEXT, data_available TEXT,
        source TEXT, source_url TEXT, retrieved_at TEXT, note TEXT,
        PRIMARY KEY(ins_code,date)
    );
    CREATE TABLE sector_index_source_corporate_actions (
        ins_code TEXT NOT NULL, date TEXT NOT NULL, event_type TEXT NOT NULL,
        source_endpoint TEXT NOT NULL, source_category TEXT, event_date TEXT,
        effective_date TEXT, old_total_shares TEXT, new_total_shares TEXT,
        share_change_amount TEXT, reported_ratio TEXT, source_url TEXT,
        verification_status TEXT, detail TEXT, notes TEXT, retrieved_at TEXT,
        PRIMARY KEY(ins_code,date,event_type,source_endpoint)
    );
    CREATE TABLE sector_index_source_price_adjustments (
        ins_code TEXT NOT NULL, date TEXT NOT NULL, adjusted_close TEXT,
        unadjusted_close TEXT, corporate_type_code TEXT, source_url TEXT,
        raw_json TEXT, retrieved_at TEXT, verification_status TEXT,
        PRIMARY KEY(ins_code,date)
    );
    CREATE TABLE sector_index_source_dividend_notices (
        ins_code TEXT NOT NULL, source_notice_id TEXT NOT NULL, title TEXT,
        announcement_date TEXT, assembly_date TEXT, ex_date TEXT,
        payment_date TEXT, dps TEXT, source_url TEXT, approval_status TEXT,
        verification_status TEXT, revision_of TEXT, raw_json TEXT, retrieved_at TEXT,
        PRIMARY KEY(ins_code,source_notice_id)
    );
    CREATE TABLE sector_index_source_data_gaps (
        id INTEGER PRIMARY KEY, ins_code TEXT, id_scheme TEXT, shareholder_id TEXT,
        date_from TEXT, date_to TEXT, data_available TEXT, reason TEXT,
        endpoint TEXT, created_at TEXT
    );
    CREATE TABLE sector_index_source_unresolved_classification (
        ins_code TEXT PRIMARY KEY, symbol TEXT, company_name TEXT, isin TEXT, market TEXT,
        instrument_type TEXT, eligibility_reason TEXT, classification_status TEXT
    );
    CREATE TABLE sector_index_source_collection_coverage (
        ins_code TEXT NOT NULL, endpoint TEXT NOT NULL, request_key TEXT NOT NULL,
        status TEXT NOT NULL, rows TEXT, detail TEXT, updated_at TEXT,
        PRIMARY KEY(ins_code,endpoint,request_key)
    );
    CREATE TABLE sector_index_import_meta (
        key TEXT PRIMARY KEY, value TEXT NOT NULL
    );
    """)


def _iter_csv(root: Path, item: dict[str, Any]):
    path = _safe_child(root, str(item["path"]))
    with gzip.open(path, "rt", encoding="utf-8", newline="") as stream:
        yield from csv.DictReader(stream)


def _to_int(value: str, field: str, *, positive: bool = False) -> int | None:
    if value == "":
        return None
    number = _number(value, field)
    if number is None or number != number.to_integral_value():
        raise ExportBundleError(f"{field} must be an integer")
    result = int(number)
    if positive and result <= 0:
        raise ExportBundleError(f"{field} must be positive")
    return result


def stage_export_bundle(bundle_dir: str | Path, staging_db_path: str | Path) -> dict[str, Any]:
    root = Path(bundle_dir).expanduser().resolve()
    target = Path(staging_db_path).expanduser().resolve()
    if target.exists():
        raise FileExistsError(f"staging database already exists; refusing to overwrite: {target}")
    if target == root or root in target.parents:
        raise ExportBundleError("staging database must be outside the export bundle directory")
    report = inspect_export_bundle(root)
    manifest, _ = _load_manifest(root)
    if manifest.get("export_mode") != "full":
        raise ExportBundleError("only a full export bundle can be staged; incremental deltas need a separately reconciled base bundle")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{target.name}.staging-", suffix=".sqlite", dir=target.parent)
    os.close(fd)
    temporary = Path(temporary_name)
    counts: dict[str, int] = {}
    files_by_dataset = manifest["datasets"]
    try:
        conn = sqlite3.connect(temporary)
        try:
            conn.row_factory = sqlite3.Row
            _create_staging_schema(conn)
            for item in files_by_dataset:
                dataset = str(item["dataset"])
                rows = _iter_csv(root, item) if item.get("format", "csv.gz") != "json" else ()
                count = 0
                if dataset == "universe":
                    for row in rows:
                        ins = row["ins_code"]
                        values = (ins,row.get("symbol") or None,row.get("company_name") or None,row.get("isin") or None)
                        conn.execute("INSERT INTO companies(ins_code,symbol,name,cisin) VALUES (?,?,?,?)", values)
                        equity = (
                            ins,row.get("symbol") or None,row.get("company_name") or None,row.get("isin") or None,
                            row["market"],row["instrument_type"],row["eligibility_decision"],
                            _to_int(row.get("flow",""),"universe.flow"),row.get("board_title") or None,
                            row.get("board_code") or None,row.get("board_title") or None,
                            row.get("eligibility_reason") or None,row.get("sector_code") or None,
                            row.get("sector_name") or None,row.get("subsector_code") or None,
                            row.get("subsector_name") or None,
                        )
                        conn.execute("""
                            INSERT INTO equity_universe
                            (ins_code,symbol,name,cisin,market,kind,decision,flow,flow_title,cgr_val_cot,
                             cgr_val_cot_title,classification_reason,cSecVal,lSecVal,cSoSecVal,lSoSecVal)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """, equity)
                        count += 1
                elif dataset == "classifications":
                    for row in rows:
                        conn.execute("""
                            INSERT INTO instrument_classifications
                            (ins_code,c_sec_val,l_sec_val,c_so_sec_val,l_so_sec_val,source_endpoint,
                             source_url,raw_json,retrieved_at)
                            VALUES (?,?,?,?,?,?,?,?,?)
                        """, (
                            row["ins_code"],row.get("sector_code") or None,row.get("sector_name") or None,
                            row.get("subsector_code") or None,row.get("subsector_name") or None,
                            row.get("source_endpoint") or None,row.get("source_url") or None,
                            row.get("raw_json") or None,row.get("retrieved_at") or None,
                        ))
                        count += 1
                elif dataset == "unresolved_classification":
                    for row in rows:
                        conn.execute("""
                            INSERT INTO sector_index_source_unresolved_classification
                            VALUES (?,?,?,?,?,?,?,?)
                        """, tuple(row.get(k) or None for k in (
                            "ins_code","symbol","company_name","isin","market",
                            "instrument_type","eligibility_reason","classification_status"
                        )))
                        count += 1
                elif dataset == "prices":
                    for row in rows:
                        conn.execute("""
                            INSERT INTO trading_days
                            (ins_code,date,jalali_date,is_trading_day,p_closing,p_last,p_first,p_min,p_max,
                             p_yesterday,trades_count,volume,value,source_url,retrieved_at)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """, (
                            row["ins_code"],row["date_gregorian"],row.get("date_jalali") or None,
                            _to_int(row.get("is_trading_day",""),"prices.is_trading_day"),
                            row.get("p_closing") or None,row.get("p_last") or None,row.get("p_first") or None,
                            row.get("p_min") or None,row.get("p_max") or None,row.get("p_yesterday") or None,
                            _to_int(row.get("trades_count",""),"prices.trades_count"),
                            row.get("volume") or None,row.get("value") or None,
                            row.get("source_url") or None,row.get("retrieved_at") or None,
                        ))
                        count += 1
                elif dataset == "shares":
                    for row in rows:
                        ins,day=row["ins_code"],row["date_gregorian"]
                        conn.execute("""
                            INSERT INTO sector_index_source_share_counts
                            (ins_code,date,total_shares,previous_total_shares,total_shares_change,effective_date,
                             availability_status,observation_basis,data_available,source,source_url,retrieved_at,note)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """, (
                            ins,day,row.get("total_shares") or None,row.get("previous_total_shares") or None,
                            row.get("total_shares_change") or None,row.get("effective_date") or None,
                            row.get("availability_status"),row.get("observation_basis"),
                            row.get("data_available"),row.get("source"),row.get("source_url"),
                            row.get("retrieved_at"),row.get("note"),
                        ))
                        # Raw share observations are retained above. The engine-facing
                        # daily denominator is populated separately from the as-of dataset.
                        count += 1
                elif dataset == "shares_asof":
                    for row in rows:
                        ins,price_day=row["ins_code"],row["price_date"]
                        status=row.get("availability_status") or "missing_asof"
                        observation_date=row.get("observation_date") or None
                        age=_to_int(row.get("age_trading_sessions",""),"shares_asof.age_trading_sessions")
                        conn.execute("""
                            INSERT INTO sector_index_source_share_asof
                            (ins_code,price_date,total_shares,observation_date,age_trading_sessions,
                             observation_basis,availability_status,data_available,source_url,retrieved_at)
                            VALUES (?,?,?,?,?,?,?,?,?,?)
                        """, (
                            ins,price_day,row.get("total_shares") or None,observation_date,
                            str(age) if age is not None else None,row.get("observation_basis") or None,
                            status,row.get("data_available") or None,row.get("source_url") or None,
                            row.get("retrieved_at") or None,
                        ))
                        if status=="observed_asof":
                            if row.get("observation_basis")!="dated_instrument_history" or not observation_date:
                                raise ExportBundleError("observed_asof must carry dated_instrument_history and its source date")
                            if age is None or age < 0:
                                raise ExportBundleError("observed_asof requires a non-negative trading-session age")
                            total=_to_int(row.get("total_shares",""),"shares_asof.total_shares",positive=True)
                            if total is None:
                                raise ExportBundleError("observed_asof has no positive issued-share value")
                            conn.execute("""
                                INSERT INTO company_daily
                                (ins_code,date,total_company_shares,total_shares_basis,share_observation_date,age_trading_sessions)
                                VALUES (?,?,?,?,?,?)
                            """,(ins,price_day,total,"dated_instrument_history",observation_date,age))
                        elif status!="missing_asof":
                            raise ExportBundleError(f"unsupported as-of shares status: {status!r}")
                        count += 1
                elif dataset == "corporate_actions":
                    for row in rows:
                        conn.execute("""
                            INSERT INTO sector_index_source_corporate_actions
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """, (
                            row["ins_code"],row["date_gregorian"],row.get("raw_event_type") or "unknown",
                            row.get("source_endpoint") or "unknown",row.get("source_category"),
                            row.get("event_date") or None,row.get("effective_date") or None,
                            row.get("old_total_shares") or None,row.get("new_total_shares") or None,
                            row.get("share_change_amount") or None,row.get("reported_ratio") or None,
                            row.get("source_url") or None,row.get("verification_status") or None,
                            row.get("detail") or None,row.get("notes") or None,row.get("retrieved_at") or None,
                        ))
                        count += 1
                elif dataset == "price_adjustments":
                    for row in rows:
                        conn.execute("""
                            INSERT INTO sector_index_source_price_adjustments
                            VALUES (?,?,?,?,?,?,?,?,?)
                        """, (
                            row["ins_code"],row["date_gregorian"],row.get("p_closing_adjusted") or None,
                            row.get("p_closing_not_adjusted") or None,row.get("corporate_type_code") or None,
                            row.get("source_url") or None,row.get("raw_json") or None,
                            row.get("retrieved_at") or None,row.get("verification_status") or None,
                        ))
                        count += 1
                elif dataset == "dividend_notices":
                    for row in rows:
                        conn.execute("""
                            INSERT INTO sector_index_source_dividend_notices
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """, (
                            row["ins_code"],row["source_notice_id"],row.get("title") or None,
                            row.get("announcement_date") or None,row.get("assembly_date") or None,
                            row.get("ex_date") or None,row.get("payment_date") or None,row.get("dps") or None,
                            row.get("source_url") or None,row.get("approval_status") or None,
                            row.get("verification_status") or None,row.get("revision_of") or None,
                            row.get("raw_json") or None,row.get("retrieved_at") or None,
                        ))
                        count += 1
                elif dataset == "quality":
                    for row in rows:
                        conn.execute("""
                            INSERT INTO sector_index_source_data_gaps VALUES (?,?,?,?,?,?,?,?,?,?)
                        """, tuple(row.get(k) or None for k in (
                            "id","ins_code","id_scheme","shareholder_id","date_from","date_to",
                            "data_available","reason","endpoint","created_at"
                        )))
                        count += 1
                elif dataset == "coverage":
                    coverage_path = _safe_child(root, str(item["path"]))
                    payload=json.loads(coverage_path.read_text(encoding="utf-8"))
                    for row in payload.get("records", []):
                        conn.execute("""
                            INSERT INTO sector_index_source_collection_coverage
                            VALUES (?,?,?,?,?,?,?)
                        """, tuple(row.get(k) for k in (
                            "ins_code","endpoint","request_key","status","rows","detail","updated_at"
                        )))
                    count = len(payload.get("records", []))
                elif dataset == "reconciliation":
                    recon_path = _safe_child(root, str(item["path"]))
                    payload=json.loads(recon_path.read_text(encoding="utf-8"))
                    conn.execute(
                        "INSERT INTO sector_index_import_meta(key,value) VALUES (?,?)",
                        ("reconciliation_json",json.dumps(payload,ensure_ascii=False,sort_keys=True)),
                    )
                    count = int(item.get("row_count",0))
                else:
                    raise ExportBundleError(f"unsupported dataset: {dataset}")
                if count != int(item.get("row_count",-1)):
                    raise ExportBundleError(f"staged row count mismatch for {dataset}: {count}")
                counts[dataset]=counts.get(dataset,0)+count

            meta = {
                "contract_version": CONTRACT_VERSION,
                "snapshot_id": manifest.get("source_database",{}).get("snapshot_id"),
                "origin_snapshot_id": (manifest.get("source_database",{}).get("origin") or {}).get("source_snapshot_id",""),
                "origin_database_filename": (manifest.get("source_database",{}).get("origin") or {}).get("source_filename",""),
                "origin_schema_sha256": (manifest.get("source_database",{}).get("origin") or {}).get("source_schema_sha256",""),
                "origin_user_version": str((manifest.get("source_database",{}).get("origin") or {}).get("source_user_version","")),
                "origin_journal_mode": (manifest.get("source_database",{}).get("origin") or {}).get("source_journal_mode",""),
                "origin_wal_growth_bytes": str((manifest.get("source_database",{}).get("origin") or {}).get("source_wal_growth_bytes","")),
                "manifest_sha256": _sha256(root/"manifest.json"),
                "source_repository_commit": manifest.get("source_repository_commit"),
                "source_schema_version": str(manifest.get("schema_version")),
                "price_units": manifest.get("price_units",""),
                "currency": manifest.get("currency",""),
                "unit_verification_status": manifest.get("unit_verification_status",""),
                "price_currency_verified": "true" if manifest.get("unit_verification_status")=="verified" else "false",
                "staged_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
                "validation_report_json": json.dumps(report,ensure_ascii=False,sort_keys=True),
                "manifest_json": json.dumps(manifest,ensure_ascii=False,sort_keys=True),
                "staging_only": "true",
            }
            conn.executemany(
                "INSERT INTO sector_index_import_meta(key,value) VALUES (?,?)",
                [(key,value or "") for key,value in meta.items()],
            )
            integrity=conn.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity!="ok":
                raise ExportBundleError(f"staging SQLite integrity_check failed: {integrity}")
            conn.commit()
        finally:
            conn.close()
        # Publish only if the target path is still absent. The temporary
        # file is created beside the target; hard-link creation is atomic and
        # fails rather than replacing a file that appeared after preflight.
        try:
            os.link(temporary,target)
        except FileExistsError:
            raise FileExistsError(f"staging database appeared during import: {target}")
        temporary.unlink()
    except sqlite3.IntegrityError as exc:
        temporary.unlink(missing_ok=True)
        raise ExportBundleError(
            "duplicate logical key or relational constraint violation while staging the export bundle"
        ) from exc
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return {
        "staged": True,
        "staging_db_path": str(target),
        "snapshot_id": manifest.get("source_database",{}).get("snapshot_id"),
        "manifest_sha256": _sha256(root/"manifest.json"),
        "row_counts": counts,
        "observed_share_rows": _count_staged_observed_rows(target),
        "missing_asof_share_rows": _count_staged_missing_asof_rows(target),
        "source_share_rows": counts.get("shares",0),
        "production_database_modified": False,
    }


def _count_staged_observed_rows(path: Path) -> int:
    with sqlite3.connect(path) as connection:
        return int(connection.execute("SELECT COUNT(*) FROM company_daily").fetchone()[0])


def _count_staged_missing_asof_rows(path: Path) -> int:
    with sqlite3.connect(path) as connection:
        return int(connection.execute(
            "SELECT COUNT(*) FROM sector_index_source_share_asof WHERE availability_status='missing_asof'"
        ).fetchone()[0])
