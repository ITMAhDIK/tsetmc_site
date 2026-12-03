"""Append-only relative capital-tier classifier; market inputs remain read-only."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sqlite3
import statistics
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

MODEL_ID = "observed_equity_value_tier"
MODEL_VERSION = "1.0.0"
FEATURE_SET_VERSION = "1.0.0"
STORE_SCHEMA_VERSION = 1
ALLOWED_MARKETS = ("TSE", "IFB", "IFB_BASE")
ALLOWED_KIND = "ordinary_equity"
ALLOWED_DECISION = "eligible"
VALID_PRICE_STATUS = "valid_same_date_price"
STABLE_SCHEMES = {"share_id", "holder_id"}
TIER_LABELS = {
    "tier_1_large": "بزرگ",
    "tier_2_medium": "متوسط",
    "tier_3_small": "کوچک",
    "unknown": "نامشخص",
}
MODEL_DEFINITION = {
    "model_id": MODEL_ID,
    "version": MODEL_VERSION,
    "purpose": "relative three-tier classification of disclosed ordinary-equity position scale",
    "instrument_scope": {
        "markets": list(ALLOWED_MARKETS),
        "kind": ALLOWED_KIND,
        "decision": ALLOWED_DECISION,
        "source": "equity_universe",
    },
    "value_measure": (
        "sum of positive same-date priced disclosed equity positions per investor-date; "
        "not purchase cost, cash invested, total wealth, or realized profit"
    ),
    "reference_statistic": "median of eligible investor-date values in the configured rolling window",
    "population_thresholds": "linear-interpolated 33rd and 67th percentiles",
    "tier_assignment": (
        "tie-aware midrank percentile: bottom third small, middle third medium, "
        "top third large; ties remain together"
    ),
    "unknowns": [
        "insufficient valid observations",
        "insufficient cross-sectional population",
        "insufficient price coverage",
        "no priced equity positions",
        "collapsed percentile thresholds",
    ],
    "no_forward_fill": True,
    "append_only_runs": True,
    "source_and_feature_store_access": "read-only",
}
MODEL_DEFINITION_JSON = json.dumps(
    MODEL_DEFINITION, ensure_ascii=False, sort_keys=True, separators=(",", ":")
)
MODEL_DEFINITION_HASH = hashlib.sha256(MODEL_DEFINITION_JSON.encode("utf-8")).hexdigest()


class CapitalClassifierContractError(RuntimeError):
    """An input database cannot safely satisfy the classifier contract."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _readonly_connection(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(f"Database not found: {path}")
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA busy_timeout=60000")
    return conn


def _parse_date(value: str | date | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _linear_percentile(values: list[float], percentile: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("percentile requires at least one value")
    position = (len(ordered) - 1) * percentile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _midrank_percentile(values: list[float], value: float) -> float:
    if len(values) <= 1:
        return 0.5
    less = sum(item < value for item in values)
    equal = sum(item == value for item in values)
    return (less + (equal - 1) / 2) / (len(values) - 1)


def _create_schema(conn: sqlite3.Connection) -> None:
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if version not in (0, STORE_SCHEMA_VERSION):
        raise CapitalClassifierContractError(
            f"unsupported classification-store schema version {version}"
        )
    conn.executescript(
        """
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS capital_model_registry (
            model_id TEXT NOT NULL,
            model_version TEXT NOT NULL,
            definition_hash TEXT NOT NULL,
            definition_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY(model_id, model_version)
        );
        CREATE TABLE IF NOT EXISTS classification_runs (
            run_id TEXT PRIMARY KEY,
            model_id TEXT NOT NULL,
            model_version TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('building','completed','failed')),
            started_at TEXT NOT NULL,
            completed_at TEXT,
            feature_run_id TEXT NOT NULL,
            source_fingerprint TEXT NOT NULL,
            as_of_date TEXT NOT NULL,
            window_start_date TEXT NOT NULL,
            window_days INTEGER NOT NULL,
            min_valid_snapshots INTEGER NOT NULL,
            min_value_coverage REAL NOT NULL,
            min_population INTEGER NOT NULL,
            p33_value_rial REAL,
            p67_value_rial REAL,
            eligible_investors INTEGER NOT NULL DEFAULT 0,
            classified_investors INTEGER NOT NULL DEFAULT 0,
            unknown_investors INTEGER NOT NULL DEFAULT 0,
            config_json TEXT NOT NULL,
            metrics_json TEXT NOT NULL DEFAULT '{}',
            error_text TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_classification_runs_status_date
            ON classification_runs(status, as_of_date);
        CREATE TABLE IF NOT EXISTS capital_classification_inputs (
            run_id TEXT NOT NULL,
            investor_key TEXT NOT NULL,
            as_of_date TEXT NOT NULL,
            eligible_position_count INTEGER NOT NULL,
            priced_position_count INTEGER NOT NULL,
            visible_equity_value_rial REAL,
            value_coverage_ratio REAL NOT NULL,
            included INTEGER NOT NULL,
            exclusion_reason TEXT,
            PRIMARY KEY(run_id, investor_key, as_of_date),
            FOREIGN KEY(run_id) REFERENCES classification_runs(run_id)
        );
        CREATE INDEX IF NOT EXISTS idx_capital_inputs_investor_date
            ON capital_classification_inputs(investor_key, as_of_date);
        CREATE TABLE IF NOT EXISTS investor_capital_tiers (
            run_id TEXT NOT NULL,
            investor_key TEXT NOT NULL,
            id_scheme TEXT NOT NULL,
            shareholder_id INTEGER NOT NULL,
            tier_code TEXT NOT NULL,
            tier_label_fa TEXT NOT NULL,
            reference_value_rial REAL,
            percentile_rank REAL,
            valid_snapshot_count INTEGER NOT NULL,
            eligible_snapshot_count INTEGER NOT NULL,
            median_value_coverage_ratio REAL,
            reason TEXT,
            PRIMARY KEY(run_id, investor_key),
            FOREIGN KEY(run_id) REFERENCES classification_runs(run_id)
        );
        CREATE INDEX IF NOT EXISTS idx_investor_capital_tiers_run_tier
            ON investor_capital_tiers(run_id, tier_code);
        """
    )
    conn.execute(f"PRAGMA user_version={STORE_SCHEMA_VERSION}")
    existing = conn.execute(
        """
        SELECT definition_hash FROM capital_model_registry
        WHERE model_id=? AND model_version=?
        """,
        (MODEL_ID, MODEL_VERSION),
    ).fetchone()
    if existing and existing["definition_hash"] != MODEL_DEFINITION_HASH:
        raise CapitalClassifierContractError(
            "model version is immutable; increment MODEL_VERSION"
        )
    if not existing:
        conn.execute(
            "INSERT INTO capital_model_registry VALUES(?,?,?,?,?)",
            (MODEL_ID, MODEL_VERSION, MODEL_DEFINITION_HASH, MODEL_DEFINITION_JSON, _utc_now()),
        )
    conn.commit()


def _load_eligible_instruments(source: sqlite3.Connection) -> set[str]:
    tables = {
        row["name"]
        for row in source.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    if "equity_universe" not in tables:
        raise CapitalClassifierContractError("source database has no equity_universe table")
    columns = {
        row["name"]
        for row in source.execute('PRAGMA table_info("equity_universe")')
    }
    required = {"ins_code", "market", "kind", "decision"}
    missing = required - columns
    if missing:
        raise CapitalClassifierContractError(
            f"equity_universe columns missing: {sorted(missing)}"
        )
    placeholders = ",".join("?" for _ in ALLOWED_MARKETS)
    rows = source.execute(
        f"""
        SELECT ins_code FROM equity_universe
        WHERE market IN ({placeholders}) AND kind=? AND decision=?
        """,
        (*ALLOWED_MARKETS, ALLOWED_KIND, ALLOWED_DECISION),
    )
    return {str(row["ins_code"]) for row in rows if row["ins_code"] is not None}


def _validate_feature_store(feature: sqlite3.Connection) -> None:
    tables = {
        row["name"]
        for row in feature.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    required = {"feature_runs", "position_observations"}
    missing = required - tables
    if missing:
        raise CapitalClassifierContractError(
            f"feature store tables missing: {sorted(missing)}"
        )
    required_columns = {
        "feature_runs": {
            "run_id", "feature_set_id", "feature_set_version", "status", "source_fingerprint"
        },
        "position_observations": {
            "run_id", "investor_key", "as_of_date", "ins_code",
            "market_value", "price_status",
        },
    }
    for table, expected in required_columns.items():
        actual = {
            row["name"]
            for row in feature.execute(f'PRAGMA table_info("{table}")')
        }
        missing_columns = expected - actual
        if missing_columns:
            raise CapitalClassifierContractError(
                f"{table} columns missing: {sorted(missing_columns)}"
            )


def build_capital_classification(
    *,
    feature_store_path: str,
    source_db_path: str,
    output_db_path: str,
    feature_run_id: str | None = None,
    as_of_date: str | None = None,
    window_days: int = 90,
    min_valid_snapshots: int = 3,
    min_value_coverage: float = 0.5,
    min_population: int = 3,
    code_version: str = "unversioned",
) -> dict:
    """Create one immutable classification run from one completed feature run."""
    feature_path = Path(feature_store_path).expanduser().resolve()
    source_path = Path(source_db_path).expanduser().resolve()
    output_path = Path(output_db_path).expanduser().resolve()

    if output_path in {feature_path, source_path}:
        raise CapitalClassifierContractError(
            "classification output must be separate from both input databases"
        )
    if window_days < 1 or min_valid_snapshots < 1 or min_population < 1:
        raise ValueError("window_days, min_valid_snapshots and min_population must be positive")
    if not 0.0 <= min_value_coverage <= 1.0:
        raise ValueError("min_value_coverage must be between 0 and 1")

    source_stat = source_path.stat()
    actual_fingerprint = f"{source_stat.st_size}:{int(source_stat.st_mtime)}"
    source = _readonly_connection(source_path)
    feature = _readonly_connection(feature_path)
    try:
        _validate_feature_store(feature)
        eligible_instruments = _load_eligible_instruments(source)
        if not eligible_instruments:
            raise CapitalClassifierContractError(
                "equity_universe contains no eligible TSE/IFB ordinary equities"
            )

        if feature_run_id:
            feature_run = feature.execute(
                "SELECT * FROM feature_runs WHERE run_id=?", (feature_run_id,)
            ).fetchone()
        else:
            feature_run = feature.execute(
                """
                SELECT * FROM feature_runs
                WHERE status='completed' AND feature_set_id='investor_profile'
                ORDER BY completed_at DESC, rowid DESC LIMIT 1
                """
            ).fetchone()
        if feature_run is None:
            raise CapitalClassifierContractError("no matching feature run is available")
        if feature_run["status"] != "completed":
            raise CapitalClassifierContractError("selected feature run is not completed")
        if (
            feature_run["feature_set_id"] != "investor_profile"
            or feature_run["feature_set_version"] != FEATURE_SET_VERSION
        ):
            raise CapitalClassifierContractError("unsupported feature set or version")
        if feature_run["source_fingerprint"] != actual_fingerprint:
            raise CapitalClassifierContractError(
                "source fingerprint does not match the selected feature run; "
                "use the exact source database that produced the feature snapshots"
            )

        if as_of_date:
            cutoff = _parse_date(as_of_date)
            if cutoff is None:
                raise ValueError("as_of_date must be YYYY-MM-DD")
        else:
            row = feature.execute(
                "SELECT MAX(as_of_date) AS latest FROM position_observations WHERE run_id=?",
                (feature_run["run_id"],),
            ).fetchone()
            cutoff = _parse_date(row["latest"]) if row and row["latest"] else None
        if cutoff is None:
            raise CapitalClassifierContractError(
                "selected feature run contains no dated position observations"
            )
        latest_row = feature.execute(
            "SELECT MAX(as_of_date) AS latest FROM position_observations WHERE run_id=?",
            (feature_run["run_id"],),
        ).fetchone()
        latest_date = _parse_date(latest_row["latest"]) if latest_row else None
        if latest_date is None or cutoff > latest_date:
            raise CapitalClassifierContractError(
                "as_of_date cannot be later than the selected feature run's latest observation"
            )

        window_start = cutoff - timedelta(days=window_days - 1)
        run_id = str(uuid.uuid4())
        config = {
            "window_days": window_days,
            "min_valid_snapshots": min_valid_snapshots,
            "min_value_coverage": min_value_coverage,
            "min_population": min_population,
            "allowed_markets": list(ALLOWED_MARKETS),
            "instrument_kind": ALLOWED_KIND,
            "universe_decision": ALLOWED_DECISION,
            "code_version": code_version,
        }

        output_path.parent.mkdir(parents=True, exist_ok=True)
        store = sqlite3.connect(output_path, timeout=60)
        store.row_factory = sqlite3.Row
        store.execute("PRAGMA journal_mode=WAL")
        store.execute("PRAGMA synchronous=NORMAL")
        _create_schema(store)
        store.execute(
            """
            INSERT INTO classification_runs (
                run_id,model_id,model_version,status,started_at,feature_run_id,
                source_fingerprint,as_of_date,window_start_date,window_days,
                min_valid_snapshots,min_value_coverage,min_population,config_json
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                run_id, MODEL_ID, MODEL_VERSION, "building", _utc_now(),
                feature_run["run_id"], actual_fingerprint, cutoff.isoformat(),
                window_start.isoformat(), window_days, min_valid_snapshots,
                min_value_coverage, min_population,
                json.dumps(config, ensure_ascii=False, sort_keys=True),
            ),
        )
        store.commit()

        try:
            grouped: dict[tuple[str, str], list[sqlite3.Row]] = defaultdict(list)
            rows = feature.execute(
                """
                SELECT investor_key,as_of_date,ins_code,market_value,price_status
                FROM position_observations
                WHERE run_id=? AND as_of_date>=? AND as_of_date<=?
                ORDER BY investor_key,as_of_date,ins_code
                """,
                (feature_run["run_id"], window_start.isoformat(), cutoff.isoformat()),
            )
            for row in rows:
                if str(row["ins_code"]) in eligible_instruments:
                    grouped[(str(row["investor_key"]), str(row["as_of_date"]))].append(row)
            if not grouped:
                raise CapitalClassifierContractError(
                    "selected feature run has no eligible ordinary-equity positions in the window"
                )

            by_investor: dict[str, list[dict]] = defaultdict(list)
            input_rows = []
            for (investor_key, snapshot_date), positions in grouped.items():
                priced_values = [
                    float(row["market_value"])
                    for row in positions
                    if row["price_status"] == VALID_PRICE_STATUS
                    and row["market_value"] is not None
                    and math.isfinite(float(row["market_value"]))
                    and float(row["market_value"]) > 0
                ]
                position_count = len(positions)
                priced_count = len(priced_values)
                coverage = priced_count / position_count if position_count else 0.0
                visible_value = sum(priced_values) if priced_values else None
                if priced_count == 0:
                    reason = "no_priced_equity_positions"
                elif coverage < min_value_coverage:
                    reason = "insufficient_equity_price_coverage"
                else:
                    reason = None
                included = reason is None
                input_rows.append(
                    (
                        run_id, investor_key, snapshot_date, position_count,
                        priced_count, visible_value, coverage, int(included), reason,
                    )
                )
                by_investor[investor_key].append(
                    {
                        "date": snapshot_date,
                        "value": visible_value,
                        "coverage": coverage,
                        "included": included,
                    }
                )

            store.executemany(
                """
                INSERT INTO capital_classification_inputs (
                    run_id,investor_key,as_of_date,eligible_position_count,
                    priced_position_count,visible_equity_value_rial,
                    value_coverage_ratio,included,exclusion_reason
                ) VALUES(?,?,?,?,?,?,?,?,?)
                """,
                input_rows,
            )

            investor_data = {}
            qualified_values = []
            for investor_key, observations in by_investor.items():
                valid = [item for item in observations if item["included"]]
                reference_value = (
                    float(statistics.median(item["value"] for item in valid))
                    if len(valid) >= min_valid_snapshots else None
                )
                investor_data[investor_key] = {
                    "valid": valid,
                    "eligible_count": len(observations),
                    "reference_value": reference_value,
                    "median_coverage": (
                        float(statistics.median(item["coverage"] for item in valid))
                        if valid else None
                    ),
                    "reason": (
                        None if reference_value is not None
                        else "insufficient_valid_snapshots"
                    ),
                }
                if reference_value is not None:
                    qualified_values.append(reference_value)

            p33 = p67 = None
            if len(qualified_values) >= min_population:
                p33 = _linear_percentile(qualified_values, 1 / 3)
                p67 = _linear_percentile(qualified_values, 2 / 3)

            tiers = []
            classified_count = 0
            unknown_count = 0
            collapsed = (
                p33 is not None
                and p67 is not None
                and math.isclose(p33, p67, rel_tol=1e-12, abs_tol=1e-9)
            )
            for investor_key, data in sorted(investor_data.items()):
                reference_value = data["reference_value"]
                percentile_rank = None
                reason = data["reason"]
                tier_code = "unknown"
                if reason is None and len(qualified_values) < min_population:
                    reason = "insufficient_classification_population"
                elif reason is None and collapsed:
                    reason = "cross_sectional_thresholds_not_separable"
                elif reason is None:
                    percentile_rank = _midrank_percentile(
                        qualified_values, reference_value
                    )
                    if percentile_rank < 1 / 3:
                        tier_code = "tier_3_small"
                    elif percentile_rank < 2 / 3:
                        tier_code = "tier_2_medium"
                    else:
                        tier_code = "tier_1_large"
                    classified_count += 1
                if tier_code == "unknown":
                    unknown_count += 1

                try:
                    scheme, raw_id = investor_key.split(":", 1)
                    shareholder_id = int(raw_id)
                except (ValueError, TypeError):
                    raise CapitalClassifierContractError(
                        f"invalid investor key in feature store: {investor_key}"
                    )
                if scheme not in STABLE_SCHEMES or shareholder_id <= 0:
                    raise CapitalClassifierContractError(
                        f"unstable investor identity in feature store: {investor_key}"
                    )
                tiers.append(
                    (
                        run_id, investor_key, scheme, shareholder_id, tier_code,
                        TIER_LABELS[tier_code], reference_value, percentile_rank,
                        len(data["valid"]), data["eligible_count"],
                        data["median_coverage"], reason,
                    )
                )

            store.executemany(
                """
                INSERT INTO investor_capital_tiers (
                    run_id,investor_key,id_scheme,shareholder_id,tier_code,
                    tier_label_fa,reference_value_rial,percentile_rank,
                    valid_snapshot_count,eligible_snapshot_count,
                    median_value_coverage_ratio,reason
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                tiers,
            )
            metrics = {
                "eligible_instruments": len(eligible_instruments),
                "investors_with_equity_observations": len(investor_data),
                "qualified_investors": len(qualified_values),
                "classified_investors": classified_count,
                "unknown_investors": unknown_count,
                "investor_date_inputs": len(input_rows),
                "p33_value_rial": p33,
                "p67_value_rial": p67,
                "thresholds_collapsed": collapsed,
            }
            store.execute(
                """
                UPDATE classification_runs
                SET status='completed',completed_at=?,p33_value_rial=?,p67_value_rial=?,
                    eligible_investors=?,classified_investors=?,unknown_investors=?,metrics_json=?
                WHERE run_id=?
                """,
                (
                    _utc_now(), p33, p67, len(investor_data), classified_count,
                    unknown_count, json.dumps(metrics, ensure_ascii=False, sort_keys=True),
                    run_id,
                ),
            )
            store.commit()
            integrity = store.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise RuntimeError(f"classification store integrity check failed: {integrity}")
            return {
                "status": "completed",
                "run_id": run_id,
                "model_id": MODEL_ID,
                "model_version": MODEL_VERSION,
                "feature_run_id": feature_run["run_id"],
                "output_database": str(output_path),
                "as_of_date": cutoff.isoformat(),
                "window_start_date": window_start.isoformat(),
                "metrics": metrics,
            }
        except Exception as exc:
            store.rollback()
            store.execute(
                """
                UPDATE classification_runs
                SET status='failed',completed_at=?,error_text=?
                WHERE run_id=?
                """,
                (_utc_now(), str(exc)[:4000], run_id),
            )
            store.commit()
            raise
        finally:
            store.close()
    finally:
        feature.close()
        source.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--features", required=True, help="Read-only Phase 2 Feature Store")
    parser.add_argument("--source", required=True, help="Read-only source DB with equity_universe")
    parser.add_argument("--output", required=True, help="Separate classification output DB")
    parser.add_argument("--feature-run-id", default=None)
    parser.add_argument("--as-of-date", default=None)
    parser.add_argument("--window-days", type=int, default=90)
    parser.add_argument("--min-valid-snapshots", type=int, default=3)
    parser.add_argument("--min-value-coverage", type=float, default=0.5)
    parser.add_argument("--min-population", type=int, default=3)
    parser.add_argument(
        "--code-version",
        default=os.getenv("INVESTOR_CAPITAL_CLASSIFIER_CODE_VERSION", "unversioned"),
    )
    args = parser.parse_args()
    try:
        result = build_capital_classification(
            feature_store_path=args.features,
            source_db_path=args.source,
            output_db_path=args.output,
            feature_run_id=args.feature_run_id,
            as_of_date=args.as_of_date,
            window_days=args.window_days,
            min_valid_snapshots=args.min_valid_snapshots,
            min_value_coverage=args.min_value_coverage,
            min_population=args.min_population,
            code_version=args.code_version,
        )
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
