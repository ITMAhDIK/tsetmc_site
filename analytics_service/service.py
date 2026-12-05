"""Consent-aware product analytics for the Analytics-owned PostgreSQL store.

Analytics-owned persistence for explicitly opted-in, authenticated product events.
Identity and session identifiers are verified upstream; no Identity tables are read.
"""
from __future__ import annotations
import json
import os
import re

from urllib.parse import urlsplit
from uuid import UUID
from analytics_service.semantic_registry import (
    ALLOWED_EVENT_NAMES, PAGE_KEYS, TAB_KEYS_BY_PAGE, PANEL_KEYS_BY_PAGE,
    TARGET_IDS, SCROLL_CONTAINER_IDS, SEMANTIC_EVENT_NAMES, SEMANTIC_ID_RE,
    FILTER_CODES, SORT_CODES, EXPORT_TYPES, EVENT_METADATA_KEYS,
)
MIN_ANALYTICS_COHORT = 5
DEFAULT_RETENTION_DAYS = 365
DEFAULT_EVENTS_PER_MINUTE = 600


class AnalyticsRateLimited(Exception):
    """The authenticated user exceeded the per-minute product-event budget."""


def events_per_minute_limit() -> int:
    try:
        value = int(os.getenv("ANALYTICS_EVENTS_PER_MINUTE", str(DEFAULT_EVENTS_PER_MINUTE)))
    except ValueError as exc:
        raise ValueError("ANALYTICS_EVENTS_PER_MINUTE must be an integer") from exc
    if not 60 <= value <= 10_000:
        raise ValueError("ANALYTICS_EVENTS_PER_MINUTE must be between 60 and 10000")
    return value
_PAGE_PATH_RE = re.compile(r"^[\w./:-]{1,300}$", re.UNICODE)
_UUID_SEGMENT_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$"
)
_DYNAMIC_ROUTE_PREFIXES = {
    "company", "companies", "stock", "stocks", "investor", "investors",
    "shareholder", "shareholders", "profile", "profiles", "user", "users",
    "ticket", "tickets", "order", "orders", "payment", "payments",
}
_NON_ID_SUBROUTES = {"settings", "edit", "new", "create", "history", "overview"}


def normalize_page_path(value: str) -> str:
    """Accept only an origin-relative pathname; never store query strings or fragments."""
    if not isinstance(value, str):
        raise TypeError("page_path must be text")
    value = value.strip()
    parsed = urlsplit(value)
    if (not value.startswith("/") or parsed.scheme or parsed.netloc
            or parsed.query or parsed.fragment or not _PAGE_PATH_RE.fullmatch(parsed.path)):
        raise ValueError("page_path must be a clean origin-relative path without query or fragment")
    segments=[]
    for segment in parsed.path.split("/"):
        if segment in {".",".."}:
            raise ValueError("page_path contains an invalid path segment")
        previous = segments[-1].lower() if segments else ""
        looks_like_identity = (
            (segment.isdigit() and len(segment) >= 4)
            or bool(_UUID_SEGMENT_RE.fullmatch(segment))
            or (previous in _DYNAMIC_ROUTE_PREFIXES
                and segment.lower() not in _NON_ID_SUBROUTES)
        )
        segments.append(":id" if looks_like_identity else segment)
    normalized="/".join(segments) or "/"
    return normalized[:300]


def _semantic_uuid(value, field):
    if value is None:
        return None
    try:
        return UUID(str(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"{field} must be a UUID") from exc


def _validate_semantic_metadata(value, event_name):
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > 12:
        raise ValueError("metadata must be a bounded object")
    allowed = {"source", "result", "reason_code", "count", "filter_code", "sort_code", "direction", "export_type"}
    if set(value) - allowed:
        raise ValueError("metadata contains unsupported keys")
    event_allowed = EVENT_METADATA_KEYS.get(event_name, frozenset())
    if set(value) - event_allowed:
        raise ValueError(f"metadata keys are not valid for {event_name}")
    normalized = {}
    for key, item in value.items():
        if key in {"source", "result", "direction"}:
            choices = {
                "source": {"user_action", "system_action", "sdk"},
                "result": {"success", "failure", "cancelled"},
                "direction": {"asc", "desc"},
            }[key]
            if not isinstance(item, str) or item not in choices:
                raise ValueError(f"metadata.{key} is not allow-listed")
        elif key == "reason_code":
            if not isinstance(item, str) or not re.fullmatch(r"^[a-z][a-z0-9_]{0,39}$", item):
                raise ValueError("metadata.reason_code must be a short semantic code")
        elif key == "filter_code":
            if not isinstance(item, str) or item not in FILTER_CODES:
                raise ValueError("metadata.filter_code is not allow-listed")
        elif key == "sort_code":
            if not isinstance(item, str) or item not in SORT_CODES:
                raise ValueError("metadata.sort_code is not allow-listed")
        elif key == "export_type":
            if not isinstance(item, str) or item not in EXPORT_TYPES:
                raise ValueError("metadata.export_type is not allow-listed")
        elif key == "count":
            if isinstance(item, bool) or not isinstance(item, int) or not 0 <= item <= 1_000_000:
                raise ValueError("metadata.count is out of range")
        normalized[key] = item
    if len(json.dumps(normalized, separators=(",", ":"), ensure_ascii=True).encode("utf-8")) > 4096:
        raise ValueError("metadata exceeds 4 KiB")
    return normalized


def validate_event(event: dict) -> dict:
    """Validate and minimize a browser event before it reaches PostgreSQL."""
    event_name = event.get("event_name")
    if not isinstance(event_name, str) or event_name not in ALLOWED_EVENT_NAMES:
        raise ValueError("unsupported analytics event")
    page_path = normalize_page_path(event.get("page_path"))
    component_id = event.get("component_id")
    element_role = event.get("element_role")
    for field, value in (("component_id", component_id), ("element_role", element_role)):
        if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,79}", value)):
            raise ValueError(f"{field} must be a short non-personal identifier")

    width, height = event.get("viewport_width"), event.get("viewport_height")
    for field, value in (("viewport_width", width), ("viewport_height", height)):
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 10_000):
            raise ValueError(f"{field} is out of range")
    scroll = event.get("scroll_depth_pct")
    if scroll is not None and (isinstance(scroll, bool) or not isinstance(scroll, (int, float)) or not 0 <= scroll <= 100):
        raise ValueError("scroll_depth_pct must be between 0 and 100")
    if scroll is not None and event_name != "scroll":
        raise ValueError("scroll_depth_pct is only valid for scroll events")
    active = event.get("active_duration_ms")
    if active is not None and (isinstance(active, bool) or not isinstance(active, int) or not 0 <= active <= 180_000):
        raise ValueError("active_duration_ms must be between 0 and 180000")
    if active is not None and event_name != "active_time":
        raise ValueError("active_duration_ms is only valid for active_time events")
    x_pct, y_pct = event.get("x_pct"), event.get("y_pct")
    if (x_pct is None) != (y_pct is None):
        raise ValueError("x_pct and y_pct must be supplied together")
    for field, value in (("x_pct", x_pct), ("y_pct", y_pct)):
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100):
            raise ValueError(f"{field} must be between 0 and 100")
    if x_pct is not None and event_name != "click":
        raise ValueError("x_pct and y_pct are only valid for click events")

    semantic = {}
    for field in ("page_key", "tab_key", "panel_key", "target_id", "scroll_container_id"):
        value = event.get(field)
        if value is not None and (not isinstance(value, str) or len(value) > 80 or not SEMANTIC_ID_RE.fullmatch(value)):
            raise ValueError(f"{field} must be lowercase snake_case (max 80)")
        semantic[field] = value
    page_key = semantic["page_key"]
    if page_key is not None and page_key not in PAGE_KEYS:
        raise ValueError("unknown page_key")
    if semantic["tab_key"] is not None and semantic["tab_key"] not in TAB_KEYS_BY_PAGE.get(page_key, set()):
        raise ValueError("unknown tab_key for page")
    if semantic["panel_key"] is not None and semantic["panel_key"] not in PANEL_KEYS_BY_PAGE.get(page_key, set()):
        raise ValueError("unknown panel_key for page")
    if semantic["target_id"] is not None and semantic["target_id"] not in TARGET_IDS:
        raise ValueError("unknown target_id")
    if semantic["scroll_container_id"] is not None and semantic["scroll_container_id"] not in SCROLL_CONTAINER_IDS:
        raise ValueError("unknown scroll_container_id")

    navigation_id = _semantic_uuid(event.get("navigation_id"), "navigation_id")
    interaction_id = _semantic_uuid(event.get("interaction_id"), "interaction_id")
    metadata = _validate_semantic_metadata(event.get("metadata"), event_name)
    required = {
        "tab_view": ("page_key", "tab_key"),
        "tab_change": ("page_key", "tab_key", "target_id", "interaction_id"),
        "panel_view": ("page_key", "panel_key"),
        "filter_apply": ("page_key", "target_id"),
        "sort_change": ("page_key", "target_id"),
        "search_submit": ("page_key", "target_id", "interaction_id"),
        "export_start": ("page_key", "target_id", "interaction_id"),
        "export_complete": ("page_key", "target_id", "interaction_id"),
        "error_view": ("page_key", "target_id"),
        "empty_state_view": ("page_key", "target_id"),
        "loading_timeout": ("page_key", "target_id"),
        "form_validation_error": ("page_key", "target_id"),
    }
    for field in required.get(event_name, ()):
        value = interaction_id if field == "interaction_id" else semantic[field]
        if value is None:
            raise ValueError(f"{event_name} requires {field}")
    if event_name == "tab_change" and metadata.get("source") != "user_action":
        raise ValueError("tab_change requires metadata.source=user_action")
    if event_name == "export_complete" and metadata.get("result") not in {"success", "failure", "cancelled"}:
        raise ValueError("export_complete requires an allow-listed result")
    if event_name in {"page_view", "navigation"} and page_key is not None and navigation_id is None:
        raise ValueError(f"{event_name} requires navigation_id")
    if event_name == "click" and page_key is not None and semantic["target_id"] is None:
        raise ValueError("semantic click requires target_id")
    if event_name == "scroll" and page_key is not None and semantic["scroll_container_id"] is None:
        raise ValueError("semantic scroll requires scroll_container_id")

    return {
        "client_event_id": event["client_event_id"], "event_name": event_name, "page_path": page_path,
        "component_id": component_id, "element_role": element_role,
        "viewport_width": width, "viewport_height": height,
        "scroll_depth_pct": scroll, "active_duration_ms": active,
        "x_pct": x_pct, "y_pct": y_pct,
        **semantic, "navigation_id": navigation_id, "interaction_id": interaction_id, "metadata": metadata,
    }

def get_consent(conn, *, user_id: UUID, expected_version: str | None = None):
    with conn.cursor() as cur:
        cur.execute(
            """SELECT essential,product_analytics,consent_version,updated_at
               FROM analytics_consents WHERE user_id=%s""",(user_id,)
        )
        row=cur.fetchone()
    if row is None:
        return {"essential":True,"product_analytics":False,
                "consent_version":None,"consent_stale":False,"updated_at":None}
    result = dict(row)
    stale = bool(
        expected_version is not None
        and result["consent_version"] != expected_version
    )
    if stale:
        # A policy revision requires an explicit fresh consent before collection.
        result["product_analytics"] = False
    result["consent_stale"] = stale
    return result


def update_consent(conn, *, user_id: UUID, product_analytics: bool, consent_version: str):
    if not isinstance(product_analytics,bool):
        raise TypeError("product_analytics must be boolean")
    if not consent_version or len(consent_version)>24:
        raise ValueError("invalid consent version")
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO analytics_consents
                   (user_id,essential,product_analytics,consent_version,updated_at)
                   VALUES (%s,TRUE,%s,%s,now())
                   ON CONFLICT(user_id) DO UPDATE SET
                     essential=TRUE,product_analytics=EXCLUDED.product_analytics,
                     consent_version=EXCLUDED.consent_version,updated_at=now()
                   RETURNING essential,product_analytics,consent_version,updated_at""",
                (user_id,product_analytics,consent_version),
            )
            consent=cur.fetchone()
            cur.execute(
                """INSERT INTO analytics_consent_history
                   (user_id,essential,product_analytics,consent_version,source,occurred_at)
                   VALUES (%s,TRUE,%s,%s,'api',now())""",
                (user_id,product_analytics,consent_version),
            )
            if not product_analytics:
                # Remove user-scope derived materializations as well as session cascades.
                cur.execute("DELETE FROM analytics_feature_materializations WHERE owner_user_id=%s",(user_id,))
                cur.execute("DELETE FROM analytics_user_feature_jobs WHERE user_id=%s",(user_id,))
                # Derived projections and queued jobs must be removed before raw-event erasure.
                cur.execute("DELETE FROM analytics_sessions WHERE user_id=%s",(user_id,))
                cur.execute("DELETE FROM analytics_reconstruction_jobs WHERE user_id=%s",(user_id,))
                cur.execute("DELETE FROM analytics_reconstruction_checkpoints WHERE user_id=%s",(user_id,))
                cur.execute("DELETE FROM analytics_events WHERE user_id=%s",(user_id,))
                cur.execute("DELETE FROM analytics_ingestion_limits WHERE user_id=%s",(user_id,))
            return consent


def record_events(
    conn, *, user_id: UUID, session_id: UUID, consent_version: str, events: list[dict]
):
    if not 1 <= len(events) <= 50:
        raise ValueError("a batch must contain between 1 and 50 events")
    clean=[validate_event(item) for item in events]
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """SELECT product_analytics,consent_version
                   FROM analytics_consents WHERE user_id=%s FOR SHARE""",
                (user_id,),
            )
            consent=cur.fetchone()
            if (
                not consent or not consent["product_analytics"]
                or consent["consent_version"] != consent_version
            ):
                raise PermissionError(
                    "current product analytics consent is required"
                )
            # Serialize a user's concurrent ingestion requests so retries with the
            # same client IDs are idempotent and do not consume the rate budget.
            cur.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 7007))",
                (str(user_id),),
            )
            client_ids = list({item["client_event_id"] for item in clean})
            cur.execute(
                """SELECT count(*)::integer AS n FROM analytics_events
                   WHERE user_id=%s AND client_event_id = ANY(%s)""",
                (user_id, client_ids),
            )
            new_count = len(client_ids) - cur.fetchone()["n"]
            maximum = events_per_minute_limit()
            if new_count:
                cur.execute(
                    """INSERT INTO analytics_ingestion_limits
                       (user_id,window_started_at,event_count,updated_at)
                       VALUES (%s,date_trunc('minute',statement_timestamp()),%s,now())
                       ON CONFLICT (user_id) DO UPDATE SET
                         window_started_at=EXCLUDED.window_started_at,
                         event_count=CASE
                           WHEN analytics_ingestion_limits.window_started_at
                                < EXCLUDED.window_started_at
                             THEN EXCLUDED.event_count
                           ELSE analytics_ingestion_limits.event_count + EXCLUDED.event_count
                         END,
                         updated_at=now()
                       RETURNING event_count""",
                    (user_id,new_count),
                )
                used = cur.fetchone()["event_count"]
                if used > maximum:
                    raise AnalyticsRateLimited(
                        f"event budget exceeded ({maximum} events per user per minute)"
                    )
            inserted=0
            for event in clean:
                cur.execute(
                    """INSERT INTO analytics_events
                       (user_id,anonymous_id,session_id,event_name,page_path,component_id,
                        element_role,occurred_at,viewport_width,viewport_height,
                        scroll_depth_pct,active_duration_ms,client_event_id,x_pct,y_pct)
                       VALUES (%s,NULL,%s,%s,%s,%s,%s,now(),%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (user_id,client_event_id)
                         WHERE user_id IS NOT NULL AND client_event_id IS NOT NULL
                       DO NOTHING
                       RETURNING id""",
                    (user_id,session_id,event["event_name"],event["page_path"],
                     event["component_id"],event["element_role"],event["viewport_width"],
                     event["viewport_height"],event["scroll_depth_pct"],
                     event["active_duration_ms"],event["client_event_id"],
                     event["x_pct"],event["y_pct"]),
                )
                if cur.fetchone():
                    inserted += 1
            return {"received":len(clean),"inserted":inserted,
                    "duplicates":len(clean)-inserted}


def _window_days(days: int):
    if isinstance(days,bool) or not isinstance(days,int) or not 1 <= days <= 730:
        raise ValueError("days must be between 1 and 730")
    return days


def overview(conn, *, days: int):
    days=_window_days(days)
    with conn.cursor() as cur:
        cur.execute(
            """SELECT COUNT(*)::bigint AS event_count,
                      COUNT(DISTINCT user_id)::bigint AS active_users,
                      COUNT(DISTINCT session_id)::bigint AS sessions,
                      COUNT(*) FILTER (WHERE event_name='page_view')::bigint AS page_views,
                      COUNT(*) FILTER (WHERE event_name='click')::bigint AS clicks,
                      COUNT(*) FILTER (WHERE event_name='navigation')::bigint AS navigations,
                      COUNT(*) FILTER (WHERE event_name='feature_view')::bigint AS feature_views,
                      COALESCE(AVG(scroll_depth_pct),0)::numeric(7,2) AS avg_scroll_depth_pct,
                      COALESCE(SUM(active_duration_ms),0)::bigint AS active_duration_ms
               FROM analytics_events
               WHERE user_id IS NOT NULL AND occurred_at >= now()-(%s * interval '1 day')""",
            (days,),
        )
        row=cur.fetchone()
    if row["active_users"] < MIN_ANALYTICS_COHORT:
        return {"suppressed":True,"minimum_cohort":MIN_ANALYTICS_COHORT}
    return {"suppressed":False,**row}


def top_pages(conn, *, days: int, limit: int = 20):
    days=_window_days(days)
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    with conn.cursor() as cur:
        cur.execute(
            """SELECT page_path,COUNT(*)::bigint AS views,
                      COUNT(DISTINCT user_id)::bigint AS users,
                      COUNT(DISTINCT session_id)::bigint AS sessions
               FROM analytics_events
               WHERE user_id IS NOT NULL AND event_name='page_view'
                 AND occurred_at >= now()-(%s * interval '1 day')
               GROUP BY page_path
               HAVING COUNT(DISTINCT user_id) >= %s
               ORDER BY views DESC,page_path LIMIT %s""",
            (days,MIN_ANALYTICS_COHORT,limit),
        )
        return cur.fetchall()


def heatmap(conn, *, page_path: str, days: int):
    days=_window_days(days)
    page_path=normalize_page_path(page_path)
    with conn.cursor() as cur:
        cur.execute(
            """SELECT (floor(x_pct/5)*5)::integer AS x_bin,
                      (floor(y_pct/5)*5)::integer AS y_bin,
                      COUNT(*)::bigint AS clicks,
                      COUNT(DISTINCT user_id)::bigint AS users
               FROM analytics_events
               WHERE user_id IS NOT NULL AND event_name='click'
                 AND page_path=%s AND x_pct IS NOT NULL AND y_pct IS NOT NULL
                 AND occurred_at >= now()-(%s * interval '1 day')
               GROUP BY x_bin,y_bin
               HAVING COUNT(DISTINCT user_id) >= %s
               ORDER BY clicks DESC""",
            (page_path,days,MIN_ANALYTICS_COHORT),
        )
        return cur.fetchall()


def funnel(conn, *, steps: list[str], days: int):
    """Measure an ordered user journey while suppressing small step counts."""
    days=_window_days(days)
    if not 2 <= len(steps) <= 5 or any(step not in ALLOWED_EVENT_NAMES for step in steps):
        raise ValueError("funnel must contain 2-5 supported event names")
    if len(set(steps)) != len(steps):
        raise ValueError("funnel steps must be unique")

    # Build only the fixed CTE aliases; every event name remains a bound parameter.
    ctes=[
        """requested_steps AS (
             SELECT event_name,ordinality::integer AS step_no
             FROM unnest(%s::text[]) WITH ORDINALITY AS s(event_name,ordinality)
           )""",
        """step_1 AS (
             SELECT DISTINCT ON (e.user_id) e.user_id,
                    e.occurred_at AS step_at,e.event_order AS step_order,
                    e.client_instance_id AS step_instance_id,
                    e.client_sequence AS step_sequence,
                    e.timestamp_validation_status AS step_status
             FROM analytics_events e
             WHERE e.user_id IS NOT NULL
               AND e.event_name=(SELECT event_name FROM requested_steps WHERE step_no=1)
               AND e.occurred_at >= now()-(%s * interval '1 day')
             ORDER BY e.user_id,e.occurred_at,
                      CASE WHEN e.timestamp_validation_status='trusted' THEN e.client_instance_id END,
                      CASE WHEN e.timestamp_validation_status='trusted' THEN e.client_sequence END,
                      e.received_at,e.event_order
           )""",
    ]
    for step_no in range(2,len(steps)+1):
        previous=f"step_{step_no-1}"
        current=f"step_{step_no}"
        ctes.append(
            f"""{current} AS (
                 SELECT prior.user_id,next_event.occurred_at AS step_at,
                        next_event.event_order AS step_order,
                        next_event.client_instance_id AS step_instance_id,
                        next_event.client_sequence AS step_sequence,
                        next_event.timestamp_validation_status AS step_status
                 FROM {previous} prior
                 JOIN LATERAL (
                   SELECT e.occurred_at,e.event_order,e.client_instance_id,e.client_sequence,
                          e.timestamp_validation_status,e.received_at
                   FROM analytics_events e
                   WHERE e.user_id=prior.user_id
                     AND e.event_name=(SELECT event_name FROM requested_steps WHERE step_no={step_no})
                     AND (
                       e.occurred_at>prior.step_at
                       OR (
                         e.occurred_at=prior.step_at AND (
                           (prior.step_status='trusted' AND e.timestamp_validation_status='trusted'
                            AND prior.step_instance_id=e.client_instance_id
                            AND e.client_sequence>prior.step_sequence)
                           OR (
                             NOT (prior.step_status='trusted' AND e.timestamp_validation_status='trusted'
                                  AND prior.step_instance_id=e.client_instance_id)
                             AND e.event_order>prior.step_order
                           )
                         )
                       )
                     )
                     AND e.occurred_at<prior.step_at+interval '30 days'
                   ORDER BY e.occurred_at,
                            CASE WHEN e.timestamp_validation_status='trusted' THEN e.client_instance_id END,
                            CASE WHEN e.timestamp_validation_status='trusted' THEN e.client_sequence END,
                            e.received_at,e.event_order LIMIT 1
                 ) next_event ON TRUE
               )"""
        )
    outputs=[]
    for step_no in range(1,len(steps)+1):
        outputs.append(
            f"""SELECT {step_no}::integer AS step_no,
                       (SELECT event_name FROM requested_steps WHERE step_no={step_no}) AS event_name,
                       (SELECT COUNT(DISTINCT user_id) FROM step_{step_no})::bigint AS users"""
        )
    query="WITH "+",\n".join(ctes)+"\n"+" UNION ALL ".join(outputs)+" ORDER BY step_no"
    with conn.cursor() as cur:
        cur.execute(query,(steps,days))
        rows=cur.fetchall()
    cohort_size=rows[0]["users"] if rows else 0
    if cohort_size < MIN_ANALYTICS_COHORT:
        return {"suppressed":True,"minimum_cohort":MIN_ANALYTICS_COHORT,"steps":[]}
    safe_steps=[]
    for row in rows:
        if row["users"] < MIN_ANALYTICS_COHORT:
            safe_steps.append({"step_no":row["step_no"],"event_name":row["event_name"],
                               "users":None,"suppressed":True})
        else:
            safe_steps.append({**row,"suppressed":False})
    return {"suppressed":False,"minimum_cohort":MIN_ANALYTICS_COHORT,"steps":safe_steps}


def retention(conn, *, days: int):
    """Return weekly cohorts; suppress cohort or maturity counts below threshold."""
    days=_window_days(days)
    with conn.cursor() as cur:
        cur.execute(
            """WITH first_seen AS (
                 SELECT user_id,MIN(occurred_at) AS first_at
                 FROM analytics_events
                 WHERE user_id IS NOT NULL AND event_name='page_view'
                   AND occurred_at >= now()-(%s * interval '1 day')
                 GROUP BY user_id
               ),
               cohort_users AS (
                 SELECT user_id,first_at,date_trunc('week',first_at)::date AS cohort_week
                 FROM first_seen
               )
               SELECT cohort_week,COUNT(*)::bigint AS cohort_size,
                 COUNT(*) FILTER (
                   WHERE first_at <= now()-interval '8 days'
                 )::bigint AS eligible_7d,
                 COUNT(*) FILTER (
                   WHERE first_at <= now()-interval '8 days'
                     AND EXISTS (
                       SELECT 1 FROM analytics_events e
                       WHERE e.user_id=cohort_users.user_id
                         AND e.occurred_at >= first_at+interval '6 days'
                         AND e.occurred_at < first_at+interval '8 days'
                     )
                 )::bigint AS retained_7d,
                 COUNT(*) FILTER (
                   WHERE first_at <= now()-interval '31 days'
                 )::bigint AS eligible_30d,
                 COUNT(*) FILTER (
                   WHERE first_at <= now()-interval '31 days'
                     AND EXISTS (
                       SELECT 1 FROM analytics_events e
                       WHERE e.user_id=cohort_users.user_id
                         AND e.occurred_at >= first_at+interval '29 days'
                         AND e.occurred_at < first_at+interval '31 days'
                     )
                 )::bigint AS retained_30d
               FROM cohort_users
               GROUP BY cohort_week ORDER BY cohort_week DESC""",
            (days,),
        )
        rows=cur.fetchall()
    result=[]
    for row in rows:
        if row["cohort_size"] < MIN_ANALYTICS_COHORT:
            result.append({"cohort_week":row["cohort_week"],"suppressed":True})
            continue
        eligible_7d=row["eligible_7d"]
        eligible_30d=row["eligible_30d"]
        show_7d=eligible_7d >= MIN_ANALYTICS_COHORT
        show_30d=eligible_30d >= MIN_ANALYTICS_COHORT
        result.append({
            "cohort_week":row["cohort_week"],
            "cohort_size":row["cohort_size"],
            "suppressed":False,
            "eligible_7d":eligible_7d if show_7d else None,
            "retained_7d":row["retained_7d"] if show_7d else None,
            "retention_7d_rate":(
                round(row["retained_7d"]/eligible_7d,4) if show_7d else None
            ),
            "eligible_30d":eligible_30d if show_30d else None,
            "retained_30d":row["retained_30d"] if show_30d else None,
            "retention_30d_rate":(
                round(row["retained_30d"]/eligible_30d,4) if show_30d else None
            ),
        })
    return result

def user_event_history(
    conn, *, user_id: UUID, actor_user_id: UUID, limit: int = 100
):
    """Read a user's behavior only with an explicit actor and audit the access."""
    if not isinstance(user_id, UUID) or not isinstance(actor_user_id, UUID):
        raise ValueError("user_id and actor_user_id must be UUID values")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise ValueError("limit must be between 1 and 200")
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """SELECT event_name,page_path,component_id,element_role,occurred_at,
                          client_occurred_at,received_at,event_order,event_schema_version,
                          client_instance_id,client_sequence,timestamp_validation_status,
                          viewport_width,viewport_height,scroll_depth_pct,active_duration_ms
                   FROM analytics_events
                   WHERE user_id=%s
                   ORDER BY occurred_at DESC,
                     CASE WHEN timestamp_validation_status='trusted' THEN client_instance_id END DESC,
                     CASE WHEN timestamp_validation_status='trusted' THEN client_sequence END DESC,
                     received_at DESC,event_order DESC,id DESC
                   LIMIT %s""",
                (user_id,limit),
            )
            rows = cur.fetchall()
            cur.execute(
                """INSERT INTO analytics_audit_logs
                   (actor_user_id,action,target_type,target_id)
                   VALUES (%s,'analytics.user_events.read','user',%s)""",
                (actor_user_id,str(user_id)),
            )
            return rows


def purge_expired_events(
    conn,
    *,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    actor_user_id: UUID | None = None,
) -> int:
    """Delete expired raw events and keep append-only evidence of every purge."""
    if isinstance(retention_days,bool) or not isinstance(retention_days,int) or not 30 <= retention_days <= 730:
        raise ValueError("retention_days must be between 30 and 730")
    if actor_user_id is not None and not isinstance(actor_user_id, UUID):
        raise ValueError("actor_user_id must be a UUID")
    with conn.transaction():
        with conn.cursor() as cur:
            expired = cur.execute(
                """DELETE FROM analytics_events
                   WHERE occurred_at < now()-(%s * interval '1 day')
                   RETURNING user_id,session_id""",
                (retention_days,),
            ).fetchall()
            deleted = len(expired)
            affected = {(row["user_id"],row["session_id"]) for row in expired}
            for affected_user, identity_session in affected:
                remaining = cur.execute(
                    "SELECT 1 FROM analytics_events WHERE user_id=%s AND session_id=%s LIMIT 1",
                    (affected_user,identity_session),
                ).fetchone()
                if remaining:
                    # Phase 4 projections depend on every referenced Phase 3
                    # timeline entry. Invalidate them immediately when retention
                    # removes any source event; never expose stale loop evidence
                    # while the replacement timeline is pending.
                    projection = cur.execute(
                        """SELECT id FROM analytics_sessions
                           WHERE user_id=%s AND identity_session_id=%s""",
                        (affected_user,identity_session),
                    ).fetchone()
                    if projection:
                        # Feature snapshots depend on every retained timeline row. Invalidate
                        # them before the asynchronous Phase 3 rebuild is scheduled.
                        from analytics_service.feature_store.user_rollups import enqueue_user_rollup
                        cur.execute("DELETE FROM analytics_user_feature_contributions WHERE analytics_session_id=%s", (projection["id"],))
                        enqueue_user_rollup(cur, affected_user)
                        cur.execute(
                            """UPDATE analytics_feature_materializations
                               SET publication_status='invalidated',freshness_status='invalidated',
                                   valid_to=GREATEST(now(),valid_from)
                               WHERE analytics_session_id=%s
                                 AND publication_status IN ('published','superseded')""",
                            (projection["id"],),
                        )
                        cur.execute(
                            """UPDATE analytics_feature_jobs
                               SET status='cancelled',last_error_code='source_timeline_invalidated',
                                   lease_owner=NULL,lease_expires_at=NULL,updated_at=now()
                               WHERE analytics_session_id=%s""",
                            (projection["id"],),
                        )
                        cur.execute(
                            "DELETE FROM analytics_loop_detections WHERE analytics_session_id=%s",
                            (projection["id"],),
                        )
                        cur.execute(
                            """UPDATE analytics_loop_detection_jobs
                               SET status='failed',last_error_code='source_timeline_invalidated',
                                   lease_owner=NULL,lease_expires_at=NULL,updated_at=now()
                               WHERE analytics_session_id=%s""",
                            (projection["id"],),
                        )
                        # Phase 5 findings also depend on the deleted timeline evidence.
                        cur.execute(
                            "DELETE FROM analytics_friction_findings WHERE analytics_session_id=%s",
                            (projection["id"],),
                        )
                        cur.execute(
                            """UPDATE analytics_friction_jobs
                               SET status='failed',source_loop_generation=NULL,
                                   last_error_code='source_timeline_invalidated',
                                   lease_owner=NULL,lease_expires_at=NULL,updated_at=now()
                               WHERE analytics_session_id=%s""",
                            (projection["id"],),
                        )
                    cur.execute(
                        """INSERT INTO analytics_reconstruction_jobs
                           (user_id,identity_session_id,generation,status,available_at,updated_at)
                           VALUES (%s,%s,1,'pending',now(),now())
                           ON CONFLICT(user_id,identity_session_id) DO UPDATE SET
                             generation=analytics_reconstruction_jobs.generation+1,status='pending',
                             available_at=now(),lease_owner=NULL,lease_expires_at=NULL,updated_at=now()""",
                        (affected_user,identity_session),
                    )
                else:
                    cur.execute("DELETE FROM analytics_sessions WHERE user_id=%s AND identity_session_id=%s",
                                (affected_user,identity_session))
                    from analytics_service.feature_store.user_rollups import enqueue_user_rollup
                    enqueue_user_rollup(cur, affected_user)
                    cur.execute("DELETE FROM analytics_reconstruction_jobs WHERE user_id=%s AND identity_session_id=%s",
                                (affected_user,identity_session))
                    cur.execute("DELETE FROM analytics_reconstruction_checkpoints WHERE user_id=%s AND identity_session_id=%s",
                                (affected_user,identity_session))
            cur.execute(
                """DELETE FROM analytics_ingestion_limits
                   WHERE window_started_at < now()-interval '1 day'"""
            )
            action = (
                "analytics.retention.purge"
                if actor_user_id is not None
                else "analytics.retention.worker_purge"
            )
            cur.execute(
                """INSERT INTO analytics_audit_logs
                   (actor_user_id,action,target_type,target_id)
                   VALUES (%s,%s,'events',%s)""",
                (actor_user_id,action,f"retention_days={retention_days};deleted={deleted}"),
            )
            return deleted


def repeated_paths(
    conn,
    *,
    days: int = 30,
    max_steps: int = 5,
    min_repetitions: int = 2,
    limit: int = 50,
    user_id: UUID | None = None,
    actor_user_id: UUID | None = None,
):
    """Report repeated contiguous page-view paths without crossing sessions.

    Aggregate reports suppress path patterns seen by fewer than the minimum
    distinct-user cohort. User-level inspection requires an actor identity and
    writes an audit record. Paths come only from consented page_view events.
    """
    days = _window_days(days)
    if isinstance(max_steps, bool) or not isinstance(max_steps, int) or not 2 <= max_steps <= 5:
        raise ValueError("max_steps must be between 2 and 5")
    if (
        isinstance(min_repetitions, bool)
        or not isinstance(min_repetitions, int)
        or not 2 <= min_repetitions <= 10_000
    ):
        raise ValueError("min_repetitions must be between 2 and 10000")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    if user_id is not None and not isinstance(user_id, UUID):
        raise ValueError("user_id must be a UUID")
    if user_id is not None and not isinstance(actor_user_id, UUID):
        raise ValueError("actor_user_id is required for user-level path reports")

    # Aggregate reports are intentionally suppressed for small audiences.
    if user_id is None:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT COUNT(DISTINCT user_id)::bigint AS users
                   FROM analytics_events
                   WHERE user_id IS NOT NULL AND session_id IS NOT NULL
                     AND event_name='page_view'
                     AND occurred_at >= now()-(%s * interval '1 day')""",
                (days,),
            )
            active_users = cur.fetchone()["users"]
        if active_users < MIN_ANALYTICS_COHORT:
            return {
                "suppressed": True,
                "minimum_cohort": MIN_ANALYTICS_COHORT,
                "paths": [],
            }

    user_filter = " AND e.user_id=%s" if user_id is not None else ""
    params = [days]
    if user_id is not None:
        params.append(user_id)
    params.extend([max_steps, min_repetitions])
    if user_id is None:
        params.append(MIN_ANALYTICS_COHORT)
    params.append(limit)

    having_user_clause = (
        " AND COUNT(DISTINCT user_id)>=%s" if user_id is None else ""
    )
    query = f"""
        WITH ordered_views AS (
            SELECT
                e.user_id,
                e.session_id,
                e.page_path,
                e.occurred_at,
                e.id,
                LEAD(e.page_path,1) OVER route_order AS next_1,
                LEAD(e.page_path,2) OVER route_order AS next_2,
                LEAD(e.page_path,3) OVER route_order AS next_3,
                LEAD(e.page_path,4) OVER route_order AS next_4
            FROM analytics_events e
            WHERE e.user_id IS NOT NULL
              AND e.session_id IS NOT NULL
              AND e.event_name='page_view'
              AND e.occurred_at >= now()-(%s * interval '1 day')
              {user_filter}
            WINDOW route_order AS (
                PARTITION BY e.user_id,e.session_id
                ORDER BY e.occurred_at,
                            CASE WHEN e.timestamp_validation_status='trusted' THEN e.client_instance_id END,
                            CASE WHEN e.timestamp_validation_status='trusted' THEN e.client_sequence END,
                            e.received_at,e.event_order,e.id
            )
        ),
        path_patterns AS (
            SELECT
                user_id,
                session_id,
                occurred_at AS started_at,
                pattern.path_length,
                pattern.path
            FROM ordered_views
            CROSS JOIN LATERAL (
                VALUES
                    (2,ARRAY[page_path,next_1]::text[]),
                    (3,ARRAY[page_path,next_1,next_2]::text[]),
                    (4,ARRAY[page_path,next_1,next_2,next_3]::text[]),
                    (5,ARRAY[page_path,next_1,next_2,next_3,next_4]::text[])
            ) AS pattern(path_length,path)
            WHERE pattern.path_length <= %s
              AND array_position(pattern.path,NULL) IS NULL
        )
        SELECT
            path_length,
            path,
            COUNT(*)::bigint AS repetitions,
            COUNT(DISTINCT session_id)::bigint AS sessions,
            COUNT(DISTINCT user_id)::bigint AS users,
            MAX(started_at) AS last_occurrence_at
        FROM path_patterns
        GROUP BY path_length,path
        HAVING COUNT(*) >= %s {having_user_clause}
        ORDER BY repetitions DESC,users DESC,sessions DESC,path_length DESC,path
        LIMIT %s
    """
    with conn.cursor() as cur:
        cur.execute(query, tuple(params))
        rows = cur.fetchall()

        if user_id is not None:
            cur.execute(
                """INSERT INTO analytics_audit_logs
                   (actor_user_id,action,target_type,target_id)
                   VALUES (%s,'analytics.user_paths.read','user',%s)""",
                (actor_user_id, str(user_id)),
            )

    return {
        "suppressed": False,
        "minimum_cohort": MIN_ANALYTICS_COHORT if user_id is None else None,
        "paths": rows,
    }
