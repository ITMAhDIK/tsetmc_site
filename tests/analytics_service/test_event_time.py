from datetime import datetime, timezone, timedelta
from uuid import uuid4
import pytest
from analytics_service.ingestion import (
    EventPayloadError, max_clock_skew_seconds, normalize_event, parse_client_timestamp,
)

def base_event(**extra):
    value = {
        "client_event_id": str(uuid4()), "event_schema_version": 1,
        "client_instance_id": str(uuid4()), "client_sequence": 10,
        "client_occurred_at": "2026-12-05T10:00:00.123Z",
        "event_name": "page_view", "page_path": "/market",
    }
    value.update(extra)
    return value

def test_rfc3339_requires_timezone_and_preserves_microseconds():
    parsed = parse_client_timestamp("2026-12-05T10:00:00.123456+03:30")
    assert parsed.tzinfo == timezone.utc
    assert parsed.microsecond == 123456

@pytest.mark.parametrize("value", [
    "2026-12-05T10:00:00", "2026-12-05T10:00:00.1234567Z",
    "not-a-time", "2026-12-05 10:00:00Z",
])
def test_rejects_missing_timezone_malformed_and_excess_precision(value):
    with pytest.raises(EventPayloadError):
        parse_client_timestamp(value)

def test_sequence_is_nonnegative_int64_and_rejects_boolean():
    now = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
    for value in (-1, True, 1 << 63, 1.5, "2"):
        with pytest.raises((EventPayloadError, ValueError)):
            normalize_event(base_event(client_sequence=value), now)

def test_v1_requires_instance_sequence_and_client_time():
    now = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
    for field in ("client_instance_id", "client_sequence", "client_occurred_at"):
        event = base_event()
        event.pop(field)
        with pytest.raises((EventPayloadError, ValueError, KeyError)):
            normalize_event(event, now)

def test_trusted_client_time_is_used_for_effective_occurrence_time():
    received = datetime(2026, 12, 5, 10, 5, tzinfo=timezone.utc)
    item = normalize_event(base_event(client_occurred_at="2026-12-05T10:04:59Z"), received)
    assert item["timestamp_validation_status"] == "trusted"
    assert item["client_occurred_at"].isoformat() == "2026-12-05T10:04:59+00:00"
    assert item["occurred_at"] == item["client_occurred_at"]

def test_suspicious_timestamp_is_preserved_but_falls_back_to_received_at(monkeypatch):
    received = datetime(2026, 12, 5, 10, 10, tzinfo=timezone.utc)
    claimed = "2026-12-05T10:00:00Z"
    item = normalize_event(base_event(client_occurred_at=claimed), received)
    assert item["timestamp_validation_status"] == "clock_skew_suspect"
    assert item["client_occurred_at"] == datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
    assert item["occurred_at"] == received

def test_v0_does_not_invent_client_time_or_sequence():
    received = datetime(2026, 12, 5, 10, 5, tzinfo=timezone.utc)
    item = normalize_event({
        "client_event_id": str(uuid4()), "event_name": "page_view", "page_path": "/market"
    }, received)
    assert item["event_schema_version"] == 0
    assert item["client_occurred_at"] is None
    assert item["client_sequence"] is None
    assert item["client_instance_id"] is None
    assert item["timestamp_validation_status"] == "legacy_unavailable"
    assert item["occurred_at"] == received

def test_unknown_fields_and_identity_claims_are_rejected():
    now = datetime.now(timezone.utc)
    for key in ("user_id", "session_id", "roles", "permissions", "typed_text"):
        with pytest.raises(EventPayloadError):
            normalize_event(base_event(**{key: "private"}), now)

def test_clock_skew_configuration_is_bounded(monkeypatch):
    monkeypatch.setenv("ANALYTICS_MAX_CLOCK_SKEW_SECONDS", "300")
    assert max_clock_skew_seconds() == 300
    monkeypatch.setenv("ANALYTICS_MAX_CLOCK_SKEW_SECONDS", "5")
    with pytest.raises(RuntimeError):
        max_clock_skew_seconds()


def test_sequence_gaps_are_valid_and_do_not_need_global_comparability():
    now = datetime.now(timezone.utc)
    instance_a, instance_b = uuid4(), uuid4()
    first = normalize_event(base_event(client_instance_id=str(instance_a), client_sequence=100), now)
    second = normalize_event(base_event(client_instance_id=str(instance_a), client_sequence=105), now)
    other_instance = normalize_event(base_event(client_instance_id=str(instance_b), client_sequence=1), now)
    assert first["client_sequence"] < second["client_sequence"]
    assert other_instance["client_sequence"] == 1
    assert other_instance["client_instance_id"] != first["client_instance_id"]

def test_unsupported_schema_version_is_rejected():
    with pytest.raises(EventPayloadError):
        normalize_event(base_event(event_schema_version=2), datetime.now(timezone.utc))

def test_significantly_future_timestamp_is_flagged_and_not_used_for_effective_time():
    received = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
    item = normalize_event(
        base_event(client_occurred_at="2026-12-05T10:20:00Z"), received
    )
    assert item["timestamp_validation_status"] == "clock_skew_suspect"
    assert item["client_occurred_at"] > received
    assert item["occurred_at"] == received


def test_phase2_semantic_fields_and_legacy_v1_compatibility():
    now=datetime.now(timezone.utc)
    event=base_event(event_name="tab_view",page_path="/stock",page_key="stock_detail",tab_key="overview")
    item=normalize_event(event,now)
    assert item["page_key"]=="stock_detail" and item["tab_key"]=="overview"
    legacy=normalize_event(base_event(),now)
    assert legacy["page_key"] is None


def test_semantic_search_requires_interaction_id_and_rejects_query_text():
    from uuid import UUID
    now=datetime.now(timezone.utc)
    event=base_event(event_name="search_submit",page_key="market",target_id="market_search")
    with pytest.raises(ValueError):
        normalize_event(event,now)
    event["interaction_id"]=str(uuid4())
    event["metadata"]={"source":"user_action"}
    normalized=normalize_event(event,now)
    assert normalized["interaction_id"]==UUID(event["interaction_id"])
    with pytest.raises((ValueError,KeyError)):
        normalize_event({**event,"metadata":{"source":"user_action","query":"secret"}},now)


def test_semantic_click_accepts_only_allowlisted_user_action_source():
    now = datetime.now(timezone.utc)
    event = base_event(
        event_name="click", page_path="/market", page_key="market",
        target_id="market_search", metadata={"source": "user_action"},
    )
    normalized = normalize_event(event, now)
    assert normalized["metadata"] == {"source": "user_action"}
    system = {**event, "client_event_id": str(uuid4()), "client_sequence": 11,
              "metadata": {"source": "system_action"}}
    assert normalize_event(system, now)["metadata"]["source"] == "system_action"
    invalid = {**event, "client_event_id": str(uuid4()), "client_sequence": 12,
               "metadata": {"source": "user_action", "text": "must-not-be-collected"}}
    with pytest.raises(ValueError):
        normalize_event(invalid, now)
