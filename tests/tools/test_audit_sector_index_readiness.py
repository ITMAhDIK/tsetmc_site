import json
import sqlite3

from tools.audit_sector_index_readiness import audit


def _db(path):
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE companies(ins_code TEXT PRIMARY KEY, symbol TEXT, total_shares_current INTEGER);
        CREATE TABLE equity_universe(ins_code TEXT PRIMARY KEY, market TEXT);
        CREATE TABLE trading_days(ins_code TEXT, date TEXT, p_closing REAL, volume INTEGER);
        CREATE TABLE company_daily(ins_code TEXT, date TEXT, total_company_shares INTEGER);
        CREATE TABLE corporate_actions(ins_code TEXT, date TEXT, effective_date TEXT, action_type TEXT, ratio REAL);
        INSERT INTO companies VALUES ('A','AAA',1000),('B','BBB',2000),('C','CCC',3000);
        INSERT INTO equity_universe VALUES ('A','TSE'),('B','IFB'),('C','IFB_BASE');
        INSERT INTO trading_days VALUES ('A','2020-01-02',10,100),('A','2020-01-03',11,110),('B','2020-01-03',20,200);
        INSERT INTO company_daily VALUES ('A','2020-01-02',1000),('A','2020-01-03',1000);
        INSERT INTO corporate_actions VALUES ('A','2020-01-03','2020-01-03','capital_increase',2.0);
    """)
    conn.commit()
    conn.close()


def test_audit_is_read_only_and_reconciles_registry(tmp_path):
    db = tmp_path / "source.sqlite"
    _db(db)
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({
        "schema_version": 1,
        "generated_at": "2026-11-24T00:00:00Z",
        "source": "fixture",
        "instruments": {
            "A": {"ins_code": "A", "symbol": "AAA", "cSecVal": "27", "lSecVal": "فلزات"},
            "B": {"ins_code": "B", "symbol": "BBB", "cSecVal": "34", "lSecVal": "خودرو"},
            "X": {"ins_code": "X", "symbol": "XXX", "cSecVal": "27", "lSecVal": "فلزات"},
        },
    }), encoding="utf-8")

    before = db.read_bytes()
    result = audit(str(db), str(registry))
    assert db.read_bytes() == before
    assert result["connection_mode"].startswith("sqlite mode=ro")
    assert result["tables"]["trading_days"]["row_count"] == 3
    assert result["tables"]["trading_days"]["date_coverage"] == {
        "earliest": "2020-01-02", "latest": "2020-01-03", "non_null_rows": 3
    }
    assert result["registry"]["instrument_count"] == 3
    reconciliation = result["registry"]["reconciliation_vs_equity_universe"]
    assert reconciliation == {
        "source_distinct_instruments": 3,
        "registry_only": 1,
        "source_only_not_in_registry": 1,
        "intersection": 2,
    }


def test_missing_source_tables_are_reported_not_assumed(tmp_path):
    db = tmp_path / "minimal.sqlite"
    sqlite3.connect(db).close()
    result = audit(str(db))
    assert result["tables"]["trading_days"] == {"exists": False}
    assert result["tables"]["corporate_actions"] == {"exists": False}
