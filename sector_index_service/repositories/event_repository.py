import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from ..models.corporate_action import DataConfidence, EventStatus, SectorIndexEvent, SectorIndexEventType


class EventConflict(ValueError):
    pass


EVENT_SCHEMA = """
CREATE TABLE IF NOT EXISTS sector_index_events (
 event_id TEXT PRIMARY KEY,ins_code TEXT NOT NULL,event_type TEXT NOT NULL,
 announcement_date TEXT,effective_date TEXT,ex_date TEXT,record_date TEXT,
 source_id TEXT NOT NULL,source_reference TEXT NOT NULL,adjustment_factor TEXT,
 cash_amount TEXT,rights_value TEXT,old_shares TEXT,new_shares TEXT,reference_price TEXT,
 subscription_price TEXT,successor_ins_code TEXT,event_status TEXT NOT NULL,confidence TEXT NOT NULL,
 payload_json TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1,created_at TEXT NOT NULL,updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_sector_event_source
 ON sector_index_events(source_id,source_reference,ins_code,event_type);
CREATE INDEX IF NOT EXISTS idx_sector_events_instrument_date
 ON sector_index_events(ins_code,effective_date,event_status);
CREATE INDEX IF NOT EXISTS idx_sector_events_type_date ON sector_index_events(event_type,effective_date);
CREATE TABLE IF NOT EXISTS sector_index_event_revisions (
 revision_id INTEGER PRIMARY KEY AUTOINCREMENT,event_id TEXT NOT NULL,revision INTEGER NOT NULL,
 old_payload_json TEXT NOT NULL,new_payload_json TEXT NOT NULL,change_reason TEXT NOT NULL,
 changed_at TEXT NOT NULL,UNIQUE(event_id,revision)
);
CREATE TABLE IF NOT EXISTS sector_index_event_audit (
 audit_id INTEGER PRIMARY KEY AUTOINCREMENT,event_id TEXT NOT NULL,action TEXT NOT NULL,
 from_status TEXT,to_status TEXT,details TEXT NOT NULL,created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sector_index_event_applications (
 event_id TEXT NOT NULL,calculation_fingerprint TEXT NOT NULL,applied_on TEXT NOT NULL,
 adjustment_explanation TEXT NOT NULL,PRIMARY KEY(event_id,calculation_fingerprint)
);
CREATE TABLE IF NOT EXISTS sector_index_rebuild_requests (
 request_id INTEGER PRIMARY KEY AUTOINCREMENT,event_id TEXT NOT NULL,revision INTEGER NOT NULL,
 affected_sector_codes_json TEXT NOT NULL,earliest_affected_date TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending',reason TEXT NOT NULL,requested_at TEXT NOT NULL,
 UNIQUE(event_id,revision)
);
CREATE INDEX IF NOT EXISTS idx_sector_rebuild_pending ON sector_index_rebuild_requests(status,earliest_affected_date);
"""


def _now():
    return datetime.now(timezone.utc).isoformat()


def _payload(event):
    return {
        "event_id":event.event_id,"ins_code":event.ins_code,"event_type":event.event_type.value,
        "effective_date":event.effective_date,"source_id":event.source_id,
        "source_reference":event.source_reference,"status":event.status.value,
        "confidence":event.confidence.value,"announcement_date":event.announcement_date,
        "ex_date":event.ex_date,"record_date":event.record_date,
        "adjustment_factor":event.adjustment_factor,"cash_amount":event.cash_amount,
        "rights_value":event.rights_value,"old_shares":event.old_shares,"new_shares":event.new_shares,
        "reference_price":event.reference_price,"subscription_price":event.subscription_price,
        "successor_ins_code":event.successor_ins_code,"source_payload":event.source_payload,
    }


def _canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False)


def deterministic_event_id(source_id,source_reference,ins_code,event_type):
    import hashlib
    kind=event_type.value if hasattr(event_type,"value") else str(event_type)
    raw="|".join((source_id,source_reference,ins_code,kind))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _conflicting_source_payloads(rows):
    grouped={}
    for row in rows:
        key=(row["ins_code"],row["event_type"],row["effective_date"])
        payload=json.loads(row["payload_json"])
        signature=tuple(payload.get(k) for k in (
            "cash_amount","rights_value","adjustment_factor","old_shares","new_shares",
            "reference_price","subscription_price"))
        grouped.setdefault(key,set()).add(signature)
    return [
        {"ins_code":key[0],"event_type":key[1],"effective_date":key[2],"distinct_payloads":len(values)}
        for key,values in grouped.items() if len(values)>1
    ]


def _counts(values):
    result={}
    for value in values: result[value]=result.get(value,0)+1
    return result


class EventRepository:
    def __init__(self,path,*,initialize=True,readonly=False):
        self.path,self.readonly=str(path),readonly
        if initialize:
            Path(self.path).parent.mkdir(parents=True,exist_ok=True)
            with self.connect() as connection: connection.executescript(EVENT_SCHEMA)

    @contextmanager
    def connect(self):
        if self.readonly:
            uri=Path(self.path).resolve().as_uri()+"?mode=ro"
            connection=sqlite3.connect(uri,uri=True,timeout=10)
            connection.execute("PRAGMA query_only=ON")
        else: connection=sqlite3.connect(self.path,timeout=10)
        connection.row_factory=sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=10000")
        try:
            yield connection
            if not self.readonly: connection.commit()
        except Exception:
            if not self.readonly: connection.rollback()
            raise
        finally: connection.close()

    @staticmethod
    def _from_row(row):
        p=json.loads(row["payload_json"])
        return SectorIndexEvent(
            event_id=p["event_id"],ins_code=p["ins_code"],event_type=SectorIndexEventType(p["event_type"]),
            effective_date=p["effective_date"],source_id=p["source_id"],source_reference=p["source_reference"],
            status=EventStatus(p["status"]),confidence=DataConfidence(p["confidence"]),
            announcement_date=p["announcement_date"],ex_date=p["ex_date"],record_date=p["record_date"],
            adjustment_factor=p["adjustment_factor"],cash_amount=p["cash_amount"],rights_value=p["rights_value"],
            old_shares=p["old_shares"],new_shares=p["new_shares"],reference_price=p["reference_price"],
            subscription_price=p["subscription_price"],successor_ins_code=p["successor_ins_code"],
            source_payload=p["source_payload"])

    def get(self,event_id):
        with self.connect() as connection:
            row=connection.execute("SELECT * FROM sector_index_events WHERE event_id=?",(event_id,)).fetchone()
        return self._from_row(row) if row else None

    def _affected_sectors(self,connection,ins_codes,start_date,end_date=None):
        if not start_date: return []
        end_date=end_date or start_date
        exists=connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sector_index_constituents'").fetchone()
        if not exists: return []
        result=set()
        for code in set(ins_codes):
            rows=connection.execute(
                """SELECT DISTINCT sector_code FROM sector_index_constituents
                   WHERE ins_code=? AND valid_from<=? AND (valid_to IS NULL OR valid_to>=?)""",
                (code,end_date,start_date)).fetchall()
            result.update(row["sector_code"] for row in rows)
        return sorted(result)

    @staticmethod
    def _impact_date(event_or_payload):
        if isinstance(event_or_payload,dict):
            kind=event_or_payload.get("event_type")
            return event_or_payload.get("ex_date") if kind=="cash_dividend" else event_or_payload.get("effective_date")
        return event_or_payload.ex_date if event_or_payload.event_type==SectorIndexEventType.CASH_DIVIDEND else event_or_payload.effective_date

    @staticmethod
    def _ready_for_invalidation(event):
        if event.confidence not in {DataConfidence.VERIFIED,DataConfidence.SOURCE_CONFIRMED}:
            return False
        kind=event.event_type
        required={
            SectorIndexEventType.CASH_DIVIDEND:(event.ex_date,event.cash_amount),
            SectorIndexEventType.RETAINED_EARNINGS_INCREASE:(event.effective_date,event.old_shares,event.new_shares),
            SectorIndexEventType.STOCK_SPLIT:(event.effective_date,event.adjustment_factor),
            SectorIndexEventType.REVERSE_SPLIT:(event.effective_date,event.adjustment_factor),
            SectorIndexEventType.CASH_CAPITAL_INCREASE:(event.effective_date,event.old_shares,event.new_shares,
                event.subscription_price,event.reference_price,event.rights_value),
            SectorIndexEventType.RIGHTS_ISSUE:(event.effective_date,event.old_shares,event.new_shares,
                event.subscription_price,event.reference_price,event.rights_value),
            SectorIndexEventType.ISSUED_SHARES_CHANGE:(event.effective_date,event.old_shares,event.new_shares),
            SectorIndexEventType.TRADING_SUSPENSION:(event.effective_date,),
            SectorIndexEventType.TRADING_RESUMPTION:(event.effective_date,),
        }
        fields=required.get(kind)
        return bool(fields) and all(value not in (None,"") for value in fields)

    @staticmethod
    def _variants_for_type(event_type):
        kind=event_type.value if hasattr(event_type,"value") else event_type
        price=("sector_cap_price","sector_equal_price")
        total=("sector_cap_total_return","sector_equal_total_return")
        if kind=="cash_dividend": return total
        if kind=="issued_shares_change": return price
        if kind in {
            "retained_earnings_increase","cash_capital_increase","rights_issue",
            "stock_split","reverse_split","trading_suspension","trading_resumption",
        }: return price+total
        return ()

    def _invalidate(self,connection,event,revision,reason,*,ins_codes=None,earliest_date=None,
                    latest_date=None,variants=None):
        day=earliest_date or self._impact_date(event)
        if not day: return None
        sectors=self._affected_sectors(connection,ins_codes or [event.ins_code],day,latest_date or day)
        cursor=connection.execute(
            """INSERT OR IGNORE INTO sector_index_rebuild_requests
            (event_id,revision,affected_sector_codes_json,earliest_affected_date,status,reason,requested_at)
            VALUES(?,?,?,?,'pending',?,?)""",
            (event.event_id,revision,_canonical(sectors),day,reason,_now()))
        has_values=connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='index_daily_values'").fetchone()
        variants=tuple(variants if variants is not None else self._variants_for_type(event.event_type))
        if has_values and sectors and variants:
            ids=[f"{sector}:{variant}" for sector in sectors for variant in variants]
            marks=",".join("?" for _ in ids)
            connection.execute(
                f"UPDATE index_daily_values SET quality_status='stale' WHERE index_id IN ({marks}) AND date>=?",
                (*ids,day))
        return cursor.lastrowid

    def ingest(self,event:SectorIndexEvent,*,change_reason="source ingestion"):
        if self.readonly: raise PermissionError("event repository is read-only")
        payload=_payload(event); encoded=_canonical(payload); now=_now()
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing=connection.execute("SELECT * FROM sector_index_events WHERE event_id=?",(event.event_id,)).fetchone()
            if existing is None:
                source=connection.execute(
                    """SELECT * FROM sector_index_events
                       WHERE source_id=? AND source_reference=? AND ins_code=? AND event_type=?""",
                    (event.source_id,event.source_reference,event.ins_code,event.event_type.value)).fetchone()
                if source:
                    if source["payload_json"]==encoded:
                        return {"created":False,"corrected":False,"revision":source["revision"]}
                    raise EventConflict("source identity already belongs to a different event payload")
                connection.execute(
                    """INSERT INTO sector_index_events
                    (event_id,ins_code,event_type,announcement_date,effective_date,ex_date,record_date,
                     source_id,source_reference,adjustment_factor,cash_amount,rights_value,old_shares,new_shares,
                     reference_price,subscription_price,successor_ins_code,event_status,confidence,
                     payload_json,revision,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
                    (event.event_id,event.ins_code,event.event_type.value,event.announcement_date,event.effective_date,
                     event.ex_date,event.record_date,event.source_id,event.source_reference,event.adjustment_factor,
                     event.cash_amount,event.rights_value,event.old_shares,event.new_shares,event.reference_price,
                     event.subscription_price,event.successor_ins_code,event.status.value,event.confidence.value,
                     encoded,now,now))
                if event.status in {EventStatus.VALIDATED,EventStatus.SCHEDULED,EventStatus.APPLIED} and self._ready_for_invalidation(event):
                    self._invalidate(connection,event,1,"new source event may affect historical index values")
                connection.execute(
                    "INSERT INTO sector_index_event_audit(event_id,action,from_status,to_status,details,created_at) VALUES(?,?,?,?,?,?)",
                    (event.event_id,"ingested",None,event.status.value,"initial source ingestion",now))
                return {"created":True,"corrected":False,"revision":1}

            if existing["payload_json"]==encoded:
                return {"created":False,"corrected":False,"revision":existing["revision"]}
            if not change_reason.strip(): raise ValueError("change_reason is required for event corrections")
            old_payload=json.loads(existing["payload_json"])
            revision=int(existing["revision"])+1
            old_status=existing["event_status"]
            connection.execute(
                """INSERT INTO sector_index_event_revisions
                (event_id,revision,old_payload_json,new_payload_json,change_reason,changed_at)
                VALUES(?,?,?,?,?,?)""",
                (event.event_id,revision,existing["payload_json"],encoded,change_reason,_now()))
            connection.execute(
                """UPDATE sector_index_events SET ins_code=?,event_type=?,announcement_date=?,effective_date=?,
                ex_date=?,record_date=?,source_id=?,source_reference=?,adjustment_factor=?,cash_amount=?,
                rights_value=?,old_shares=?,new_shares=?,reference_price=?,subscription_price=?,
                successor_ins_code=?,event_status=?,confidence=?,payload_json=?,revision=?,updated_at=?
                WHERE event_id=?""",
                (event.ins_code,event.event_type.value,event.announcement_date,event.effective_date,event.ex_date,
                 event.record_date,event.source_id,event.source_reference,event.adjustment_factor,event.cash_amount,
                 event.rights_value,event.old_shares,event.new_shares,event.reference_price,event.subscription_price,
                 event.successor_ins_code,event.status.value,event.confidence.value,encoded,revision,_now(),event.event_id))
            dates=[d for d in (self._impact_date(old_payload),self._impact_date(event)) if d]
            earliest=min(dates) if dates else None
            latest=max(dates) if dates else None
            if old_status=="applied" or (
                event.status in {EventStatus.VALIDATED,EventStatus.SCHEDULED,EventStatus.APPLIED}
                and self._ready_for_invalidation(event)
            ):
                old_variants=self._variants_for_type(old_payload.get("event_type"))
                new_variants=self._variants_for_type(event.event_type)
                variants=tuple(dict.fromkeys(old_variants+new_variants))
                self._invalidate(
                    connection,event,revision,f"corrected event: {change_reason}",
                    ins_codes=[old_payload["ins_code"],event.ins_code],
                    earliest_date=earliest,latest_date=latest,variants=variants)
            connection.execute(
                "INSERT INTO sector_index_event_audit(event_id,action,from_status,to_status,details,created_at) VALUES(?,?,?,?,?,?)",
                (event.event_id,"corrected",old_status,event.status.value,change_reason,_now()))
            return {"created":False,"corrected":True,"revision":revision}

    def bulk_ingest_detected(self,events):
        """Fast idempotent import for raw detected events; validation remains separate."""
        if self.readonly: raise PermissionError("event repository is read-only")
        rows=list(events)
        if any(event.status!=EventStatus.DETECTED for event in rows):
            raise ValueError("bulk_ingest_detected accepts detected events only")
        created=0; now=_now()
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for event in rows:
                payload=_payload(event); encoded=_canonical(payload)
                existing=connection.execute(
                    "SELECT payload_json FROM sector_index_events WHERE event_id=?",(event.event_id,)).fetchone()
                if existing:
                    if existing["payload_json"]==encoded: continue
                    raise EventConflict(f"event id already exists with different payload: {event.event_id}")
                source=connection.execute(
                    """SELECT event_id,payload_json FROM sector_index_events
                       WHERE source_id=? AND source_reference=? AND ins_code=? AND event_type=?""",
                    (event.source_id,event.source_reference,event.ins_code,event.event_type.value)).fetchone()
                if source:
                    if source["payload_json"]==encoded: continue
                    raise EventConflict(f"source identity conflict: {event.source_reference}")
                connection.execute(
                    """INSERT INTO sector_index_events
                    (event_id,ins_code,event_type,announcement_date,effective_date,ex_date,record_date,
                     source_id,source_reference,adjustment_factor,cash_amount,rights_value,old_shares,new_shares,
                     reference_price,subscription_price,successor_ins_code,event_status,confidence,
                     payload_json,revision,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
                    (event.event_id,event.ins_code,event.event_type.value,event.announcement_date,event.effective_date,
                     event.ex_date,event.record_date,event.source_id,event.source_reference,event.adjustment_factor,
                     event.cash_amount,event.rights_value,event.old_shares,event.new_shares,event.reference_price,
                     event.subscription_price,event.successor_ins_code,event.status.value,event.confidence.value,
                     encoded,now,now))
                connection.execute(
                    "INSERT INTO sector_index_event_audit(event_id,action,from_status,to_status,details,created_at) VALUES(?,?,?,?,?,?)",
                    (event.event_id,"bulk_detected_ingestion",None,event.status.value,"bulk source import",now))
                created+=1
        return created

    def transition(self,event_id,new_status:EventStatus,*,reason=""):
        if self.readonly: raise PermissionError("event repository is read-only")
        allowed={
            EventStatus.DETECTED:{EventStatus.VALIDATED,EventStatus.INCOMPLETE,EventStatus.REJECTED,EventStatus.CANCELLED},
            EventStatus.INCOMPLETE:{EventStatus.VALIDATED,EventStatus.REJECTED,EventStatus.CANCELLED},
            EventStatus.VALIDATED:{EventStatus.SCHEDULED,EventStatus.APPLIED,EventStatus.REJECTED,EventStatus.CANCELLED},
            EventStatus.SCHEDULED:{EventStatus.APPLIED,EventStatus.REJECTED,EventStatus.CANCELLED},
            EventStatus.APPLIED:{EventStatus.SUPERSEDED,EventStatus.CANCELLED},
            EventStatus.SUPERSEDED:set(),EventStatus.REJECTED:set(),EventStatus.CANCELLED:set()}
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row=connection.execute(
                "SELECT event_status,payload_json FROM sector_index_events WHERE event_id=?",(event_id,)).fetchone()
            if not row: raise KeyError(event_id)
            old=EventStatus(row["event_status"])
            if old==new_status: return False
            if new_status not in allowed[old]: raise ValueError(f"invalid event transition {old.value}->{new_status.value}")
            payload=json.loads(row["payload_json"]); payload["status"]=new_status.value
            now=_now()
            revision=int(connection.execute(
                "SELECT revision FROM sector_index_events WHERE event_id=?",(event_id,)).fetchone()["revision"])
            if old==EventStatus.APPLIED and new_status in {EventStatus.CANCELLED,EventStatus.SUPERSEDED}:
                next_revision=revision+1
                connection.execute(
                    """INSERT INTO sector_index_event_revisions
                    (event_id,revision,old_payload_json,new_payload_json,change_reason,changed_at)
                    VALUES(?,?,?,?,?,?)""",
                    (event_id,next_revision,row["payload_json"],_canonical(payload),
                     reason or f"event {new_status.value}",now))
                connection.execute(
                    "UPDATE sector_index_events SET event_status=?,payload_json=?,revision=?,updated_at=? WHERE event_id=?",
                    (new_status.value,_canonical(payload),next_revision,now,event_id))
                current=self._from_row(connection.execute(
                    "SELECT * FROM sector_index_events WHERE event_id=?",(event_id,)).fetchone())
                self._invalidate(connection,current,next_revision,reason or f"applied event {new_status.value}")
            else:
                connection.execute(
                    "UPDATE sector_index_events SET event_status=?,payload_json=?,updated_at=? WHERE event_id=?",
                    (new_status.value,_canonical(payload),now,event_id))
            connection.execute(
                "INSERT INTO sector_index_event_audit(event_id,action,from_status,to_status,details,created_at) VALUES(?,?,?,?,?,?)",
                (event_id,"status_transition",old.value,new_status.value,reason,now))
            return True

    def record_application(self,event_id,calculation_fingerprint,explanation):
        if self.readonly: raise PermissionError("event repository is read-only")
        if not str(explanation).strip():
            raise ValueError("adjustment explanation is required")
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row=connection.execute(
                "SELECT event_status,payload_json FROM sector_index_events WHERE event_id=?",(event_id,)).fetchone()
            if not row: raise KeyError(event_id)
            if row["event_status"] not in {"validated","scheduled","applied"}:
                raise ValueError("only validated/scheduled events can be applied")
            cursor=connection.execute(
                """INSERT OR IGNORE INTO sector_index_event_applications
                (event_id,calculation_fingerprint,applied_on,adjustment_explanation) VALUES(?,?,?,?)""",
                (event_id,calculation_fingerprint,_now(),explanation))
            payload=json.loads(row["payload_json"]); payload["status"]=EventStatus.APPLIED.value
            connection.execute(
                "UPDATE sector_index_events SET event_status='applied',payload_json=?,updated_at=? WHERE event_id=?",
                (_canonical(payload),_now(),event_id))
            connection.execute(
                "INSERT INTO sector_index_event_audit(event_id,action,from_status,to_status,details,created_at) VALUES(?,?,?,?,?,?)",
                (event_id,"application_recorded",row["event_status"],"applied",explanation,_now()))
            return cursor.rowcount==1

    def events(self,ins_code=None,start_date=None,end_date=None,statuses=None):
        clauses,args=[],[]
        if ins_code: clauses.append("ins_code=?"); args.append(ins_code)
        date_expr="CASE WHEN event_type='cash_dividend' THEN ex_date ELSE effective_date END"
        if start_date: clauses.append(date_expr+">=?"); args.append(start_date)
        if end_date: clauses.append(date_expr+"<=?"); args.append(end_date)
        if statuses:
            clauses.append("event_status IN ("+",".join("?" for _ in statuses)+")")
            args.extend(status.value for status in statuses)
        sql="SELECT * FROM sector_index_events"
        if clauses: sql+=" WHERE "+" AND ".join(clauses)
        sql+=" ORDER BY "+date_expr+",event_id"
        with self.connect() as connection: rows=connection.execute(sql,args).fetchall()
        return [self._from_row(row) for row in rows]

    def rebuild_requests(self,status="pending"):
        with self.connect() as connection:
            rows=connection.execute(
                "SELECT * FROM sector_index_rebuild_requests WHERE status=? ORDER BY earliest_affected_date,request_id",
                (status,)).fetchall()
        return [dict(row)|{"affected_sector_codes":json.loads(row["affected_sector_codes_json"])} for row in rows]

    def complete_rebuild_request(self,request_id,*,note):
        if self.readonly: raise PermissionError("event repository is read-only")
        with self.connect() as connection:
            cursor=connection.execute(
                "UPDATE sector_index_rebuild_requests SET status='completed',reason=reason||? WHERE request_id=? AND status='pending'",
                (f"; {note}",request_id))
            return cursor.rowcount==1

    def active_suspension_event(self,ins_code,day):
        rows=self.events(ins_code=ins_code,end_date=day,statuses=[
            EventStatus.VALIDATED,EventStatus.SCHEDULED,EventStatus.APPLIED])
        rows.sort(key=lambda event: (
            event.effective_date or "",
            0 if event.event_type==SectorIndexEventType.TRADING_SUSPENSION else 1,
            event.event_id,
        ))
        active=None
        for event in rows:
            if event.event_type==SectorIndexEventType.TRADING_SUSPENSION:
                active=event
            elif event.event_type==SectorIndexEventType.TRADING_RESUMPTION:
                active=None
        return active

    def is_suspended(self,ins_code,day):
        return self.active_suspension_event(ins_code,day) is not None

    def data_quality_report(self):
        with self.connect() as connection:
            rows=connection.execute("SELECT * FROM sector_index_events").fetchall()
            revisions=connection.execute("SELECT COUNT(*) FROM sector_index_event_revisions").fetchone()[0]
            audits=connection.execute("SELECT COUNT(*) FROM sector_index_event_audit").fetchone()[0]
            pending=connection.execute(
                "SELECT COUNT(*) FROM sector_index_rebuild_requests WHERE status='pending'").fetchone()[0]
        return {
            "events":len(rows),"event_status_counts":_counts(row["event_status"] for row in rows),
            "confidence_counts":_counts(row["confidence"] for row in rows),
            "missing_effective_dates":sum(not (row["ex_date"] if row["event_type"]=="cash_dividend" else row["effective_date"]) for row in rows),
            "cash_dividends_missing_ex_date":sum(row["event_type"]=="cash_dividend" and not row["ex_date"] for row in rows),
            "cash_dividends_missing_amount":sum(row["event_type"]=="cash_dividend" and not row["cash_amount"] for row in rows),
            "share_events_missing_share_counts":sum(
                row["event_type"] in {"retained_earnings_increase","cash_capital_increase","rights_issue","issued_shares_change"}
                and (not row["old_shares"] or not row["new_shares"]) for row in rows),
            "rights_events_missing_valuation":sum(
                row["event_type"] in {"cash_capital_increase","rights_issue"}
                and (not row["rights_value"] or not row["subscription_price"] or not row["reference_price"])
                for row in rows),
            "revisions":revisions,"audit_entries":audits,"pending_rebuild_requests":pending,
            "unsupported_event_types":sorted({row["event_type"] for row in rows
                if row["event_type"] in {"merger","special_distribution","unknown"}}),
            "conflicting_source_payloads":_conflicting_source_payloads(rows),
        }
