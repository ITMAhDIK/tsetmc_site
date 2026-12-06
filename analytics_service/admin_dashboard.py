"""Privacy-first aggregate reporting over accepted Phase 6 Feature Store outputs.

This module deliberately does not read raw events or rebuild Phase 3-5 evidence.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
import re
from decimal import Decimal
from typing import Any

from analytics_service.feature_store.registry import FEATURE_DEFINITIONS, list_definitions
from analytics_service.semantic_registry import PAGE_KEYS, TAB_KEYS_BY_PAGE, PANEL_KEYS_BY_PAGE, TARGET_IDS

MIN_COHORT = 5
PERIOD_DAYS = {"7d": 7, "30d": 30, "90d": 90}
QUERY_WINDOW_TTL_HOURS = 24
DASHBOARD_PERMISSION = "analytics.read"
ADMIN_ROLES = frozenset({"admin", "superadmin"})

SESSION_METRICS = (
    "session_navigation_count",
    "session_navigation_path_length",
    "session_navigation_transition_count",
    "session_unique_page_count",
    "session_unique_tab_count",
    "session_unique_panel_count",
    "session_feature_view_count",
    "session_feature_interaction_count",
    "session_repeated_click_burst_count",
    "session_friction_occurrence_count",
    "session_unique_friction_target_count",
    "session_active_duration_seconds",
    "session_confirmed_loop_count",
    "session_loop_candidate_count",
    "session_loop_occurrence_count",
    "session_unique_loop_pattern_count",
    "session_loop_duration_seconds",
    "session_repeated_navigation_pattern_count",
)

UNAVAILABLE_METRICS = {
    "session_active_duration_seconds": "timeline_projection_does_not_retain_active_duration",
    "session_confirmed_loop_count": "phase4_acceptance_blocked",
    "session_loop_candidate_count": "phase4_acceptance_blocked",
    "session_loop_occurrence_count": "phase4_acceptance_blocked",
    "session_unique_loop_pattern_count": "phase4_acceptance_blocked",
    "session_loop_duration_seconds": "phase4_acceptance_blocked",
    "session_repeated_navigation_pattern_count": "phase4_acceptance_blocked",
}

DIMENSIONS = {
    "page": ("page_feature_view_count", tuple(sorted(PAGE_KEYS))),
    "tab": ("tab_view_count", tuple(sorted({v for values in TAB_KEYS_BY_PAGE.values() for v in values}))),
    "panel": ("panel_view_count", tuple(sorted({v for values in PANEL_KEYS_BY_PAGE.values() for v in values}))),
    "target": ("target_repeated_click_burst_count", tuple(sorted(TARGET_IDS))),
}


class DashboardAuthorizationError(ValueError):
    pass


class DashboardWindowSuppressed(ValueError):
    pass


def require_dashboard_admin(principal: dict, *, now: datetime | None = None) -> None:
    """Require aggregate analytics permission, an admin role and recent privileged MFA."""
    if not isinstance(principal, dict):
        raise DashboardAuthorizationError("permission_denied")
    permissions = principal.get("permissions")
    roles = principal.get("roles")
    if (not isinstance(permissions, list) or DASHBOARD_PERMISSION not in permissions
            or not isinstance(roles, list) or not ADMIN_ROLES.intersection(roles)):
        raise DashboardAuthorizationError("permission_denied")
    if principal.get("mfa_enabled") is not True:
        raise DashboardAuthorizationError("recent_mfa_required")
    verified = principal.get("mfa_verified_at")
    try:
        if isinstance(verified, datetime):
            verified_at = verified
        elif isinstance(verified, str):
            verified_at = datetime.fromisoformat(verified.replace("Z", "+00:00"))
        else:
            raise ValueError("missing MFA timestamp")
        if verified_at.tzinfo is None or verified_at.utcoffset() is None:
            raise ValueError("naive MFA timestamp")
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("naive current timestamp")
        age = current.astimezone(timezone.utc) - verified_at.astimezone(timezone.utc)
        if age < timedelta(seconds=-120) or age > timedelta(minutes=15):
            raise ValueError("MFA timestamp is not recent")
    except (TypeError, ValueError, OverflowError):
        raise DashboardAuthorizationError("recent_mfa_required") from None


def period_bounds(period: str, *, now: datetime | None = None) -> tuple[datetime, datetime]:
    """Resolve a bounded, UTC calendar-day period; arbitrary custom ranges are not accepted."""
    if period not in PERIOD_DAYS:
        raise ValueError("unsupported_reporting_period")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("timezone_aware_time_required")
    end_day = current.astimezone(timezone.utc).date() + timedelta(days=1)
    start_day = end_day - timedelta(days=PERIOD_DAYS[period])
    return (
        datetime.combine(start_day, time.min, tzinfo=timezone.utc),
        datetime.combine(end_day, time.min, tzinfo=timezone.utc),
    )


def period_metadata(start: datetime, end: datetime, *, period: str) -> dict:
    return {
        "preset": period,
        "start": start.isoformat(),
        "end_exclusive": end.isoformat(),
        "timezone": "UTC",
    }


def register_dashboard_query(conn, *, actor_id, start: datetime, end: datetime,
                             section: str, request_id: str | None = None) -> bool:
    """Audit the aggregate query and block overlapping reporting windows for 24 hours.

    All dashboard sections for the same window are allowed. A different overlapping
    window is denied globally, preventing cross-window differencing by multiple admins.
    """
    window_key = f"{start.date().isoformat()}|{end.date().isoformat()}"
    safe_request_id = request_id if isinstance(request_id, str) and re.fullmatch(r"[A-Za-z0-9._:-]{1,80}", request_id) else None
    with conn.transaction():
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            ("tloomberg:admin-analytics-dashboard-window",),
        )
        overlap = conn.execute(
            """SELECT EXISTS(
                 SELECT 1 FROM analytics_audit_logs
                  WHERE target_type='admin_analytics_window'
                    AND created_at >= now() - (%s * interval '1 hour')
                    AND target_id <> %s
                    AND target_id ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[|][0-9]{4}-[0-9]{2}-[0-9]{2}$'
                    AND split_part(target_id,'|',1)::date < %s::date
                    AND split_part(target_id,'|',2)::date > %s::date
             ) AS blocked""",
            (QUERY_WINDOW_TTL_HOURS, window_key, end.date(), start.date()),
        ).fetchone()["blocked"]
        if overlap:
            conn.execute(
                """INSERT INTO analytics_audit_logs
                   (actor_user_id,action,target_type,target_id,request_id)
                   VALUES (%s,'analytics.dashboard.suppressed','admin_analytics_suppression',
                           'overlapping_reporting_window',%s)""",
                (actor_id, safe_request_id),
            )
            return False
        conn.execute(
            """INSERT INTO analytics_audit_logs
               (actor_user_id,action,target_type,target_id,request_id)
               VALUES (%s,%s,'admin_analytics_window',%s,%s)""",
            (actor_id, f"analytics.dashboard.{section}", window_key, safe_request_id),
        )
    return True



def record_dashboard_denial(conn, *, actor_id=None, reason: str, request_id: str | None = None) -> None:
    """Append a minimal audit record for authorization or recent-MFA denial."""
    safe_request_id = request_id if isinstance(request_id, str) and re.fullmatch(r"[A-Za-z0-9._:-]{1,80}", request_id) else None
    safe_reason = reason if reason in {"permission_denied", "recent_mfa_required"} else "authorization_denied"
    with conn.transaction():
        conn.execute(
            """INSERT INTO analytics_audit_logs
               (actor_user_id,action,target_type,target_id,request_id)
               VALUES (%s,'analytics.dashboard.authorization_denied',
                       'admin_analytics_authorization',%s,%s)""",
            (actor_id, safe_reason, safe_request_id),
        )


def _number(value):
    if value is None:
        return None
    number = Decimal(value)
    if number == number.to_integral_value():
        return int(number)
    return float(number)


def _current_materializations_cte():
    return """WITH current_materializations AS (
        SELECT DISTINCT ON (m.analytics_session_id,m.entity_scope,m.entity_id)
               m.id,m.owner_user_id,m.analytics_session_id,m.entity_scope,m.entity_id,
               m.observation_window_start,m.observation_window_end,m.source_generations,
               m.published_at,m.data_quality
          FROM analytics_feature_materializations m
         WHERE m.entity_scope=%s
           AND m.publication_status='published'
           AND m.freshness_status='fresh'
           AND m.valid_to IS NULL
           AND m.observation_window_end >= %s
           AND m.observation_window_end < %s
         ORDER BY m.analytics_session_id,m.entity_scope,m.entity_id,
                  m.materialization_version DESC,m.published_at DESC,m.id DESC
    )"""


def aggregate_feature_values(conn, *, scope: str, feature_keys: tuple[str, ...],
                             start: datetime, end: datetime, group_by_entity: bool = False) -> dict:
    if scope not in {"session", "page", "tab", "panel", "target"}:
        raise ValueError("unsupported_feature_scope")
    if not feature_keys:
        return {}
    group_expr = ", split_part(m.entity_id,':',2) AS semantic_key" if group_by_entity else ""
    group_by = "GROUP BY v.feature_key,split_part(m.entity_id,':',2)" if group_by_entity else "GROUP BY v.feature_key"
    sql = _current_materializations_cte() + f"""
        SELECT v.feature_key{group_expr},
               COUNT(DISTINCT m.owner_user_id) FILTER (
                   WHERE v.availability_status='available' AND v.value IS NOT NULL
               )::bigint AS eligible_users,
               COUNT(DISTINCT m.analytics_session_id) FILTER (
                   WHERE v.availability_status='available' AND v.value IS NOT NULL
               )::bigint AS eligible_sessions,
               SUM(CASE WHEN v.availability_status='available' AND v.value IS NOT NULL
                        THEN (v.value #>> '{{}}')::numeric ELSE 0 END) AS total_value,
               AVG(CASE WHEN v.availability_status='available' AND v.value IS NOT NULL
                        THEN (v.value #>> '{{}}')::numeric END) AS average_value,
               COUNT(*) FILTER (WHERE v.quality->>'status'='partial')::bigint AS partial_values,
               COUNT(*) FILTER (WHERE v.availability_status<>'available')::bigint AS unavailable_values,
               (array_agg(v.reason_code) FILTER (WHERE v.availability_status<>'available'))[1] AS unavailable_reason,
               MAX(m.published_at) AS latest_published_at,
               MAX((m.source_generations->>'phase3_timeline')::bigint) AS max_timeline_generation,
               MAX((m.source_generations->>'phase5_friction')::bigint) AS max_friction_generation
          FROM current_materializations m
          JOIN analytics_feature_values v ON v.materialization_id=m.id
         WHERE v.feature_key = ANY(%s)
         {group_by}
    """
    rows = conn.execute(sql, (scope, start, end, list(feature_keys))).fetchall()
    result = {}
    for row in rows:
        key = row["feature_key"]
        if group_by_entity:
            key = (key, row["semantic_key"])
        result[key] = dict(row)
    return result


def present_metric(row: dict | None, *, feature_key: str, value_kind: str = "total") -> dict:
    definition = FEATURE_DEFINITIONS.get(feature_key)
    if definition is None:
        return {"value": None, "availability_status": "unavailable", "reason_code": "definition_missing"}
    if row is None:
        if feature_key in UNAVAILABLE_METRICS:
            return {"value": None, "availability_status": "unavailable",
                    "reason_code": UNAVAILABLE_METRICS[feature_key],
                    "definition_version": definition.definition_version}
        return {"value": None, "availability_status": "no_data", "reason_code": "no_published_materialization",
                "definition_version": definition.definition_version}
    eligible_users = int(row.get("eligible_users") or 0)
    if eligible_users == 0 and int(row.get("unavailable_values") or 0) > 0:
        return {"value": None, "availability_status": "unavailable",
                "reason_code": row.get("unavailable_reason") or "source_feature_unavailable",
                "definition_version": definition.definition_version}
    if eligible_users < MIN_COHORT:
        return {"value": None, "availability_status": "suppressed",
                "reason_code": "minimum_distinct_user_cohort_not_met",
                "minimum_cohort": MIN_COHORT, "definition_version": definition.definition_version}
    source_value = row.get("average_value") if value_kind == "average" else row.get("total_value")
    return {
        "value": _number(source_value),
        "availability_status": "available",
        "reason_code": None,
        "distinct_users": eligible_users,
        "observed_sessions": int(row.get("eligible_sessions") or 0),
        "quality_status": "partial" if int(row.get("partial_values") or 0) or int(row.get("unavailable_values") or 0) else "valid",
        "partial_materializations": int(row.get("partial_values") or 0),
        "definition_version": definition.definition_version,
        "algorithm_version": definition.algorithm_version,
        "latest_published_at": row["latest_published_at"].isoformat() if row.get("latest_published_at") else None,
        "source_generation": {
            "phase3_timeline_max": row.get("max_timeline_generation"),
            "phase5_friction_max": row.get("max_friction_generation"),
        },
    }


def _base_population(conn, *, start: datetime, end: datetime) -> dict:
    rows = conn.execute(
        """SELECT COUNT(DISTINCT analytics_session_id)::bigint AS sessions,
                  COUNT(DISTINCT owner_user_id)::bigint AS users,
                  MAX(published_at) AS latest_published_at,
                  MAX(observation_window_end) AS data_as_of,
                  MAX((source_generations->>'phase3_timeline')::bigint) AS max_timeline_generation,
                  MAX((source_generations->>'phase5_friction')::bigint) AS max_friction_generation
           FROM analytics_feature_materializations
          WHERE entity_scope='session' AND publication_status='published'
            AND freshness_status='fresh' AND valid_to IS NULL
            AND observation_window_end >= %s AND observation_window_end < %s""",
        (start, end),
    ).fetchone()
    return dict(rows)


def _population_metric(population: dict) -> dict:
    users = int(population.get("users") or 0)
    if users == 0:
        return {"value": None, "availability_status": "no_data", "reason_code": "no_published_sessions"}
    if users < MIN_COHORT:
        return {"value": None, "availability_status": "suppressed",
                "reason_code": "minimum_distinct_user_cohort_not_met", "minimum_cohort": MIN_COHORT}
    return {"value": int(population["sessions"]), "availability_status": "available",
            "distinct_users": users, "definition": "count distinct published, fresh session materializations"}


def _response_metadata(conn, *, start: datetime, end: datetime, period: str) -> dict:
    population = _base_population(conn, start=start, end=end)
    data_as_of = population.get("data_as_of")
    latest = population.get("latest_published_at")
    freshness = "unknown" if data_as_of is None else "source_materializations_fresh"
    return {
        "reporting_period": period_metadata(start, end, period=period),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_as_of": data_as_of.isoformat() if data_as_of else None,
        "latest_materialization_published_at": latest.isoformat() if latest else None,
        "freshness_status": freshness,
        "availability_status": "available" if data_as_of else "no_data",
        "coverage_status": "partial_or_unknown",
        "suppression_status": "server_side_k_5",
        "feature_definition_version": 1,
        "source_generation": {
            "phase3_timeline_max": population.get("max_timeline_generation"),
            "phase5_friction_max": population.get("max_friction_generation"),
        },
    }


def _session_metrics(conn, *, start, end, keys):
    return aggregate_feature_values(conn, scope="session", feature_keys=tuple(keys), start=start, end=end)


def build_overview(conn, *, start, end, period):
    population = _base_population(conn, start=start, end=end)
    values = _session_metrics(conn, start=start, end=end, keys=SESSION_METRICS)
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "metrics": {
            "observed_sessions": _population_metric(population),
            "navigation_events": present_metric(values.get("session_navigation_count"), feature_key="session_navigation_count"),
            "observed_navigation_steps": present_metric(values.get("session_navigation_path_length"), feature_key="session_navigation_path_length"),
            "navigation_transitions": present_metric(values.get("session_navigation_transition_count"), feature_key="session_navigation_transition_count"),
            "feature_view_events": present_metric(values.get("session_feature_view_count"), feature_key="session_feature_view_count"),
            "meaningful_interaction_events": present_metric(values.get("session_feature_interaction_count"), feature_key="session_feature_interaction_count"),
            "repeated_click_candidates": present_metric(values.get("session_repeated_click_burst_count"), feature_key="session_repeated_click_burst_count"),
            "active_duration_seconds": present_metric(values.get("session_active_duration_seconds"), feature_key="session_active_duration_seconds"),
            "confirmed_loop_count": present_metric(values.get("session_confirmed_loop_count"), feature_key="session_confirmed_loop_count"),
        },
    }


def _daily_series(conn, *, start, end):
    """Count sessions by observed session-start day, not event-time activity."""
    rows = conn.execute(
        """WITH current_materializations AS (
             SELECT DISTINCT ON (m.analytics_session_id,m.entity_scope,m.entity_id)
                    m.id,m.owner_user_id,m.analytics_session_id,m.observation_window_start
               FROM analytics_feature_materializations m
              WHERE m.entity_scope='session'
                AND m.publication_status='published'
                AND m.freshness_status='fresh'
                AND m.valid_to IS NULL
                AND m.observation_window_start >= %s
                AND m.observation_window_start < %s
              ORDER BY m.analytics_session_id,m.entity_scope,m.entity_id,
                       m.materialization_version DESC,m.published_at DESC,m.id DESC
           )
           SELECT (observation_window_start AT TIME ZONE 'UTC')::date AS day,
                  COUNT(DISTINCT owner_user_id)::bigint AS users,
                  COUNT(DISTINCT analytics_session_id)::bigint AS sessions
             FROM current_materializations
            GROUP BY day ORDER BY day""",
        (start, end),
    ).fetchall()
    by_day = {row["day"]: row for row in rows}
    result = []
    cursor = start.date()
    while cursor < end.date():
        row = by_day.get(cursor)
        users = int(row["users"]) if row else 0
        if row is None:
            result.append({"date": cursor.isoformat(), "value": None, "availability_status": "no_data"})
        elif users < MIN_COHORT:
            result.append({"date": cursor.isoformat(), "value": None, "availability_status": "suppressed",
                           "reason_code": "minimum_distinct_user_cohort_not_met"})
        else:
            result.append({
                "date": cursor.isoformat(),
                "value": int(row["sessions"]),
                "availability_status": "available",
                "distinct_users": users,
            })
        cursor += timedelta(days=1)
    return result


def apply_complementary_suppression(items: list[dict], *, value_key: str = "value") -> list[dict]:
    """Hide one additional visible cell when exactly one cell is suppressed.

    This prevents a displayed total elsewhere in the dashboard from trivially
    revealing the sole suppressed category/day by subtraction.
    """
    result = [dict(item) for item in items]
    suppressed = [i for i, item in enumerate(result)
                  if item.get("availability_status") == "suppressed"]
    visible = [i for i, item in enumerate(result)
               if item.get("availability_status") == "available" and item.get(value_key) is not None]
    if len(suppressed) == 1 and visible:
        index = min(visible, key=lambda i: result[i].get(value_key))
        result[index][value_key] = None
        result[index]["availability_status"] = "suppressed"
        result[index]["reason_code"] = "complementary_suppression"
        for key in ("distinct_users", "observed_sessions", "quality_status",
                    "partial_materializations", "latest_published_at", "source_generation"):
            result[index].pop(key, None)
    return result


def build_engagement(conn, *, start, end, period):
    values = _session_metrics(conn, start=start, end=end, keys=SESSION_METRICS)
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "metrics": {
            "interaction_events": present_metric(values.get("session_feature_interaction_count"), feature_key="session_feature_interaction_count"),
            "navigation_path_steps": present_metric(values.get("session_navigation_path_length"), feature_key="session_navigation_path_length"),
            "navigation_transitions": present_metric(values.get("session_navigation_transition_count"), feature_key="session_navigation_transition_count"),
            "active_duration_seconds": present_metric(values.get("session_active_duration_seconds"), feature_key="session_active_duration_seconds"),
        },
        "daily_sessions": apply_complementary_suppression(_daily_series(conn, start=start, end=end)),
    }


def _dimension_items(conn, *, scope, start, end):
    feature_key, allowed_ids = DIMENSIONS[scope]
    rows = aggregate_feature_values(conn, scope=scope, feature_keys=(feature_key,),
                                    start=start, end=end, group_by_entity=True)
    items = []
    for semantic_id in allowed_ids:
        row = rows.get((feature_key, semantic_id))
        metric = present_metric(row, feature_key=feature_key)
        items.append({"semantic_id": semantic_id, **metric})
    return items


def build_features(conn, *, start, end, period):
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "interpretation": "Observed views of registered pages, tabs and panels; views do not prove feature use or task completion.",
        "pages": apply_complementary_suppression(_dimension_items(conn, scope="page", start=start, end=end)),
        "tabs": apply_complementary_suppression(_dimension_items(conn, scope="tab", start=start, end=end)),
        "panels": apply_complementary_suppression(_dimension_items(conn, scope="panel", start=start, end=end)),
    }


def build_navigation(conn, *, start, end, period):
    values = _session_metrics(conn, start=start, end=end, keys=SESSION_METRICS)
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "metrics": {
            key: present_metric(values.get(key), feature_key=key)
            for key in ("session_navigation_count", "session_navigation_path_length",
                        "session_navigation_transition_count", "session_unique_page_count",
                        "session_unique_tab_count", "session_unique_panel_count")
        },
        "registered_page_views": apply_complementary_suppression(_dimension_items(conn, scope="page", start=start, end=end)),
        "registered_tab_views": apply_complementary_suppression(_dimension_items(conn, scope="tab", start=start, end=end)),
        "registered_panel_views": apply_complementary_suppression(_dimension_items(conn, scope="panel", start=start, end=end)),
        "loop_evidence": present_metric(values.get("session_confirmed_loop_count"), feature_key="session_confirmed_loop_count"),
    }


def build_friction(conn, *, start, end, period):
    values = _session_metrics(conn, start=start, end=end, keys=SESSION_METRICS)
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "classification": "candidate_only",
        "interpretation": "Repeated-click bursts are low-severity candidates, not confirmed failures or evidence of emotion.",
        "metrics": {
            "candidate_findings": present_metric(values.get("session_repeated_click_burst_count"), feature_key="session_repeated_click_burst_count"),
            "candidate_click_occurrences": present_metric(values.get("session_friction_occurrence_count"), feature_key="session_friction_occurrence_count"),
            "candidate_targets_per_session": present_metric(values.get("session_unique_friction_target_count"), feature_key="session_unique_friction_target_count"),
        },
        "targets": apply_complementary_suppression(_dimension_items(conn, scope="target", start=start, end=end)),
    }


def build_data_quality(conn, *, start, end, period):
    session_jobs = conn.execute(
        """SELECT COUNT(*) FILTER (WHERE status='pending')::bigint AS pending,
                  COUNT(*) FILTER (WHERE status='running')::bigint AS running,
                  COUNT(*) FILTER (WHERE status='failed')::bigint AS failed,
                  COUNT(*) FILTER (WHERE status='running' AND lease_expires_at<now())::bigint AS expired_leases
           FROM analytics_feature_jobs"""
    ).fetchone()
    user_jobs = conn.execute(
        """SELECT COUNT(*) FILTER (WHERE status='pending')::bigint AS pending,
                  COUNT(*) FILTER (WHERE status='running')::bigint AS running,
                  COUNT(*) FILTER (WHERE status='failed')::bigint AS failed,
                  COUNT(*) FILTER (WHERE status='running' AND lease_expires_at<now())::bigint AS expired_leases
           FROM analytics_user_feature_jobs"""
    ).fetchone()
    stale = conn.execute(
        """SELECT COUNT(*)::bigint AS count FROM analytics_feature_materializations
           WHERE publication_status='published' AND freshness_status IN ('stale','invalidated')"""
    ).fetchone()["count"]
    population = _base_population(conn, start=start, end=end)
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "session_feature_jobs": dict(session_jobs),
        "user_rollup_jobs": dict(user_jobs),
        "stale_or_invalidated_materializations": int(stale),
        "published_session_materializations_in_period": _population_metric(population),
        "limitations": [
            "User rollups are consented-lifetime values and are not used as date-filtered metrics.",
            "Live production Prometheus scraping and alert delivery have not been verified.",
            "Operational counts describe the Analytics worker queues, not end-to-end raw-event throughput.",
        ],
    }


def build_metadata(conn, *, start, end, period):
    definitions = list_definitions()
    items = []
    for item in definitions:
        key = item["feature_key"]
        items.append({
            **item,
            "dashboard_support": (
                "unavailable" if key in UNAVAILABLE_METRICS else
                "supported" if key in SESSION_METRICS or key in {
                    "page_feature_view_count", "tab_view_count", "panel_view_count",
                    "target_repeated_click_burst_count",
                } else "not_used_by_phase7"
            ),
            "dashboard_reason": UNAVAILABLE_METRICS.get(key),
        })
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "minimum_cohort": MIN_COHORT,
        "supported_periods": [{"key": key, "days": days} for key, days in PERIOD_DAYS.items()],
        "features": items,
    }


                    AND split_part(target_id,'|',1)::date < %s::date
                    AND split_part(target_id,'|',2)::date > %s::date
             ) AS blocked""",
            (QUERY_WINDOW_TTL_HOURS, window_key, end.date(), start.date()),
        ).fetchone()["blocked"]
        if overlap:
            conn.execute(
                """INSERT INTO analytics_audit_logs
                   (actor_user_id,action,target_type,target_id,request_id)
                   VALUES (%s,'analytics.dashboard.suppressed','admin_analytics_suppression',
                           'overlapping_reporting_window',%s)""",
                (actor_id, safe_request_id),
            )
            return False
        conn.execute(
            """INSERT INTO analytics_audit_logs
               (actor_user_id,action,target_type,target_id,request_id)
               VALUES (%s,%s,'admin_analytics_window',%s,%s)""",
            (actor_id, f"analytics.dashboard.{section}", window_key, safe_request_id),
        )
    return True



def record_dashboard_denial(conn, *, actor_id=None, reason: str, request_id: str | None = None) -> None:
    """Append a minimal audit record for authorization or recent-MFA denial."""
    safe_request_id = request_id if isinstance(request_id, str) and re.fullmatch(r"[A-Za-z0-9._:-]{1,80}", request_id) else None
    safe_reason = reason if reason in {"permission_denied", "recent_mfa_required"} else "authorization_denied"
    with conn.transaction():
        conn.execute(
            """INSERT INTO analytics_audit_logs
               (actor_user_id,action,target_type,target_id,request_id)
               VALUES (%s,'analytics.dashboard.authorization_denied',
                       'admin_analytics_authorization',%s,%s)""",
            (actor_id, safe_reason, safe_request_id),
        )


def _number(value):
    if value is None:
        return None
    number = Decimal(value)
    if number == number.to_integral_value():
        return int(number)
    return float(number)


def _current_materializations_cte():
    return """WITH current_materializations AS (
        SELECT DISTINCT ON (m.analytics_session_id,m.entity_scope,m.entity_id)
               m.id,m.owner_user_id,m.analytics_session_id,m.entity_scope,m.entity_id,
               m.observation_window_start,m.observation_window_end,m.source_generations,
               m.published_at,m.data_quality
          FROM analytics_feature_materializations m
         WHERE m.entity_scope=%s
           AND m.publication_status='published'
           AND m.freshness_status='fresh'
           AND m.valid_to IS NULL
           AND m.observation_window_end >= %s
           AND m.observation_window_end < %s
         ORDER BY m.analytics_session_id,m.entity_scope,m.entity_id,
                  m.materialization_version DESC,m.published_at DESC,m.id DESC
    )"""


def aggregate_feature_values(conn, *, scope: str, feature_keys: tuple[str, ...],
                             start: datetime, end: datetime, group_by_entity: bool = False) -> dict:
    if scope not in {"session", "page", "tab", "panel", "target"}:
        raise ValueError("unsupported_feature_scope")
    if not feature_keys:
        return {}
    group_expr = ", split_part(m.entity_id,':',2) AS semantic_key" if group_by_entity else ""
    group_by = "GROUP BY v.feature_key,split_part(m.entity_id,':',2)" if group_by_entity else "GROUP BY v.feature_key"
    sql = _current_materializations_cte() + f"""
        SELECT v.feature_key{group_expr},
               COUNT(DISTINCT m.owner_user_id) FILTER (
                   WHERE v.availability_status='available' AND v.value IS NOT NULL
               )::bigint AS eligible_users,
               COUNT(DISTINCT m.analytics_session_id) FILTER (
                   WHERE v.availability_status='available' AND v.value IS NOT NULL
               )::bigint AS eligible_sessions,
               SUM(CASE WHEN v.availability_status='available' AND v.value IS NOT NULL
                        THEN (v.value #>> '{{}}')::numeric ELSE 0 END) AS total_value,
               AVG(CASE WHEN v.availability_status='available' AND v.value IS NOT NULL
                        THEN (v.value #>> '{{}}')::numeric END) AS average_value,
               COUNT(*) FILTER (WHERE v.quality->>'status'='partial')::bigint AS partial_values,
               COUNT(*) FILTER (WHERE v.availability_status<>'available')::bigint AS unavailable_values,
               (array_agg(v.reason_code) FILTER (WHERE v.availability_status<>'available'))[1] AS unavailable_reason,
               MAX(m.published_at) AS latest_published_at,
               MAX((m.source_generations->>'phase3_timeline')::bigint) AS max_timeline_generation,
               MAX((m.source_generations->>'phase5_friction')::bigint) AS max_friction_generation
          FROM current_materializations m
          JOIN analytics_feature_values v ON v.materialization_id=m.id
         WHERE v.feature_key = ANY(%s)
         {group_by}
    """
    rows = conn.execute(sql, (scope, start, end, list(feature_keys))).fetchall()
    result = {}
    for row in rows:
        key = row["feature_key"]
        if group_by_entity:
            key = (key, row["semantic_key"])
        result[key] = dict(row)
    return result


def present_metric(row: dict | None, *, feature_key: str, value_kind: str = "total") -> dict:
    definition = FEATURE_DEFINITIONS.get(feature_key)
    if definition is None:
        return {"value": None, "availability_status": "unavailable", "reason_code": "definition_missing"}
    if row is None:
        if feature_key in UNAVAILABLE_METRICS:
            return {"value": None, "availability_status": "unavailable",
                    "reason_code": UNAVAILABLE_METRICS[feature_key],
                    "definition_version": definition.definition_version}
        return {"value": None, "availability_status": "no_data", "reason_code": "no_published_materialization",
                "definition_version": definition.definition_version}
    eligible_users = int(row.get("eligible_users") or 0)
    if eligible_users == 0 and int(row.get("unavailable_values") or 0) > 0:
        return {"value": None, "availability_status": "unavailable",
                "reason_code": row.get("unavailable_reason") or "source_feature_unavailable",
                "definition_version": definition.definition_version}
    if eligible_users < MIN_COHORT:
        return {"value": None, "availability_status": "suppressed",
                "reason_code": "minimum_distinct_user_cohort_not_met",
                "minimum_cohort": MIN_COHORT, "definition_version": definition.definition_version}
    source_value = row.get("average_value") if value_kind == "average" else row.get("total_value")
    return {
        "value": _number(source_value),
        "availability_status": "available",
        "reason_code": None,
        "distinct_users": eligible_users,
        "observed_sessions": int(row.get("eligible_sessions") or 0),
        "quality_status": "partial" if int(row.get("partial_values") or 0) or int(row.get("unavailable_values") or 0) else "valid",
        "partial_materializations": int(row.get("partial_values") or 0),
        "definition_version": definition.definition_version,
        "algorithm_version": definition.algorithm_version,
        "latest_published_at": row["latest_published_at"].isoformat() if row.get("latest_published_at") else None,
        "source_generation": {
            "phase3_timeline_max": row.get("max_timeline_generation"),
            "phase5_friction_max": row.get("max_friction_generation"),
        },
    }


def _base_population(conn, *, start: datetime, end: datetime) -> dict:
    rows = conn.execute(
        """SELECT COUNT(DISTINCT analytics_session_id)::bigint AS sessions,
                  COUNT(DISTINCT owner_user_id)::bigint AS users,
                  MAX(published_at) AS latest_published_at,
                  MAX(observation_window_end) AS data_as_of,
                  MAX((source_generations->>'phase3_timeline')::bigint) AS max_timeline_generation,
                  MAX((source_generations->>'phase5_friction')::bigint) AS max_friction_generation
           FROM analytics_feature_materializations
          WHERE entity_scope='session' AND publication_status='published'
            AND freshness_status='fresh' AND valid_to IS NULL
            AND observation_window_end >= %s AND observation_window_end < %s""",
        (start, end),
    ).fetchone()
    return dict(rows)


def _population_metric(population: dict) -> dict:
    users = int(population.get("users") or 0)
    if users == 0:
        return {"value": None, "availability_status": "no_data", "reason_code": "no_published_sessions"}
    if users < MIN_COHORT:
        return {"value": None, "availability_status": "suppressed",
                "reason_code": "minimum_distinct_user_cohort_not_met", "minimum_cohort": MIN_COHORT}
    return {"value": int(population["sessions"]), "availability_status": "available",
            "distinct_users": users, "definition": "count distinct published, fresh session materializations"}


def _response_metadata(conn, *, start: datetime, end: datetime, period: str) -> dict:
    population = _base_population(conn, start=start, end=end)
    data_as_of = population.get("data_as_of")
    latest = population.get("latest_published_at")
    freshness = "unknown" if data_as_of is None else "source_materializations_fresh"
    return {
        "reporting_period": period_metadata(start, end, period=period),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_as_of": data_as_of.isoformat() if data_as_of else None,
        "latest_materialization_published_at": latest.isoformat() if latest else None,
        "freshness_status": freshness,
        "availability_status": "available" if data_as_of else "no_data",
        "coverage_status": "partial_or_unknown",
        "suppression_status": "server_side_k_5",
        "feature_definition_version": 1,
        "source_generation": {
            "phase3_timeline_max": population.get("max_timeline_generation"),
            "phase5_friction_max": population.get("max_friction_generation"),
        },
    }


def _session_metrics(conn, *, start, end, keys):
    return aggregate_feature_values(conn, scope="session", feature_keys=tuple(keys), start=start, end=end)


def build_overview(conn, *, start, end, period):
    population = _base_population(conn, start=start, end=end)
    values = _session_metrics(conn, start=start, end=end, keys=SESSION_METRICS)
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "metrics": {
            "observed_sessions": _population_metric(population),
            "navigation_events": present_metric(values.get("session_navigation_count"), feature_key="session_navigation_count"),
            "observed_navigation_steps": present_metric(values.get("session_navigation_path_length"), feature_key="session_navigation_path_length"),
            "navigation_transitions": present_metric(values.get("session_navigation_transition_count"), feature_key="session_navigation_transition_count"),
            "feature_view_events": present_metric(values.get("session_feature_view_count"), feature_key="session_feature_view_count"),
            "meaningful_interaction_events": present_metric(values.get("session_feature_interaction_count"), feature_key="session_feature_interaction_count"),
            "repeated_click_candidates": present_metric(values.get("session_repeated_click_burst_count"), feature_key="session_repeated_click_burst_count"),
            "active_duration_seconds": present_metric(values.get("session_active_duration_seconds"), feature_key="session_active_duration_seconds"),
            "confirmed_loop_count": present_metric(values.get("session_confirmed_loop_count"), feature_key="session_confirmed_loop_count"),
        },
    }


def _daily_series(conn, *, start, end):
    """Count sessions by observed session-start day, not event-time activity."""
    rows = conn.execute(
        """WITH current_materializations AS (
             SELECT DISTINCT ON (m.analytics_session_id,m.entity_scope,m.entity_id)
                    m.id,m.owner_user_id,m.analytics_session_id,m.observation_window_start
               FROM analytics_feature_materializations m
              WHERE m.entity_scope='session'
                AND m.publication_status='published'
                AND m.freshness_status='fresh'
                AND m.valid_to IS NULL
                AND m.observation_window_start >= %s
                AND m.observation_window_start < %s
              ORDER BY m.analytics_session_id,m.entity_scope,m.entity_id,
                       m.materialization_version DESC,m.published_at DESC,m.id DESC
           )
           SELECT (observation_window_start AT TIME ZONE 'UTC')::date AS day,
                  COUNT(DISTINCT owner_user_id)::bigint AS users,
                  COUNT(DISTINCT analytics_session_id)::bigint AS sessions
             FROM current_materializations
            GROUP BY day ORDER BY day""",
        (start, end),
    ).fetchall()
    by_day = {row["day"]: row for row in rows}
    result = []
    cursor = start.date()
    while cursor < end.date():
        row = by_day.get(cursor)
        users = int(row["users"]) if row else 0
        if row is None:
            result.append({"date": cursor.isoformat(), "value": None, "availability_status": "no_data"})
        elif users < MIN_COHORT:
            result.append({"date": cursor.isoformat(), "value": None, "availability_status": "suppressed",
                           "reason_code": "minimum_distinct_user_cohort_not_met"})
        else:
            result.append({
                "date": cursor.isoformat(),
                "value": int(row["sessions"]),
                "availability_status": "available",
                "distinct_users": users,
            })
        cursor += timedelta(days=1)
    return result


def apply_complementary_suppression(items: list[dict], *, value_key: str = "value") -> list[dict]:
    """Hide one additional visible cell when exactly one cell is suppressed.

    This prevents a displayed total elsewhere in the dashboard from trivially
    revealing the sole suppressed category/day by subtraction.
    """
    result = [dict(item) for item in items]
    suppressed = [i for i, item in enumerate(result)
                  if item.get("availability_status") == "suppressed"]
    visible = [i for i, item in enumerate(result)
               if item.get("availability_status") == "available" and item.get(value_key) is not None]
    if len(suppressed) == 1 and visible:
        index = min(visible, key=lambda i: result[i].get(value_key))
        result[index][value_key] = None
        result[index]["availability_status"] = "suppressed"
        result[index]["reason_code"] = "complementary_suppression"
        for key in ("distinct_users", "observed_sessions", "quality_status",
                    "partial_materializations", "latest_published_at", "source_generation"):
            result[index].pop(key, None)
    return result


def build_engagement(conn, *, start, end, period):
    values = _session_metrics(conn, start=start, end=end, keys=SESSION_METRICS)
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "metrics": {
            "interaction_events": present_metric(values.get("session_feature_interaction_count"), feature_key="session_feature_interaction_count"),
            "navigation_path_steps": present_metric(values.get("session_navigation_path_length"), feature_key="session_navigation_path_length"),
            "navigation_transitions": present_metric(values.get("session_navigation_transition_count"), feature_key="session_navigation_transition_count"),
            "active_duration_seconds": present_metric(values.get("session_active_duration_seconds"), feature_key="session_active_duration_seconds"),
        },
        "daily_sessions": apply_complementary_suppression(_daily_series(conn, start=start, end=end)),
    }


def _dimension_items(conn, *, scope, start, end):
    feature_key, allowed_ids = DIMENSIONS[scope]
    rows = aggregate_feature_values(conn, scope=scope, feature_keys=(feature_key,),
                                    start=start, end=end, group_by_entity=True)
    items = []
    for semantic_id in allowed_ids:
        row = rows.get((feature_key, semantic_id))
        metric = present_metric(row, feature_key=feature_key)
        items.append({"semantic_id": semantic_id, **metric})
    return items


def build_features(conn, *, start, end, period):
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "interpretation": "Observed views of registered pages, tabs and panels; views do not prove feature use or task completion.",
        "pages": apply_complementary_suppression(_dimension_items(conn, scope="page", start=start, end=end)),
        "tabs": apply_complementary_suppression(_dimension_items(conn, scope="tab", start=start, end=end)),
        "panels": apply_complementary_suppression(_dimension_items(conn, scope="panel", start=start, end=end)),
    }


def build_navigation(conn, *, start, end, period):
    values = _session_metrics(conn, start=start, end=end, keys=SESSION_METRICS)
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "metrics": {
            key: present_metric(values.get(key), feature_key=key)
            for key in ("session_navigation_count", "session_navigation_path_length",
                        "session_navigation_transition_count", "session_unique_page_count",
                        "session_unique_tab_count", "session_unique_panel_count")
        },
        "registered_page_views": apply_complementary_suppression(_dimension_items(conn, scope="page", start=start, end=end)),
        "registered_tab_views": apply_complementary_suppression(_dimension_items(conn, scope="tab", start=start, end=end)),
        "registered_panel_views": apply_complementary_suppression(_dimension_items(conn, scope="panel", start=start, end=end)),
        "loop_evidence": present_metric(values.get("session_confirmed_loop_count"), feature_key="session_confirmed_loop_count"),
    }


def build_friction(conn, *, start, end, period):
    values = _session_metrics(conn, start=start, end=end, keys=SESSION_METRICS)
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "classification": "candidate_only",
        "interpretation": "Repeated-click bursts are low-severity candidates, not confirmed failures or evidence of emotion.",
        "metrics": {
            "candidate_findings": present_metric(values.get("session_repeated_click_burst_count"), feature_key="session_repeated_click_burst_count"),
            "candidate_click_occurrences": present_metric(values.get("session_friction_occurrence_count"), feature_key="session_friction_occurrence_count"),
            "candidate_targets_per_session": present_metric(values.get("session_unique_friction_target_count"), feature_key="session_unique_friction_target_count"),
        },
        "targets": apply_complementary_suppression(_dimension_items(conn, scope="target", start=start, end=end)),
    }


def build_data_quality(conn, *, start, end, period):
    session_jobs = conn.execute(
        """SELECT COUNT(*) FILTER (WHERE status='pending')::bigint AS pending,
                  COUNT(*) FILTER (WHERE status='running')::bigint AS running,
                  COUNT(*) FILTER (WHERE status='failed')::bigint AS failed,
                  COUNT(*) FILTER (WHERE status='running' AND lease_expires_at<now())::bigint AS expired_leases
           FROM analytics_feature_jobs"""
    ).fetchone()
    user_jobs = conn.execute(
        """SELECT COUNT(*) FILTER (WHERE status='pending')::bigint AS pending,
                  COUNT(*) FILTER (WHERE status='running')::bigint AS running,
                  COUNT(*) FILTER (WHERE status='failed')::bigint AS failed,
                  COUNT(*) FILTER (WHERE status='running' AND lease_expires_at<now())::bigint AS expired_leases
           FROM analytics_user_feature_jobs"""
    ).fetchone()
    stale = conn.execute(
        """SELECT COUNT(*)::bigint AS count FROM analytics_feature_materializations
           WHERE publication_status='published' AND freshness_status IN ('stale','invalidated')"""
    ).fetchone()["count"]
    population = _base_population(conn, start=start, end=end)
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "session_feature_jobs": dict(session_jobs),
        "user_rollup_jobs": dict(user_jobs),
        "stale_or_invalidated_materializations": int(stale),
        "published_session_materializations_in_period": _population_metric(population),
        "limitations": [
            "User rollups are consented-lifetime values and are not used as date-filtered metrics.",
            "Live production Prometheus scraping and alert delivery have not been verified.",
            "Operational counts describe the Analytics worker queues, not end-to-end raw-event throughput.",
        ],
    }


def build_metadata(conn, *, start, end, period):
    definitions = list_definitions()
    items = []
    for item in definitions:
        key = item["feature_key"]
        items.append({
            **item,
            "dashboard_support": (
                "unavailable" if key in UNAVAILABLE_METRICS else
                "supported" if key in SESSION_METRICS or key in {
                    "page_feature_view_count", "tab_view_count", "panel_view_count",
                    "target_repeated_click_burst_count",
                } else "not_used_by_phase7",
            ),
            "dashboard_reason": UNAVAILABLE_METRICS.get(key),
        })
    return {
        "metadata": _response_metadata(conn, start=start, end=end, period=period),
        "minimum_cohort": MIN_COHORT,
        "supported_periods": [{"key": key, "days": days} for key, days in PERIOD_DAYS.items()],
        "features": items,
    }

