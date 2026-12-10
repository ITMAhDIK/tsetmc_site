"""The extraction tool must be read-only on the source, schema-preserving, and lossless for the builder."""
from __future__ import annotations

import hashlib
import importlib.util
import pathlib
import sqlite3

import pytest

from sector_index_v2.data.v5_source import build_from_v5
from test_sector_index_v2_builder import CFG, db  # noqa: F401  (reuse the synthetic real-DDL fixture)

_spec = importlib.util.spec_from_file_location(
    "extract_tool", pathlib.Path(__file__).resolve().parents[1] / "tools" / "extract_sector_sample_v5.py")
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def test_extract_is_readonly_schema_preserving_and_builds_identical_indices(db, tmp_path):  # noqa: F811
    c = sqlite3.connect(db)
    c.executescript("""create table market_indices (index_code TEXT PRIMARY KEY, market TEXT NOT NULL, index_name TEXT NOT NULL, index_kind TEXT NOT NULL, provider TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, source_url TEXT, retrieved_at TEXT);
      create table market_index_daily (index_code TEXT NOT NULL, date TEXT NOT NULL, index_close NUMERIC NOT NULL, index_low NUMERIC, index_high NUMERIC, provider TEXT NOT NULL, source_endpoint TEXT NOT NULL, source_url TEXT NOT NULL, raw_json TEXT, retrieved_at TEXT NOT NULL, quality_status TEXT NOT NULL DEFAULT 'observed', PRIMARY KEY(index_code,date,provider));
      insert into market_indices values('32097828799138957','TSE','Total','broad','tsetmc',1,'u','t'),('OTHER','TSE','x','broad','tsetmc',1,'u','t');
      insert into market_index_daily values('32097828799138957','2026-03-01',100,NULL,NULL,'tsetmc','e','u','{"secret":1}','t','observed'),('OTHER','2026-03-01',5,NULL,NULL,'tsetmc','e','u',NULL,'t','observed');
      update price_adjustment_observations set raw_json='{"big":"payload"}';""")
    c.commit(); c.close()
    before = _sha(db)
    out = tmp_path / "extract.sqlite"
    assert tool.main(["--db", db, "--out", str(out), "--sector-code", "S2"]) == 0
    assert _sha(db) == before                                            # source untouched

    e = sqlite3.connect(out)
    assert {r[0] for r in e.execute("select distinct ins_code from trading_days")} == {"X"}   # S2 has only X
    assert e.execute("select count(*) from market_index_daily").fetchone()[0] == 1              # only the default benchmark
    assert e.execute("select raw_json from market_index_daily").fetchone()[0] == "{}"           # blanked
    assert e.execute("select count(*) from extract_info").fetchone()[0] >= 6
    e.close()

    # lossless for the builder: S1 extract must give the same series as the full source
    out1 = tmp_path / "extract_s1.sqlite"
    assert tool.main(["--db", db, "--out", str(out1), "--sector-code", "S1"]) == 0
    assert build_from_v5(str(out1), cfg=CFG)["S1"].series == build_from_v5(db, cfg=CFG)["S1"].series


def test_refuses_to_overwrite_and_requires_a_selector(db, tmp_path):  # noqa: F811
    out = tmp_path / "x.sqlite"; out.write_bytes(b"keep me")
    with pytest.raises(SystemExit):
        tool.main(["--db", db, "--out", str(out), "--sector-code", "S1"])
    assert out.read_bytes() == b"keep me"
    with pytest.raises(SystemExit):
        tool.main(["--db", db, "--out", str(tmp_path / "y.sqlite")])
    assert tool.main(["--db", db, "--out", str(tmp_path / "z.sqlite"), "--sector-code", "NOPE"]) == 2
    assert not (tmp_path / "z.sqlite").exists()
