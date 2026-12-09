from __future__ import annotations

import json
import sqlite3

from tools.sector_index_runtime_database_identity import _file_identity, main


def test_identity_probe_is_readonly_and_reports_device_inode(tmp_path):
    database = tmp_path / "sidecar.sqlite"
    con = sqlite3.connect(database)
    con.execute("CREATE TABLE sector_indices(index_id TEXT PRIMARY KEY)")
    con.execute("CREATE TABLE sector_index_daily(index_id TEXT, date TEXT)")
    con.commit()
    before = {
        "schema_version": con.execute("PRAGMA schema_version").fetchone()[0],
        "journal_mode": con.execute("PRAGMA journal_mode").fetchone()[0],
        "tables": tuple(row[0] for row in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )),
    }
    con.close()

    result = _file_identity(str(database))
    assert result["status"] == "present"
    assert result["physical_identity"] == f"{result['device']}:{result['inode']}"
    assert result["sqlite"]["query_only"] == 1
    assert result["sqlite"]["sector_index_schema_ready"] is True

    verify = sqlite3.connect(database)
    after = {
        "schema_version": verify.execute("PRAGMA schema_version").fetchone()[0],
        "journal_mode": verify.execute("PRAGMA journal_mode").fetchone()[0],
        "tables": tuple(row[0] for row in verify.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )),
    }
    verify.close()
    assert after == before


def test_identity_report_refuses_overwrite_and_records_unknown_runtime(tmp_path):
    database = tmp_path / "source.sqlite"
    con = sqlite3.connect(database)
    con.execute("CREATE TABLE companies(ins_code TEXT)")
    con.commit()
    con.close()
    json_path = tmp_path / "identity.json"
    md_path = tmp_path / "identity.md"

    result = main([
        "--database", f"source={database}",
        "--output-json", str(json_path),
        "--output-md", str(md_path),
        "--runtime-context", "unit-test",
    ])
    assert result == 2  # no API/worker processes are visible in the test process
    report = json.loads(json_path.read_text(encoding="utf-8"))
    assert report["read_only"] is True
    assert report["databases"]["source"]["status"] == "present"
    assert any("no running server.py" in item for item in report["issues"])
    assert md_path.is_file()

    try:
        main([
            "--database", f"source={database}",
            "--output-json", str(json_path),
            "--output-md", str(tmp_path / "second.md"),
        ])
    except SystemExit as exc:
        assert exc.code == 2
    else:
        raise AssertionError("existing report must not be overwritten")
