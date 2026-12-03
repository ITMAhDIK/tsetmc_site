"""Read-only instrument-family candidate audit; never auto-approves issuer aliases."""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path


ALLOWED_MARKETS = ("TSE", "IFB", "IFB_BASE")


def _readonly_connection(path: str | Path) -> sqlite3.Connection:
    target = Path(path).expanduser().resolve()
    if not target.is_file():
        raise FileNotFoundError(f"source database not found: {target}")
    conn = sqlite3.connect(target.as_uri() + "?mode=ro", uri=True, timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA busy_timeout=60000")
    return conn


def audit_instrument_family_candidates(source_db_path: str | Path) -> dict:
    """Group current eligible ordinary-equity lines by exact non-empty CISIN.

    The output is deliberately a review queue, not a registry accepted by the
    Phase 4 graph engine. A shared CISIN can indicate a common issuer but does
    not prove equivalent share rights or an identical economic instrument.
    """
    conn = _readonly_connection(source_db_path)
    try:
        tables = {
            str(row["name"])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        missing_tables = {"equity_universe", "companies"} - tables
        if missing_tables:
            return {
                "status": "schema_unavailable",
                "missing_tables": sorted(missing_tables),
                "candidate_groups": [],
                "approved_families": [],
            }

        universe_columns = {
            str(row["name"])
            for row in conn.execute('PRAGMA table_info("equity_universe")')
        }
        company_columns = {
            str(row["name"])
            for row in conn.execute('PRAGMA table_info("companies")')
        }
        required_universe = {"ins_code", "market", "kind", "decision"}
        missing_universe = required_universe - universe_columns
        if missing_universe or not {"ins_code", "cisin"}.issubset(company_columns):
            return {
                "status": "schema_unavailable",
                "missing_columns": {
                    "equity_universe": sorted(missing_universe),
                    "companies": sorted({"ins_code", "cisin"} - company_columns),
                },
                "candidate_groups": [],
                "approved_families": [],
            }

        symbol_expr = "u.symbol" if "symbol" in universe_columns else "u.ins_code"
        rows = conn.execute(
            f"""
            SELECT u.ins_code,{symbol_expr} AS symbol,u.market,c.cisin
            FROM equity_universe AS u
            INNER JOIN companies AS c ON c.ins_code=u.ins_code
            WHERE u.market IN (?,?,?)
              AND u.kind='ordinary_equity'
              AND u.decision='eligible'
              AND c.cisin IS NOT NULL
              AND TRIM(CAST(c.cisin AS TEXT)) <> ''
            ORDER BY c.cisin,u.ins_code
            """,
            ALLOWED_MARKETS,
        )
        grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in rows:
            grouped[str(row["cisin"]).strip()].append(
                {
                    "ins_code": str(row["ins_code"]),
                    "symbol": str(row["symbol"] or row["ins_code"]),
                    "market": str(row["market"]),
                }
            )

        candidates = []
        for cisin, members in sorted(grouped.items()):
            unique_members = {
                item["ins_code"]: item for item in members
            }
            if len(unique_members) < 2:
                continue
            candidates.append(
                {
                    "candidate_id": f"cisin:{cisin}",
                    "evidence_type": "exact_cisin_issuer_link_candidate",
                    "review_required": True,
                    "status": "not_approved",
                    "ins_codes": sorted(unique_members.values(), key=lambda item: item["ins_code"]),
                    "approval_requirements": [
                        "confirm same legal issuer and instrument lineage",
                        "review share class and economic rights",
                        "review market and listing-line differences",
                        "review effective dates and corporate-action lineage",
                        "confirm that grouping will not sum or merge position quantities",
                    ],
                }
            )

        return {
            "status": "completed",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "scope": {
                "markets": list(ALLOWED_MARKETS),
                "kind": "ordinary_equity",
                "decision": "eligible",
            },
            "source": "read-only equity_universe joined to companies.cisin",
            "cisin_groups_scanned": len(grouped),
            "candidate_group_count": len(candidates),
            "approved_family_count": 0,
            "candidate_groups": candidates,
            "approved_families": [],
            "policy": (
                "CISIN equality is a review candidate only. Nothing in this report "
                "is automatically accepted by Phase 4."
            ),
        }
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="Read-only market source SQLite")
    parser.add_argument("--output", required=True, help="JSON review report path")
    args = parser.parse_args()
    report = audit_instrument_family_candidates(args.db)
    output = Path(args.output).expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nReport written: {output.resolve()}")
    return 0 if report["status"] == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
