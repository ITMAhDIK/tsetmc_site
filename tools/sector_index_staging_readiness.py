#!/usr/bin/env python3
"""Read-only readiness report for an isolated Sector Index staging database."""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any


ELIGIBLE_SQL = (
    "decision='eligible' AND kind='ordinary_equity' "
    "AND market IN ('TSE','IFB','IFB_BASE')"
)


def _open_readonly(path_text: str) -> sqlite3.Connection:
    raw = str(path_text or "").strip()
    if not raw:
        raise ValueError("an explicit staging database path is required")
    path = Path(raw).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError("staging database path is not a regular file")
    conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    if int(conn.execute("PRAGMA query_only").fetchone()[0]) != 1:
        conn.close()
        raise RuntimeError("could not enable SQLite query_only")
    return conn


def _table_names(conn: sqlite3.Connection) -> set[str]:
    return {str(row[0]) for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()}


def _nonnegative_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        number = int(str(value))
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _percentile(values: list[int], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return float(ordered[lower] * (1 - weight) + ordered[upper] * weight)


def _meta(conn: sqlite3.Connection, tables: set[str]) -> dict[str, str]:
    if "sector_index_import_meta" not in tables:
        return {}
    return {str(row["key"]): str(row["value"]) for row in conn.execute(
        "SELECT key,value FROM sector_index_import_meta ORDER BY key"
    )}


def build_report(conn: sqlite3.Connection) -> dict[str, Any]:
    # Accept both regular sqlite3 connections and callers that already configured
    # Row access; changing the Python row factory does not mutate the database.
    conn.row_factory = sqlite3.Row
    tables = _table_names(conn)
    required = {
        "equity_universe", "trading_days", "sector_index_source_share_asof",
        "sector_index_source_corporate_actions", "sector_index_source_dividend_notices",
        "sector_index_source_price_adjustments", "sector_index_import_meta",
    }
    missing_tables = sorted(required - tables)
    meta = _meta(conn, tables)
    provenance: dict[str, Any] = {}
    try:
        manifest = json.loads(meta.get("manifest_json", "{}"))
        source = manifest.get("source_database", {})
        provenance = {
            "source_repository_commit": manifest.get("source_repository_commit"),
            "source_snapshot_id": source.get("origin", {}).get("source_snapshot_id"),
            "source_schema_sha256": source.get("schema_sha256"),
            "price_basis": manifest.get("query", {}).get("price_basis"),
            "price_units": manifest.get("price_units"),
            "currency": manifest.get("currency"),
            "unit_verification_status": manifest.get("unit_verification_status"),
            "source_database_filename": source.get("filename"),
            "manifest_exported_at": manifest.get("exported_at"),
        }
    except (TypeError, ValueError):
        provenance = {"manifest_status": "missing_or_invalid"}

    if missing_tables:
        return {
            "report_version": "1.0",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "status": "blocked",
            "missing_required_tables": missing_tables,
            "source_provenance": provenance,
            "groups": [],
            "limitations": ["Required staging import tables are missing; no series can be assessed."],
        }

    universe_rows = conn.execute(f"""
        SELECT ins_code,symbol,name,market,kind,decision,classification_reason,cSecVal,lSecVal
        FROM equity_universe WHERE {ELIGIBLE_SQL}
        ORDER BY cSecVal,ins_code
    """).fetchall()
    universe = [dict(row) for row in universe_rows]
    per_group: dict[str, list[dict[str, Any]]] = {}
    unclassified = []
    for row in universe:
        group = str(row.get("cSecVal") or "").strip()
        if not group:
            unclassified.append(row)
        else:
            per_group.setdefault(group, []).append(row)

    instrument_report: dict[str, dict[str, Any]] = {}
    for row in universe:
        ins = str(row["ins_code"])
        prices = conn.execute("""
            SELECT COUNT(*) AS rows, MIN(date) AS first_date, MAX(date) AS last_date,
                   SUM(CASE WHEN p_closing IS NULL OR CAST(p_closing AS REAL)<=0 THEN 1 ELSE 0 END) AS invalid_close
            FROM trading_days WHERE ins_code=?
        """, (ins,)).fetchone()
        shares = conn.execute("""
            SELECT availability_status, age_trading_sessions
            FROM sector_index_source_share_asof WHERE ins_code=? ORDER BY price_date
        """, (ins,)).fetchall()
        observed_ages = [
            age for item in shares
            if item["availability_status"] == "observed_asof"
            for age in [_nonnegative_int(item["age_trading_sessions"])]
            if age is not None
        ]
        observed_count = sum(item["availability_status"] == "observed_asof" for item in shares)
        missing_count = sum(item["availability_status"] == "missing_asof" for item in shares)
        instrument_report[ins] = {
            "ins_code": ins,
            "symbol": row["symbol"],
            "market": row["market"],
            "current_group_code": row["cSecVal"],
            "current_group_name": row["lSecVal"],
            "price_row_count": int(prices["rows"] or 0),
            "first_price_date": prices["first_date"],
            "last_price_date": prices["last_date"],
            "invalid_or_missing_close_rows": int(prices["invalid_close"] or 0),
            "shares_asof_rows": len(shares),
            "observed_asof_rows": int(observed_count),
            "missing_asof_rows": int(missing_count),
            "share_age_trading_sessions": {
                "count": len(observed_ages),
                "min": min(observed_ages) if observed_ages else None,
                "p50": _percentile(observed_ages, .50),
                "p90": _percentile(observed_ages, .90),
                "max": max(observed_ages) if observed_ages else None,
            },
        }

    groups = []
    for code, members in sorted(per_group.items()):
        ids = [str(row["ins_code"]) for row in members]
        placeholders = ",".join("?" for _ in ids)
        prices = conn.execute(f"""
            SELECT COUNT(*) AS rows, COUNT(DISTINCT ins_code) AS instruments,
                   MIN(date) AS first_date, MAX(date) AS last_date,
                   SUM(CASE WHEN p_closing IS NULL OR CAST(p_closing AS REAL)<=0 THEN 1 ELSE 0 END) AS invalid_close
            FROM trading_days WHERE ins_code IN ({placeholders})
        """, ids).fetchone()
        shares = conn.execute(f"""
            SELECT availability_status,age_trading_sessions
            FROM sector_index_source_share_asof WHERE ins_code IN ({placeholders})
        """, ids).fetchall()
        ages = [
            age for row in shares
            if row["availability_status"] == "observed_asof"
            for age in [_nonnegative_int(row["age_trading_sessions"])]
            if age is not None
        ]
        observed_rows = sum(row["availability_status"] == "observed_asof" for row in shares)
        missing_rows = sum(row["availability_status"] == "missing_asof" for row in shares)
        missing_share_instruments = sum(
            instrument_report[item]["observed_asof_rows"] == 0 for item in ids
        )
        raw_actions = conn.execute(f"""
            SELECT COALESCE(verification_status,'NULL') AS verification_status,COUNT(*) AS rows
            FROM sector_index_source_corporate_actions
            WHERE ins_code IN ({placeholders})
            GROUP BY verification_status ORDER BY verification_status
        """, ids).fetchall()
        adjustments = int(conn.execute(f"""
            SELECT COUNT(*) FROM sector_index_source_price_adjustments
            WHERE ins_code IN ({placeholders})
        """, ids).fetchone()[0])
        notices = int(conn.execute(f"""
            SELECT COUNT(*) FROM sector_index_source_dividend_notices
            WHERE ins_code IN ({placeholders})
        """, ids).fetchone()[0])
        price_rows = int(prices["rows"] or 0)
        price_instruments = int(prices["instruments"] or 0)
        price_status = "provisional" if price_rows and price_instruments == len(ids) else "blocked"
        equal_status = price_status
        cap_status = (
            "provisional" if price_status == "provisional" and missing_share_instruments == 0
            and missing_rows == 0 and observed_rows == price_rows and len(shares) == price_rows
            else "blocked"
        )
        reasons = [
            "Membership data is current cSecVal/lSecVal snapshot only; no historical effective-date evidence is imported.",
            "Production source database identity and live data audit have not been supplied.",
            "Price units and currency remain unverified in source manifest." if provenance.get("unit_verification_status") != "verified"
            else "Price/currency manifest says verified; independent source validation is still required before production release.",
        ]
        groups.append({
            "group_code": code,
            "group_name": members[0].get("lSecVal"),
            "eligible_constituent_count": len(ids),
            "membership_status": "current_snapshot_only",
            "constituent_ids": ids,
            "price_coverage": {
                "instruments_with_any_price": price_instruments,
                "eligible_instruments": len(ids),
                "price_rows": price_rows,
                "invalid_or_missing_close_rows": int(prices["invalid_close"] or 0),
                "first_price_date": prices["first_date"],
                "last_price_date": prices["last_date"],
            },
            "point_in_time_share_coverage": {
                "asof_rows": len(shares),
                "observed_asof_rows": int(observed_rows),
                "missing_asof_rows": int(missing_rows),
                "instruments_without_any_observed_share": int(missing_share_instruments),
                "age_trading_sessions": {
                    "count": len(ages),
                    "min": min(ages) if ages else None,
                    "p50": _percentile(ages, .50),
                    "p90": _percentile(ages, .90),
                    "max": max(ages) if ages else None,
                },
            },
            "raw_corporate_action_counts_by_verification_status": [
                dict(row) for row in raw_actions
            ],
            "raw_price_adjustment_observation_count": adjustments,
            "dividend_notice_count": notices,
            "verified_cash_dividend_event_count": 0,
            "series": {
                "sector_cap_price": {
                    "status": cap_status,
                    "methodology_id": "cap_price_total_issued_shares_provisional_v1",
                    "reasons": ([] if cap_status == "provisional" else
                                ["One or more constituents lacks price coverage or observed point-in-time shares."])
                                + reasons,
                },
                "sector_equal_price": {
                    "status": equal_status,
                    "methodology_id": "equal_price_monthly_rebalance_provisional_v1",
                    "reasons": ([] if equal_status == "provisional" else
                                ["One or more constituents lacks price coverage."]) + reasons,
                },
                "sector_cap_total_return": {
                    "status": "blocked",
                    "methodology_id": "cap_total_return_gross_reinvestment_unapproved_v1",
                    "reasons": ["No verified cash-dividend event stream with complete Ex-date/DPS evidence is imported.",
                                "Dividend notices remain raw notices, not cash-dividend events."],
                },
                "sector_equal_total_return": {
                    "status": "blocked",
                    "methodology_id": "equal_total_return_gross_reinvestment_unapproved_v1",
                    "reasons": ["No verified cash-dividend event stream with complete Ex-date/DPS evidence is imported.",
                                "Dividend notices remain raw notices, not cash-dividend events."],
                },
            },
        })

    group_codes = {group["group_code"] for group in groups}
    return {
        "report_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "provisional" if groups and not unclassified else "blocked",
        "database": {
            "resolved_path": None,
            "journal_mode": str(conn.execute("PRAGMA journal_mode").fetchone()[0]),
            "query_only": int(conn.execute("PRAGMA query_only").fetchone()[0]),
            "page_count": int(conn.execute("PRAGMA page_count").fetchone()[0]),
            "page_size": int(conn.execute("PRAGMA page_size").fetchone()[0]),
            "user_version": int(conn.execute("PRAGMA user_version").fetchone()[0]),
        },
        "source_provenance": provenance,
        "universe": {
            "eligible_ordinary_equity_count": len(universe),
            "group_count": len(group_codes),
            "unclassified_count": len(unclassified),
            "unclassified_instrument_ids": [row["ins_code"] for row in unclassified],
        },
        "groups": groups,
        "instrument_details": [instrument_report[key] for key in sorted(instrument_report)],
        "limitations": [
            "This report audits a staging import only; it is not a production DB audit.",
            "Current classification does not establish historical membership.",
            "No missing daily price row is classified as holiday, no-trade, suspension, not-yet-listed, delisted or ingestion failure without separate evidence.",
            "Raw corporate actions and price adjustments are not automatically verified economic events.",
            "Dividend notices are not transformed into verified cash-dividend events; Total Return remains blocked.",
            "Share ages are reported in source trading-session units; no unsupported maximum-age threshold is imposed.",
            "Price Return statuses are provisional because source currency/units and production identity are still not verified.",
        ],
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Sector Index Staging Readiness",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Overall status: **{report['status']}**",
        f"- Eligible ordinary equities: {report.get('universe', {}).get('eligible_ordinary_equity_count', 0)}",
        f"- Groups: {report.get('universe', {}).get('group_count', 0)}",
        f"- Unclassified: {report.get('universe', {}).get('unclassified_count', 0)}",
        "",
        "| Group | Members | Price rows | Observed shares | Missing shares | Price cap | Price equal | TR cap | TR equal |",
        "|---|---:|---:|---:|---:|---|---|---|---|",
    ]
    for group in report.get("groups", []):
        shares = group["point_in_time_share_coverage"]
        series = group["series"]
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            group["group_code"], group["eligible_constituent_count"],
            group["price_coverage"]["price_rows"], shares["observed_asof_rows"],
            shares["missing_asof_rows"], series["sector_cap_price"]["status"],
            series["sector_equal_price"]["status"],
            series["sector_cap_total_return"]["status"],
            series["sector_equal_total_return"]["status"],
        ))
    lines.extend(["", "## Blocking limitations", ""])
    lines.extend(f"- {item}" for item in report.get("limitations", []))
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staging-db", required=True, help="explicit isolated staging SQLite path")
    parser.add_argument("--output-json", required=True, help="new JSON report path; must not exist")
    parser.add_argument("--output-md", required=True, help="new Markdown report path; must not exist")
    args = parser.parse_args(argv)
    outputs = [Path(args.output_json).expanduser().absolute(), Path(args.output_md).expanduser().absolute()]
    if outputs[0] == outputs[1]:
        parser.error("output paths must be different")
    for output in outputs:
        if output.exists():
            parser.error(f"refusing to overwrite existing output: {output}")
        if not output.parent.is_dir():
            parser.error(f"output directory does not exist: {output.parent}")
    conn = _open_readonly(args.staging_db)
    try:
        report = build_report(conn)
        report["database"]["resolved_path"] = str(Path(args.staging_db).expanduser().resolve())
    finally:
        conn.close()
    payload = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    markdown = render_markdown(report)
    created = []
    try:
        for target, data in zip(outputs, (payload, markdown)):
            fd = __import__("os").open(target, __import__("os").O_WRONLY | __import__("os").O_CREAT | __import__("os").O_EXCL, 0o600)
            created.append(target)
            with __import__("os").fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(data)
    except BaseException:
        for target in created:
            try: target.unlink()
            except OSError: pass
        raise
    print(json.dumps({"status": report["status"], "groups": len(report.get("groups", [])),
                      "output_json": str(outputs[0]), "output_md": str(outputs[1])},
                     ensure_ascii=False))
    return 2 if report["status"] == "blocked" else 0


if __name__ == "__main__":
    raise SystemExit(main())
