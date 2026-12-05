"""Phase 1 event-time validation and idempotent ingestion."""
from __future__ import annotations
import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from uuid import UUID
from analytics_service.service import AnalyticsRateLimited, events_per_minute_limit, validate_event

logger = logging.getLogger(__name__)

MAX_SEQUENCE = (1 << 63) - 1
RFC3339_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$"
)
V1_FIELDS = {"client_instance_id", "client_sequence", "client_occurred_at"}
SEMANTIC_FIELDS = {"page_key", "tab_key", "panel_key", "target_id", "scroll_container_id",
                   "navigation_id", "interaction_id", "metadata"}
LEGACY_FIELDS = {
    "client_event_id", "event_name", "page_path", "component_id", "element_role",
    "viewport_width", "viewport_height", "scroll_depth_pct", "active_duration_ms",
    "x_pct", "y_pct",
}
ALLOWED_FIELDS = LEGACY_FIELDS | V1_FIELDS | SEMANTIC_FIELDS | {"event_schema_version"}

class EventPayloadError(ValueError):
    """A single event is invalid; other events in the batch may still be accepted."""

def max_clock_skew_seconds() -> int:
    raw = os.getenv("ANALYTICS_MAX_CLOCK_SKEW_SECONDS", "300")
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError("ANALYTICS_MAX_CLOCK_SKEW_SECONDS must be an integer") from exc
    if not 30 <= value <= 3600:
        raise RuntimeError("ANALYTICS_MAX_CLOCK_SKEW_SECONDS must be between 30 and 3600")
    return value

def parse_client_timestamp(value: object) -> datetime:
    if not isinstance(value, str) or not RFC3339_RE.fullmatch(value):
        raise EventPayloadError("client_occurred_at must be RFC3339 with explicit timezone and <=6 fractional digits")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError as exc:
        raise EventPayloadError("client_occurred_at is malformed") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise EventPayloadError("client_occurred_at must include a timezone")
    return parsed.astimezone(timezone.utc)

def _canonical_hash(event: dict, version: int) -> str:
    payload = {
        "canonicalization_version": 1, "event_schema_version": version,
        "client_event_id": str(event["client_event_id"]),
        "event_name": event["event_name"], "page_path": event["page_path"],
        "component_id": event["component_id"], "element_role": event["element_role"],
        "viewport_width": event["viewport_width"], "viewport_height": event["viewport_height"],
        "scroll_depth_pct": event["scroll_depth_pct"], "active_duration_ms": event["active_duration_ms"],
        "x_pct": event["x_pct"], "y_pct": event["y_pct"],
    }
    semantic_fields = ("page_key", "tab_key", "panel_key", "target_id",
                       "scroll_container_id", "navigation_id", "interaction_id")
    if any(event.get(field) is not None for field in semantic_fields) or event.get("metadata"):
        payload["semantic"] = {
            field: (str(event[field]) if isinstance(event.get(field), UUID) else event.get(field))
            for field in semantic_fields
        }
        payload["metadata"] = event.get("metadata") or {}
    if version == 1:
        payload.update({
            "client_instance_id": str(event["client_instance_id"]),
            "client_sequence": event["client_sequence"],
            "client_occurred_at": event["client_occurred_at"].isoformat(timespec="microseconds"),
        })
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                         allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()

def normalize_event(raw: object, received_at: datetime) -> dict:
    if not isinstance(raw, dict):
        raise EventPayloadError("event_must_be_object")
    if set(raw) - ALLOWED_FIELDS:
        raise EventPayloadError("unsupported_event_fields")
    try:
        event_id = UUID(str(raw.get("client_event_id", "")))
    except (TypeError, ValueError, AttributeError) as exc:
        raise EventPayloadError("invalid_client_event_id") from exc
    version = raw.get("event_schema_version", 0)
    if isinstance(version, bool) or not isinstance(version, int) or version not in (0, 1):
        raise EventPayloadError("unsupported_event_schema_version")
    if version == 0:
        if (V1_FIELDS | SEMANTIC_FIELDS) & set(raw):
            raise EventPayloadError("v1_fields_require_schema_version_1")
        instance_id = sequence = client_time = None
        time_status = "legacy_unavailable"
    else:
        try:
            instance_id = UUID(str(raw["client_instance_id"]))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise EventPayloadError("invalid_client_instance_id") from exc
        sequence = raw.get("client_sequence")
        if (isinstance(sequence, bool) or not isinstance(sequence, int)
                or not 0 <= sequence <= MAX_SEQUENCE):
            raise EventPayloadError("invalid_client_sequence")
        client_time = parse_client_timestamp(raw.get("client_occurred_at"))
        time_status = ("trusted" if abs((client_time - received_at).total_seconds())
                       <= max_clock_skew_seconds() else "clock_skew_suspect")
    base = validate_event({**raw, "client_event_id": event_id})
    effective_time = received_at if version == 0 or time_status == "clock_skew_suspect" else client_time
    item = {
        **base, "event_schema_version": version, "client_instance_id": instance_id,
        "client_sequence": sequence, "client_occurred_at": client_time,
        "received_at": received_at, "occurred_at": effective_time,
        "timestamp_validation_status": time_status,
    }
    item["event_payload_hash"] = _canonical_hash(item, version)
    item["event_payload_hash_version"] = 1
    return item

def _legacy_payload_matches(existing: dict, incoming: dict) -> bool:
    if int(existing["event_schema_version"]) != 0 or incoming["event_schema_version"] != 0:
        return False
    fields = ("event_name", "page_path", "component_id", "element_role", "viewport_width",
              "viewport_height", "scroll_depth_pct", "active_duration_ms", "x_pct", "y_pct")
    return all(existing[field] == incoming[field] for field in fields)

def _same_payload(existing: dict, incoming: dict) -> bool:
    stored_hash = existing["event_payload_hash"]
    if stored_hash:
        return int(existing["event_payload_hash_version"] or 0) == 1 and stored_hash.strip() == incoming["event_payload_hash"]
    return _legacy_payload_matches(existing, incoming)

def record_event_batch(conn, *, user_id: UUID, session_id: UUID,
                       consent_version: str, events: list[dict]) -> dict:
    if not 1 <= len(events) <= 50:
        raise ValueError("a batch must contain between 1 and 50 events")
    started_at = time.perf_counter()
    received_at = datetime.now(timezone.utc)
    results = []
    normalized = []
    for index, raw in enumerate(events):
        try:
            normalized.append((index, normalize_event(raw, received_at)))
            results.append(None)
        except EventPayloadError as exc:
            try:
                event_id = str(UUID(str(raw.get("client_event_id", "")))) if isinstance(raw, dict) else None
            except (TypeError, ValueError, AttributeError):
                event_id = None
            results.append({"client_event_id": event_id, "status": "rejected", "reason": str(exc)})
        except (TypeError, ValueError, KeyError):
            try:
                event_id = str(UUID(str(raw.get("client_event_id", "")))) if isinstance(raw, dict) else None
            except (TypeError, ValueError, AttributeError):
                event_id = None
            results.append({"client_event_id": event_id, "status": "rejected", "reason": "invalid_event"})
    inserted = duplicates = conflicts = 0
    db_tx_started_at = time.perf_counter()
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """SELECT product_analytics,consent_version FROM analytics_consents
                   WHERE user_id=%s FOR SHARE""", (user_id,))
            consent = cur.fetchone()
            if not consent or not consent["product_analytics"] or consent["consent_version"] != consent_version:
                raise PermissionError("current product analytics consent is required")
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 7007))", (str(user_id),))
            pending, staged_ids, staged_sequences = [], {}, {}
            for index, item in normalized:
                staged = staged_ids.get(item["client_event_id"])
                if staged is not None:
                    if staged["event_payload_hash"] == item["event_payload_hash"]:
                        results[index] = {"client_event_id": str(item["client_event_id"]), "status": "duplicate"}
                        duplicates += 1
                    else:
                        results[index] = {"client_event_id": str(item["client_event_id"]), "status": "conflict",
                                           "reason": "idempotency_conflict"}
                        conflicts += 1
                    continue
                sequence_key = (item["client_instance_id"], item["client_sequence"])
                if item["client_instance_id"] is not None and sequence_key in staged_sequences:
                    results[index] = {"client_event_id": str(item["client_event_id"]), "status": "conflict",
                                      "reason": "client_sequence_conflict"}
                    conflicts += 1
                    continue
                cur.execute(
                    """SELECT client_event_id,event_schema_version,event_payload_hash,event_payload_hash_version,
                              event_name,page_path,component_id,element_role,viewport_width,viewport_height,
                              scroll_depth_pct,active_duration_ms,x_pct,y_pct
                       FROM analytics_events WHERE user_id=%s AND client_event_id=%s FOR UPDATE""",
                    (user_id, item["client_event_id"]))
                existing = cur.fetchone()
                if existing:
                    if _same_payload(existing, item):
                        results[index] = {"client_event_id": str(item["client_event_id"]), "status": "duplicate"}
                        duplicates += 1
                    else:
                        results[index] = {"client_event_id": str(item["client_event_id"]), "status": "conflict",
                                          "reason": "idempotency_conflict"}
                        conflicts += 1
                    continue
                if item["client_instance_id"] is not None:
                    cur.execute(
                        """SELECT client_event_id FROM analytics_events
                           WHERE user_id=%s AND client_instance_id=%s AND client_sequence=%s FOR UPDATE""",
                        (user_id, item["client_instance_id"], item["client_sequence"]))
                    if cur.fetchone():
                        results[index] = {"client_event_id": str(item["client_event_id"]), "status": "conflict",
                                          "reason": "client_sequence_conflict"}
                        conflicts += 1
                        continue
                pending.append((index, item))
                staged_ids[item["client_event_id"]] = item
                if item["client_instance_id"] is not None:
                    staged_sequences[sequence_key] = item["client_event_id"]
            if pending:
                cur.execute(
                    """INSERT INTO analytics_ingestion_limits
                       (user_id,window_started_at,event_count,updated_at)
                       VALUES (%s,date_trunc('minute',statement_timestamp()),%s,now())
                       ON CONFLICT (user_id) DO UPDATE SET
                         window_started_at=EXCLUDED.window_started_at,
                         event_count=CASE WHEN analytics_ingestion_limits.window_started_at < EXCLUDED.window_started_at
                           THEN EXCLUDED.event_count ELSE analytics_ingestion_limits.event_count + EXCLUDED.event_count END,
                         updated_at=now() RETURNING event_count""",
                    (user_id, len(pending)))
                if cur.fetchone()["event_count"] > events_per_minute_limit():
                    raise AnalyticsRateLimited("event budget exceeded")
            for index, item in pending:
                cur.execute(
                    """INSERT INTO analytics_events
                       (user_id,anonymous_id,session_id,event_name,page_path,component_id,element_role,
                        page_key,tab_key,panel_key,target_id,scroll_container_id,navigation_id,interaction_id,metadata,
                        occurred_at,received_at,viewport_width,viewport_height,scroll_depth_pct,active_duration_ms,
                        client_event_id,x_pct,y_pct,client_instance_id,client_sequence,client_occurred_at,
                        event_schema_version,timestamp_validation_status,event_payload_hash,event_payload_hash_version)
                       VALUES (%s,NULL,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,
                               %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT DO NOTHING RETURNING id""",
                    (user_id, session_id, item["event_name"], item["page_path"], item["component_id"],
                     item["element_role"], item["page_key"], item["tab_key"], item["panel_key"],
                     item["target_id"], item["scroll_container_id"], item["navigation_id"],
                     item["interaction_id"], json.dumps(item["metadata"], separators=(",", ":")),
                     item["occurred_at"], item["received_at"], item["viewport_width"], item["viewport_height"],
                     item["scroll_depth_pct"], item["active_duration_ms"], item["client_event_id"],
                     item["x_pct"], item["y_pct"], item["client_instance_id"], item["client_sequence"],
                     item["client_occurred_at"], item["event_schema_version"],
                     item["timestamp_validation_status"], item["event_payload_hash"],
                     item["event_payload_hash_version"]))
                if cur.fetchone():
                    inserted += 1
                    # Persist reconstruction work in the same transaction; never rebuild in the request path.
                    cur.execute(
                        """INSERT INTO analytics_reconstruction_jobs
                           (user_id,identity_session_id,generation,status,available_at,updated_at)
                           VALUES (%s,%s,1,'pending',now(),now())
                           ON CONFLICT(user_id,identity_session_id) DO UPDATE SET
                             generation=analytics_reconstruction_jobs.generation+1,
                             status='pending',available_at=now(),lease_owner=NULL,
                             lease_expires_at=NULL,last_error_code=NULL,updated_at=now()""",
                        (user_id,session_id),
                    )
                    results[index] = {"client_event_id": str(item["client_event_id"]), "status": "accepted"}
                else:
                    cur.execute(
                        """SELECT client_event_id,event_schema_version,event_payload_hash,event_payload_hash_version,
                                  event_name,page_path,component_id,element_role,viewport_width,viewport_height,
                                  scroll_depth_pct,active_duration_ms,x_pct,y_pct
                           FROM analytics_events WHERE user_id=%s AND client_event_id=%s""",
                        (user_id, item["client_event_id"]))
                    existing = cur.fetchone()
                    if existing and _same_payload(existing, item):
                        duplicates += 1
                        results[index] = {"client_event_id": str(item["client_event_id"]), "status": "duplicate"}
                    else:
                        conflicts += 1
                        results[index] = {"client_event_id": str(item["client_event_id"]), "status": "conflict",
                                          "reason": "unique_constraint_conflict"}
    db_tx_ms = (time.perf_counter() - db_tx_started_at) * 1000
    rejected_results = [result for result in results if result and result["status"] == "rejected"]
    rejected = len(rejected_results)
    invalid_timestamps = sum(1 for result in rejected_results
                             if str(result.get("reason", "")).startswith("client_occurred_at"))
    unsupported_versions = sum(1 for result in rejected_results
                                if result.get("reason") == "unsupported_event_schema_version")
    clock_skew = sum(1 for _, item in normalized if item["timestamp_validation_status"] == "clock_skew_suspect")
    legacy = sum(1 for _, item in normalized if item["event_schema_version"] == 0)
    logger.info(
        "analytics_ingestion_batch received=%d inserted=%d duplicates=%d conflicts=%d "
        "rejected=%d invalid_timestamps=%d unsupported_versions=%d legacy_v0=%d "
        "clock_skew=%d duration_ms=%.2f db_tx_ms=%.2f",
        len(events), inserted, duplicates, conflicts, rejected, invalid_timestamps,
        unsupported_versions, legacy, clock_skew,
        (time.perf_counter() - started_at) * 1000, db_tx_ms,
    )
    return {
        "received": len(events), "inserted": inserted, "duplicates": duplicates,
        "conflicts": conflicts, "rejected": rejected, "event_results": results,
    }
