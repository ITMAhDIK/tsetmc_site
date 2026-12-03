from __future__ import annotations

import sqlite3

import pytest

from tools.audit_investor_network_data import audit_investor_data


def _build_databases(tmp_path):
    source_path = tmp_path / "source.sqlite"
    sidecar_path = tmp_path / "sidecar.sqlite"
    source = sqlite3.connect(source_path)
    source.executescript("""
        CREATE TABLE companies(ins_code TEXT,cisin TEXT,total_shares_current INTEGER);
        CREATE TABLE company_daily(ins_code TEXT,date TEXT,total_company_shares INTEGER);
        CREATE TABLE trading_days(ins_code TEXT,date TEXT,p_closing REAL,volume INTEGER);
        CREATE TABLE shareholder_holdings(
            ins_code TEXT,date TEXT,id_scheme TEXT,shareholder_id INTEGER,
            shares INTEGER,total_company_shares INTEGER,ownership_percent REAL
        );
        CREATE TABLE shareholders(
            id_scheme TEXT,shareholder_id INTEGER,name TEXT,shareholder_type TEXT
        );
        CREATE TABLE shareholder_id_xref(
            ins_code TEXT,source_scheme TEXT,source_id INTEGER,
            canonical_scheme TEXT,canonical_id INTEGER,status TEXT
        );
        CREATE TABLE corporate_actions(
            ins_code TEXT,date TEXT,action_type TEXT,ratio REAL
        );
        CREATE TABLE data_gaps(ins_code TEXT,date TEXT,reason TEXT);
        INSERT INTO companies VALUES('A','ISIN-A',1000);
        INSERT INTO companies VALUES('A2','ISIN-A',1000);
        INSERT INTO company_daily VALUES('A','2026-01-02',1000);
        INSERT INTO trading_days VALUES('A','2026-01-02',2500,10000);
        INSERT INTO shareholder_holdings VALUES('A','2026-01-02','share_id',11,250,1000,25);
        INSERT INTO shareholders VALUES('share_id',11,'Investor A','legal');
        INSERT INTO shareholder_id_xref VALUES('A','share_id',11,'share_id',11,'verified_same_source_row');
        INSERT INTO corporate_actions VALUES('A','2026-01-02','capital_increase',1.2);
        INSERT INTO data_gaps VALUES('A','2026-01-03','not_disclosed');
    """)
    source.commit()
    source.close()

    side = sqlite3.connect(sidecar_path)
    side.executescript("""
        CREATE TABLE site_meta(key TEXT PRIMARY KEY,value TEXT);
        INSERT INTO site_meta VALUES('sidecar_version','10');
        INSERT INTO site_meta VALUES('last_refresh','2026-01-03T00:00:00Z');
        CREATE TABLE site_holder_history(
            id INTEGER, id_scheme TEXT, shareholder_id INTEGER, ins_code TEXT,
            symbol TEXT, identity_status TEXT, date TEXT, change_type TEXT,
            change_calculation_status TEXT, data_available INTEGER,
            corporate_action TEXT, corporate_action_ratio REAL, anomaly_flags TEXT
        );
        INSERT INTO site_holder_history VALUES
            (1,'share_id',11,'A','AAA','verified_same_source_row','2026-01-02',
             'increase','consecutive_observations',1,NULL,1,NULL);
        CREATE TABLE site_holder_latest(
            ins_code TEXT,symbol TEXT,id_scheme TEXT,shareholder_id INTEGER,
            identity_status TEXT,latest_date TEXT,shares INTEGER,change_type TEXT
        );
        INSERT INTO site_holder_latest VALUES
            ('A','AAA','share_id',11,'verified_same_source_row','2026-01-02',250,'increase');
    """)
    side.commit()
    side.close()
    return source_path, sidecar_path


def test_audit_profiles_both_stores_identity_prices_actions_and_aliases(tmp_path):
    source, sidecar = _build_databases(tmp_path)
    report = audit_investor_data(source, sidecar)

    assert report["status"] == "completed"
    assert report["read_only"] is True
    assert report["missing_required_tables"] == {"sidecar": [], "source": []}
    assert report["history"]["rows"] == 1
    assert report["latest"]["rows"] == 1
    assert report["source_holdings"]["rows"] == 1
    assert report["source_holdings"]["id_scheme_counts"]["share_id"] == 1
    assert report["identity"]["status_counts"]["verified_same_source_row"] == 1
    assert report["prices"]["rows"] == 1
    assert report["corporate_actions"]["status"] == "found"
    action = report["corporate_actions"]["tables"][0]
    assert action["samples"][0]["action_type"] == "capital_increase"
    gap = report["data_gaps_and_reconciliation"]["tables"][0]
    assert gap["name"] == "data_gaps"
    assert gap["date_coverage"]["distinct_dates"] == 1
    assert report["instrument_aliases_by_cisin"]["multi_instrument_cisin_groups"] == 1
    sample = report["reviewable_same_date_samples"][0]
    assert sample["recalculated_ownership_pct"] == 25.0
    assert sample["close_price"] == 2500


def test_audit_keeps_absent_corporate_actions_as_unavailable_not_zero(tmp_path):
    source, sidecar = _build_databases(tmp_path)
    with sqlite3.connect(source) as conn:
        conn.execute("DROP TABLE corporate_actions")
        conn.commit()
    report = audit_investor_data(source, sidecar)
    assert report["corporate_actions"]["status"] == "no_candidate_table_found"
    assert report["corporate_actions"]["tables"] == []


def test_audit_does_not_modify_source_or_sidecar(tmp_path):
    source, sidecar = _build_databases(tmp_path)
    before = []
    for path in (source, sidecar):
        with sqlite3.connect(path) as conn:
            before.append(conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0])
    audit_investor_data(source, sidecar)
    after = []
    for path in (source, sidecar):
        with sqlite3.connect(path) as conn:
            after.append(conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0])
    assert before == after


def test_invalid_sample_limit_is_rejected(tmp_path):
    source, sidecar = _build_databases(tmp_path)
    with pytest.raises(ValueError):
        audit_investor_data(source, sidecar, sample_limit=0)



def test_audit_handles_missing_trading_days_table_without_failing(tmp_path):
    source, sidecar = _build_databases(tmp_path)
    with sqlite3.connect(source) as conn:
        conn.execute("DROP TABLE trading_days")
        conn.commit()
    report = audit_investor_data(source, sidecar)
    assert report["prices"]["available"] is False
    sample = report["reviewable_same_date_samples"][0]
    assert sample["close_price"] is None
    assert sample["recalculated_market_value"] is None
