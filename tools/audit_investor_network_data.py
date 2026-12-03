#!/usr/bin/env python3
"""Read-only Phase 1 audit for investor-network source and Sidecar contracts.

Both SQLite stores are opened read-only/query-only. The command writes only
the optional JSON report; it never rebuilds or modifies either database.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any


def _uri(path: str | Path) -> str:
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Database not found: {resolved}")
    return resolved.as_uri() + "?mode=ro"


def _tables(conn: sqlite3.Connection, schema: str) -> set[str]:
    return {
        str(row[0]) for row in conn.execute(
            f"SELECT name FROM {schema}.sqlite_master WHERE type='table'"
        )
    }


def _columns(conn: sqlite3.Connection, schema: str, table: str) -> set[str]:
    return {
        str(row[1]) for row in conn.execute(
            f'PRAGMA {schema}.table_info("{table}")'
        )
    }


def _count(conn: sqlite3.Connection, schema: str, table: str) -> int:
    return int(conn.execute(f'SELECT COUNT(*) FROM {schema}."{table}"').fetchone()[0])


def _value_counts(conn: sqlite3.Connection, table: str, column: str,
                  schema: str = "main", limit: int = 100) -> dict[str, int]:
    rows = conn.execute(
        f'SELECT COALESCE(CAST("{column}" AS TEXT), "<NULL>") AS value, '
        f'COUNT(*) AS n FROM {schema}."{table}" '
        f'GROUP BY "{column}" ORDER BY n DESC, value LIMIT ?',
        (limit,),
    ).fetchall()
    return {str(row[0]): int(row[1]) for row in rows}


def _date_coverage(conn: sqlite3.Connection, schema: str, table: str,
                   date_column: str) -> dict[str, Any]:
    row = conn.execute(
        f'SELECT MIN("{date_column}"), MAX("{date_column}"), '
        f'COUNT(DISTINCT "{date_column}") FROM {schema}."{table}" '
        f'WHERE "{date_column}" IS NOT NULL AND TRIM(CAST("{date_column}" AS TEXT)) <> ""'
    ).fetchone()
    return {"min_date": row[0], "max_date": row[1], "distinct_dates": int(row[2])}


def _first_existing(columns: set[str], choices: tuple[str, ...]) -> str | None:
    return next((name for name in choices if name in columns), None)


def audit_investor_data(source_path: str | Path, sidecar_path: str | Path,
                        sample_limit: int = 10) -> dict[str, Any]:
    """Inspect actual source/Sidecar schemas, coverage, identities and event inputs."""
    if not 1 <= sample_limit <= 100:
        raise ValueError("sample_limit must be between 1 and 100")

    conn = sqlite3.connect(_uri(sidecar_path), uri=True, timeout=60)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("ATTACH DATABASE ? AS source", (_uri(source_path),))
        conn.execute("PRAGMA query_only=ON")

        side_tables = _tables(conn, "main")
        source_tables = _tables(conn, "source")
        required_side = {"site_meta", "site_holder_history", "site_holder_latest"}
        required_source = {
            "shareholder_holdings", "shareholders", "shareholder_id_xref",
            "company_daily", "companies", "trading_days",
        }
        missing_side = sorted(required_side - side_tables)
        missing_source = sorted(required_source - source_tables)

        table_names = {"sidecar": sorted(side_tables), "source": sorted(source_tables)}
        table_columns: dict[str, Any] = {"sidecar": {}, "source": {}}
        for schema, names in (("main", side_tables), ("source", source_tables)):
            key = "sidecar" if schema == "main" else "source"
            for table in sorted(names):
                table_columns[key][table] = sorted(_columns(conn, schema, table))

        metadata = {}
        if "site_meta" in side_tables:
            metadata = {
                str(row["key"]): str(row["value"] or "")
                for row in conn.execute("SELECT key,value FROM site_meta")
            }

        history: dict[str, Any] = {"available": "site_holder_history" in side_tables}
        if "site_holder_history" in side_tables:
            cols = _columns(conn, "main", "site_holder_history")
            history["rows"] = _count(conn, "main", "site_holder_history")
            date_col = _first_existing(cols, ("date", "observed_date", "latest_date"))
            if date_col:
                history["date_coverage"] = _date_coverage(conn, "main", "site_holder_history", date_col)
            for col in (
                "id_scheme", "identity_status", "change_type",
                "change_calculation_status", "data_available",
                "corporate_action", "corporate_action_ratio", "anomaly_flags",
            ):
                if col in cols:
                    history[f"{col}_counts"] = _value_counts(conn, "site_holder_history", col)
            for col in ("ins_code", "symbol", "shareholder_id"):
                if col in cols:
                    history[f"distinct_{col}"] = int(conn.execute(
                        f'SELECT COUNT(DISTINCT "{col}") FROM site_holder_history'
                    ).fetchone()[0])
            if {"ins_code", "symbol"}.issubset(cols):
                history["symbols_per_instrument_examples"] = [
                    dict(row) for row in conn.execute("""
                        SELECT ins_code, COUNT(DISTINCT symbol) AS symbol_count,
                               GROUP_CONCAT(DISTINCT symbol) AS symbols
                        FROM site_holder_history
                        GROUP BY ins_code HAVING COUNT(DISTINCT symbol)>1
                        ORDER BY symbol_count DESC, ins_code LIMIT ?
                    """, (sample_limit,))
                ]

        latest: dict[str, Any] = {"available": "site_holder_latest" in side_tables}
        if "site_holder_latest" in side_tables:
            cols = _columns(conn, "main", "site_holder_latest")
            latest["rows"] = _count(conn, "main", "site_holder_latest")
            date_col = _first_existing(cols, ("latest_date", "date"))
            if date_col:
                latest["date_coverage"] = _date_coverage(conn, "main", "site_holder_latest", date_col)
            for col in ("id_scheme", "identity_status", "entry_status", "change_type"):
                if col in cols:
                    latest[f"{col}_counts"] = _value_counts(conn, "site_holder_latest", col)
            for col in ("ins_code", "symbol", "shareholder_id"):
                if col in cols:
                    latest[f"distinct_{col}"] = int(conn.execute(
                        f'SELECT COUNT(DISTINCT "{col}") FROM site_holder_latest'
                    ).fetchone()[0])

        source_holdings: dict[str, Any] = {"available": "shareholder_holdings" in source_tables}
        if "shareholder_holdings" in source_tables:
            hcols = _columns(conn, "source", "shareholder_holdings")
            source_holdings["rows"] = _count(conn, "source", "shareholder_holdings")
            if "date" in hcols:
                source_holdings["date_coverage"] = _date_coverage(
                    conn, "source", "shareholder_holdings", "date"
                )
            if "ins_code" in hcols:
                source_holdings["distinct_instruments"] = int(conn.execute(
                    "SELECT COUNT(DISTINCT ins_code) FROM source.shareholder_holdings"
                ).fetchone()[0])
            for col in ("id_scheme", "identity_status", "data_availability_status"):
                if col in hcols:
                    source_holdings[f"{col}_counts"] = _value_counts(
                        conn, "shareholder_holdings", col, schema="source"
                    )
            if "shares" in hcols:
                source_holdings["missing_or_nonpositive_shares"] = int(conn.execute("""
                    SELECT COUNT(*) FROM source.shareholder_holdings
                    WHERE shares IS NULL OR shares<=0
                """).fetchone()[0])

        identity: dict[str, Any] = {"available": "shareholder_id_xref" in source_tables}
        if "shareholders" in source_tables:
            identity["shareholder_registry_rows"] = _count(conn, "source", "shareholders")
            ncols = _columns(conn, "source", "shareholders")
            for col in ("id_scheme", "shareholder_type"):
                if col in ncols:
                    identity[f"registry_{col}_counts"] = _value_counts(
                        conn, "shareholders", col, schema="source"
                    )
        if "shareholder_id_xref" in source_tables:
            xcols = _columns(conn, "source", "shareholder_id_xref")
            identity["xref_rows"] = _count(conn, "source", "shareholder_id_xref")
            for col in ("status", "source_scheme", "canonical_scheme"):
                if col in xcols:
                    identity[f"{col}_counts"] = _value_counts(
                        conn, "shareholder_id_xref", col, schema="source"
                    )
            key_cols = {"ins_code", "source_scheme", "source_id", "canonical_scheme", "canonical_id"}
            if key_cols.issubset(xcols):
                identity["duplicate_source_keys"] = int(conn.execute("""
                    SELECT COUNT(*) FROM (
                        SELECT ins_code,source_scheme,source_id
                        FROM source.shareholder_id_xref
                        GROUP BY ins_code,source_scheme,source_id HAVING COUNT(*)>1
                    )
                """).fetchone()[0])
                identity["ambiguous_source_keys"] = int(conn.execute("""
                    SELECT COUNT(*) FROM (
                        SELECT ins_code,source_scheme,source_id
                        FROM source.shareholder_id_xref
                        GROUP BY ins_code,source_scheme,source_id
                        HAVING COUNT(DISTINCT canonical_scheme || ':' || canonical_id)>1
                    )
                """).fetchone()[0])
                identity["ondate_link_examples"] = [
                    dict(row) for row in conn.execute("""
                        SELECT source_scheme, status, COUNT(*) AS rows,
                               COUNT(DISTINCT canonical_scheme || ':' || canonical_id) AS targets
                        FROM source.shareholder_id_xref
                        WHERE source_scheme='ondate_share_id'
                        GROUP BY source_scheme,status ORDER BY rows DESC LIMIT ?
                    """, (sample_limit,))
                ]

        prices: dict[str, Any] = {"available": "trading_days" in source_tables}
        if "trading_days" in source_tables:
            pcols = _columns(conn, "source", "trading_days")
            prices["rows"] = _count(conn, "source", "trading_days")
            if "date" in pcols:
                prices["date_coverage"] = _date_coverage(conn, "source", "trading_days", "date")
            if "ins_code" in pcols:
                prices["distinct_instruments"] = int(conn.execute(
                    "SELECT COUNT(DISTINCT ins_code) FROM source.trading_days"
                ).fetchone()[0])
            for col in ("p_closing", "volume"):
                if col in pcols:
                    prices[f"{col}_null_rows"] = int(conn.execute(
                        f'SELECT COUNT(*) FROM source.trading_days WHERE "{col}" IS NULL'
                    ).fetchone()[0])

        denominators: dict[str, Any] = {"available": "company_daily" in source_tables}
        if "company_daily" in source_tables:
            dcols = _columns(conn, "source", "company_daily")
            denominators["rows"] = _count(conn, "source", "company_daily")
            if {"ins_code", "date"}.issubset(dcols):
                denominators["date_coverage"] = _date_coverage(conn, "source", "company_daily", "date")
            if "total_company_shares" in dcols:
                denominators["missing_or_nonpositive_rows"] = int(conn.execute("""
                    SELECT COUNT(*) FROM source.company_daily
                    WHERE total_company_shares IS NULL OR total_company_shares<=0
                """).fetchone()[0])

        actions: dict[str, Any] = {"tables": []}
        action_candidates = sorted(
            name for name in source_tables
            if any(token in name.lower() for token in ("corporate", "capital", "action", "adjust"))
        )
        for table in action_candidates:
            cols = _columns(conn, "source", table)
            date_col = _first_existing(cols, ("date", "event_date", "effective_date", "register_date"))
            profile = {
                "name": table, "rows": _count(conn, "source", table),
                "columns": sorted(cols), "date_column": date_col,
                "date_coverage": _date_coverage(conn, "source", table, date_col) if date_col else None,
            }
            for col in ("action_type", "verification_status", "status"):
                if col in cols:
                    profile[f"{col}_counts"] = _value_counts(
                        conn, table, col, schema="source"
                    )
            sample_cols = [
                col for col in (
                    "ins_code", "symbol", "date", "event_date", "effective_date",
                    "action_type", "capital_increase_ratio", "share_ratio_new_over_old",
                    "old_total_shares", "new_total_shares", "verification_status",
                ) if col in cols
            ]
            if sample_cols:
                selected = ", ".join(f'"{col}"' for col in sample_cols)
                profile["samples"] = [
                    dict(row) for row in conn.execute(
                        f'SELECT {selected} FROM source."{table}" LIMIT ?',
                        (sample_limit,),
                    )
                ]
            actions["tables"].append(profile)
        actions["status"] = "found" if action_candidates else "no_candidate_table_found"

        gap_candidates = sorted(
            name for name in source_tables
            if any(token in name.lower() for token in ("data_gap", "gap", "reconciliation", "error"))
        )
        gap_profiles = []
        for table in gap_candidates:
            cols = _columns(conn, "source", table)
            date_col = _first_existing(cols, (
                "date", "observed_date", "event_date", "from_date", "to_date",
            ))
            profile = {
                "name": table, "rows": _count(conn, "source", table),
                "columns": sorted(cols), "date_column": date_col,
                "date_coverage": _date_coverage(conn, "source", table, date_col) if date_col else None,
            }
            for col in ("category", "severity", "reason", "status", "gap_type"):
                if col in cols:
                    profile[f"{col}_counts"] = _value_counts(
                        conn, table, col, schema="source"
                    )
            gap_profiles.append(profile)
        gaps = {"tables": gap_profiles}

        aliases: dict[str, Any] = {"available": False, "groups": []}
        if "companies" in source_tables:
            ccols = _columns(conn, "source", "companies")
            if {"ins_code", "cisin"}.issubset(ccols):
                aliases["available"] = True
                aliases["groups"] = [
                    dict(row) for row in conn.execute("""
                        SELECT cisin, COUNT(DISTINCT ins_code) AS instrument_count,
                               GROUP_CONCAT(DISTINCT ins_code) AS ins_codes
                        FROM source.companies
                        WHERE cisin IS NOT NULL AND TRIM(cisin)<>''
                        GROUP BY cisin HAVING COUNT(DISTINCT ins_code)>1
                        ORDER BY instrument_count DESC, cisin LIMIT ?
                    """, (sample_limit,))
                ]
                aliases["multi_instrument_cisin_groups"] = int(conn.execute("""
                    SELECT COUNT(*) FROM (
                        SELECT cisin FROM source.companies
                        WHERE cisin IS NOT NULL AND TRIM(cisin)<>''
                        GROUP BY cisin HAVING COUNT(DISTINCT ins_code)>1
                    )
                """).fetchone()[0])

        title_aliases: dict[str, Any] = {"available": False, "groups": []}
        if "site_watch" in side_tables:
            wcols = _columns(conn, "main", "site_watch")
            if {"ins_code", "company_name"}.issubset(wcols):
                title_aliases["available"] = True
                title_aliases["groups"] = [
                    dict(row) for row in conn.execute("""
                        SELECT company_name, COUNT(DISTINCT ins_code) AS instrument_count,
                               GROUP_CONCAT(DISTINCT ins_code) AS ins_codes
                        FROM site_watch
                        WHERE company_name IS NOT NULL AND TRIM(company_name)<>''
                        GROUP BY company_name
                        HAVING COUNT(DISTINCT ins_code)>1
                        ORDER BY instrument_count DESC, company_name LIMIT ?
                    """, (sample_limit,))
                ]

        samples: list[dict[str, Any]] = []
        if {"shareholder_holdings", "company_daily"}.issubset(source_tables):
            hcols = _columns(conn, "source", "shareholder_holdings")
            dcols = _columns(conn, "source", "company_daily")
            if {"ins_code", "date", "shares", "id_scheme", "shareholder_id"} <= hcols and {
                "ins_code", "date", "total_company_shares"
            } <= dcols:
                pcols = _columns(conn, "source", "trading_days") if "trading_days" in source_tables else set()
                price_join = ""
                price_select = "NULL AS close_price"
                market_value_select = "NULL AS recalculated_market_value"
                if {"ins_code", "date", "p_closing"}.issubset(pcols):
                    price_join = "LEFT JOIN source.trading_days p ON p.ins_code=h.ins_code AND p.date=h.date"
                    price_select = "p.p_closing AS close_price"
                    market_value_select = "ROUND(h.shares*p.p_closing,2) AS recalculated_market_value"
                samples = [
                    dict(row) for row in conn.execute(f"""
                        WITH denominators AS (
                            SELECT ins_code,date,MIN(total_company_shares) AS total_shares
                            FROM source.company_daily
                            WHERE total_company_shares>0
                            GROUP BY ins_code,date
                            HAVING COUNT(DISTINCT total_company_shares)=1
                        )
                        SELECT h.ins_code,h.date,h.id_scheme,h.shareholder_id,h.shares,
                               d.total_shares,
                               ROUND(h.shares*100.0/NULLIF(d.total_shares,0),6) AS recalculated_ownership_pct,
                               {price_select},
                               {market_value_select}
                        FROM source.shareholder_holdings h
                        JOIN denominators d ON d.ins_code=h.ins_code AND d.date=h.date
                        {price_join}
                        WHERE h.shares IS NOT NULL AND h.shares>0
                        ORDER BY h.date DESC,h.ins_code,h.id_scheme,h.shareholder_id
                        LIMIT ?
                    """, (sample_limit,))
                ]

        return {
            "status": "completed", "read_only": True,
            "source_database": str(Path(source_path).expanduser().resolve()),
            "sidecar_database": str(Path(sidecar_path).expanduser().resolve()),
            "metadata": {
                key: metadata.get(key) for key in
                ("sidecar_version", "last_refresh", "db_fingerprint", "ownership_resolver_schema")
            },
            "missing_required_tables": {"sidecar": missing_side, "source": missing_source},
            "table_catalog": table_names, "table_columns": table_columns,
            "history": history, "latest": latest, "source_holdings": source_holdings,
            "identity": identity,
            "prices": prices, "issued_share_denominators": denominators,
            "corporate_actions": actions, "data_gaps_and_reconciliation": gaps,
            "instrument_aliases_by_cisin": aliases,
            "reviewable_same_date_samples": samples,
            "limitations": [
                "Schema presence and row counts do not prove semantic correctness or completeness.",
                "Repeated CISIN is an issuer/instrument identity clue, not proof that instruments are interchangeable for every date or event.",
                "No corporate-action candidate table means unavailable evidence, not zero corporate actions.",
                "Missing or undisclosed holders are not zero holdings and do not prove a sale.",
                "A shareholder name alone is not identity evidence; unresolved and ambiguous rows remain explicitly unresolved.",
                "Sample percentages are recalculated only where the same-date company_daily denominator is unique and positive.",
            ],
        }
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="source TSETMC holdings SQLite path")
    parser.add_argument("--sidecar", required=True, help="read-only Site Sidecar SQLite path")
    parser.add_argument("--sample-limit", type=int, default=10)
    parser.add_argument("--output", default="", help="optional JSON report path")
    args = parser.parse_args()
    try:
        report = audit_investor_data(args.db, args.sidecar, args.sample_limit)
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        target = Path(args.output).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered + "\n", encoding="utf-8")
        print(f"Report written to {target.resolve()}")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
