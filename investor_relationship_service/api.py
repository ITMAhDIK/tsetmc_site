"""Public read-only API for Investor Behavioral Affinity."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

DB_PATH = os.getenv(
    "INVESTOR_RELATIONSHIP_DB_PATH",
    "/var/lib/tloomberg/relationships/investor_relationships.sqlite",
)
STABLE_SCHEMES = {"share_id", "holder_id"}


def _db_uri() -> str:
    return Path(DB_PATH).resolve().as_uri() + "?mode=ro"


@contextmanager
def _connection():
    if not Path(DB_PATH).is_file():
        raise HTTPException(status_code=503, detail="شبکه ارتباط سرمایه‌گذاران هنوز ساخته نشده است.")
    conn = None
    try:
        conn = sqlite3.connect(_db_uri(), uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        yield conn
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="پایگاه داده شبکه ارتباط موقتاً در دسترس نیست.") from None
    finally:
        if conn is not None:
            conn.close()


def _metadata(conn) -> dict[str, str]:
    try:
        return {str(row["key"]): str(row["value"]) for row in conn.execute("SELECT key,value FROM metadata")}
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="نسخه شبکه ارتباط ناقص یا ناسازگار است.") from None


def _require_ready(conn) -> dict[str, str]:
    meta = _metadata(conn)
    if meta.get("schema_version") != "1" or not meta.get("built_at"):
        raise HTTPException(status_code=503, detail="نسخه معتبر شبکه ارتباط در دسترس نیست.")
    return meta


def _node(row):
    if row is None:
        return None
    return {
        "investor_key": row["investor_key"],
        "id_scheme": row["id_scheme"],
        "shareholder_id": int(row["shareholder_id"]),
        "display_name": row["display_name"],
        "shareholder_type": row["shareholder_type"],
        "event_count": int(row["event_count"]),
        "relationship_count": int(row["relationship_count"]),
    }


def _edge(row):
    return {
        "raw_score": float(row["raw_score"]),
        "positive_raw_score": float(row["positive_raw_score"]),
        "opposition_raw_score": float(row["opposition_raw_score"]),
        "score": float(row["normalized_score"]),
        "confidence": round(float(row["confidence_score"]) * 100, 2),
        "identity_confidence": round(float(row["identity_confidence"]) * 100, 2),
        "same_instrument_count": int(row["same_instrument_count"]),
        "same_sector_count": int(row["same_sector_count"]),
        "buy_buy_count": int(row["buy_buy_count"]),
        "sell_sell_count": int(row["sell_sell_count"]),
        "opposed_count": int(row["opposed_count"]),
        "first_evidence_date": row["first_evidence_date"],
        "last_evidence_date": row["last_evidence_date"],
    }


def _evidence(row):
    return {
        "type": row["evidence_type"], "instrument_code": row["ins_code"],
        "symbol_a": row["symbol_a"], "symbol_b": row["symbol_b"],
        "sector_code": row["sector_code"], "sector_name": row["sector_name"],
        "direction_a": row["direction_a"], "direction_b": row["direction_b"],
        "start_date_a": row["start_date_a"], "end_date_a": row["end_date_a"],
        "start_date_b": row["start_date_b"], "end_date_b": row["end_date_b"],
        "distance_days": int(row["distance_days"]),
        "temporal_weight": float(row["temporal_weight"]),
        "recency_weight": float(row["recency_weight"]),
        "contribution": float(row["contribution"]),
        "observation_count_a": int(row["observation_count_a"]),
        "observation_count_b": int(row["observation_count_b"]),
    }


def _validate_investor_key(id_scheme: str, shareholder_id: int) -> str:
    if id_scheme not in STABLE_SCHEMES:
        raise HTTPException(status_code=422, detail="این نوع شناسه برای تطبیق بین شرکت‌ها پایدار و قابل اتکا نیست.")
    if isinstance(shareholder_id, bool) or shareholder_id <= 0:
        raise HTTPException(status_code=422, detail="شناسه سرمایه‌گذار نامعتبر است.")
    return f"{id_scheme}:{shareholder_id}"


app = FastAPI(
    title="Tloomberg Investor Relationship Service",
    version="1.0.0",
    description="Sparse network of inferred co-movements in disclosed shareholder ownership.",
)

trusted_hosts = [v.strip() for v in os.getenv("INVESTOR_RELATIONSHIP_TRUSTED_HOSTS", "").split(",") if v.strip()]
if trusted_hosts:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=trusted_hosts)

allowed_origins = [
    v.strip().rstrip("/") for v in os.getenv("INVESTOR_RELATIONSHIP_ALLOWED_ORIGINS", "").split(",") if v.strip()
]
if allowed_origins:
    for origin in allowed_origins:
        parsed = urlsplit(origin)
        if parsed.scheme != "https" or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
            raise RuntimeError("Investor Relationship origins must be HTTPS origins")
    app.add_middleware(
        CORSMiddleware, allow_origins=allowed_origins, allow_credentials=False,
        allow_methods=["GET", "OPTIONS"], allow_headers=["Accept"], max_age=600,
    )


@app.get("/healthz")
def health():
    return {"status": "ok", "service": "investor-relationships"}


@app.get("/readyz")
def ready():
    with _connection() as conn:
        meta = _require_ready(conn)
        return {
            "status": "ready", "service": "investor-relationships",
            "built_at": meta["built_at"],
            "source_refresh_marker": meta.get("source_refresh_marker"),
        }


@app.get("/api/v1/investor-relationships/summary")
def summary():
    with _connection() as conn:
        meta = _require_ready(conn)
        return {
            "built_at": meta.get("built_at"),
            "source_refresh_marker": meta.get("source_refresh_marker"),
            "source_fingerprint": meta.get("source_fingerprint"),
            "investors": int(meta.get("investors", "0")),
            "relationships": int(meta.get("relationships", "0")),
            "events": int(meta.get("events", "0")),
            "input_rows": int(meta.get("input_rows", "0")),
            "excluded_identity": int(meta.get("excluded_identity", "0")),
            "excluded_first_or_unknown": int(meta.get("excluded_first_or_unknown", "0")),
            "excluded_corporate_action": int(meta.get("excluded_corporate_action", "0")),
            "excluded_gap_or_anomaly": int(meta.get("excluded_gap_or_anomaly", "0")),
            "methodology": {
                "identity": "verified or inferred canonical share_id/holder_id only; names are never identity",
                "source": "inferred consecutive disclosed-ownership changes, not exchange transaction records",
                "same_instrument_weights": {"increase_increase": 1.0, "decrease_decrease": 0.6, "opposite": -0.35},
                "same_sector_weights": {"increase_increase": 0.2, "decrease_decrease": 0.12, "opposite": -0.08},
                "temporal_proximity_days": 30, "recency_half_life_days": 90,
                "candidate_limits_per_event": {
                    "same_instrument": int(meta.get("max_instrument_candidates_per_event", "1000")),
                    "same_sector": int(meta.get("max_sector_candidates_per_event", "20")),
                },
                "score": "unbounded raw evidence mapped to 0-100 for display",
            },
            "limitations": [
                "The source contains disclosed holdings snapshots, not a complete trade-by-trade ledger.",
                "First observations and undisclosed holders are not treated as purchases or sales.",
                "An increase/decrease in disclosed holdings is an inferred ownership-change signal, not proof of an exchange execution.",
                "Unlinked ondate_share_id records are excluded from cross-company identity matching.",
            ],
        }


@app.get("/api/v1/investor-relationships/search")
def search(q: str = Query(default="", max_length=120), limit: int = Query(default=20, ge=1, le=50)):
    query = q.strip()
    if not query:
        return {"results": []}
    with _connection() as conn:
        _require_ready(conn)
        if ":" in query:
            scheme, raw_id = query.split(":", 1)
            if scheme not in STABLE_SCHEMES or not raw_id.isdigit():
                return {"results": []}
            rows = conn.execute(
                "SELECT * FROM investor_nodes WHERE investor_key=? LIMIT ?",
                (f"{scheme}:{int(raw_id)}", limit),
            ).fetchall()
        elif query.isdigit():
            rows = conn.execute(
                """SELECT * FROM investor_nodes
                   WHERE CAST(shareholder_id AS TEXT)=?
                   ORDER BY relationship_count DESC,event_count DESC LIMIT ?""",
                (str(int(query)), limit),
            ).fetchall()
        else:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            rows = conn.execute(
                """SELECT * FROM investor_nodes WHERE display_name LIKE ? ESCAPE '\\'
                   ORDER BY relationship_count DESC,event_count DESC LIMIT ?""",
                (f"%{escaped}%", limit),
            ).fetchall()
        return {"results": [_node(row) for row in rows]}


@app.get("/api/v1/investor-relationships/{id_scheme}/{shareholder_id}")
def investor_relationships(
    id_scheme: str,
    shareholder_id: int,
    limit: int = Query(default=30, ge=1, le=100),
    min_score: float = Query(default=0, ge=0, le=100),
    include_evidence: bool = Query(default=True),
):
    investor_key = _validate_investor_key(id_scheme, shareholder_id)
    with _connection() as conn:
        meta = _require_ready(conn)
        node_row = conn.execute("SELECT * FROM investor_nodes WHERE investor_key=?", (investor_key,)).fetchone()
        if node_row is None:
            raise HTTPException(status_code=404, detail="برای این سرمایه‌گذار رابطه‌ای در شبکه ثبت نشده است.")
        edge_rows = conn.execute(
            """SELECT * FROM relationship_edges
               WHERE (investor_a=? OR investor_b=?) AND normalized_score>=?
               ORDER BY normalized_score DESC,raw_score DESC LIMIT ?""",
            (investor_key, investor_key, float(min_score), limit),
        ).fetchall()
        neighbors = []
        for edge_row in edge_rows:
            edge = _edge(edge_row)
            neighbor_key = edge_row["investor_b"] if edge_row["investor_a"] == investor_key else edge_row["investor_a"]
            neighbor_row = conn.execute("SELECT * FROM investor_nodes WHERE investor_key=?", (neighbor_key,)).fetchone()
            item = {"investor": _node(neighbor_row), "relationship": edge}
            if include_evidence:
                evidence_rows = conn.execute(
                    """SELECT * FROM relationship_evidence WHERE investor_a=? AND investor_b=?
                       ORDER BY ABS(contribution) DESC,id DESC LIMIT 50""",
                    (edge_row["investor_a"], edge_row["investor_b"]),
                ).fetchall()
                item["evidence"] = [_evidence(row) for row in evidence_rows]
            neighbors.append(item)
        return {
            "investor": _node(node_row), "neighbors": neighbors,
            "network": {
                "total_relationships": int(node_row["relationship_count"]),
                "returned_relationships": len(neighbors), "built_at": meta.get("built_at"),
            },
        }



# Phase 4 is served from its own immutable graph projection. It is not mixed
# with the legacy co-movement/event-affinity graph above.
OVERLAP_DB_PATH = os.getenv(
    "INVESTOR_OVERLAP_DB_PATH",
    "/var/lib/tloomberg/relationships/investor_co_investment.sqlite",
)


@contextmanager
def _overlap_connection():
    if not Path(OVERLAP_DB_PATH).is_file():
        raise HTTPException(
            status_code=503,
            detail="شبکه هم‌سرمایه‌گذاری هنوز ساخته نشده است.",
        )
    conn = None
    try:
        conn = sqlite3.connect(
            Path(OVERLAP_DB_PATH).resolve().as_uri() + "?mode=ro",
            uri=True,
            timeout=5,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        yield conn
    except sqlite3.Error:
        raise HTTPException(
            status_code=503,
            detail="پایگاه داده شبکه هم‌سرمایه‌گذاری موقتاً در دسترس نیست.",
        ) from None
    finally:
        if conn is not None:
            conn.close()


def _overlap_metadata(conn) -> dict[str, str]:
    try:
        return {
            str(row["key"]): str(row["value"])
            for row in conn.execute("SELECT key,value FROM metadata")
        }
    except sqlite3.Error:
        raise HTTPException(
            status_code=503,
            detail="نسخه شبکه هم‌سرمایه‌گذاری ناقص یا ناسازگار است.",
        ) from None


def _require_overlap_ready(conn) -> dict[str, str]:
    meta = _overlap_metadata(conn)
    if (
        meta.get("schema_version") != "1"
        or meta.get("graph_type") != "co_investment_overlap"
        or meta.get("graph_version") != "1.0.0"
        or not meta.get("built_at")
    ):
        raise HTTPException(
            status_code=503,
            detail="نسخه معتبر شبکه هم‌سرمایه‌گذاری در دسترس نیست.",
        )
    return meta


def _json_value(value: str | None, default):
    if value is None:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _overlap_node(row):
    if row is None:
        return None
    return {
        "investor_key": row["investor_key"],
        "id_scheme": row["id_scheme"],
        "shareholder_id": int(row["shareholder_id"]),
        "display_name": row["display_name"],
        "shareholder_type": row["shareholder_type"],
        "observed_company_count": int(row["observed_company_count"]),
        "observed_date_count": int(row["observed_date_count"]),
        "identity_confidence": round(float(row["identity_confidence_mean"]) * 100, 2),
        "identity_status_counts": _json_value(row["identity_status_counts_json"], {}),
        "sector_codes": _json_value(row["sector_codes_json"], []),
        "relationship_count": int(row["relationship_count"]),
        "capital_tier": {
            "code": row["capital_tier_code"],
            "label": row["capital_tier_label_fa"],
            "reference_value_rial": row["capital_reference_value_rial"],
            "percentile_rank": row["capital_percentile_rank"],
            "reason": row["capital_classification_reason"],
        },
    }


def _overlap_edge(row):
    return {
        "score": round(float(row["score"]), 2),
        "score_semantics": "co-investment evidence strength, not probability",
        "evidence_confidence": round(float(row["evidence_confidence"]) * 100, 2),
        "identity_confidence": round(float(row["identity_confidence"]) * 100, 2),
        "common_company_count": int(row["common_company_count"]),
        "shared_company_date_count": int(row["shared_company_date_count"]),
        "shared_observation_dates": int(row["shared_observation_dates"]),
        "shared_date_coverage_ratio": round(
            float(row["shared_date_coverage_ratio"]) * 100, 2
        ),
        "overlap_start_date": row["overlap_start_date"],
        "overlap_end_date": row["overlap_end_date"],
        "overlap_calendar_span_days": int(row["overlap_calendar_span_days"]),
        "portfolio_company_count_a": int(row["portfolio_company_count_a"]),
        "portfolio_company_count_b": int(row["portfolio_company_count_b"]),
        "weighted_company_jaccard": round(float(row["weighted_company_jaccard"]), 4),
        "company_rarity_weight": round(float(row["company_rarity_weight"]), 4),
        "expected_common_company_count": round(
            float(row["expected_common_company_count"]), 4
        ),
        "chance_lift": round(float(row["chance_lift"]), 4),
        "chance_adjustment_strength": round(
            float(row["chance_adjustment_strength"]), 4
        ),
        "common_sector_count": int(row["common_sector_count"]),
        "common_sector_codes": _json_value(row["common_sector_codes_json"], []),
        "sector_jaccard": round(float(row["sector_jaccard"]), 4),
        "verified_or_direct_identity_evidence_count": int(
            row["verified_or_direct_identity_evidence_count"]
        ),
        "inferred_identity_evidence_count": int(
            row["inferred_identity_evidence_count"]
        ),
    }


def _overlap_evidence(row):
    return {
        "company_key": row["company_key"],
        "family_id": row["family_id"],
        "instrument_codes": _json_value(row["instrument_codes_json"], []),
        "sector_codes": _json_value(row["sector_codes_json"], []),
        "shared_dates": _json_value(row["shared_dates_json"], []),
        "shared_observations": _json_value(row["shared_observations_json"], []),
        "shared_date_count": int(row["shared_date_count"]),
        "first_shared_date": row["first_shared_date"],
        "last_shared_date": row["last_shared_date"],
        "company_investor_prevalence": int(row["company_investor_prevalence"]),
        "rarity_weight": round(float(row["rarity_weight"]), 4),
    }


@app.get("/api/v1/investor-overlap/summary")
def overlap_summary():
    with _overlap_connection() as conn:
        meta = _require_overlap_ready(conn)
        keys = (
            "built_at", "as_of_date", "window_start_date", "window_days",
            "source_fingerprint", "feature_run_id", "feature_set_version",
            "eligible_instruments", "eligible_markets", "instrument_kind",
            "instrument_family_registry_status", "corporate_action_metadata",
            "investors", "relationships", "candidate_pairs",
            "skipped_high_prevalence_companies",
            "skipped_high_prevalence_pair_opportunities",
            "common_company_threshold", "shared_date_threshold",
            "score_semantics", "score_formula",
            "capital_classification_join",
            "capital_classification_changes_relationship_score",
            "identity_policy", "non_observation_policy",
        )
        response = {}
        for key in keys:
            if key in meta:
                response[key] = _json_value(meta[key], meta[key])
        response["graph_type"] = "co_investment_overlap"
        return response


@app.get("/api/v1/investor-overlap/search")
def overlap_search(
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=20, ge=1, le=50),
):
    query = q.strip()
    if not query:
        return {"results": []}
    with _overlap_connection() as conn:
        _require_overlap_ready(conn)
        if ":" in query:
            scheme, raw_id = query.split(":", 1)
            if scheme not in STABLE_SCHEMES or not raw_id.isdigit():
                return {"results": []}
            rows = conn.execute(
                "SELECT * FROM investor_nodes WHERE investor_key=? LIMIT ?",
                (f"{scheme}:{int(raw_id)}", limit),
            ).fetchall()
        elif query.isdigit():
            rows = conn.execute(
                """
                SELECT * FROM investor_nodes
                WHERE CAST(shareholder_id AS TEXT)=?
                ORDER BY relationship_count DESC,observed_company_count DESC
                LIMIT ?
                """,
                (str(int(query)), limit),
            ).fetchall()
        else:
            escaped = (
                query.replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            rows = conn.execute(
                """
                SELECT * FROM investor_nodes
                WHERE display_name LIKE ? ESCAPE '\\'
                ORDER BY relationship_count DESC,observed_company_count DESC
                LIMIT ?
                """,
                (f"%{escaped}%", limit),
            ).fetchall()
        return {"results": [_overlap_node(row) for row in rows]}


@app.get("/api/v1/investor-overlap/{id_scheme}/{shareholder_id}")
def investor_co_investment_overlaps(
    id_scheme: str,
    shareholder_id: int,
    limit: int = Query(default=30, ge=1, le=100),
    min_score: float = Query(default=0, ge=0, le=100),
    include_evidence: bool = Query(default=True),
):
    investor_key = _validate_investor_key(id_scheme, shareholder_id)
    with _overlap_connection() as conn:
        meta = _require_overlap_ready(conn)
        node_row = conn.execute(
            "SELECT * FROM investor_nodes WHERE investor_key=?",
            (investor_key,),
        ).fetchone()
        if node_row is None:
            raise HTTPException(
                status_code=404,
                detail="برای این سرمایه‌گذار در شبکه هم‌سرمایه‌گذاری داده‌ای ثبت نشده است.",
            )
        edge_rows = conn.execute(
            """
            SELECT * FROM co_investment_edges
            WHERE (investor_a=? OR investor_b=?) AND score>=?
            ORDER BY score DESC,common_company_count DESC,shared_observation_dates DESC
            LIMIT ?
            """,
            (investor_key, investor_key, float(min_score), limit),
        ).fetchall()
        neighbors = []
        for edge_row in edge_rows:
            neighbor_key = (
                edge_row["investor_b"]
                if edge_row["investor_a"] == investor_key
                else edge_row["investor_a"]
            )
            neighbor_row = conn.execute(
                "SELECT * FROM investor_nodes WHERE investor_key=?",
                (neighbor_key,),
            ).fetchone()
            item = {
                "investor": _overlap_node(neighbor_row),
                "relationship": _overlap_edge(edge_row),
            }
            if include_evidence:
                evidence_rows = conn.execute(
                    """
                    SELECT * FROM co_investment_evidence
                    WHERE investor_a=? AND investor_b=?
                    ORDER BY rarity_weight DESC,shared_date_count DESC,company_key
                    LIMIT 100
                    """,
                    (edge_row["investor_a"], edge_row["investor_b"]),
                ).fetchall()
                item["evidence"] = [
                    _overlap_evidence(row) for row in evidence_rows
                ]
            neighbors.append(item)
        return {
            "investor": _overlap_node(node_row),
            "neighbors": neighbors,
            "network": {
                "total_relationships": int(node_row["relationship_count"]),
                "returned_relationships": len(neighbors),
                "built_at": meta.get("built_at"),
                "feature_run_id": meta.get("feature_run_id"),
                "score_semantics": "co-investment evidence strength, not probability",
            },
        }
