from __future__ import annotations

import sqlite3

import pytest

from tools import stage_sector_index_export


def _create_protected(path):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE protected(value TEXT)")
    con.execute("INSERT INTO protected VALUES ('untouched')")
    con.commit()
    before = {
        "schema_version": con.execute("PRAGMA schema_version").fetchone()[0],
        "rows": con.execute("SELECT COUNT(*) FROM protected").fetchone()[0],
        "value": con.execute("SELECT value FROM protected").fetchone()[0],
    }
    con.close()
    return before


def _fake_stage(_bundle, target):
    con = sqlite3.connect(target)
    con.executescript("""
        CREATE TABLE sector_indices(index_id TEXT PRIMARY KEY);
        CREATE TABLE sector_index_daily(index_id TEXT,date TEXT);
    """)
    con.commit()
    con.close()
    return {"row_counts": {"universe": 1, "prices": 2}, "production_database_modified": False}


def test_stage_cli_keeps_protected_sidecar_identity_and_contents_unchanged(tmp_path, monkeypatch):
    protected = tmp_path / "active-sidecar.sqlite"
    protected_before = _create_protected(protected)
    protected_stat = protected.stat()
    staging = tmp_path / "isolated-stage.sqlite"
    report_json = tmp_path / "import.json"
    report_md = tmp_path / "import.md"
    monkeypatch.setattr(stage_sector_index_export, "stage_export_bundle", _fake_stage)

    result = stage_sector_index_export.main([
        "--bundle-dir", str(tmp_path / "verified-bundle"),
        "--staging-db", str(staging),
        "--protected-sidecar", str(protected),
        "--output-json", str(report_json),
        "--output-md", str(report_md),
    ])

    assert result == 0
    assert staging.is_file()
    assert (staging.stat().st_dev, staging.stat().st_ino) != (
        protected.stat().st_dev, protected.stat().st_ino
    )
    assert (protected.stat().st_dev, protected.stat().st_ino) == (
        protected_stat.st_dev, protected_stat.st_ino
    )
    con = sqlite3.connect(protected)
    protected_after = {
        "schema_version": con.execute("PRAGMA schema_version").fetchone()[0],
        "rows": con.execute("SELECT COUNT(*) FROM protected").fetchone()[0],
        "value": con.execute("SELECT value FROM protected").fetchone()[0],
    }
    con.close()
    assert protected_after == protected_before

    import json
    report = json.loads(report_json.read_text(encoding="utf-8"))
    assert report["status"] == "staged"
    assert report["protected_sidecar_identity_unchanged"] is True
    assert report["production_database_modified_by_staging_cli"] is False
    assert report["staging_database"]["query_only_validation"] == 1
    assert report["staging_database"]["integrity_check"] == ["ok"]
    assert "staging" in report_md.read_text(encoding="utf-8").lower()


def test_stage_cli_refuses_existing_staging_target_without_overwrite(tmp_path, monkeypatch):
    protected = tmp_path / "active-sidecar.sqlite"
    _create_protected(protected)
    target = tmp_path / "existing.sqlite"
    target.write_text("preserve me", encoding="utf-8")
    monkeypatch.setattr(stage_sector_index_export, "stage_export_bundle", _fake_stage)

    with pytest.raises(SystemExit) as error:
        stage_sector_index_export.main([
            "--bundle-dir", str(tmp_path / "verified-bundle"),
            "--staging-db", str(target),
            "--protected-sidecar", str(protected),
            "--output-json", str(tmp_path / "import.json"),
            "--output-md", str(tmp_path / "import.md"),
        ])
    assert error.value.code == 2
    assert target.read_text(encoding="utf-8") == "preserve me"
