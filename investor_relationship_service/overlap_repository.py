"""Read-only Phase 2/market adapters and atomic co-investment graph writer."""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from datetime import date, timedelta, datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping

from .overlap_engine import build_co_investment_relationships


class CoInvestmentDataUnavailable(RuntimeError):
    """Raised when source or feature data cannot safely support an overlap build."""


def _readonly_uri(path: str | os.PathLike[str]) -> str:
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Database not found: {resolved}")
    return resolved.as_uri() + "?mode=ro"


def _parse_date(value: Any) -> date | None:
    if value is None:
        return None
    raw = str(value).strip().replace("/", "-")
    if len(raw) == 8 and raw.isdigit():
        raw = f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    try:
        return date.fromisoformat(raw[:10])
    except (TypeError, ValueError):
        return None


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _table_names(conn: sqlite3.Connection, schema: str = "main") -> set[str]:
    return {
        str(row[0])
        for row in conn.execute(
            f"SELECT name FROM {schema}.sqlite_master WHERE type='table'"
        )
    }


def _columns(conn: sqlite3.Connection, schema: str, table: str) -> set[str]:
    return {
        str(row[1])
        for row in conn.execute(f'PRAGMA {schema}.table_info("{table}")')
    }


def _load_family_registry(
    path: str | os.PathLike[str] | None,
) -> tuple[dict[str, list[tuple[str, date | None, date | None]]], str]:
    """Load only manually verified equivalent share-line families.

    CISIN, company title, symbol suffix and similar names are intentionally not
    accepted as automatic family evidence.
    """
    if not path:
        return {}, "not_configured"
    target = Path(path).expanduser()
    if not target.is_file():
        return {}, "not_found"
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CoInvestmentDataUnavailable(f"invalid instrument-family registry: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise CoInvestmentDataUnavailable("instrument-family registry schema_version must be 1")
    families = payload.get("families")
    if not isinstance(families, dict):
        raise CoInvestmentDataUnavailable("instrument-family registry families must be an object")

    memberships: dict[str, list[tuple[str, date | None, date | None]]] = {}
    seen_memberships: list[tuple[str, str, date | None, date | None]] = []
    for family_id, item in families.items():
        if not isinstance(item, dict):
            raise CoInvestmentDataUnavailable(f"family {family_id!r} must be an object")
        if item.get("status") != "verified_equivalent_share_line":
            continue
        codes = item.get("ins_codes")
        if not isinstance(codes, list) or len(codes) < 2:
            raise CoInvestmentDataUnavailable(
                f"verified family {family_id!r} must contain at least two ins_codes"
            )
        effective_from = _parse_date(item.get("effective_from"))
        effective_to = _parse_date(item.get("effective_to"))
        if item.get("effective_from") and effective_from is None:
            raise CoInvestmentDataUnavailable(f"invalid effective_from for family {family_id!r}")
        if item.get("effective_to") and effective_to is None:
            raise CoInvestmentDataUnavailable(f"invalid effective_to for family {family_id!r}")
        if effective_from and effective_to and effective_from > effective_to:
            raise CoInvestmentDataUnavailable(f"invalid effective interval for family {family_id!r}")
        for raw_code in codes:
            code = str(raw_code).strip()
            if not code:
                raise CoInvestmentDataUnavailable(f"family {family_id!r} contains an empty ins_code")
            seen_memberships.append((code, str(family_id), effective_from, effective_to))
            memberships.setdefault(code, []).append(
                (str(family_id), effective_from, effective_to)
            )

    for index, (code_a, family_a, start_a, end_a) in enumerate(seen_memberships):
        for code_b, family_b, start_b, end_b in seen_memberships[index + 1:]:
            if code_a != code_b or family_a == family_b:
                continue
            left_start = start_a or date.min
            left_end = end_a or date.max
            right_start = start_b or date.min
            right_end = end_b or date.max
            if max(left_start, right_start) <= min(left_end, right_end):
                raise CoInvestmentDataUnavailable(
                    f"instrument {code_a} belongs to overlapping verified families "
                    f"{family_a} and {family_b}"
                )
    return memberships, "loaded"


def _load_instrument_universe(
    conn: sqlite3.Connection,
    family_memberships: Mapping[str, list[tuple[str, date | None, date | None]]],
) -> dict[str, dict[str, Any]]:
    tables = _table_names(conn, "source")
    if "equity_universe" not in tables:
        raise CoInvestmentDataUnavailable("source database has no equity_universe table")
    columns = _columns(conn, "source", "equity_universe")
    required = {"ins_code", "market", "kind", "decision"}
    missing = required - columns
    if missing:
        raise CoInvestmentDataUnavailable(
            f"equity_universe columns missing: {sorted(missing)}"
        )
    symbol_expr = "symbol" if "symbol" in columns else "ins_code"
    rows = conn.execute(
        f"""
        SELECT ins_code, {symbol_expr} AS symbol, market, kind, decision
        FROM source.equity_universe
        WHERE market IN ('TSE','IFB','IFB_BASE')
          AND kind='ordinary_equity' AND decision='eligible'
        ORDER BY ins_code
        """
    )
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        code = str(row["ins_code"] or "").strip()
        if not code:
            continue
        result[code] = {
            "symbol": str(row["symbol"] or code),
            "market": str(row["market"] or ""),
            "kind": str(row["kind"] or ""),
            "decision": str(row["decision"] or ""),
        }
    if not result:
        raise CoInvestmentDataUnavailable(
            "equity_universe has no eligible TSE/IFB/IFB_BASE ordinary equities"
        )
    return result


def _load_sector_registry(path: str | os.PathLike[str] | None) -> dict[str, dict[str, str]]:
    if not path:
        return {}
    target = Path(path).expanduser()
    if not target.is_file():
        return {}
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CoInvestmentDataUnavailable(f"invalid sector registry: {exc}") from exc
    instruments = payload.get("instruments", {})
    if not isinstance(instruments, dict):
        raise CoInvestmentDataUnavailable("sector registry instruments must be an object")
    result = {}
    for key, item in instruments.items():
        if not isinstance(item, dict):
            continue
        code = str(item.get("ins_code") or key).strip()
        if code:
            result[code] = {
                "sector_code": str(item.get("cSecVal") or "").strip(),
                "sector_name": str(item.get("lSecVal") or "").strip(),
            }
    return result


def _validate_feature_store(conn: sqlite3.Connection) -> None:
    tables = _table_names(conn)
    required_tables = {"feature_runs", "position_observations"}
    missing = required_tables - tables
    if missing:
        raise CoInvestmentDataUnavailable(
            f"Feature Store tables missing: {sorted(missing)}"
        )
    required_columns = {
        "feature_runs": {
            "run_id", "feature_set_id", "feature_set_version",
            "status", "completed_at", "source_fingerprint",
        },
        "position_observations": {
            "run_id", "investor_key", "id_scheme", "shareholder_id",
            "as_of_date", "ins_code", "shares", "identity_status",
            "identity_confidence", "shares_change_status",
        },
    }
    for table, expected in required_columns.items():
        actual = _columns(conn, "main", table)
        missing_columns = expected - actual
        if missing_columns:
            raise CoInvestmentDataUnavailable(
                f"Feature Store {table} columns missing: {sorted(missing_columns)}"
            )


def _select_feature_run(
    conn: sqlite3.Connection,
    feature_run_id: str | None,
) -> sqlite3.Row:
    if feature_run_id:
        row = conn.execute(
            "SELECT * FROM feature_runs WHERE run_id=?", (feature_run_id,)
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT * FROM feature_runs
            WHERE status='completed' AND feature_set_id='investor_profile'
            ORDER BY completed_at DESC, rowid DESC LIMIT 1
            """
        ).fetchone()
    if row is None:
        raise CoInvestmentDataUnavailable("no matching completed Phase 2 feature run exists")
    if row["status"] != "completed":
        raise CoInvestmentDataUnavailable("selected Feature Store run is not completed")
    if (
        row["feature_set_id"] != "investor_profile"
        or row["feature_set_version"] != "1.0.0"
    ):
        raise CoInvestmentDataUnavailable("unsupported Feature Store set or version")
    return row


def _load_corporate_action_dates(
    conn: sqlite3.Connection,
) -> tuple[dict[str, set[date]], dict[str, Any]]:
    """Read action effective dates conservatively; unknown schemas are not 'no actions'."""
    tables = _table_names(conn, "source")
    if "corporate_actions" not in tables:
        return {}, {"status": "table_not_found", "rows_seen": 0, "dated_actions": 0}
    columns = _columns(conn, "source", "corporate_actions")
    ins_col = next(
        (name for name in ("ins_code", "instrument_code") if name in columns),
        None,
    )
    date_col = next(
        (
            name for name in (
                "effective_date", "event_date", "date", "register_date", "ex_date"
            )
            if name in columns
        ),
        None,
    )
    if not ins_col or not date_col:
        return {}, {
            "status": "schema_unavailable",
            "rows_seen": None,
            "dated_actions": 0,
            "columns": sorted(columns),
        }
    status_col = next(
        (name for name in ("verification_status", "status") if name in columns),
        None,
    )
    selected = [ins_col, date_col]
    if status_col:
        selected.append(status_col)
    quoted = ", ".join(f'"{name}"' for name in selected)
    result: dict[str, set[date]] = {}
    rows_seen = 0
    dated_actions = 0
    for row in conn.execute(f'SELECT {quoted} FROM source."corporate_actions"'):
        rows_seen += 1
        code = str(row[ins_col] or "").strip()
        action_date = _parse_date(row[date_col])
        if not code or action_date is None:
            continue
        status = str(row[status_col] or "").strip().lower() if status_col else ""
        if status in {"cancelled", "canceled", "rejected", "void", "deleted"}:
            continue
        result.setdefault(code, set()).add(action_date)
        dated_actions += 1
    return result, {
        "status": "loaded",
        "rows_seen": rows_seen,
        "dated_actions": dated_actions,
        "instrument_count": len(result),
        "date_column": date_col,
        "status_column": status_col,
        "policy": "exclude observations within the configured guard window around recorded action dates",
    }


def _load_identity_audit_metrics(
    conn: sqlite3.Connection,
    feature_run_id: str,
) -> dict[str, int]:
    if "source_observation_audit" not in _table_names(conn):
        return {}
    columns = _columns(conn, "main", "source_observation_audit")
    if not {"run_id", "disposition", "reason"}.issubset(columns):
        return {}
    rows = conn.execute(
        """
        SELECT reason, COUNT(*) AS n
        FROM source_observation_audit
        WHERE run_id=? AND disposition='excluded'
        GROUP BY reason
        """,
        (feature_run_id,),
    )
    return {str(row["reason"]): int(row["n"]) for row in rows}


def _load_display_names(
    conn: sqlite3.Connection,
    investor_keys: set[str],
) -> dict[str, dict[str, str | None]]:
    if "shareholders" not in _table_names(conn, "source"):
        return {}
    columns = _columns(conn, "source", "shareholders")
    if not {"id_scheme", "shareholder_id", "name"}.issubset(columns):
        return {}
    type_expr = "shareholder_type" if "shareholder_type" in columns else "NULL"
    rows = conn.execute(
        f"""
        SELECT id_scheme, shareholder_id, name, {type_expr} AS shareholder_type
        FROM source.shareholders
        """
    )
    result = {}
    for row in rows:
        key = f"{row['id_scheme']}:{row['shareholder_id']}"
        if key in investor_keys and key not in result:
            result[key] = {
                "display_name": str(row["name"]).strip() if row["name"] else None,
                "shareholder_type": (
                    str(row["shareholder_type"]).strip()
                    if row["shareholder_type"] else None
                ),
            }
    return result


def _load_capital_tiers(
    path: str | os.PathLike[str],
    run_id: str | None,
    *,
    expected_feature_run_id: str,
    expected_source_fingerprint: str,
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    conn = sqlite3.connect(_readonly_uri(path), uri=True, timeout=60)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        tables = _table_names(conn)
        if not {"classification_runs", "investor_capital_tiers"}.issubset(tables):
            raise CoInvestmentDataUnavailable("capital-classification database schema is incomplete")
        run_columns = _columns(conn, "main", "classification_runs")
        if not {"feature_run_id", "source_fingerprint"}.issubset(run_columns):
            raise CoInvestmentDataUnavailable(
                "capital-classification run lacks Phase 2 feature-run provenance"
            )
        if run_id:
            run = conn.execute(
                "SELECT * FROM classification_runs WHERE run_id=?", (run_id,)
            ).fetchone()
        else:
            run = conn.execute(
                """
                SELECT * FROM classification_runs
                WHERE status='completed' AND model_id='observed_equity_value_tier'
                ORDER BY completed_at DESC, rowid DESC LIMIT 1
                """
            ).fetchone()
        if run is None or run["status"] != "completed":
            raise CoInvestmentDataUnavailable("selected capital-classification run is not completed")
        if run["model_id"] != "observed_equity_value_tier":
            raise CoInvestmentDataUnavailable("unsupported capital-classification model")
        if str(run["feature_run_id"]) != expected_feature_run_id:
            raise CoInvestmentDataUnavailable(
                "capital classification was built from a different Phase 2 feature run"
            )
        if str(run["source_fingerprint"]) != expected_source_fingerprint:
            raise CoInvestmentDataUnavailable(
                "capital classification source fingerprint does not match the selected graph inputs"
            )
        tiers = {}
        for row in conn.execute(
            """
            SELECT investor_key,tier_code,tier_label_fa,reference_value_rial,
                   percentile_rank,reason
            FROM investor_capital_tiers WHERE run_id=?
            """,
            (run["run_id"],),
        ):
            tiers[str(row["investor_key"])] = {
                "capital_tier_code": str(row["tier_code"]),
                "capital_tier_label_fa": str(row["tier_label_fa"]),
                "capital_reference_value_rial": row["reference_value_rial"],
                "capital_percentile_rank": row["percentile_rank"],
                "capital_classification_reason": row["reason"],
            }
        metadata = {
            "capital_classification_run_id": str(run["run_id"]),
            "capital_model_id": str(run["model_id"]),
            "capital_model_version": str(run["model_version"]),
            "capital_feature_run_id": str(run["feature_run_id"]),
            "capital_source_fingerprint": str(run["source_fingerprint"]),
        }
        return tiers, metadata
    finally:
        conn.close()


def _create_projection_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA journal_mode=DELETE;
        PRAGMA synchronous=FULL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE investor_nodes (
            investor_key TEXT PRIMARY KEY,
            id_scheme TEXT NOT NULL,
            shareholder_id INTEGER NOT NULL,
            display_name TEXT,
            shareholder_type TEXT,
            observed_company_count INTEGER NOT NULL,
            observed_date_count INTEGER NOT NULL,
            identity_confidence_mean REAL NOT NULL,
            identity_status_counts_json TEXT NOT NULL,
            sector_codes_json TEXT NOT NULL,
            relationship_count INTEGER NOT NULL DEFAULT 0,
            capital_tier_code TEXT NOT NULL DEFAULT 'unknown',
            capital_tier_label_fa TEXT NOT NULL DEFAULT 'نامشخص',
            capital_reference_value_rial REAL,
            capital_percentile_rank REAL,
            capital_classification_reason TEXT
        );
        CREATE INDEX idx_co_investment_nodes_tier
            ON investor_nodes(capital_tier_code, relationship_count DESC);
        CREATE TABLE co_investment_edges (
            investor_a TEXT NOT NULL,
            investor_b TEXT NOT NULL,
            score REAL NOT NULL CHECK(score >= 0 AND score <= 100),
            evidence_confidence REAL NOT NULL,
            identity_confidence REAL NOT NULL,
            common_company_count INTEGER NOT NULL,
            shared_company_date_count INTEGER NOT NULL,
            shared_observation_dates INTEGER NOT NULL,
            shared_date_coverage_ratio REAL NOT NULL,
            overlap_start_date TEXT NOT NULL,
            overlap_end_date TEXT NOT NULL,
            overlap_calendar_span_days INTEGER NOT NULL,
            portfolio_company_count_a INTEGER NOT NULL,
            portfolio_company_count_b INTEGER NOT NULL,
            weighted_company_jaccard REAL NOT NULL,
            company_rarity_weight REAL NOT NULL,
            expected_common_company_count REAL NOT NULL,
            chance_lift REAL NOT NULL,
            chance_adjustment_strength REAL NOT NULL,
            common_sector_count INTEGER NOT NULL,
            common_sector_codes_json TEXT NOT NULL,
            sector_jaccard REAL NOT NULL,
            verified_or_direct_identity_evidence_count INTEGER NOT NULL,
            inferred_identity_evidence_count INTEGER NOT NULL,
            PRIMARY KEY(investor_a, investor_b),
            CHECK(investor_a < investor_b)
        );
        CREATE INDEX idx_co_investment_edges_a
            ON co_investment_edges(investor_a, score DESC);
        CREATE INDEX idx_co_investment_edges_b
            ON co_investment_edges(investor_b, score DESC);
        CREATE INDEX idx_co_investment_edges_score
            ON co_investment_edges(score DESC);
        CREATE TABLE co_investment_evidence (
            id INTEGER PRIMARY KEY,
            investor_a TEXT NOT NULL,
            investor_b TEXT NOT NULL,
            company_key TEXT NOT NULL,
            family_id TEXT,
            instrument_codes_json TEXT NOT NULL,
            sector_codes_json TEXT NOT NULL,
            shared_dates_json TEXT NOT NULL,
            shared_observations_json TEXT NOT NULL,
            shared_date_count INTEGER NOT NULL,
            first_shared_date TEXT NOT NULL,
            last_shared_date TEXT NOT NULL,
            company_investor_prevalence INTEGER NOT NULL,
            rarity_weight REAL NOT NULL,
            UNIQUE(investor_a, investor_b, company_key)
        );
        CREATE INDEX idx_co_investment_evidence_pair
            ON co_investment_evidence(investor_a, investor_b, rarity_weight DESC);
        """
    )


def rebuild_co_investment_database(
    *,
    feature_store_path: str,
    source_db_path: str,
    output_db_path: str,
    site_dir: str,
    feature_run_id: str | None = None,
    classification_store_path: str | None = None,
    classification_run_id: str | None = None,
    family_registry_path: str | None = None,
    as_of_date: str | None = None,
    window_days: int = 365,
    min_common_companies: int = 2,
    min_shared_dates: int = 2,
    max_investors_per_company: int = 1500,
    max_candidate_pairs: int = 1_000_000,
    corporate_action_guard_days: int = 1,
) -> dict[str, Any]:
    """Build an isolated, versioned co-investment graph from one Phase 2 run."""
    feature_path = Path(feature_store_path).expanduser().resolve()
    source_path = Path(source_db_path).expanduser().resolve()
    output_path = Path(output_db_path).expanduser().resolve()
    classification_path = (
        Path(classification_store_path).expanduser().resolve()
        if classification_store_path else None
    )
    protected_inputs = {feature_path, source_path}
    if classification_path:
        protected_inputs.add(classification_path)
    if output_path in protected_inputs:
        raise CoInvestmentDataUnavailable(
            "co-investment output must be separate from every input database"
        )
    if classification_path and classification_path in {feature_path, source_path}:
        raise CoInvestmentDataUnavailable(
            "capital-classification input must be separate from Source and Feature Store"
        )
    if window_days < 1:
        raise ValueError("window_days must be positive")

    source_stat = source_path.stat()
    source_fingerprint = f"{source_stat.st_size}:{int(source_stat.st_mtime)}"
    family_memberships, family_registry_status = _load_family_registry(
        family_registry_path
    )
    sector_path = Path(site_dir) / "data" / "instrument_sectors.json"
    sectors = _load_sector_registry(sector_path)

    feature = sqlite3.connect(_readonly_uri(feature_path), uri=True, timeout=120)
    feature.row_factory = sqlite3.Row
    try:
        feature.execute(
            "ATTACH DATABASE ? AS source", (_readonly_uri(source_path),)
        )
        feature.execute("PRAGMA query_only=ON")
        feature.execute("PRAGMA busy_timeout=120000")
        _validate_feature_store(feature)
        feature_run = _select_feature_run(feature, feature_run_id)
        if feature_run["source_fingerprint"] != source_fingerprint:
            raise CoInvestmentDataUnavailable(
                "source fingerprint does not match the selected Phase 2 feature run"
            )

        instrument_universe = _load_instrument_universe(
            feature, family_memberships
        )
        latest_row = feature.execute(
            """
            SELECT MAX(as_of_date) AS latest
            FROM position_observations WHERE run_id=?
            """,
            (feature_run["run_id"],),
        ).fetchone()
        latest_date = _parse_date(latest_row["latest"]) if latest_row else None
        if as_of_date:
            cutoff = _parse_date(as_of_date)
            if cutoff is None:
                raise ValueError("as_of_date must be YYYY-MM-DD")
        else:
            cutoff = latest_date
        if cutoff is None or latest_date is None:
            raise CoInvestmentDataUnavailable(
                "selected Feature Store run contains no dated position observations"
            )
        if cutoff > latest_date:
            raise CoInvestmentDataUnavailable(
                "as_of_date cannot be later than the selected feature run's latest observation"
            )
        window_start = cutoff - timedelta(days=window_days - 1)

        corporate_actions, corporate_action_metadata = _load_corporate_action_dates(
            feature
        )
        audit_metrics = _load_identity_audit_metrics(
            feature, str(feature_run["run_id"])
        )

        pcols = _columns(feature, "main", "position_observations")
        required_position_columns = {
            "run_id", "investor_key", "id_scheme", "shareholder_id",
            "as_of_date", "ins_code", "shares", "identity_status",
            "identity_confidence", "shares_change_status",
        }
        missing = required_position_columns - pcols
        if missing:
            raise CoInvestmentDataUnavailable(
                f"position_observations columns missing: {sorted(missing)}"
            )
        sector_code_expr = "p.sector_code" if "sector_code" in pcols else "NULL"
        sector_name_expr = "p.sector_name" if "sector_name" in pcols else "NULL"
        source_row_id_expr = "p.source_row_id" if "source_row_id" in pcols else "NULL"
        source_scheme_expr = (
            "p.source_id_scheme" if "source_id_scheme" in pcols else "p.id_scheme"
        )
        query = f"""
            SELECT p.investor_key,p.id_scheme,p.shareholder_id,p.as_of_date,
                   p.ins_code,p.shares,p.identity_status,p.identity_confidence,
                   p.shares_change_status,{source_row_id_expr} AS source_row_id,
                   {source_scheme_expr} AS source_id_scheme,
                   {sector_code_expr} AS sector_code,{sector_name_expr} AS sector_name,
                   u.symbol,u.market,u.kind,u.decision
            FROM position_observations AS p
            INNER JOIN source.equity_universe AS u
                ON u.ins_code=p.ins_code
            WHERE p.run_id=?
              AND p.as_of_date>=? AND p.as_of_date<=?
              AND u.market IN ('TSE','IFB','IFB_BASE')
              AND u.kind='ordinary_equity' AND u.decision='eligible'
            ORDER BY p.ins_code,p.as_of_date,p.investor_key
        """
        rows = (
            dict(row)
            for row in feature.execute(
                query,
                (
                    feature_run["run_id"],
                    window_start.isoformat(),
                    cutoff.isoformat(),
                ),
            )
        )
        # Add sector-registry fallback without replacing a source-provided sector.
        def enriched_rows() -> Iterator[dict[str, Any]]:
            for row in rows:
                registry_item = sectors.get(str(row["ins_code"]), {})
                if not row.get("sector_code"):
                    row["sector_code"] = registry_item.get("sector_code")
                if not row.get("sector_name"):
                    row["sector_name"] = registry_item.get("sector_name")
                yield row

        edges, nodes, metrics = build_co_investment_relationships(
            enriched_rows(),
            eligible_instruments=instrument_universe,
            family_memberships=family_memberships,
            corporate_action_dates=corporate_actions,
            as_of_date=cutoff,
            min_common_companies=min_common_companies,
            min_shared_dates=min_shared_dates,
            max_investors_per_company=max_investors_per_company,
            max_candidate_pairs=max_candidate_pairs,
            corporate_action_guard_days=corporate_action_guard_days,
        )
        investor_keys = set(nodes)
        display_names = _load_display_names(feature, investor_keys)
        classification_tiers: dict[str, dict[str, Any]] = {}
        classification_metadata: dict[str, str] = {
            "capital_classification_run_id": "",
            "capital_model_id": "",
            "capital_model_version": "",
        }
        if classification_path:
            classification_tiers, classification_metadata = _load_capital_tiers(
                str(classification_path),
                classification_run_id,
                expected_feature_run_id=str(feature_run["run_id"]),
                expected_source_fingerprint=source_fingerprint,
            )
        for investor_key, node in nodes.items():
            node.update(display_names.get(investor_key, {}))
            tier = classification_tiers.get(investor_key)
            if tier:
                node.update(tier)
            else:
                node.update(
                    {
                        "capital_tier_code": "unknown",
                        "capital_tier_label_fa": "نامشخص",
                        "capital_reference_value_rial": None,
                        "capital_percentile_rank": None,
                        "capital_classification_reason": (
                            "no_classification_run"
                            if not classification_path
                            else "investor_not_classified_in_selected_run"
                        ),
                    }
                )

        now = datetime.now(timezone.utc).isoformat()
        metadata: dict[str, Any] = {
            "schema_version": "1",
            "graph_type": "co_investment_overlap",
            "graph_version": "1.0.0",
            "built_at": now,
            "as_of_date": cutoff.isoformat(),
            "window_start_date": window_start.isoformat(),
            "window_days": window_days,
            "source_fingerprint": source_fingerprint,
            "feature_run_id": str(feature_run["run_id"]),
            "feature_set_id": str(feature_run["feature_set_id"]),
            "feature_set_version": str(feature_run["feature_set_version"]),
            "eligible_instruments": len(instrument_universe),
            "eligible_markets": ["TSE", "IFB", "IFB_BASE"],
            "instrument_kind": "ordinary_equity",
            "instrument_family_registry_status": family_registry_status,
            "instrument_family_groups": len({
                family_id
                for entries in family_memberships.values()
                for family_id, _, _ in entries
            }),
            "corporate_action_metadata": corporate_action_metadata,
            "feature_identity_exclusion_metrics": audit_metrics,
            "identity_policy": (
                "stable canonical share_id/holder_id only; name-only matching is never used"
            ),
            "non_observation_policy": (
                "absence from a disclosed-holder list is unknown, never treated as zero or a sale"
            ),
            "score_semantics": (
                "0-100 deterministic co-investment evidence-strength index; not a probability, "
                "friendship score, coordination detector, or proof of exchange trades"
            ),
            "score_formula": {
                "weighted_company_jaccard_base_weight": 0.50,
                "company_rarity_multiplier": (
                    "mean normalized inverse-frequency weight of the common economic companies"
                ),
                "observed_persistence_weight": 0.30,
                "chance_adjusted_overlap_surprise_weight": 0.15,
                "chance_null_universe": (
                    "distinct economic companies observed in the selected feature window"
                ),
                "sector_similarity_weight": 0.05,
                "identity_confidence_multiplier": True,
                "company_rarity": "normalized inverse frequency across canonical investors",
            },
            "capital_classification_join": classification_metadata,
            "capital_classification_changes_relationship_score": False,
            "min_common_companies": min_common_companies,
            "min_shared_dates": min_shared_dates,
            "max_investors_per_company": max_investors_per_company,
            "max_candidate_pairs": max_candidate_pairs,
            "corporate_action_guard_days": corporate_action_guard_days,
            "investors": len(nodes),
            **metrics,
        }
    finally:
        feature.close()

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=output_path.name + ".", suffix=".building", dir=str(output_path.parent)
    )
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        conn = sqlite3.connect(temp_path, timeout=120)
        try:
            _create_projection_schema(conn)
            with conn:
                conn.executemany(
                    "INSERT INTO metadata(key,value) VALUES(?,?)",
                    [(key, value if isinstance(value, str) else _json(value))
                     for key, value in metadata.items()],
                )
                conn.executemany(
                    """
                    INSERT INTO investor_nodes (
                        investor_key,id_scheme,shareholder_id,display_name,shareholder_type,
                        observed_company_count,observed_date_count,identity_confidence_mean,
                        identity_status_counts_json,sector_codes_json,relationship_count,
                        capital_tier_code,capital_tier_label_fa,capital_reference_value_rial,
                        capital_percentile_rank,capital_classification_reason
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    [
                        (
                            node["investor_key"], node["id_scheme"], node["shareholder_id"],
                            node.get("display_name"), node.get("shareholder_type"),
                            node["observed_company_count"], node["observed_date_count"],
                            node["identity_confidence_mean"], _json(node["identity_status_counts"]),
                            _json(node["sector_codes"]), node["relationship_count"],
                            node.get("capital_tier_code", "unknown"),
                            node.get("capital_tier_label_fa", "نامشخص"),
                            node.get("capital_reference_value_rial"),
                            node.get("capital_percentile_rank"),
                            node.get("capital_classification_reason"),
                        )
                        for node in nodes.values()
                    ],
                )
                conn.executemany(
                    """
                    INSERT INTO co_investment_edges (
                        investor_a,investor_b,score,evidence_confidence,identity_confidence,
                        common_company_count,shared_company_date_count,shared_observation_dates,
                        shared_date_coverage_ratio,overlap_start_date,overlap_end_date,
                        overlap_calendar_span_days,portfolio_company_count_a,portfolio_company_count_b,
                        weighted_company_jaccard,company_rarity_weight,expected_common_company_count,
                        chance_lift,chance_adjustment_strength,common_sector_count,common_sector_codes_json,
                        sector_jaccard,verified_or_direct_identity_evidence_count,
                        inferred_identity_evidence_count
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    [
                        (
                            edge["investor_a"], edge["investor_b"], edge["score"],
                            edge["evidence_confidence"], edge["identity_confidence"],
                            edge["common_company_count"], edge["shared_company_date_count"],
                            edge["shared_observation_dates"], edge["shared_date_coverage_ratio"],
                            edge["overlap_start_date"], edge["overlap_end_date"],
                            edge["overlap_calendar_span_days"], edge["portfolio_company_count_a"],
                            edge["portfolio_company_count_b"], edge["weighted_company_jaccard"],
                            edge["company_rarity_weight"], edge["expected_common_company_count"],
                            edge["chance_lift"],
                            edge["chance_adjustment_strength"], edge["common_sector_count"],
                            _json(edge["common_sector_codes"]), edge["sector_jaccard"],
                            edge["verified_or_direct_identity_evidence_count"],
                            edge["inferred_identity_evidence_count"],
                        )
                        for edge in edges
                    ],
                )
                evidence_rows = []
                for edge in edges:
                    for evidence in edge["evidence"]:
                        evidence_rows.append(
                            (
                                edge["investor_a"], edge["investor_b"],
                                evidence["company_key"], evidence["family_id"],
                                _json(evidence["instrument_codes"]),
                                _json(evidence["sector_codes"]),
                                _json(evidence["shared_dates"]),
                                _json(evidence["shared_observations"]),
                                evidence["shared_date_count"],
                                evidence["first_shared_date"], evidence["last_shared_date"],
                                evidence["company_investor_prevalence"],
                                evidence["rarity_weight"],
                            )
                        )
                conn.executemany(
                    """
                    INSERT INTO co_investment_evidence (
                        investor_a,investor_b,company_key,family_id,instrument_codes_json,
                        sector_codes_json,shared_dates_json,shared_observations_json,
                        shared_date_count,first_shared_date,last_shared_date,
                        company_investor_prevalence,rarity_weight
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    evidence_rows,
                )
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise RuntimeError(f"co-investment database integrity check failed: {integrity}")
        finally:
            conn.close()
        os.replace(temp_path, output_path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise

    return {
        "status": "completed",
        "output_database": str(output_path),
        "feature_run_id": str(feature_run["run_id"]),
        "as_of_date": cutoff.isoformat(),
        "metrics": metrics,
    }
