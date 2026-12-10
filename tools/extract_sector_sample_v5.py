#!/usr/bin/env python3
"""Extract a small, self-contained v5-shaped SQLite for one or more industry groups.

Run on the machine that holds the production database. The source is opened READ-ONLY and is never
modified. The output keeps the exact table schemas, so ``sector_index_v2`` reads it unchanged.

  python tools/extract_sector_sample_v5.py --db data/tsetmc_holdings.sqlite \\
      --sector-code 27 --out sector27_extract.sqlite

Pick groups with --sector-code (repeatable) or list instruments with --ins-code.
Market benchmarks (TSE ``32097828799138957`` and IFB ``43685683301327984`` by default) are copied
from market_indices / market_index_daily. ``raw_json`` columns are replaced by '{}' unless --keep-raw-json.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone

BY_INSTRUMENT = [
    "equity_universe", "trading_days", "company_share_counts", "instrument_classification_history",
    "instrument_classifications", "instrument_adjusted_prices", "price_adjustment_observations",
    "dividend_notices", "corporate_actions",
]
DEFAULT_BENCHMARKS = ["32097828799138957", "43685683301327984"]


def _cols(con, table, schema="src"):
    return [r[1] for r in con.execute(f'pragma {schema}.table_info("{table}")')]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--sector-code", action="append", default=[])
    ap.add_argument("--ins-code", action="append", default=[])
    ap.add_argument("--benchmark", action="append", default=None)
    ap.add_argument("--keep-raw-json", action="store_true")
    a = ap.parse_args(argv)
    if not (a.sector_code or a.ins_code):
        ap.error("give at least one --sector-code or --ins-code")

    if os.path.exists(a.out):
        ap.error(f"{a.out} already exists; refusing to overwrite")
    con = sqlite3.connect(a.out, uri=True)   # uri=True is required for the read-only ATTACH below
    con.execute("attach database ? as src", (f"file:{a.db}?mode=ro",))
    have = {r[0] for r in con.execute("select name from src.sqlite_master where type='table'")}

    ins = set(a.ins_code)
    if a.sector_code and "instrument_classification_history" in have:
        ph = ",".join("?" * len(a.sector_code))
        ins |= {r[0] for r in con.execute(
            f"select distinct ins_code from src.instrument_classification_history where sector_code in ({ph})", a.sector_code)}
    if not ins:
        print("no instruments matched; nothing written", file=sys.stderr)
        con.close()
        os.remove(a.out)          # do not leave an empty file behind
        return 2
    ins_list = sorted(ins)
    con.execute("create temp table want(ins_code text primary key)")
    con.executemany("insert into want values(?)", [(i,) for i in ins_list])

    counts, skipped = {}, []
    def clone(table, where_sql="", params=()):
        sql = con.execute("select sql from src.sqlite_master where type='table' and name=?", (table,)).fetchone()[0]
        con.execute(sql)
        cols = _cols(con, table)
        sel = ", ".join("'{}'" if (c == "raw_json" and not a.keep_raw_json) else f'"{c}"' for c in cols)
        con.execute(f'insert into main."{table}" select {sel} from src."{table}" {where_sql}', params)
        counts[table] = con.execute(f'select count(*) from main."{table}"').fetchone()[0]

    for t in BY_INSTRUMENT:
        if t not in have:
            skipped.append(t); continue
        if "ins_code" not in _cols(con, t):
            skipped.append(t + " (no ins_code column)"); continue
        clone(t, "where ins_code in (select ins_code from want)")
    bm = a.benchmark or DEFAULT_BENCHMARKS
    ph = ",".join("?" * len(bm))
    for t in ("market_indices", "market_index_daily"):
        if t in have:
            clone(t, f"where index_code in ({ph})", bm)
        else:
            skipped.append(t)

    con.execute("create table extract_info(key text primary key, value text)")
    info = {"created_at_utc": datetime.now(timezone.utc).isoformat(), "source_db_basename": a.db.replace("\\", "/").split("/")[-1],
            "sector_codes": a.sector_code, "instruments": len(ins_list), "benchmarks": bm,
            "raw_json_blanked": not a.keep_raw_json, "row_counts": counts, "skipped_tables": skipped}
    con.executemany("insert into extract_info values(?,?)", [(k, json.dumps(v, ensure_ascii=False)) for k, v in info.items()])
    con.commit()
    con.close()
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
