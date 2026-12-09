from __future__ import annotations

import json
import sqlite3

from tools.sector_index_staging_readiness import build_report


def _database(path):
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE equity_universe (
            ins_code TEXT PRIMARY KEY, symbol TEXT, name TEXT, market TEXT,
            kind TEXT, decision TEXT, classification_reason TEXT, cSecVal TEXT, lSecVal TEXT
        );
        CREATE TABLE trading_days (
            ins_code TEXT, date TEXT, p_closing TEXT
        );
        CREATE TABLE sector_index_source_share_asof (
            ins_code TEXT, price_date TEXT, total_shares TEXT, observation_date TEXT,
            age_trading_sessions TEXT, observation_basis TEXT, availability_status TEXT,
            data_available TEXT, source_url TEXT, retrieved_at TEXT
        );
        CREATE TABLE sector_index_source_corporate_actions (
            ins_code TEXT, date TEXT, event_type TEXT, source_endpoint TEXT,
            source_category TEXT, event_date TEXT, effective_date TEXT, old_total_shares TEXT,
            new_total_shares TEXT, share_change_amount TEXT, reported_ratio TEXT,
            source_url TEXT, verification_status TEXT, detail TEXT, notes TEXT, retrieved_at TEXT
        );
        CREATE TABLE sector_index_source_dividend_notices (
            ins_code TEXT, source_notice_id TEXT, title TEXT, announcement_date TEXT,
            assembly_date TEXT, ex_date TEXT, payment_date TEXT, dps TEXT, source_url TEXT,
            approval_status TEXT, verification_status TEXT, revision_of TEXT,
            raw_json TEXT, retrieved_at TEXT
        );
        CREATE TABLE sector_index_source_price_adjustments (
            ins_code TEXT, date TEXT, adjusted_close TEXT, unadjusted_close TEXT,
            corporate_type_code TEXT, source_url TEXT, raw_json TEXT, retrieved_at TEXT,
            verification_status TEXT
        );
        CREATE TABLE sector_index_import_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO equity_universe VALUES
            ('A','AAA','A Co','TSE','ordinary_equity','eligible',NULL,'10','Group 10'),
            ('B','BBB','B Co','IFB','ordinary_equity','eligible',NULL,'10','Group 10'),
            ('C','CCC','C Co','TSE','ordinary_equity','eligible',NULL,NULL,NULL);
        INSERT INTO trading_days VALUES
            ('A','2026-01-01','100'),('B','2026-01-01','200');
        INSERT INTO sector_index_source_share_asof VALUES
            ('A','2026-01-01','1000','2025-12-31','0','dated_instrument_history','observed_asof','true',NULL,NULL),
            ('B','2026-01-01',NULL,NULL,NULL,NULL,'missing_asof','false',NULL,NULL);
        INSERT INTO sector_index_source_dividend_notices VALUES
            ('A','NOTICE-1','DPS notice','2026-01-01','2026-01-01',NULL,'2026-03-01','5',NULL,'approved','unverified',NULL,'{}','2026-01-02');
        INSERT INTO sector_index_import_meta VALUES
            ('manifest_json','{}'),
            ('price_units','native TSETMC raw close'),
            ('currency','unverified'),
            ('unit_verification_status','unverified');
    """)
    con.commit()
    con.close()


def test_readiness_separates_price_and_total_return_per_group(tmp_path):
    db = tmp_path / "staging.sqlite"
    _database(db)
    con = sqlite3.connect(db)
    before = {
        "schema_version": con.execute("PRAGMA schema_version").fetchone()[0],
        "tables": tuple(row[0] for row in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )),
        "universe_rows": con.execute("SELECT COUNT(*) FROM equity_universe").fetchone()[0],
    }
    con.execute("PRAGMA query_only=ON")
    report = build_report(con)
    assert con.execute("PRAGMA query_only").fetchone()[0] == 1
    con.close()

    group = report["groups"][0]
    assert group["group_code"] == "10"
    assert group["eligible_constituent_count"] == 2
    assert group["membership_status"] == "current_snapshot_only"
    assert group["series"]["sector_equal_price"]["status"] == "provisional"
    assert group["series"]["sector_cap_price"]["status"] == "blocked"
    assert group["series"]["sector_cap_total_return"]["status"] == "blocked"
    assert group["series"]["sector_equal_total_return"]["status"] == "blocked"
    assert group["dividend_notice_count"] == 1
    assert group["verified_cash_dividend_event_count"] == 0
    assert group["point_in_time_share_coverage"]["missing_asof_rows"] == 1
    assert report["universe"]["unclassified_count"] == 1

    verify = sqlite3.connect(db)
    after = {
        "schema_version": verify.execute("PRAGMA schema_version").fetchone()[0],
        "tables": tuple(row[0] for row in verify.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )),
        "universe_rows": verify.execute("SELECT COUNT(*) FROM equity_universe").fetchone()[0],
    }
    verify.close()
    assert after == before


def test_readiness_fails_closed_when_required_staging_tables_are_missing(tmp_path):
    db = tmp_path / "incomplete.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE unrelated(value TEXT)")
    con.commit()
    con.execute("PRAGMA query_only=ON")
    report = build_report(con)
    con.close()
    assert report["status"] == "blocked"
    assert "trading_days" in report["missing_required_tables"]
    assert report["groups"] == []
