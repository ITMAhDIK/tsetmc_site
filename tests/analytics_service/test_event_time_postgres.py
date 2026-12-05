"""Phase 1 event-time/idempotency tests against a real disposable PostgreSQL DB."""
from __future__ import annotations
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4
import psycopg
import pytest
from psycopg.rows import dict_row
from analytics_service.ingestion import record_event_batch

DSN = os.getenv("ANALYTICS_TEST_DATABASE_URL", "").strip()
EXPECTED = os.getenv("ANALYTICS_TEST_DATABASE_NAME", "").strip()
pytestmark = pytest.mark.skipif(not DSN or not EXPECTED, reason="requires disposable Analytics PostgreSQL")

def connect():
    conn = psycopg.connect(DSN, row_factory=dict_row)
    actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
    if actual != EXPECTED:
        conn.close()
        pytest.fail("refusing Phase 1 integration test against unexpected database")
    return conn

def create_consent(user_id):
    with connect() as conn:
        conn.execute(
            """INSERT INTO analytics_consents(user_id,essential,product_analytics,consent_version)
               VALUES (%s,TRUE,TRUE,'v1') ON CONFLICT(user_id) DO UPDATE
               SET product_analytics=TRUE,consent_version='v1'""", (user_id,)
        )

def v1_event(instance, sequence, occurred_at, event_id=None, page="/market"):
    return {
        "client_event_id": str(event_id or uuid4()), "event_schema_version": 1,
        "client_instance_id": str(instance), "client_sequence": sequence,
        "client_occurred_at": occurred_at.isoformat().replace("+00:00", "Z"),
        "event_name": "page_view", "page_path": page,
    }

def ingest(user_id, session_id, events):
    with connect() as conn:
        return record_event_batch(conn, user_id=user_id, session_id=session_id,
                                  consent_version="v1", events=events)

def rows_by_insertion(user_id):
    with connect() as conn:
        return conn.execute(
            "SELECT page_path,event_order FROM analytics_events WHERE user_id=%s ORDER BY event_order",
            (user_id,),
        ).fetchall()

def test_delayed_and_out_of_order_delivery_reconstructs_browser_order():
    user_id, session_id, instance = uuid4(), uuid4(), uuid4()
    create_consent(user_id)
    now = datetime.now(timezone.utc)
    a = v1_event(instance, 101, now - timedelta(seconds=3), page="/a")
    b = v1_event(instance, 102, now - timedelta(seconds=2), page="/b")
    c = v1_event(instance, 103, now - timedelta(seconds=1), page="/c")
    result = ingest(user_id, session_id, [c, a, b])
    assert result["inserted"] == 3
    with connect() as conn:
        rows = conn.execute(
            """SELECT page_path,client_sequence,event_order,client_occurred_at,
                      received_at,timestamp_validation_status
               FROM analytics_events WHERE user_id=%s ORDER BY occurred_at,client_sequence""",
            (user_id,),
        ).fetchall()
    assert [row["page_path"] for row in rows] == ["/a", "/b", "/c"]
    assert [row["client_sequence"] for row in rows] == [101, 102, 103]
    assert all(row["timestamp_validation_status"] == "trusted" for row in rows)
    assert all(row["client_occurred_at"] is not None and row["received_at"] is not None for row in rows)
    inserted_rows = rows_by_insertion(user_id)
    assert [row["page_path"] for row in inserted_rows] == ["/c", "/a", "/b"]
    assert [row["event_order"] for row in inserted_rows] == sorted(row["event_order"] for row in inserted_rows)

def test_same_payload_is_duplicate_and_changed_payload_is_conflict():
    user_id, session_id, instance, event_id = uuid4(), uuid4(), uuid4(), uuid4()
    create_consent(user_id)
    occurred = datetime.now(timezone.utc)
    event = v1_event(instance, 1, occurred, event_id=event_id)
    assert ingest(user_id, session_id, [event])["inserted"] == 1
    duplicate = ingest(user_id, session_id, [event])
    assert duplicate["duplicates"] == 1
    changed = {**event, "page_path": "/different"}
    conflict = ingest(user_id, session_id, [changed])
    assert conflict["conflicts"] == 1
    assert conflict["event_results"][0]["reason"] == "idempotency_conflict"
    with connect() as conn:
        assert conn.execute(
            "SELECT count(*) AS n FROM analytics_events WHERE user_id=%s AND client_event_id=%s",
            (user_id, event_id),
        ).fetchone()["n"] == 1

def test_concurrent_duplicate_requests_create_one_row():
    user_id, session_id, instance, event_id = uuid4(), uuid4(), uuid4(), uuid4()
    create_consent(user_id)
    event = v1_event(instance, 77, datetime.now(timezone.utc), event_id=event_id)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: ingest(user_id, session_id, [event]), range(2)))
    assert sum(result["inserted"] for result in results) == 1
    assert sum(result["duplicates"] for result in results) == 1
    with connect() as conn:
        assert conn.execute(
            "SELECT count(*) AS n FROM analytics_events WHERE user_id=%s AND client_event_id=%s",
            (user_id, event_id),
        ).fetchone()["n"] == 1

def test_same_client_event_id_is_scoped_to_authenticated_user():
    event_id, instance, occurred = uuid4(), uuid4(), datetime.now(timezone.utc)
    user_a, session_a, user_b, session_b = uuid4(), uuid4(), uuid4(), uuid4()
    create_consent(user_a)
    create_consent(user_b)
    assert ingest(user_a, session_a, [v1_event(instance, 1, occurred, event_id)])["inserted"] == 1
    assert ingest(user_b, session_b, [v1_event(instance, 1, occurred, event_id)])["inserted"] == 1

def test_sequence_collision_with_different_event_id_is_conflict():
    user_id, session_id, instance = uuid4(), uuid4(), uuid4()
    create_consent(user_id)
    now = datetime.now(timezone.utc)
    first = v1_event(instance, 5, now)
    second = v1_event(instance, 5, now + timedelta(milliseconds=1))
    assert ingest(user_id, session_id, [first])["inserted"] == 1
    result = ingest(user_id, session_id, [second])
    assert result["conflicts"] == 1
    assert result["event_results"][0]["reason"] == "client_sequence_conflict"

def test_partial_batch_acceptance_and_duplicate_inside_same_batch():
    user_id, session_id, instance = uuid4(), uuid4(), uuid4()
    create_consent(user_id)
    now = datetime.now(timezone.utc)
    first = v1_event(instance, 1, now)
    same = dict(first)
    invalid = {**v1_event(instance, 2, now), "typed_text": "must-not-be-stored"}
    third = v1_event(instance, 3, now + timedelta(milliseconds=1))
    result = ingest(user_id, session_id, [first, same, invalid, third])
    assert result["inserted"] == 2
    assert result["duplicates"] == 1
    assert result["rejected"] == 1
    assert [item["status"] for item in result["event_results"]] == [
        "accepted", "duplicate", "rejected", "accepted"
    ]


def test_legacy_v0_event_keeps_client_chronology_unavailable():
    user_id, session_id = uuid4(), uuid4()
    create_consent(user_id)
    event = {
        "client_event_id": str(uuid4()),
        "event_name": "page_view",
        "page_path": "/legacy",
    }
    result = ingest(user_id, session_id, [event])
    assert result["inserted"] == 1
    with connect() as conn:
        row = conn.execute(
            """SELECT client_instance_id,client_sequence,client_occurred_at,
                      event_schema_version,timestamp_validation_status,occurred_at,received_at
               FROM analytics_events WHERE user_id=%s""", (user_id,)
        ).fetchone()
    assert row["client_instance_id"] is None
    assert row["client_sequence"] is None
    assert row["client_occurred_at"] is None
    assert row["event_schema_version"] == 0
    assert row["timestamp_validation_status"] == "legacy_unavailable"
    assert row["occurred_at"] == row["received_at"]


def test_semantic_tab_change_fields_persist_and_duplicate_safely():
    user_id,session_id,instance=uuid4(),uuid4(),uuid4()
    create_consent(user_id)
    occurred=datetime.now(timezone.utc)
    event=v1_event(instance,1,occurred,page="/stock")
    event.update({"event_name":"tab_change","page_key":"stock_detail","tab_key":"holders",
                  "target_id":"stock_tab_holders","interaction_id":str(uuid4()),
                  "metadata":{"source":"user_action"}})
    result=ingest(user_id,session_id,[event])
    assert result["inserted"]==1
    assert ingest(user_id,session_id,[event])["duplicates"]==1
    with connect() as conn:
        row=conn.execute(
            """SELECT page_key,tab_key,target_id,interaction_id,metadata
               FROM analytics_events WHERE user_id=%s AND client_event_id=%s""",
            (user_id,event["client_event_id"]),
        ).fetchone()
    assert row["page_key"]=="stock_detail" and row["tab_key"]=="holders"
    assert row["target_id"]=="stock_tab_holders"
    assert str(row["interaction_id"])==event["interaction_id"]
    assert row["metadata"]=={"source":"user_action"}
