import sqlite3
from contextlib import contextmanager
from pathlib import Path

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
"""


class IndexRepository:
    def __init__(self, path, *, initialize=True, readonly=False):
        self.path = str(path)
        self.readonly = readonly
        if initialize:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            with self.connect() as connection:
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
            connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=10000")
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

    def save_definition(self, definition):
        if self.readonly:
            raise PermissionError("index repository is read-only")
        with self.connect() as connection:
            connection.execute(
                """INSERT INTO index_definitions VALUES(?,?,?,?,?,?,?,1)
                ON CONFLICT(index_id) DO UPDATE SET group_code=excluded.group_code,
                variant=excluded.variant,base_value=excluded.base_value,
                base_date=excluded.base_date,rebalance_frequency=excluded.rebalance_frequency,
                methodology_version=excluded.methodology_version,active=1""",
                (
                    definition.index_id, definition.group_code, definition.variant.value,
                    definition.base_value, definition.base_date,
                    definition.rebalance_frequency, definition.methodology_version,
                ),
            )

    def save_values(self, values):
        if self.readonly:
            raise PermissionError("index repository is read-only")
        rows = [
            (
                item.index_id, item.date, item.value, item.daily_return, item.divisor,
                item.aggregate_market_value, item.constituent_count, item.quality_status,
                item.cumulative_return, item.input_fingerprint, item.algorithm_version,
            )
            for item in values
        ]
        if not rows:
            return 0
        with self.connect() as connection:
            connection.executemany(
                """INSERT INTO index_daily_values
                (index_id,date,value,daily_return,divisor,aggregate_market_value,
                 constituent_count,quality_status,cumulative_return,input_fingerprint,
                 algorithm_version) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(index_id,date) DO UPDATE SET value=excluded.value,
                daily_return=excluded.daily_return,divisor=excluded.divisor,
                aggregate_market_value=excluded.aggregate_market_value,
                constituent_count=excluded.constituent_count,quality_status=excluded.quality_status,
                cumulative_return=excluded.cumulative_return,
                input_fingerprint=excluded.input_fingerprint,
                algorithm_version=excluded.algorithm_version""",
                rows,
            )
        return len(rows)

    def history(self, index_id, start_date=None, end_date=None):
        clauses, args = ["index_id=?"], [index_id]
        if start_date:
            clauses.append("date>=?")
            args.append(start_date)
        if end_date:
            clauses.append("date<=?")
            args.append(end_date)
        with self.connect() as connection:
            return [
                dict(row) for row in connection.execute(
                    "SELECT * FROM index_daily_values WHERE "
                    + " AND ".join(clauses) + " ORDER BY date", args
                )
            ]

    def definitions(self, group_code=None):
        sql, args = "SELECT * FROM index_definitions WHERE active=1", []
        if group_code:
            sql += " AND group_code=?"
            args.append(group_code)
        with self.connect() as connection:
            return [
                dict(row) for row in connection.execute(
                    sql + " ORDER BY group_code,variant", args
                )
            ]


    def save_calculation_batch(self, definitions, values):
        """Persist the four definitions and all daily rows in one SQLite transaction."""
        if self.readonly:
            raise PermissionError("index repository is read-only")
        definition_rows = [
            (
                item.index_id, item.group_code, item.variant.value, item.base_value,
                item.base_date, item.rebalance_frequency, item.methodology_version,
            )
            for item in definitions
        ]
        value_rows = [
            (
                item.index_id, item.date, item.value, item.daily_return, item.divisor,
                item.aggregate_market_value, item.constituent_count, item.quality_status,
                item.cumulative_return, item.input_fingerprint, item.algorithm_version,
            )
            for item in values
        ]
        with self.connect() as connection:
            connection.executemany(
                """INSERT INTO index_definitions
                (index_id,group_code,variant,base_value,base_date,rebalance_frequency,methodology_version,active)
                VALUES(?,?,?,?,?,?,?,1)
                ON CONFLICT(index_id) DO UPDATE SET group_code=excluded.group_code,
                variant=excluded.variant,base_value=excluded.base_value,base_date=excluded.base_date,
                rebalance_frequency=excluded.rebalance_frequency,
                methodology_version=excluded.methodology_version,active=1""",
                definition_rows,
            )
            connection.executemany(
                """INSERT INTO index_daily_values
                (index_id,date,value,daily_return,divisor,aggregate_market_value,
                 constituent_count,quality_status,cumulative_return,input_fingerprint,algorithm_version)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(index_id,date) DO UPDATE SET value=excluded.value,
                daily_return=excluded.daily_return,divisor=excluded.divisor,
                aggregate_market_value=excluded.aggregate_market_value,
                constituent_count=excluded.constituent_count,quality_status=excluded.quality_status,
                cumulative_return=excluded.cumulative_return,input_fingerprint=excluded.input_fingerprint,
                algorithm_version=excluded.algorithm_version""",
                value_rows,
            )
        return len(value_rows)

    def start_run(self, run_id, started_at, start=None, end=None, fingerprint=None):
        if self.readonly:
            raise PermissionError("index repository is read-only")
        with self.connect() as connection:
            connection.execute(
                """INSERT INTO calculation_runs
                (run_id,started_at,status,range_start,range_end,input_fingerprint)
                VALUES(?,?,'running',?,?,?)""",
                (run_id, started_at, start, end, fingerprint),
            )

    def finish_run(self, run_id, completed_at, status, error=None):
        if self.readonly:
            raise PermissionError("index repository is read-only")
        if status not in {"success", "failed"}:
            raise ValueError("invalid run status")
        with self.connect() as connection:
            cursor = connection.execute(
                "UPDATE calculation_runs SET completed_at=?,status=?,error_summary=? WHERE run_id=?",
                (completed_at, status, error, run_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"calculation run not found: {run_id}")
