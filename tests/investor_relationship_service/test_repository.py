import json
import sqlite3

from investor_relationship_service.repository import rebuild_relationship_database


def insert_history(conn, row_id, scheme, shareholder_id, ins_code, symbol,
                   identity_status, previous, observed, change, change_type="increase",
                   calc="consecutive_observations", action=None, anomaly=None):
    conn.execute(
        """INSERT INTO site_holder_history
           (id,id_scheme,shareholder_id,ins_code,symbol,identity_status,date,
            previous_date,shares_change,gap_trading_days,change_type,
            change_calculation_status,corporate_action,corporate_action_ratio,
            anomaly_flags,data_available)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (row_id,scheme,shareholder_id,ins_code,symbol,identity_status,observed,
         previous,change,1,change_type,calc,action,None,anomaly,1),
    )


def test_rebuild_uses_canonical_cross_company_ids_and_publishes_sparse_edges(tmp_path):
    source, sidecar, output = (tmp_path / name for name in ("source.sqlite","sidecar.sqlite","relationships.sqlite"))
    docs = tmp_path / "docs"
    (docs / "data").mkdir(parents=True)
    (docs / "data" / "instrument_sectors.json").write_text(json.dumps({
        "instruments": {
            "X": {"ins_code":"X","cSecVal":"G1","lSecVal":"گروه یک"},
            "Y": {"ins_code":"Y","cSecVal":"G1","lSecVal":"گروه یک"},
        }
    }, ensure_ascii=False), encoding="utf-8")

    src = sqlite3.connect(source)
    src.executescript("""
        CREATE TABLE shareholder_id_xref (
            ins_code TEXT, source_scheme TEXT, source_id INTEGER,
            canonical_scheme TEXT, canonical_id INTEGER, status TEXT
        );
        CREATE TABLE shareholders (
            id_scheme TEXT, shareholder_id INTEGER, name TEXT, shareholder_type TEXT
        );
    """)
    src.executemany("INSERT INTO shareholder_id_xref VALUES(?,?,?,?,?,?)", [
        ("X","ondate_share_id",900,"share_id",200,"inferred_exact_match"),
        ("X","ondate_share_id",901,"share_id",201,"source_id"),
    ])
    src.executemany("INSERT INTO shareholders VALUES(?,?,?,?)", [
        ("share_id",100,"سرمایه‌گذار A","legal"),
        ("share_id",200,"سرمایه‌گذار B","individual"),
        ("share_id",300,"سرمایه‌گذار C","legal"),
        ("share_id",400,"سرمایه‌گذار D","legal"),
    ])
    src.commit()
    src.close()

    sc = sqlite3.connect(sidecar)
    sc.executescript("""
        CREATE TABLE site_meta(key TEXT PRIMARY KEY,value TEXT);
        INSERT INTO site_meta VALUES('last_refresh','2026-01-05T10:00:00Z');
        INSERT INTO site_meta VALUES('sidecar_version','10');
        CREATE TABLE site_holder_history (
            id INTEGER PRIMARY KEY, id_scheme TEXT, shareholder_id INTEGER,
            ins_code TEXT, symbol TEXT, identity_status TEXT, date TEXT,
            previous_date TEXT, shares_change INTEGER, gap_trading_days INTEGER,
            change_type TEXT, change_calculation_status TEXT, corporate_action TEXT,
            corporate_action_ratio REAL, anomaly_flags TEXT, data_available INTEGER
        );
    """)
    insert_history(sc,1,"share_id",100,"X","نماد X","inferred_exact_match","2026-01-01","2026-01-02",100)
    insert_history(sc,2,"ondate_share_id",900,"X","نماد X","unlinked_record_id","2026-01-02","2026-01-03",200)
    insert_history(sc,3,"share_id",400,"Y","نماد Y","inferred_exact_match","2026-01-02","2026-01-03",50)
    insert_history(sc,4,"ondate_share_id",901,"X","نماد X","unlinked_record_id","2026-01-02","2026-01-03",80)
    insert_history(sc,5,"share_id",300,"X","نماد X","inferred_exact_match","2026-01-02","2026-01-03",None,
                   change_type="new",calc="first_observation_no_previous")
    insert_history(sc,6,"share_id",300,"X","نماد X","inferred_exact_match","2026-01-02","2026-01-03",500,
                   action="capital_increase")
    insert_history(sc,7,"share_id",300,"X","نماد X","inferred_exact_match","2026-01-02","2026-01-03",500,
                   anomaly="issued_shares_mismatch")
    sc.commit()
    sc.close()

    result = rebuild_relationship_database(
        source_db_path=str(source), sidecar_path=str(sidecar),
        output_db_path=str(output), site_dir=str(docs),
    )
    assert result["events"] == 3
    assert result["investors"] == 3
    assert result["relationships"] == 3

    conn = sqlite3.connect(output)
    conn.row_factory = sqlite3.Row
    try:
        pairs = {
            (r["investor_a"],r["investor_b"],r["same_instrument_count"],r["same_sector_count"])
            for r in conn.execute("SELECT * FROM relationship_edges")
        }
        assert ("share_id:100","share_id:200",1,0) in pairs
        assert ("share_id:100","share_id:400",0,1) in pairs
        assert ("share_id:200","share_id:400",0,1) in pairs
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM relationship_evidence").fetchone()[0] == 3
    finally:
        conn.close()


def test_rebuild_fails_closed_when_required_source_identity_table_is_missing(tmp_path):
    source, sidecar = tmp_path / "source.sqlite", tmp_path / "sidecar.sqlite"
    src = sqlite3.connect(source)
    src.execute("CREATE TABLE shareholders(id_scheme TEXT, shareholder_id INTEGER)")
    src.commit()
    src.close()
    sc = sqlite3.connect(sidecar)
    sc.executescript("""
        CREATE TABLE site_meta(key TEXT PRIMARY KEY,value TEXT);
        INSERT INTO site_meta VALUES('last_refresh','2026-01-01');
        CREATE TABLE site_holder_history(id INTEGER);
    """)
    sc.commit()
    sc.close()
    try:
        rebuild_relationship_database(
            source_db_path=str(source), sidecar_path=str(sidecar),
            output_db_path=str(tmp_path / "out.sqlite"), site_dir=str(tmp_path),
        )
    except RuntimeError as exc:
        assert "identity schema" in str(exc)
    else:
        raise AssertionError("missing identity xref must block graph rebuild")
