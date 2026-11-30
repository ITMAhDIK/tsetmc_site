"""Shared fixtures for the step 8.3 characterization tests (a helper module, not a test module).

Builds a real ``SiteApi`` on disposable SQLite files and drives it through the real dispatcher.

Limitation that applies to every test using it: the source ("live") pipeline database is owned by an
external pipeline and its DDL is not in this repository. ``LIVE_DDL`` therefore contains only the
columns the queries read. Behaviour against the real database's column types and extra columns is NOT
proven by these fixtures.
"""
from __future__ import annotations

import hashlib
import sqlite3

import server
from server import SiteApi
from site_api.dispatch import dispatch_api

LIVE_DDL = """
CREATE TABLE companies (
    ins_code TEXT PRIMARY KEY, symbol TEXT, name TEXT, cisin TEXT, total_shares_current INTEGER);
CREATE TABLE company_daily (
    ins_code TEXT, date TEXT, disclosed_shareholder_count INTEGER,
    disclosed_ownership_percent_sum REAL);
"""

# Persian letters with their Arabic look-alikes (the database may store either form).
KAYAN_ARABIC = "\u0643\u064a\u0627\u0646"   # Arabic kaf + Arabic yeh
KAYAN_PERSIAN = "\u06a9\u06cc\u0627\u0646"  # Persian keheh + Farsi yeh


class LegacyDb:
    def __init__(self, tmp_path, *, live_ddl=LIVE_DDL, ready=False, output_dir=""):
        self.tmp_path = tmp_path
        self.source = tmp_path / "source.sqlite"
        self.sidecar = tmp_path / "sidecar.sqlite"
        side = sqlite3.connect(self.sidecar)
        side.executescript(server.SIDECAR_SCHEMA)
        side.commit()
        side.close()
        live = sqlite3.connect(self.source)
        live.executescript(live_ddl)
        live.commit()
        live.close()
        self.api = SiteApi(str(self.source), str(self.sidecar), "", str(output_dir))
        if ready:
            self.make_ready()

    # -- sidecar / live setup ---------------------------------------------------------------
    def _side(self, sql, params=()):
        con = sqlite3.connect(self.sidecar)
        con.row_factory = sqlite3.Row
        try:
            cur = con.execute(sql, params)
            rows = cur.fetchall()
            con.commit()
            return rows
        finally:
            con.close()

    def make_ready(self):
        """Satisfy SiteApi.require_ready (same four conditions the production check uses)."""
        self.set_meta(last_refresh="2026-11-26T18:00:00",
                      ownership_resolver_schema="resolved-v1-source-exclusions",
                      sidecar_version=str(server.SIDECAR_VERSION))
        self._side("CREATE TABLE IF NOT EXISTS site_holder_history (id INTEGER PRIMARY KEY)")

    def set_meta(self, **pairs):
        for key, value in pairs.items():
            self._side("INSERT OR REPLACE INTO site_meta (key, value) VALUES (?,?)", (key, value))

    def delete_meta(self, key):
        self._side("DELETE FROM site_meta WHERE key=?", (key,))

    def add_watch(self, ins_code, symbol, market="TSE", **columns):
        cols = {"ins_code": ins_code, "symbol": symbol, "market": market, **columns}
        names = ",".join(cols)
        self._side("INSERT INTO site_watch (%s) VALUES (%s)" % (names, ",".join("?" * len(cols))),
                   tuple(cols.values()))

    def add_sidecar_row(self, table, **columns):
        names = ",".join(columns)
        self._side("INSERT INTO %s (%s) VALUES (%s)" % (table, names, ",".join("?" * len(columns))),
                   tuple(columns.values()))

    def add_live_row(self, table, **columns):
        con = sqlite3.connect(self.source)
        con.execute("INSERT INTO %s (%s) VALUES (%s)" % (table, ",".join(columns), ",".join("?" * len(columns))),
                    tuple(columns.values()))
        con.commit()
        con.close()

    def sidecar_rows(self, table, order_by="rowid"):
        return [dict(r) for r in self._side("SELECT * FROM %s ORDER BY %s" % (table, order_by))]

    def insert_sidecar(self, table, rows):
        marks = ",".join("?" * len(rows[0]))
        for row in rows:
            self._side("INSERT INTO %s VALUES (%s)" % (table, marks), tuple(row))

    def insert_live(self, table, rows):
        con = sqlite3.connect(self.source)
        con.executemany("INSERT INTO %s VALUES (%s)" % (table, ",".join("?" * len(rows[0]))), rows)
        con.commit()
        con.close()

    # -- requests through the real dispatcher ------------------------------------------------
    def call(self, method, path, params=None, body=None):
        return dispatch_api(self.api, method, "/api/v1" + path, params or {}, body or {})

    def get(self, path, params=None):
        return self.call("GET", path, params)

    # -- side-effect detection ----------------------------------------------------------------
    def fingerprint(self):
        """Digest of both database files and the directory listing around them."""
        digest = hashlib.sha256()
        for path in (self.source, self.sidecar):
            digest.update(path.read_bytes())
        digest.update("|".join(sorted(p.name for p in self.tmp_path.iterdir())).encode("utf-8"))
        return digest.hexdigest()
