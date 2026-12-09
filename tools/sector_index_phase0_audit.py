#!/usr/bin/env python3
"""Read-only Phase 0 audit for sector-index data readiness.

The source SQLite database is opened in read-only mode. This tool
never creates tables, updates rows, or writes to the source database.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

REFERENCE_DEFAULT = "data/instrument_sectors.json"
TABLE_CANDIDATES = {
    "universe": ("companies", "equity_universe"),
    "prices": ("trading_days",),
    "shares_history": ("company_daily", "shareholder_holdings"),
    "corporate_actions": ("corporate_actions",),
    "dividends": ("dividends", "cash_dividends", "corporate_actions"),
}
FIELD_HINTS = {
    "instrument_id": ("ins_code", "instrument_id"),
    "symbol": ("symbol", "ticker", "lVal18AFC"),
    "group_code": ("cSecVal", "sector_code"),
    "group_name": ("lSecVal", "sector_name"),
    "market": ("market", "market_type", "exchange", "market_code"),
    "date": ("date", "trade_date", "effective_date"),
    "close": ("p_closing", "close", "closing_price", "price"),
    "shares": ("total_company_shares", "total_shares_current", "total_shares", "shares"),
}

def _norm(value):
    if value is None:
        return None
    value = str(value).strip()
    return value or None

def _pick(columns, candidates):
    return next((name for name in candidates if name in columns), None)

def _table_info(conn):
    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )]
    result = {}
    for name in names:
        quoted = '"' + name.replace('"', '""') + '"'
        result[name] = [r[1] for r in conn.execute("PRAGMA table_info(%s)" % quoted)]
    return result

def _read_reference(path):
    if not os.path.isfile(path):
        return {}, {"present": False, "path": path, "error": "reference file not found"}
    with open(path, encoding="utf-8") as handle:
        doc = json.load(handle)
    raw = doc.get("instruments", {})
    if not isinstance(raw, dict):
        raise ValueError("reference 'instruments' must be an object")
    items = {}
    for key, row in raw.items():
        if not isinstance(row, dict):
            continue
        ins = _norm(row.get("ins_code") or key)
        if ins:
            items[ins] = {
                "ins_code": ins, "symbol": _norm(row.get("symbol")),
                "cSecVal": _norm(row.get("cSecVal")),
                "lSecVal": _norm(row.get("lSecVal")),
                "cSoSecVal": _norm(row.get("cSoSecVal")),
                "lSoSecVal": _norm(row.get("lSoSecVal")),
            }
    return items, {
        "present": True, "path": path, "source": doc.get("source"),
        "generated_at": doc.get("generated_at"), "instrument_count": len(items),
    }

def _rows(conn, table, columns):
    qtable = '"' + table.replace('"', '""') + '"'
    return conn.execute("SELECT %s FROM %s" % (
        ", ".join('"%s"' % c.replace('"', '""') for c in columns), qtable
    ))

def _coverage_for_table(conn, table, columns):
    cols = set(columns)
    id_col = _pick(cols, FIELD_HINTS["instrument_id"])
    date_col = _pick(cols, FIELD_HINTS["date"])
    if not id_col:
        return {"table": table, "usable": False, "reason": "no instrument identifier"}
    qtable = '"' + table.replace('"', '""') + '"'
    qid = '"' + id_col + '"'
    result = {"table": table, "usable": True, "instrument_id_column": id_col}
    result["row_count"] = conn.execute("SELECT COUNT(*) FROM %s" % qtable).fetchone()[0]
    result["instrument_count"] = conn.execute(
        "SELECT COUNT(DISTINCT %s) FROM %s WHERE %s IS NOT NULL AND TRIM(CAST(%s AS TEXT))<>''" %
        (qid, qtable, qid, qid)
    ).fetchone()[0]
    if date_col:
        qdate = '"' + date_col + '"'
        result["date_column"] = date_col
        result["min_date"], result["max_date"] = conn.execute(
            "SELECT MIN(%s), MAX(%s) FROM %s" % (qdate, qdate, qtable)
        ).fetchone()
        result["distinct_dates"] = conn.execute(
            "SELECT COUNT(DISTINCT %s) FROM %s WHERE %s IS NOT NULL" %
            (qdate, qtable, qdate)
        ).fetchone()[0]
        result["duplicate_instrument_dates"] = conn.execute(
            "SELECT COUNT(*) FROM (SELECT %s, %s, COUNT(*) n FROM %s "
            "WHERE %s IS NOT NULL GROUP BY %s, %s HAVING COUNT(*)>1)" %
            (qid, qdate, qtable, qdate, qid, qdate)
        ).fetchone()[0]
    close_col = _pick(cols, FIELD_HINTS["close"])
    if close_col:
        qclose = '"' + close_col + '"'
        result["value_column"] = close_col
        result["null_value_rows"] = conn.execute(
            "SELECT COUNT(*) FROM %s WHERE %s IS NULL" % (qtable, qclose)
        ).fetchone()[0]
        result["nonpositive_value_rows"] = conn.execute(
            "SELECT COUNT(*) FROM %s WHERE %s IS NOT NULL AND CAST(%s AS REAL)<=0" %
            (qtable, qclose, qclose)
        ).fetchone()[0]
    shares_col = _pick(cols, FIELD_HINTS["shares"])
    if shares_col:
        qshares = '"' + shares_col + '"'
        result["shares_column"] = shares_col
        result["null_shares_rows"] = conn.execute(
            "SELECT COUNT(*) FROM %s WHERE %s IS NULL" % (qtable, qshares)
        ).fetchone()[0]
        result["negative_shares_rows"] = conn.execute(
            "SELECT COUNT(*) FROM %s WHERE %s IS NOT NULL AND CAST(%s AS REAL)<0" %
            (qtable, qshares, qshares)
        ).fetchone()[0]
    return result

def audit_database(db_path, reference_path=REFERENCE_DEFAULT):
    absolute = os.path.abspath(db_path)
    if not os.path.isfile(absolute):
        raise FileNotFoundError(absolute)
    uri = Path(absolute).as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        tables = _table_info(conn)
        reference, reference_meta = _read_reference(reference_path)
        base_tables = [t for t in TABLE_CANDIDATES["universe"] if t in tables]
        if not base_tables:
            raise RuntimeError("no recognized universe table found (expected companies/equity_universe)")
        universe = {}
        provenance = defaultdict(set)
        for table in base_tables:
            cols = set(tables[table])
            id_col = _pick(cols, FIELD_HINTS["instrument_id"])
            if not id_col:
                continue
            symbol_col = _pick(cols, FIELD_HINTS["symbol"])
            group_col = _pick(cols, FIELD_HINTS["group_code"])
            group_name_col = _pick(cols, FIELD_HINTS["group_name"])
            market_col = _pick(cols, FIELD_HINTS["market"])
            status_col = _pick(cols, ("status", "instrument_status", "ins_state", "state", "is_active", "active"))
            selected = [id_col] + [c for c in (symbol_col, group_col, group_name_col, market_col, status_col) if c and c != id_col]
            for row in _rows(conn, table, selected):
                ins = _norm(row[id_col])
                if not ins:
                    continue
                item = universe.setdefault(ins, {"ins_code": ins, "symbol": None,
                    "cSecVal": None, "lSecVal": None, "market": None, "sources": []})
                for field, col in (("symbol", symbol_col), ("cSecVal", group_col),
                                   ("lSecVal", group_name_col), ("market", market_col),
                                   ("status", status_col)):
                    if col and _norm(row[col]) is not None:
                        item[field] = _norm(row[col])
                provenance[ins].add(table)
        # Supplement the universe with instruments found in historical data tables.
        supporting_tables = sorted(set(sum((list(v) for v in TABLE_CANDIDATES.values()), [])) & set(tables))
        for table in supporting_tables:
            cols = set(tables[table])
            id_col = _pick(cols, FIELD_HINTS["instrument_id"])
            if not id_col:
                continue
            qtable = '"' + table.replace('"', '""') + '"'
            qid = '"' + id_col + '"'
            for (raw_id,) in conn.execute(
                "SELECT DISTINCT %s FROM %s WHERE %s IS NOT NULL" % (qid, qtable, qid)
            ):
                ins = _norm(raw_id)
                if ins:
                    universe.setdefault(ins, {"ins_code": ins, "symbol": None,
                        "cSecVal": None, "lSecVal": None, "market": None, "sources": []})
                    provenance[ins].add(table)
        for ins, item in universe.items():
            item["sources"] = sorted(provenance[ins])
            ref = reference.get(ins)
            # Official reference metadata fills absent live-table fields, but
            # disagreement is retained as a data-quality conflict.
            if ref:
                for key in ("symbol", "cSecVal", "lSecVal"):
                    if item.get(key) is None:
                        item[key] = ref.get(key)
        ref_ids, db_ids = set(reference), set(universe)
        matched = sorted(ref_ids & db_ids)
        reference_only = sorted(ref_ids - db_ids)
        database_only = sorted(db_ids - ref_ids)
        group_members = defaultdict(list)
        for ins, item in universe.items():
            code, label = item.get("cSecVal"), item.get("lSecVal")
            if code:
                group_members[(code, label or "")].append(ins)
        missing_group = sorted(ins for ins, item in universe.items() if not item.get("cSecVal"))
        group_conflicts = []
        for ins in sorted(ref_ids & db_ids):
            ref, live = reference[ins], universe[ins]
            for field in ("cSecVal", "lSecVal"):
                if ref.get(field) and live.get(field) and ref[field] != live[field]:
                    group_conflicts.append({"ins_code": ins, "field": field,
                        "reference": ref[field], "universe": live[field]})
        table_coverage = {}
        for table, cols in tables.items():
            if table in supporting_tables:
                table_coverage[table] = _coverage_for_table(conn, table, cols)
        # Explicit historical-field availability assessment.
        field_sources = []
        for field, candidates in (
            ("daily close price", ("trading_days",)),
            ("historical total shares", ("company_daily",)),
            ("current total shares", ("companies",)),
            ("capital changes", ("corporate_actions",)),
            ("cash dividends", ("dividends", "cash_dividends", "corporate_actions")),
            ("market segment", ("equity_universe",)),
            ("official sector classification", ("instrument_sectors.json",)),
        ):
            present = [name for name in candidates if name in tables or
                       (name == "instrument_sectors.json" and reference_meta["present"])]
            status = "missing_or_external"
            if present:
                status = "present_requires_completeness_validation"
            if field == "cash dividends" and present == ["corporate_actions"]:
                status = "candidate_source_requires_action_type_validation"
            field_sources.append({"field": field, "candidate_sources": list(candidates),
                "available_tables_or_files": present, "status": status})
        # Explicit Phase 1 handoff contract. Presence of a table alone is not
        # enough: required columns are checked before the adapter attempts a load.
        def contract_source(table_name, required_groups):
            if table_name not in tables:
                return {"table": table_name, "ready": False, "missing_columns": ["<table missing>"]}
            available = set(tables[table_name])
            selected = {label: _pick(available, candidates) for label, candidates in required_groups.items()}
            missing = [label for label, column in selected.items() if column is None]
            return {"table": table_name, "ready": not missing, "columns": selected,
                    "missing_columns": missing}

        price_contract = contract_source("trading_days", {
            "instrument_id": ("ins_code", "instrument_id"),
            "date": ("date", "trade_date"),
            "close": ("p_closing", "close", "closing_price"),
        })
        shares_contract = contract_source("company_daily", {
            "instrument_id": ("ins_code", "instrument_id"),
            "date": ("date", "effective_date"),
            "total_company_shares": ("total_company_shares", "total_shares"),
        })
        sector_contract = contract_source("equity_universe", {
            "instrument_id": ("ins_code", "instrument_id"),
            "group_code": ("cSecVal", "sector_code"),
        })
        if not sector_contract["ready"] and reference_meta["present"]:
            sector_contract = {"table": "instrument_sectors.json", "ready": True,
                               "columns": {"instrument_id": "ins_code", "group_code": "cSecVal"},
                               "missing_columns": []}
        action_contract = contract_source("corporate_actions", {
            "instrument_id": ("ins_code", "instrument_id"),
            "effective_date": ("effective_date", "event_date", "date"),
            "action_type": ("action_type", "type", "event_type"),
            "verification": ("verification_status", "verified", "status"),
        })
        if action_contract["ready"]:
            action_cols = set(tables["corporate_actions"])
            action_contract["cash_per_share_available"] = bool(
                _pick(action_cols, ("cash_per_share", "dividend_per_share"))
            )
            action_contract["share_count_transition_available"] = bool(
                _pick(action_cols, ("old_total_shares", "old_shares")) and
                _pick(action_cols, ("new_total_shares", "new_shares"))
            )
        dividend_contract = {"table": None, "ready": False, "missing_columns": ["cash dividend source"]}
        for candidate in ("dividends", "cash_dividends", "corporate_actions"):
            if candidate not in tables:
                continue
            dividend_cols = set(tables[candidate])
            dividend_fields = {
                "instrument_id": _pick(dividend_cols, ("ins_code", "instrument_id")),
                "effective_date": _pick(dividend_cols, ("ex_date", "effective_date")),
                "cash_per_share": _pick(dividend_cols, ("cash_per_share", "dividend_per_share", "amount_per_share")),
                "verification": _pick(dividend_cols, ("verification_status", "verified", "status")),
            }
            missing = [key for key, value in dividend_fields.items() if value is None]
            if not missing:
                dividend_contract = {"table": candidate, "ready": True,
                                     "columns": dividend_fields, "missing_columns": []}
                break
            if candidate == "corporate_actions":
                dividend_contract = {"table": candidate, "ready": False,
                                     "columns": dividend_fields, "missing_columns": missing}
        price_index_ready = price_contract["ready"] and shares_contract["ready"] and sector_contract["ready"]
        total_return_ready = price_index_ready and dividend_contract["ready"]
        phase1_input_contract = {
            "price_history": price_contract,
            "historical_total_shares": shares_contract,
            "sector_membership_snapshot": sector_contract,
            "corporate_actions": action_contract,
            "cash_dividend_source": dividend_contract,
            "price_indices_structurally_loadable": price_index_ready,
            "dividend_source_schema_present": dividend_contract["ready"],
            "total_return_structurally_loadable": total_return_ready,
            "total_return_history_certified": False,
            "total_return_ready": False,
            "membership_is_historical": False,
            "limitations": [
                "The sector table/reference is a current snapshot unless a dated classification-history source is separately supplied.",
                "Structural readiness does not establish row-level completeness, point-in-time action verification, or final production suitability.",
                "This auditor never certifies Total Return: a schema match is not evidence of complete verified dividend rows or complete dividend-free intervals.",
                "Generic date/event_date columns are not promoted to cash-dividend Ex-dates; only ex_date/effective_date is considered structurally usable.",
            ],
        }
        phase2_membership_contract = contract_source("sector_index_constituents", {
            "index_id": ("index_id",),
            "instrument_id": ("ins_code",),
            "group_code": ("group_code",),
            "valid_from": ("valid_from",),
            "valid_to": ("valid_to",),
            "eligible": ("eligible",),
            "exclusion_reason": ("exclusion_reason",),
            "initial_weight": ("initial_weight",),
            "adjustment_factor": ("adjustment_factor",),
            "source_reference": ("source_reference",),
        })
        phase2_event_contract = contract_source("sector_index_events", {
            "event_id": ("event_id",),
            "index_id": ("index_id",),
            "instrument_id": ("ins_code",),
            "event_type": ("event_type",),
            "effective_date": ("effective_date",),
            "adjustment_factor": ("adjustment_factor",),
            "source_reference": ("source_reference",),
            "metadata": ("metadata_json",),
        })
        phase2_weight_contract = contract_source("sector_index_constituent_weights", {
            "index_id": ("index_id",),
            "instrument_id": ("ins_code",),
            "date": ("date",),
            "weight": ("weight",),
            "weight_type": ("weight_type",),
            "source_reference": ("source_reference",),
        })
        phase2_input_contract = {
            "membership_history": phase2_membership_contract,
            "event_log": phase2_event_contract,
            "daily_weights": phase2_weight_contract,
            "storage_structurally_ready": (
                phase2_membership_contract["ready"] and
                phase2_event_contract["ready"] and
                phase2_weight_contract["ready"]
            ),
            "limitations": [
                "A structurally valid Phase 2 table does not prove complete historical membership or event coverage.",
                "Source references and verification status still require reconciliation against official exchange/Codal records.",
            ],
        }
        market_counts = Counter(
            item["market"] or "UNKNOWN" for item in universe.values()
        )
        status_counts = Counter(
            item.get("status") or "UNKNOWN" for item in universe.values()
        )
        action_summary = {}
        if "corporate_actions" in tables:
            cols = set(tables["corporate_actions"])
            action_col = _pick(cols, ("action_type", "type", "event_type"))
            if action_col:
                q = '"' + action_col + '"'
                action_summary = {str(r[0]): r[1] for r in conn.execute(
                    "SELECT COALESCE(%s,'UNKNOWN'), COUNT(*) FROM corporate_actions GROUP BY %s" % (q, q)
                )}
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "database": os.path.basename(absolute),
            "read_only": True,
            "reference": reference_meta,
            "summary": {
                "database_universe_instruments": len(universe),
                "reference_instruments": len(reference),
                "matched": len(matched), "reference_only": len(reference_only),
                "database_only": len(database_only),
                "group_count": len({code for code, _ in group_members}),
                "reference_group_count": len({v.get("cSecVal") for v in reference.values() if v.get("cSecVal")}),
                "unclassified_instruments": len(missing_group),
                "group_metadata_conflicts": len(group_conflicts),
            },
            "universe": [dict(universe[k]) for k in sorted(universe)],
            "groups": [{"cSecVal": code, "lSecVal": label or None,
                "instrument_count": len(ids), "members": sorted(ids)}
                for (code, label), ids in sorted(group_members.items())],
            "reconciliation": {
                "matched": matched, "reference_only": reference_only,
                "database_only": database_only, "unclassified": missing_group,
                "group_conflicts": group_conflicts,
            },
            "market_counts": dict(sorted(market_counts.items())),
            "instrument_status_counts": dict(sorted(status_counts.items())),
            "table_coverage": table_coverage,
            "field_source_matrix": field_sources,
            "phase1_input_contract": phase1_input_contract,
            "phase2_input_contract": phase2_input_contract,
            "corporate_action_types": action_summary,
            "methodology_readiness": {
                "sector_cap_price": "requires daily price history plus point-in-time shares and dated membership",
                "sector_equal_price": "requires daily price history and dated membership; monthly/quarterly rebalance inputs",
                "sector_cap_total_return": "requires all cap-price inputs plus verified cash-dividend history and reinvestment convention",
                "sector_equal_total_return": "requires equal-price inputs plus verified cash-dividend history and reinvestment convention",
            },
            "limitations": [
                "No market segment is inferred from an absent market field.",
                "Historical group membership is not reconstructed unless dated classification history exists.",
                "A present corporate_actions table does not prove that cash dividends are complete or verified.",
                "External market segments (TSE, IFB, ETFs, commodity, energy) require explicit source fields or a separately reconciled source.",
            ],
        }
    finally:
        conn.close()

def write_reports(report, output_dir):
    os.makedirs(output_dir, exist_ok=True)
    json_path = os.path.join(output_dir, "sector_index_phase0_audit.json")
    md_path = os.path.join(output_dir, "sector_index_phase0_audit.md")
    members_path = os.path.join(output_dir, "sector_index_group_members.csv")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    s = report["summary"]
    lines = [
        "# Sector Index — Phase 0 Data Audit", "",
        "> Generated from a read-only SQLite inspection. Counts describe only the supplied database and reference snapshot.", "",
        "## Summary", "",
        "| Metric | Count |", "|---|---:|",
        "| Database universe | %s |" % s["database_universe_instruments"],
        "| Reference instruments | %s |" % s["reference_instruments"],
        "| Matched | %s |" % s["matched"],
        "| Reference only | %s |" % s["reference_only"],
        "| Database only | %s |" % s["database_only"],
        "| Groups | %s |" % s["group_count"],
        "| Unclassified | %s |" % s["unclassified_instruments"],
        "| Group metadata conflicts | %s |" % s["group_metadata_conflicts"], "",
        "## Market coverage", "",
    ]
    lines.extend("| %s | %s |" % (k, v) for k, v in report["market_counts"].items())
    lines.extend(["", "## Instrument status", ""])
    lines.extend("| %s | %s |" % (k, v) for k, v in report.get("instrument_status_counts", {}).items())
    lines.extend(["", "## Field source matrix", "", "| Field | Available source(s) | Status |",
        "|---|---|---|"])
    lines.extend("| %s | %s | %s |" % (x["field"], ", ".join(x["available_tables_or_files"]) or "—", x["status"])
        for x in report["field_source_matrix"])
    lines.extend(["", "## Reconciliation", "",
        "- Reference-only and database-only instrument IDs are listed in the JSON report.",
        "- Every unclassified instrument remains in the audited universe and is listed explicitly.",
        "- Group members are included in the CSV export.", "",
        "## Methodology readiness", ""])
    lines.extend("- **%s:** %s" % (k, v) for k, v in report["methodology_readiness"].items())
    lines.extend(["", "## Limitations", ""])
    lines.extend("- " + x for x in report["limitations"])
    with open(md_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    with open(members_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["cSecVal", "lSecVal", "ins_code", "symbol"])
        writer.writeheader()
        for item in report["universe"]:
            writer.writerow({"cSecVal": item["cSecVal"], "lSecVal": item["lSecVal"],
                "ins_code": item["ins_code"], "symbol": item["symbol"]})
    return [json_path, md_path, members_path]

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="Path to tsetmc_holdings SQLite database")
    parser.add_argument("--reference", default=REFERENCE_DEFAULT)
    parser.add_argument("--output-dir", default="output/sector_index_phase0")
    args = parser.parse_args(argv)
    report = audit_database(args.db, args.reference)
    paths = write_reports(report, args.output_dir)
    print(json.dumps({"summary": report["summary"], "market_counts": report["market_counts"],
        "reports": paths}, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
