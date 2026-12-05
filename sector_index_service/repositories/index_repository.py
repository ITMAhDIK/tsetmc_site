import math
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from ..models.index import IndexVariant
from ..observability import redis_client
from ..read_cache import invalidate_after_publication

SCHEMA = """
CREATE TABLE IF NOT EXISTS index_definitions(
 index_id TEXT PRIMARY KEY,group_code TEXT NOT NULL,variant TEXT NOT NULL,
 base_value REAL NOT NULL,base_date TEXT,rebalance_frequency TEXT NOT NULL,
 methodology_version TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS index_daily_values(
 index_id TEXT NOT NULL,date TEXT NOT NULL,value REAL NOT NULL,daily_return REAL,
 divisor REAL,aggregate_market_value REAL,constituent_count INTEGER NOT NULL,
 quality_status TEXT NOT NULL,cumulative_return REAL,
 input_fingerprint TEXT NOT NULL DEFAULT '',algorithm_version TEXT NOT NULL DEFAULT '1.0',
 PRIMARY KEY(index_id,date),FOREIGN KEY(index_id) REFERENCES index_definitions(index_id)
);
CREATE TABLE IF NOT EXISTS calculation_runs(
 run_id TEXT PRIMARY KEY,started_at TEXT NOT NULL,completed_at TEXT,
 status TEXT NOT NULL,range_start TEXT,range_end TEXT,input_fingerprint TEXT,error_summary TEXT
);
CREATE TABLE IF NOT EXISTS index_daily_values_staging(
 run_id TEXT NOT NULL,index_id TEXT NOT NULL,date TEXT NOT NULL,value REAL NOT NULL,
 daily_return REAL,divisor REAL,aggregate_market_value REAL,constituent_count INTEGER NOT NULL,
 quality_status TEXT NOT NULL,cumulative_return REAL,input_fingerprint TEXT NOT NULL,
 algorithm_version TEXT NOT NULL,PRIMARY KEY(run_id,index_id,date)
);
CREATE TABLE IF NOT EXISTS calculation_checkpoints(
 run_id TEXT PRIMARY KEY,last_completed_date TEXT NOT NULL,rows_written INTEGER NOT NULL,
 checksum TEXT NOT NULL,updated_at TEXT NOT NULL,
 FOREIGN KEY(run_id) REFERENCES calculation_runs(run_id)
);
CREATE INDEX IF NOT EXISTS idx_index_stage_run_date
 ON index_daily_values_staging(run_id,date);
CREATE TABLE IF NOT EXISTS index_publication_state(
 singleton_id INTEGER PRIMARY KEY CHECK(singleton_id=1),
 generation INTEGER NOT NULL DEFAULT 0, published_at TEXT
);
INSERT OR IGNORE INTO index_publication_state(singleton_id,generation) VALUES(1,0);
CREATE TABLE IF NOT EXISTS instrument_metadata(
 ins_code TEXT PRIMARY KEY, symbol TEXT, instrument_name TEXT, market TEXT,
 source TEXT, source_as_of TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS sector_metadata(
 group_code TEXT PRIMARY KEY, sector_name TEXT NOT NULL, source TEXT NOT NULL,
 source_as_of TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS constituent_weight_history(
 index_id TEXT NOT NULL, ins_code TEXT NOT NULL, valid_from TEXT NOT NULL,
 valid_to TEXT, weight REAL NOT NULL CHECK(weight>=0 AND weight<=1),
 weight_kind TEXT NOT NULL, source TEXT NOT NULL,
 PRIMARY KEY(index_id,ins_code,valid_from)
);
CREATE TABLE IF NOT EXISTS index_data_quality(
 index_id TEXT NOT NULL, date TEXT NOT NULL, expected_constituents INTEGER,
 observed_constituents INTEGER NOT NULL, coverage_ratio REAL,
 missing_observations INTEGER, quality_status TEXT NOT NULL,
 calculated_at TEXT, PRIMARY KEY(index_id,date)
);
CREATE TABLE IF NOT EXISTS member_daily_analytics(
 index_id TEXT NOT NULL, date TEXT NOT NULL, ins_code TEXT NOT NULL,
 member_return REAL, prior_weight REAL, membership_valid_from TEXT NOT NULL,
 membership_valid_to TEXT, membership_source TEXT NOT NULL,
 membership_confidence TEXT NOT NULL, quality_status TEXT NOT NULL,
 price_source_reference TEXT NOT NULL, input_fingerprint TEXT NOT NULL,
 algorithm_version TEXT NOT NULL, PRIMARY KEY(index_id,date,ins_code),
 FOREIGN KEY(index_id) REFERENCES index_definitions(index_id)
);
CREATE INDEX IF NOT EXISTS idx_member_analytics_date_index
 ON member_daily_analytics(date,index_id);
CREATE INDEX IF NOT EXISTS idx_member_analytics_instrument_date
 ON member_daily_analytics(ins_code,date);
"""


class IndexRepository:
    """Service-owned SQLite persistence. Production source DBs must never be passed here."""

    def __init__(self, path, *, initialize=True, readonly=False):
        self.path = str(path)
        self.readonly = readonly
        if initialize:
            if readonly:
                raise ValueError("readonly repository cannot initialize schema")
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            with self.connect() as connection:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.executescript(SCHEMA)
                existing = {
                    row[1] for row in connection.execute("PRAGMA table_info(index_daily_values)")
                }
                additions = {
                    "cumulative_return": "REAL",
                    "input_fingerprint": "TEXT NOT NULL DEFAULT ''",
                    "algorithm_version": "TEXT NOT NULL DEFAULT '1.0'",
                }
                for name, declaration in additions.items():
                    if name not in existing:
                        connection.execute(
                            f"ALTER TABLE index_daily_values ADD COLUMN {name} {declaration}"
                        )

    @contextmanager
    def connect(self):
        if self.readonly:
            uri = Path(self.path).resolve().as_uri() + "?mode=ro"
            connection = sqlite3.connect(uri, uri=True, timeout=10)
            connection.execute("PRAGMA query_only=ON")
        else:
            connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        if not self.readonly:
            connection.execute("PRAGMA synchronous=NORMAL")
        try:
            yield connection
            if not self.readonly:
                connection.commit()
        except Exception:
            if not self.readonly:
                connection.rollback()
            raise
        finally:
            connection.close()

    def _writable(self):
        if self.readonly:
            raise PermissionError("index repository is read-only")

    @staticmethod
    def _definition_rows(definitions):
        return [
            (x.index_id, x.group_code, x.variant.value, x.base_value, x.base_date,
             x.rebalance_frequency, x.methodology_version)
            for x in definitions
        ]

    @staticmethod
    def _value_rows(values):
        return [
            (x.index_id, x.date, x.value, x.daily_return, x.divisor,
             x.aggregate_market_value, x.constituent_count, x.quality_status,
             x.cumulative_return, x.input_fingerprint, x.algorithm_version)
            for x in values
        ]

    def save_definition(self, definition):
        self._writable()
        with self.connect() as c:
            c.execute(
                """INSERT INTO index_definitions VALUES(?,?,?,?,?,?,?,1)
                ON CONFLICT(index_id) DO UPDATE SET group_code=excluded.group_code,
                variant=excluded.variant,base_value=excluded.base_value,
                base_date=excluded.base_date,rebalance_frequency=excluded.rebalance_frequency,
                methodology_version=excluded.methodology_version,active=1""",
                self._definition_rows([definition])[0],
            )

    def save_values(self, values):
        self._writable()
        rows = self._value_rows(values)
        if not rows:
            return 0
        with self.connect() as c:
            c.executemany(
                """INSERT INTO index_daily_values
                (index_id,date,value,daily_return,divisor,aggregate_market_value,
                 constituent_count,quality_status,cumulative_return,input_fingerprint,
                 algorithm_version) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(index_id,date) DO UPDATE SET value=excluded.value,
                daily_return=excluded.daily_return,divisor=excluded.divisor,
                aggregate_market_value=excluded.aggregate_market_value,
                constituent_count=excluded.constituent_count,quality_status=excluded.quality_status,
                cumulative_return=excluded.cumulative_return,input_fingerprint=excluded.input_fingerprint,
                algorithm_version=excluded.algorithm_version""", rows,
            )
        return len(rows)

    def member_analytics(self, index_id, *, start_date=None, end_date=None, quality_status=None, limit=100000):
        """Read the immutable published per-member analytical inputs for one index."""
        clauses, args = ["index_id=?"], [index_id]
        if start_date:
            clauses.append("date>=?")
            args.append(start_date)
        if end_date:
            clauses.append("date<=?")
            args.append(end_date)
        if quality_status:
            clauses.append("quality_status=?")
            args.append(quality_status)
        if not 1 <= limit <= 500000:
            raise ValueError("limit must be between 1 and 500000")
        args.append(limit)
        with self.connect() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT * FROM member_daily_analytics WHERE " + " AND ".join(clauses) +
                " ORDER BY date,ins_code LIMIT ?", args
            )]

    def history(self, index_id, start_date=None, end_date=None):
        clauses, args = ["index_id=?"], [index_id]
        if start_date:
            clauses.append("date>=?")
            args.append(start_date)
        if end_date:
            clauses.append("date<=?")
            args.append(end_date)
        with self.connect() as c:
            return [dict(row) for row in c.execute(
                "SELECT * FROM index_daily_values WHERE " + " AND ".join(clauses) +
                " ORDER BY date", args
            )]

    def definitions(self, group_code=None):
        sql, args = "SELECT * FROM index_definitions WHERE active=1", []
        if group_code:
            sql += " AND group_code=?"
            args.append(group_code)
        with self.connect() as c:
            return [dict(row) for row in c.execute(
                sql + " ORDER BY group_code,variant", args
            )]

    def save_calculation_batch(self, definitions, values):
        self._writable()
        definition_rows, value_rows = self._definition_rows(definitions), self._value_rows(values)
        with self.connect() as c:
            self._upsert_definitions(c, definition_rows)
            self._upsert_values(c, value_rows)
        return len(value_rows)

    @staticmethod
    def _upsert_definitions(c, rows):
        c.executemany(
            """INSERT INTO index_definitions
            (index_id,group_code,variant,base_value,base_date,rebalance_frequency,methodology_version,active)
            VALUES(?,?,?,?,?,?,?,1)
            ON CONFLICT(index_id) DO UPDATE SET group_code=excluded.group_code,
            variant=excluded.variant,base_value=excluded.base_value,base_date=excluded.base_date,
            rebalance_frequency=excluded.rebalance_frequency,
            methodology_version=excluded.methodology_version,active=1""", rows,
        )

    @staticmethod
    def _upsert_values(c, rows):
        c.executemany(
            """INSERT INTO index_daily_values
            (index_id,date,value,daily_return,divisor,aggregate_market_value,
             constituent_count,quality_status,cumulative_return,input_fingerprint,
             algorithm_version) VALUES(?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(index_id,date) DO UPDATE SET value=excluded.value,
            daily_return=excluded.daily_return,divisor=excluded.divisor,
            aggregate_market_value=excluded.aggregate_market_value,
            constituent_count=excluded.constituent_count,quality_status=excluded.quality_status,
            cumulative_return=excluded.cumulative_return,input_fingerprint=excluded.input_fingerprint,
            algorithm_version=excluded.algorithm_version""", rows,
        )

    def prepare_run(self, run_id, started_at, start, end, fingerprint):
        self._writable()
        with self.connect() as c:
            row = c.execute(
                "SELECT status,input_fingerprint FROM calculation_runs WHERE run_id=?", (run_id,)
            ).fetchone()
            if row and row["input_fingerprint"] != fingerprint:
                raise ValueError("run id is already associated with a different input fingerprint")
            if row and row["status"] == "success":
                return {"already_complete": True, "checkpoint": None}
            c.execute(
                """INSERT INTO calculation_runs
                (run_id,started_at,status,range_start,range_end,input_fingerprint,error_summary)
                VALUES(?,?,'running',?,?,?,NULL)
                ON CONFLICT(run_id) DO UPDATE SET status='running',completed_at=NULL,error_summary=NULL""",
                (run_id, started_at, start, end, fingerprint),
            )
            cp = c.execute(
                "SELECT last_completed_date,rows_written,checksum FROM calculation_checkpoints WHERE run_id=?",
                (run_id,),
            ).fetchone()
            if cp:
                staged = c.execute(
                    "SELECT COUNT(*) AS n,MAX(date) AS last_date FROM index_daily_values_staging WHERE run_id=?",
                    (run_id,),
                ).fetchone()
                if staged["n"] != cp["rows_written"] or staged["last_date"] != cp["last_completed_date"]:
                    raise ValueError("checkpoint does not match staged rows; refusing unsafe resume")
            return {
                "already_complete": False,
                "checkpoint": dict(cp) if cp else None,
            }

    def save_stage_batch_and_checkpoint(self, run_id, values, last_date, rows_written, checksum, updated_at):
        self._writable()
        rows = [
            (run_id, *row) for row in self._value_rows(values)
        ]
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            c.executemany(
                """INSERT INTO index_daily_values_staging
                (run_id,index_id,date,value,daily_return,divisor,aggregate_market_value,
                 constituent_count,quality_status,cumulative_return,input_fingerprint,algorithm_version)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(run_id,index_id,date) DO UPDATE SET
                value=excluded.value,daily_return=excluded.daily_return,divisor=excluded.divisor,
                aggregate_market_value=excluded.aggregate_market_value,
                constituent_count=excluded.constituent_count,quality_status=excluded.quality_status,
                cumulative_return=excluded.cumulative_return,input_fingerprint=excluded.input_fingerprint,
                algorithm_version=excluded.algorithm_version""", rows,
            )
            c.execute(
                """INSERT INTO calculation_checkpoints
                (run_id,last_completed_date,rows_written,checksum,updated_at) VALUES(?,?,?,?,?)
                ON CONFLICT(run_id) DO UPDATE SET last_completed_date=excluded.last_completed_date,
                rows_written=excluded.rows_written,checksum=excluded.checksum,updated_at=excluded.updated_at""",
                (run_id, last_date, rows_written, checksum, updated_at),
            )
        return len(rows)

    def promote_run(self, run_id, definitions, completed_at, *, instrument_metadata=(), weight_history=(), data_quality=(), sector_metadata=(), member_analytics=()):
        """Atomically publish a complete staged generation, preserving old output until commit."""
        self._writable()
        definition_rows = self._definition_rows(definitions)
        if not definition_rows:
            raise ValueError("cannot promote a run without definitions")
        sector_metadata = list(sector_metadata or ())
        seen_sector_codes = set()
        for item in sector_metadata:
            code = str(item.get("group_code") or "").strip()
            name = str(item.get("sector_name") or "").strip()
            source = str(item.get("source") or "").strip()
            if (
                not code or not name or not source or code in seen_sector_codes
                or code != definitions[0].group_code
            ):
                raise ValueError("sector metadata requires the published group code, a unique name and provenance")
            seen_sector_codes.add(code)
        data_quality = list(data_quality or ())
        normalized_quality = []
        for item in data_quality:
            expected = item.get("expected_constituents")
            observed = int(item["observed_constituents"])
            supplied_ratio = item.get("coverage_ratio")
            supplied_missing = item.get("missing_observations")
            if observed < 0:
                raise ValueError("observed constituent count cannot be negative")
            if expected is None:
                if supplied_ratio is not None or supplied_missing is not None:
                    raise ValueError("coverage ratio and missing count require an expected constituent denominator")
                status = "coverage_unknown"
                missing = None
                ratio = None
            else:
                expected = int(expected)
                if expected <= 0 or observed < 0 or observed > expected:
                    raise ValueError("coverage counts are outside the valid range")
                ratio = observed / expected
                missing = expected - observed
                if supplied_ratio is not None and (
                    not math.isfinite(float(supplied_ratio))
                    or not math.isclose(float(supplied_ratio), ratio, rel_tol=1e-9, abs_tol=1e-9)
                ):
                    raise ValueError("coverage ratio does not reconcile with observed and expected constituents")
                if supplied_missing is not None and int(supplied_missing) != missing:
                    raise ValueError("coverage missing count does not reconcile with expected constituents")
                status = "complete" if missing == 0 else "incomplete"
            normalized_quality.append({
                **item, "expected_constituents": expected,
                "observed_constituents": observed, "coverage_ratio": ratio,
                "missing_observations": missing, "quality_status": status,
            })
        data_quality = normalized_quality
        group_code = definitions[0].group_code
        all_index_ids = [f"{group_code}:{variant.value}" for variant in IndexVariant]
        placeholders = ",".join("?" for _ in all_index_ids)
        index_ids = [row[0] for row in definition_rows]
        selected_placeholders = ",".join("?" for _ in index_ids)
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            staged = c.execute(
                "SELECT COUNT(*) AS n FROM index_daily_values_staging WHERE run_id=?", (run_id,)
            ).fetchone()["n"]
            if staged == 0:
                raise ValueError("cannot promote an empty calculation run")
            staged_counts = {
                (row["index_id"], row["date"]): int(row["constituent_count"])
                for row in c.execute(
                    "SELECT index_id,date,constituent_count FROM index_daily_values_staging "
                    "WHERE run_id=? AND index_id IN (" + selected_placeholders + ")",
                    [run_id, *index_ids],
                )
            }
            seen_quality_keys = set()
            for item in data_quality:
                key = (item["index_id"], item["date"])
                if key in seen_quality_keys:
                    raise ValueError("duplicate data quality row for index/date")
                seen_quality_keys.add(key)
                if key not in staged_counts:
                    raise ValueError("data quality row has no matching staged index observation")
                if int(item["observed_constituents"]) != staged_counts[key]:
                    raise ValueError("data quality observed count does not match calculated constituents")
            c.execute("UPDATE index_definitions SET active=0 WHERE group_code=?", (group_code,))
            c.execute(f"DELETE FROM index_daily_values WHERE index_id IN ({placeholders})", all_index_ids)
            self._upsert_definitions(c, definition_rows)
            c.execute(
                f"""INSERT INTO index_daily_values
                (index_id,date,value,daily_return,divisor,aggregate_market_value,
                 constituent_count,quality_status,cumulative_return,input_fingerprint,algorithm_version)
                SELECT index_id,date,value,daily_return,divisor,aggregate_market_value,
                 constituent_count,quality_status,cumulative_return,input_fingerprint,algorithm_version
                FROM index_daily_values_staging WHERE run_id=? AND index_id IN ({selected_placeholders})""",
                [run_id, *index_ids],
            )
            c.execute("DELETE FROM index_daily_values_staging WHERE run_id=?", (run_id,))
            c.execute("DELETE FROM calculation_checkpoints WHERE run_id=?", (run_id,))
            c.execute(
                "UPDATE index_publication_state SET generation=generation+1,published_at=? WHERE singleton_id=1",
                (completed_at,),
            )
            c.execute(
                f"DELETE FROM index_data_quality WHERE index_id IN ({selected_placeholders})",
                index_ids,
            )
            c.execute(
                f"DELETE FROM member_daily_analytics WHERE index_id IN ({selected_placeholders})",
                index_ids,
            )
            c.execute(
                f"DELETE FROM constituent_weight_history WHERE index_id IN ({selected_placeholders})",
                index_ids,
            )
            if sector_metadata:
                c.executemany(
                    """INSERT INTO sector_metadata
                    (group_code,sector_name,source,source_as_of,updated_at)
                    VALUES(?,?,?,?,?)
                    ON CONFLICT(group_code) DO UPDATE SET
                    sector_name=excluded.sector_name,source=excluded.source,
                    source_as_of=excluded.source_as_of,updated_at=excluded.updated_at""",
                    [(x["group_code"], x["sector_name"], x["source"],
                      x.get("source_as_of"), x.get("updated_at", completed_at))
                     for x in sector_metadata],
                )
            if instrument_metadata:
                c.executemany(
                    """INSERT INTO instrument_metadata
                    (ins_code,symbol,instrument_name,market,source,source_as_of,updated_at)
                    VALUES(?,?,?,?,?,?,?)
                    ON CONFLICT(ins_code) DO UPDATE SET symbol=excluded.symbol,
                    instrument_name=excluded.instrument_name,market=excluded.market,
                    source=excluded.source,source_as_of=excluded.source_as_of,
                    updated_at=excluded.updated_at""",
                    [(x["ins_code"],x.get("symbol"),x.get("instrument_name"),x.get("market"),
                      x["source"],x.get("source_as_of"),x.get("updated_at",completed_at))
                     for x in instrument_metadata],
                )
            if weight_history:
                c.executemany(
                    """INSERT INTO constituent_weight_history
                    (index_id,ins_code,valid_from,valid_to,weight,weight_kind,source)
                    VALUES(?,?,?,?,?,?,?)
                    ON CONFLICT(index_id,ins_code,valid_from) DO UPDATE SET
                    valid_to=excluded.valid_to,weight=excluded.weight,
                    weight_kind=excluded.weight_kind,source=excluded.source""",
                    [(x["index_id"],x["ins_code"],x["valid_from"],x.get("valid_to"),
                      float(x["weight"]),x["weight_kind"],x["source"])
                     for x in weight_history],
                )
            if member_analytics:
                seen_analytics = set()
                analytics_rows = []
                for item in member_analytics:
                    key = (item["index_id"], item["date"], item["ins_code"])
                    if key in seen_analytics:
                        raise ValueError("duplicate member analytics row")
                    seen_analytics.add(key)
                    if item["index_id"] not in index_ids:
                        raise ValueError("member analytics row references an unpublished index")
                    member_return = item.get("member_return")
                    prior_weight = item.get("prior_weight")
                    if member_return is not None and not math.isfinite(float(member_return)):
                        raise ValueError("member return must be finite")
                    if prior_weight is not None and (
                        not math.isfinite(float(prior_weight)) or not 0 <= float(prior_weight) <= 1
                    ):
                        raise ValueError("prior weight must be finite and in [0,1]")
                    analytics_rows.append((
                        item["index_id"], item["date"], item["ins_code"], member_return,
                        prior_weight, item["membership_valid_from"], item.get("membership_valid_to"),
                        item["membership_source"], item["membership_confidence"],
                        item["quality_status"], item["price_source_reference"],
                        item["input_fingerprint"], item["algorithm_version"],
                    ))
                c.executemany(
                    """INSERT INTO member_daily_analytics
                    (index_id,date,ins_code,member_return,prior_weight,membership_valid_from,
                     membership_valid_to,membership_source,membership_confidence,quality_status,
                     price_source_reference,input_fingerprint,algorithm_version)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    analytics_rows,
                )
            if data_quality:
                c.executemany(
                    """INSERT INTO index_data_quality
                    (index_id,date,expected_constituents,observed_constituents,coverage_ratio,
                     missing_observations,quality_status,calculated_at)
                    VALUES(?,?,?,?,?,?,?,?)
                    ON CONFLICT(index_id,date) DO UPDATE SET
                    expected_constituents=excluded.expected_constituents,
                    observed_constituents=excluded.observed_constituents,
                    coverage_ratio=excluded.coverage_ratio,
                    missing_observations=excluded.missing_observations,
                    quality_status=excluded.quality_status,calculated_at=excluded.calculated_at""",
                    [(x["index_id"],x["date"],x.get("expected_constituents"),
                      int(x["observed_constituents"]),x.get("coverage_ratio"),
                      x.get("missing_observations"),x["quality_status"],
                      x.get("calculated_at",completed_at)) for x in data_quality],
                )
            c.execute(
                f"""INSERT OR IGNORE INTO index_data_quality
                (index_id,date,expected_constituents,observed_constituents,coverage_ratio,
                 missing_observations,quality_status,calculated_at)
                SELECT index_id,date,NULL,constituent_count,NULL,NULL,'coverage_unknown',?
                FROM index_daily_values WHERE index_id IN ({selected_placeholders})""",
                [completed_at, *index_ids],
            )
            c.execute(
                "UPDATE calculation_runs SET status='success',completed_at=?,error_summary=NULL WHERE run_id=?",
                (completed_at, run_id),
            )
            exists = c.execute("SELECT 1 FROM calculation_runs WHERE run_id=?", (run_id,)).fetchone()
            if exists is None:
                raise KeyError(f"calculation run not found: {run_id}")
        # The API mounts the published SQLite snapshot immutable/read-only.
        # Checkpoint WAL after the commit so readers never depend on writable -shm files.
        with self.connect() as checkpoint_connection:
            checkpoint = checkpoint_connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if checkpoint is not None and int(checkpoint[0]) != 0:
                raise RuntimeError("SQLite WAL checkpoint was busy after index publication")
        try:
            client = redis_client()
            if client is not None:
                with self.connect() as c:
                    generation = c.execute(
                        "SELECT generation FROM index_publication_state WHERE singleton_id=1"
                    ).fetchone()[0]
                invalidate_after_publication(client, int(generation))
        except Exception:
            # Publication is durable; versioned keys prevent stale reads if Redis is down.
            pass
        return staged

    def fail_run(self, run_id, completed_at, error):
        self._writable()
        with self.connect() as c:
            cur = c.execute(
                "UPDATE calculation_runs SET status='failed',completed_at=?,error_summary=? WHERE run_id=?",
                (completed_at, error[:1000], run_id),
            )
            if cur.rowcount != 1:
                raise KeyError(f"calculation run not found: {run_id}")

    def start_run(self, run_id, started_at, start=None, end=None, fingerprint=None):
        return self.prepare_run(run_id, started_at, start, end, fingerprint)

    def finish_run(self, run_id, completed_at, status, error=None):
        if status == "failed":
            return self.fail_run(run_id, completed_at, error or "calculation failed")
        if status != "success":
            raise ValueError("invalid run status")
        with self.connect() as c:
            cur = c.execute(
                "UPDATE calculation_runs SET completed_at=?,status='success',error_summary=NULL WHERE run_id=?",
                (completed_at, run_id),
            )
            if cur.rowcount != 1:
                raise KeyError(f"calculation run not found: {run_id}")
