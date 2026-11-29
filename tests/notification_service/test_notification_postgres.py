from pathlib import Path
from uuid import uuid4
import os
import pytest
import psycopg
from psycopg.rows import dict_row
from fastapi import HTTPException
DSN=os.getenv("NOTIFICATION_TEST_DATABASE_URL","").strip()
EXPECTED=os.getenv("NOTIFICATION_EXPECTED_DATABASE_NAME","").strip()
pytestmark=pytest.mark.skipif(not DSN or not EXPECTED,reason="requires dedicated disposable Notification PostgreSQL database")

def test_notification_enqueue_is_idempotent_and_creates_inbox_and_queue():
 from notification_service.service import enqueue,claim,deliver_one
 user=uuid4(); key="integration-"+uuid4().hex
 with psycopg.connect(DSN,row_factory=dict_row) as conn:
  assert conn.execute("SELECT current_database() AS n").fetchone()["n"]==EXPECTED
  result=enqueue(conn,[user],"welcome",{"name":"Test"},["in_app","email"],key)
  assert result["duplicate"] is False and len(result["notification_ids"])==1
  repeated=enqueue(conn,[user],"welcome",{"name":"Test"},["in_app","email"],key)
  assert repeated["duplicate"] is True and repeated["notification_ids"]==result["notification_ids"]
  with pytest.raises(HTTPException) as err:
   enqueue(conn,[user],"security_alert",{},["in_app"],key)
  assert err.value.status_code==409
  nid=result["notification_ids"][0]
  assert conn.execute("SELECT count(*) FROM notification_deliveries WHERE notification_id=%s",(nid,)).fetchone()["count"]==2
  jobs=claim(conn,10)
  assert len(jobs)==2
  inbox=conn.execute("SELECT id FROM notifications WHERE id=%s AND in_app_visible=TRUE",(nid,)).fetchone()
  assert inbox is not None
  for job in jobs:
   if job["channel"]=="in_app": deliver_one(conn,job)
  assert conn.execute("SELECT status FROM notification_deliveries WHERE notification_id=%s AND channel='in_app'",(nid,)).fetchone()["status"]=="sent"
  conn.rollback()

def test_user_opt_out_suppresses_channel_delivery():
 from notification_service.service import enqueue
 user=uuid4(); key="integration-"+uuid4().hex
 with psycopg.connect(DSN,row_factory=dict_row) as conn:
  conn.execute("INSERT INTO notification_preferences(user_id,email_enabled,sms_enabled,in_app_enabled) VALUES(%s,FALSE,FALSE,FALSE)",(user,))
  result=enqueue(conn,[user],"welcome",{},["email","sms","in_app"],key)
  nid=result["notification_ids"][0]
  assert conn.execute("SELECT count(*) FROM notification_deliveries WHERE notification_id=%s",(nid,)).fetchone()["count"]==0
  assert conn.execute("SELECT in_app_visible FROM notifications WHERE id=%s",(nid,)).fetchone()["in_app_visible"] is False
  conn.rollback()

def test_missing_verified_contact_is_permanent_delivery_failure(monkeypatch):
 from notification_service.service import enqueue,claim,deliver_one
 import notification_service.service as service
 user=uuid4(); key="integration-"+uuid4().hex
 with psycopg.connect(DSN,row_factory=dict_row) as conn:
  result=enqueue(conn,[user],"welcome",{},["email"],key)
  job=claim(conn,10)[0]
  monkeypatch.setattr(service,"verified_contact",lambda _user:{})
  deliver_one(conn,job)
  state=conn.execute("SELECT status,last_error_code FROM notification_deliveries WHERE id=%s",(job["id"],)).fetchone()
  assert state["status"]=="dead"
  assert state["last_error_code"]=="verified_email_unavailable"
  conn.rollback()

 
def test_sms_delivery_persists_keyed_destination_hash(monkeypatch):
    import notification_service.service as service
    from notification_service.service import enqueue, claim, deliver_one
    user=uuid4(); key="sms-integration-"+uuid4().hex
    monkeypatch.setenv("NOTIFICATION_DESTINATION_HMAC_SECRET","h"*48)
    monkeypatch.setattr(service,"verified_contact",lambda _user:{
        "phone_e164":"+989121234567","phone_verified":True
    })
    monkeypatch.setattr(service,"send_sms",lambda destination,body,**kwargs:"provider-message-001")
    with psycopg.connect(DSN,row_factory=dict_row) as conn:
        assert conn.execute("SELECT current_database() AS n").fetchone()["n"]==EXPECTED
        result=enqueue(conn,[user],"security_alert",{},["sms"],key)
        jobs=claim(conn,10)
        sms_job=next(job for job in jobs if job["channel"]=="sms")
        deliver_one(conn,sms_job)
        row=conn.execute(
            "SELECT status,destination_hash,provider_message_id,attempts FROM notification_deliveries WHERE id=%s",
            (sms_job["id"],),
        ).fetchone()
        assert row["status"]=="sent"
        assert row["destination_hash"]==service._destination_hash("+989121234567")
        assert row["provider_message_id"]=="provider-message-001"
        assert row["attempts"]==1
        conn.rollback()

 
def test_provider_retry_backoff_then_success_is_recorded_once(monkeypatch):
    import notification_service.service as service
    from notification_service.providers import DeliveryError
    from notification_service.service import enqueue, claim, deliver_one

    user = uuid4()
    key = "retry-integration-" + uuid4().hex
    monkeypatch.setenv("NOTIFICATION_DESTINATION_HMAC_SECRET", "retry-destination-hmac-secret-" + "h" * 32)
    monkeypatch.setattr(service, "verified_contact", lambda _user: {
        "email": "verified@example.test", "email_verified": True
    })
    calls = {"count": 0}

    def flaky_provider(destination, subject, body, html_body, *, delivery_id=None):
        calls["count"] += 1
        if calls["count"] == 1:
            raise DeliveryError("provider_temporary_failure", True)
        return None

    monkeypatch.setattr(service, "send_email", flaky_provider)
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        enqueue(conn, [user], "welcome", {"name": "Test"}, ["email"], key)
        first = claim(conn, 10)[0]
        deliver_one(conn, first)
        retry = conn.execute(
            "SELECT status,attempts,last_error_code,next_attempt_at FROM notification_deliveries WHERE id=%s",
            (first["id"],),
        ).fetchone()
        assert retry["status"] == "retry"
        assert retry["attempts"] == 1
        assert retry["last_error_code"] == "provider_temporary_failure"
        conn.execute(
            "UPDATE notification_deliveries SET next_attempt_at=now()-interval '1 second' WHERE id=%s",
            (first["id"],),
        )
        second = claim(conn, 10)[0]
        assert second["id"] == first["id"]
        assert second["lock_token"] != first["lock_token"]
        deliver_one(conn, second)
        sent = conn.execute(
            "SELECT status,attempts,sent_at FROM notification_deliveries WHERE id=%s",
            (first["id"],),
        ).fetchone()
        assert sent["status"] == "sent"
        assert sent["attempts"] == 2
        assert sent["sent_at"] is not None
        assert calls["count"] == 2
        conn.rollback()


def test_expired_lease_becomes_uncertain_and_stale_worker_cannot_overwrite():
    from notification_service.service import enqueue, claim, deliver_one

    user = uuid4()
    key = "lease-integration-" + uuid4().hex
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        result = enqueue(conn, [user], "welcome", {}, ["in_app"], key)
        stale_job = claim(conn, 1)[0]
        conn.execute(
            "UPDATE notification_deliveries SET locked_at=now()-interval '6 minutes' WHERE id=%s",
            (stale_job["id"],),
        )

        # Expired processing leases are not reassigned: an external provider may
        # already have accepted the message before the old worker disappeared.
        assert claim(conn, 1) == []
        uncertain = conn.execute(
            "SELECT status,lock_token,attempts,last_error_code,uncertain_at "
            "FROM notification_deliveries WHERE id=%s",
            (stale_job["id"],),
        ).fetchone()
        assert uncertain["status"] == "uncertain"
        assert uncertain["lock_token"] is None
        assert uncertain["attempts"] == 1
        assert uncertain["last_error_code"] == "delivery_lease_expired_outcome_unknown"
        assert uncertain["uncertain_at"] is not None

        deliver_one(conn, stale_job)
        unchanged = conn.execute(
            "SELECT status,attempts FROM notification_deliveries WHERE id=%s",
            (stale_job["id"],),
        ).fetchone()
        assert unchanged["status"] == "uncertain"
        assert unchanged["attempts"] == 1
        conn.rollback()


def test_ambiguous_provider_result_requires_reconciliation_before_replay(monkeypatch):
    import notification_service.service as service
    from notification_service.providers import DeliveryError
    from notification_service.service import enqueue, claim, deliver_one

    user = uuid4()
    key = "uncertain-integration-" + uuid4().hex
    monkeypatch.setenv("NOTIFICATION_DESTINATION_HMAC_SECRET", "uncertain-destination-hmac-secret-" + "h" * 32)
    monkeypatch.setattr(service, "verified_contact", lambda _user: {
        "email": "verified@example.test", "email_verified": True
    })
    monkeypatch.setattr(
        service,
        "send_email",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            DeliveryError("email_delivery_outcome_unknown", False, outcome_unknown=True)
        ),
    )

    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        enqueue(conn, [user], "welcome", {"name": "Test"}, ["email"], key)
        job = claim(conn, 1)[0]
        deliver_one(conn, job)
        state = conn.execute(
            "SELECT status,last_error_code,uncertain_at FROM notification_deliveries WHERE id=%s",
            (job["id"],),
        ).fetchone()
        assert state["status"] == "uncertain"
        assert state["last_error_code"] == "email_delivery_outcome_unknown"
        assert state["uncertain_at"] is not None
        assert claim(conn, 1) == []

        # Explicit operator replay is auditable in the database trigger.
        conn.execute(
            """UPDATE notification_deliveries
               SET status='pending',attempts=0,next_attempt_at=now()
               WHERE id=%s AND status='uncertain'""",
            (job["id"],),
        )
        audit = conn.execute(
            """SELECT action FROM notification_audit_log
               WHERE notification_id=%s AND action='notification.delivery.uncertain_replay'""",
            (job["notification_id"],),
        ).fetchone()
        assert audit is not None
        replay = claim(conn, 1)
        assert len(replay) == 1
        assert replay[0]["id"] == job["id"]
        conn.rollback()

def test_two_workers_claim_distinct_jobs_concurrently():
    from concurrent.futures import ThreadPoolExecutor
    from notification_service.service import enqueue, claim

    key = "parallel-claim-" + uuid4().hex
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        users = [uuid4(), uuid4()]
        result = enqueue(conn, users, "security_alert", {}, ["in_app"], key)
        assert len(result["notification_ids"]) == 2
        conn.commit()

    def claim_one():
        with psycopg.connect(DSN, row_factory=dict_row) as worker_conn:
            jobs = claim(worker_conn, 1)
            worker_conn.commit()
            assert len(jobs) == 1
            return jobs[0]["id"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        claimed = list(pool.map(lambda _index: claim_one(), range(2)))
    assert len(set(claimed)) == 2

    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        rows = conn.execute(
            "SELECT id,status FROM notification_deliveries WHERE notification_id=ANY(%s)",
            (result["notification_ids"],),
        ).fetchall()
        assert len(rows) == 2
        assert all(row["status"] == "processing" for row in rows)
        conn.rollback()

    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        conn.execute(
            "DELETE FROM notifications WHERE id = ANY(%s)",
            (result["notification_ids"],),
        )
        conn.commit()

 
def test_notification_inbox_and_read_receipts_are_owner_scoped():
    from fastapi import Request, HTTPException
    from fastapi.testclient import TestClient
    from notification_service.api import app
    from notification_service.db import get_conn
    from notification_service.identity import current_user

    owner_id, other_id = uuid4(), uuid4()
    owner_notification, other_notification = uuid4(), uuid4()
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        conn.execute(
            """INSERT INTO notifications(id,user_id,template_key,payload,category,in_app_visible)
               VALUES (%s,%s,'security_alert','{}'::jsonb,'security',TRUE),
                      (%s,%s,'security_alert','{}'::jsonb,'security',TRUE)""",
            (owner_notification, owner_id, other_notification, other_id),
        )
        conn.commit()

    tokens = {
        "owner-" + uuid4().hex: {"id": owner_id, "permissions": [], "roles": []},
        "other-" + uuid4().hex: {"id": other_id, "permissions": [], "roles": []},
    }
    owner_token, other_token = list(tokens)

    def database():
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            try:
                yield conn
            finally:
                conn.rollback()

    def identity(request: Request):
        token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        if token not in tokens:
            raise HTTPException(401, detail="authentication required")
        return tokens[token]

    previous_db = app.dependency_overrides.get(get_conn)
    previous_identity = app.dependency_overrides.get(current_user)
    app.dependency_overrides[get_conn] = database
    app.dependency_overrides[current_user] = identity
    try:
        with TestClient(app) as client:
            own_inbox = client.get(
                "/notifications",
                headers={"Authorization": f"Bearer {owner_token}"},
            )
            assert own_inbox.status_code == 200, own_inbox.text
            assert {row["id"] for row in own_inbox.json()["notifications"]} == {str(owner_notification)}

            foreign_read = client.patch(
                f"/notifications/{other_notification}/read",
                headers={"Authorization": f"Bearer {owner_token}"},
            )
            assert foreign_read.status_code == 404

            other_inbox = client.get(
                "/notifications",
                headers={"Authorization": f"Bearer {other_token}"},
            )
            assert other_inbox.status_code == 200, other_inbox.text
            assert {row["id"] for row in other_inbox.json()["notifications"]} == {str(other_notification)}
    finally:
        if previous_db is None:
            app.dependency_overrides.pop(get_conn, None)
        else:
            app.dependency_overrides[get_conn] = previous_db
        if previous_identity is None:
            app.dependency_overrides.pop(current_user, None)
        else:
            app.dependency_overrides[current_user] = previous_identity
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            conn.execute(
                "DELETE FROM notifications WHERE id = ANY(%s)",
                ([owner_notification, other_notification],),
            )
            conn.commit()
