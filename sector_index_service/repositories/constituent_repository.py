import sqlite3
from contextlib import contextmanager
from pathlib import Path
from ..models.constituent import Constituent


class ConstituentRepository:
    def __init__(self, path, *, initialize=True, readonly=False):
        self.path = str(path)
        self.readonly = readonly
        if initialize:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            with self.connect() as connection:
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS index_constituents(
                    ins_code TEXT NOT NULL,group_code TEXT NOT NULL,valid_from TEXT NOT NULL,
                    valid_to TEXT,inclusion_reason TEXT,exclusion_reason TEXT,
                    PRIMARY KEY(ins_code,group_code,valid_from))"""
                )

    @contextmanager
    def connect(self):
        if self.readonly:
            uri = Path(self.path).resolve().as_uri() + "?mode=ro"
            connection = sqlite3.connect(uri, uri=True, timeout=10)
            connection.execute("PRAGMA query_only=ON")
        else:
            connection = sqlite3.connect(self.path, timeout=10)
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

    def save(self, item, inclusion_reason=None):
        if self.readonly:
            raise PermissionError("constituent repository is read-only")
        with self.connect() as connection:
            connection.execute(
                """INSERT INTO index_constituents
                (ins_code,group_code,valid_from,valid_to,inclusion_reason)
                VALUES(?,?,?,?,?)
                ON CONFLICT(ins_code,group_code,valid_from) DO UPDATE SET
                valid_to=excluded.valid_to,inclusion_reason=excluded.inclusion_reason""",
                (item.ins_code, item.group_code, item.valid_from, item.valid_to, inclusion_reason),
            )

    def list(self, group_code=None, as_of=None):
        clauses, args = [], []
        if group_code:
            clauses.append("group_code=?")
            args.append(group_code)
        if as_of:
            clauses.append("valid_from<=? AND (valid_to IS NULL OR valid_to>?)")
            args.extend([as_of, as_of])
        sql = "SELECT ins_code,group_code,valid_from,valid_to FROM index_constituents"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        with self.connect() as connection:
            rows = connection.execute(
                sql + " ORDER BY group_code,ins_code,valid_from", args
            ).fetchall()
        return [Constituent(*row) for row in rows]
