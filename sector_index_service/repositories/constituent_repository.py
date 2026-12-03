import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from ..models.constituent import Constituent, MembershipConfidence, SectorIndexConstituent


class MembershipConflict(ValueError):
    pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS sector_index_constituents (
 index_id TEXT NOT NULL,sector_code TEXT NOT NULL,ins_code TEXT NOT NULL,
 valid_from TEXT NOT NULL,valid_to TEXT,initial_weight TEXT,
 adjustment_factor TEXT NOT NULL DEFAULT '1',membership_source TEXT NOT NULL,
 membership_confidence TEXT NOT NULL,valid_to_source_reference TEXT,valid_to_confidence TEXT,
 created_at TEXT NOT NULL,updated_at TEXT NOT NULL,
 PRIMARY KEY(index_id,ins_code,valid_from),CHECK(valid_to IS NULL OR valid_to>valid_from)
);
CREATE INDEX IF NOT EXISTS idx_sector_constituents_asof ON sector_index_constituents(index_id,valid_from,valid_to);
CREATE INDEX IF NOT EXISTS idx_sector_constituents_instrument ON sector_index_constituents(ins_code,valid_from,valid_to);
CREATE INDEX IF NOT EXISTS idx_sector_constituents_sector ON sector_index_constituents(sector_code,valid_from,valid_to);
CREATE TABLE IF NOT EXISTS sector_index_membership_issues (
 issue_id INTEGER PRIMARY KEY AUTOINCREMENT,ins_code TEXT NOT NULL,observed_sector_code TEXT,
 source_reference TEXT NOT NULL,confidence TEXT NOT NULL,reason TEXT NOT NULL,
 recorded_at TEXT NOT NULL,resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_membership_issues_instrument ON sector_index_membership_issues(ins_code,resolved_at);
"""


def _now():
    return datetime.now(timezone.utc).isoformat()


class ConstituentRepository:
    def __init__(self,path,*,initialize=True,readonly=False):
        self.path,self.readonly=str(path),readonly
        if initialize:
            Path(self.path).parent.mkdir(parents=True,exist_ok=True)
            with self.connect() as connection:
                connection.executescript(SCHEMA)
                columns={r["name"] for r in connection.execute("PRAGMA table_info(sector_index_constituents)")}
                for name,ddl in {
                    "valid_to_source_reference":"TEXT","valid_to_confidence":"TEXT"
                }.items():
                    if name not in columns:
                        connection.execute(f"ALTER TABLE sector_index_constituents ADD COLUMN {name} {ddl}")
                connection.execute("""CREATE TABLE IF NOT EXISTS index_constituents(
                    ins_code TEXT NOT NULL,group_code TEXT NOT NULL,valid_from TEXT NOT NULL,
                    valid_to TEXT,inclusion_reason TEXT,exclusion_reason TEXT,
                    PRIMARY KEY(ins_code,group_code,valid_from))""")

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
    def _model(row):
        return SectorIndexConstituent(
            index_id=row["index_id"],sector_code=row["sector_code"],ins_code=row["ins_code"],
            valid_from=row["valid_from"],valid_to=row["valid_to"],initial_weight=row["initial_weight"],
            adjustment_factor=row["adjustment_factor"],membership_source=row["membership_source"],
            membership_confidence=MembershipConfidence(row["membership_confidence"]),
            valid_to_source_reference=row["valid_to_source_reference"],
            valid_to_confidence=MembershipConfidence(row["valid_to_confidence"]) if row["valid_to_confidence"] else None)

    @staticmethod
    def _overlap(a_start,a_end,b_start,b_end):
        return (a_end is None or b_start<a_end) and (b_end is None or a_start<b_end)

    def save_membership(self,item):
        if self.readonly: raise PermissionError("constituent repository is read-only")
        now=_now()
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            existing=c.execute(
                "SELECT * FROM sector_index_constituents WHERE index_id=? AND ins_code=? AND valid_from=?",
                (item.index_id,item.ins_code,item.valid_from)).fetchone()
            expected=(item.sector_code,item.valid_to,item.initial_weight,item.adjustment_factor,
                      item.membership_source,item.membership_confidence.value,
                      item.valid_to_source_reference,item.valid_to_confidence.value if item.valid_to_confidence else None)
            if existing:
                actual=tuple(existing[k] for k in ("sector_code","valid_to","initial_weight","adjustment_factor",
                    "membership_source","membership_confidence","valid_to_source_reference","valid_to_confidence"))
                if actual==expected: return False
                raise MembershipConflict("membership primary key already exists with different content")
            family=item.index_family
            rows=c.execute("SELECT * FROM sector_index_constituents WHERE ins_code=? AND index_id LIKE ?",
                           (item.ins_code,f"%:{family}")).fetchall()
            for row in rows:
                if self._overlap(item.valid_from,item.valid_to,row["valid_from"],row["valid_to"]):
                    raise MembershipConflict(f"overlapping membership for {item.ins_code}/{family}: {row['sector_code']} vs {item.sector_code}")
            c.execute("""INSERT INTO sector_index_constituents
                (index_id,sector_code,ins_code,valid_from,valid_to,initial_weight,adjustment_factor,
                 membership_source,membership_confidence,valid_to_source_reference,valid_to_confidence,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (item.index_id,item.sector_code,item.ins_code,item.valid_from,item.valid_to,item.initial_weight,
                 item.adjustment_factor,item.membership_source,item.membership_confidence.value,
                 item.valid_to_source_reference,item.valid_to_confidence.value if item.valid_to_confidence else None,now,now))
            return True

    def bulk_save_memberships(self,items):
        """Validated batch insert used by controlled imports and scale benchmarks."""
        if self.readonly: raise PermissionError("constituent repository is read-only")
        items=list(items)
        seen={}
        for item in items:
            key=(item.index_id,item.ins_code,item.valid_from)
            if key in seen and seen[key]!=item:
                raise MembershipConflict("conflicting duplicate membership inside batch")
            seen[key]=item
        unique=list(seen.values())
        grouped={}
        for item in unique:
            grouped.setdefault((item.ins_code,item.index_family),[]).append(item)
        for key,rows in grouped.items():
            rows.sort(key=lambda x:x.valid_from)
            for left,right in zip(rows,rows[1:]):
                if self._overlap(left.valid_from,left.valid_to,right.valid_from,right.valid_to):
                    raise MembershipConflict(f"overlapping membership inside batch: {key}")
        now=_now()
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            existing=c.execute("SELECT * FROM sector_index_constituents").fetchall()
            existing_by_key={(r["index_id"],r["ins_code"],r["valid_from"]):r for r in existing}
            existing_by_family={}
            for old in existing:
                key=(old["ins_code"],old["index_id"].rsplit(":",1)[-1])
                existing_by_family.setdefault(key,[]).append(old)
            for item in unique:
                key=(item.index_id,item.ins_code,item.valid_from)
                row=existing_by_key.get(key)
                if row:
                    expected=(item.sector_code,item.valid_to,item.initial_weight,item.adjustment_factor,
                              item.membership_source,item.membership_confidence.value,
                              item.valid_to_source_reference,
                              item.valid_to_confidence.value if item.valid_to_confidence else None)
                    actual=tuple(row[k] for k in ("sector_code","valid_to","initial_weight","adjustment_factor",
                              "membership_source","membership_confidence","valid_to_source_reference","valid_to_confidence"))
                    if actual != expected:
                        raise MembershipConflict("existing membership conflicts with batch")
                else:
                    for old in existing_by_family.get((item.ins_code,item.index_family),[]):
                        if self._overlap(item.valid_from,item.valid_to,old["valid_from"],old["valid_to"]):
                            raise MembershipConflict(f"overlap with existing membership: {item.ins_code}")
            c.executemany("""INSERT OR IGNORE INTO sector_index_constituents
                (index_id,sector_code,ins_code,valid_from,valid_to,initial_weight,adjustment_factor,
                 membership_source,membership_confidence,valid_to_source_reference,valid_to_confidence,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [(x.index_id,x.sector_code,x.ins_code,x.valid_from,x.valid_to,x.initial_weight,x.adjustment_factor,
                  x.membership_source,x.membership_confidence.value,x.valid_to_source_reference,
                  x.valid_to_confidence.value if x.valid_to_confidence else None,now,now) for x in unique])
        return len(unique)

    def close_membership(self,index_id,ins_code,effective_date,*,source_reference,
                         confidence=MembershipConfidence.SOURCE_CONFIRMED):
        if self.readonly: raise PermissionError("constituent repository is read-only")
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("""SELECT * FROM sector_index_constituents WHERE index_id=? AND ins_code=?
                AND valid_to IS NULL ORDER BY valid_from DESC LIMIT 1""",(index_id,ins_code)).fetchone()
            if row is None: raise KeyError(f"active membership not found: {index_id}/{ins_code}")
            if effective_date<=row["valid_from"]: raise MembershipConflict("removal date must be after valid_from")
            c.execute("""UPDATE sector_index_constituents SET valid_to=?,valid_to_source_reference=?,
                valid_to_confidence=?,updated_at=? WHERE index_id=? AND ins_code=? AND valid_from=?""",
                (effective_date,source_reference,confidence.value,_now(),index_id,ins_code,row["valid_from"]))
            updated=dict(row)|{"valid_to":effective_date,"valid_to_source_reference":source_reference,
                               "valid_to_confidence":confidence.value}
            return self._model(updated)

    def change_group(self,ins_code,old_sector_code,new_sector_code,effective_date,*,
                     source_reference,confidence=MembershipConfidence.SOURCE_CONFIRMED,variants=None):
        if self.readonly: raise PermissionError("constituent repository is read-only")
        if old_sector_code==new_sector_code: raise ValueError("old and new sector codes must differ")
        variants=tuple(variants or ("sector_cap_price","sector_equal_price","sector_cap_total_return","sector_equal_total_return"))
        now,changed=_now(),[]
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            for variant in variants:
                old_id,new_id=f"{old_sector_code}:{variant}",f"{new_sector_code}:{variant}"
                row=c.execute("""SELECT * FROM sector_index_constituents WHERE index_id=? AND ins_code=?
                    AND valid_to IS NULL ORDER BY valid_from DESC LIMIT 1""",(old_id,ins_code)).fetchone()
                if row is None: raise KeyError(f"active previous membership not found: {old_id}/{ins_code}")
                if effective_date<=row["valid_from"]: raise MembershipConflict("group-change date must be after previous valid_from")
                conflicts=c.execute("""SELECT * FROM sector_index_constituents
                    WHERE ins_code=? AND index_id LIKE ? AND sector_code<>?""",
                    (ins_code,f"%:{variant}",old_sector_code)).fetchall()
                if any(self._overlap(effective_date,None,x["valid_from"],x["valid_to"]) for x in conflicts):
                    raise MembershipConflict(f"instrument already belongs to another sector at {effective_date}: {ins_code}/{variant}")
                c.execute("""UPDATE sector_index_constituents SET valid_to=?,valid_to_source_reference=?,
                    valid_to_confidence=?,updated_at=? WHERE index_id=? AND ins_code=? AND valid_from=?""",
                    (effective_date,source_reference,confidence.value,now,old_id,ins_code,row["valid_from"]))
                c.execute("""INSERT INTO sector_index_constituents
                    (index_id,sector_code,ins_code,valid_from,valid_to,initial_weight,adjustment_factor,
                     membership_source,membership_confidence,created_at,updated_at)
                    VALUES(?,?,?,?,NULL,NULL,'1',?,?,?,?)""",
                    (new_id,new_sector_code,ins_code,effective_date,source_reference,confidence.value,now,now))
                changed.append((old_id,new_id))
        return changed

    def record_unresolved(self,ins_code,observed_sector_code,source_reference,reason,
                          confidence=MembershipConfidence.INCOMPLETE):
        if self.readonly: raise PermissionError("constituent repository is read-only")
        with self.connect() as c:
            cur=c.execute("""INSERT INTO sector_index_membership_issues
                (ins_code,observed_sector_code,source_reference,confidence,reason,recorded_at)
                VALUES(?,?,?,?,?,?)""",
                (ins_code,observed_sector_code,source_reference,confidence.value,reason,_now()))
            return cur.lastrowid

    def membership_as_of(self,index_id,day,*,include_unverified=False):
        sql="""SELECT * FROM sector_index_constituents WHERE index_id=? AND valid_from<=?
               AND (valid_to IS NULL OR valid_to>?)"""
        args=[index_id,day,day]
        if not include_unverified: sql+=" AND membership_confidence IN ('verified','source_confirmed')"
        sql+=" ORDER BY ins_code"
        with self.connect() as c: rows=c.execute(sql,args).fetchall()
        return [self._model(r) for r in rows]

    def history(self,ins_code=None,sector_code=None,index_id=None):
        clauses,args=[],[]
        for field,value in (("ins_code",ins_code),("sector_code",sector_code),("index_id",index_id)):
            if value is not None: clauses.append(f"{field}=?"); args.append(value)
        sql="SELECT * FROM sector_index_constituents"
        if clauses: sql+=" WHERE "+" AND ".join(clauses)
        sql+=" ORDER BY index_id,ins_code,valid_from"
        with self.connect() as c: rows=c.execute(sql,args).fetchall()
        return [self._model(r) for r in rows]

    def to_phase1_constituents(self,index_id):
        return [Constituent(x.ins_code,x.sector_code,x.valid_from,x.valid_to) for x in self.history(index_id=index_id)
            if x.membership_confidence in {MembershipConfidence.VERIFIED,MembershipConfidence.SOURCE_CONFIRMED}]

    def data_quality_report(self):
        with self.connect() as c:
            rows=c.execute("SELECT * FROM sector_index_constituents").fetchall()
            issues=c.execute("SELECT confidence,COUNT(*) n FROM sector_index_membership_issues WHERE resolved_at IS NULL GROUP BY confidence").fetchall()
        overlaps=[]; grouped={}
        for row in rows:
            key=(row["ins_code"],row["index_id"].rsplit(":",1)[-1]); grouped.setdefault(key,[]).append(row)
        for key,items in grouped.items():
            items.sort(key=lambda x:x["valid_from"])
            for left,right in zip(items,items[1:]):
                if self._overlap(left["valid_from"],left["valid_to"],right["valid_from"],right["valid_to"]):
                    overlaps.append({"ins_code":key[0],"index_family":key[1],"left":left["sector_code"],"right":right["sector_code"]})
        return {"membership_records":len(rows),"unresolved_issues":sum(x["n"] for x in issues),
            "issue_confidence_counts":{x["confidence"]:x["n"] for x in issues},"overlaps":overlaps,
            "non_calculation_confidence":sum(x["membership_confidence"] not in {"verified","source_confirmed"} for x in rows),
            "closed_intervals_missing_exit_provenance":sum(bool(x["valid_to"]) and not x["valid_to_source_reference"] for x in rows)}

    # Phase 1 legacy compatibility.
    def save(self,item,inclusion_reason=None):
        if self.readonly: raise PermissionError("constituent repository is read-only")
        with self.connect() as c:
            c.execute("""INSERT INTO index_constituents(ins_code,group_code,valid_from,valid_to,inclusion_reason)
                VALUES(?,?,?,?,?) ON CONFLICT(ins_code,group_code,valid_from) DO UPDATE SET
                valid_to=excluded.valid_to,inclusion_reason=excluded.inclusion_reason""",
                (item.ins_code,item.group_code,item.valid_from,item.valid_to,inclusion_reason))

    def list(self,group_code=None,as_of=None):
        clauses,args=[],[]
        if group_code: clauses.append("group_code=?"); args.append(group_code)
        if as_of: clauses.append("valid_from<=? AND (valid_to IS NULL OR valid_to>?)"); args.extend([as_of,as_of])
        sql="SELECT ins_code,group_code,valid_from,valid_to FROM index_constituents"
        if clauses: sql+=" WHERE "+" AND ".join(clauses)
        with self.connect() as c: rows=c.execute(sql+" ORDER BY group_code,ins_code,valid_from",args).fetchall()
        return [Constituent(*row) for row in rows]
