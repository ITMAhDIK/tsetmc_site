from __future__ import annotations
import json, sqlite3, pytest
from investor_feature_store import FeatureStoreContractError, build_feature_store

def _databases(tmp_path):
    source_path=tmp_path/"source.sqlite"; sidecar_path=tmp_path/"sidecar.sqlite"
    source=sqlite3.connect(source_path)
    source.executescript("""
      CREATE TABLE shareholder_holdings(id INTEGER PRIMARY KEY,ins_code TEXT,date TEXT,id_scheme TEXT,shareholder_id INTEGER,shares INTEGER,identity_status TEXT);
      CREATE TABLE shareholder_id_xref(ins_code TEXT,source_scheme TEXT,source_id INTEGER,canonical_scheme TEXT,canonical_id INTEGER,status TEXT);
      CREATE TABLE trading_days(ins_code TEXT,date TEXT,p_closing REAL,volume INTEGER);
      CREATE TABLE shareholders(id_scheme TEXT,shareholder_id INTEGER,name TEXT,shareholder_type TEXT);
      INSERT INTO shareholders VALUES('share_id',1,'Investor One','legal');
      INSERT INTO shareholders VALUES('share_id',2,'Investor Two','legal');
      INSERT INTO shareholder_holdings VALUES
        (1,'A','2026-01-01','share_id',1,100,'source_id'),(2,'B','2026-01-01','share_id',1,200,'source_id'),
        (3,'A','2026-01-01','share_id',2,50,'source_id'),(4,'C','2026-01-01','ondate_share_id',1,10,'unlinked_record_id'),
        (5,'D','2026-01-01','holder_id',99,30,'source_id'),(6,'A','2026-01-02','share_id',1,120,'source_id'),
        (7,'B','2026-01-02','share_id',1,180,'source_id'),(8,'A','2026-01-02','share_id',2,60,'source_id'),
        (9,'C','2026-01-02','share_id',2,5,'source_id'),(10,'A','2026-01-03','share_id',3,25,'source_id');
      INSERT INTO shareholder_id_xref VALUES('C','ondate_share_id',1,'share_id',1,'verified_same_source_row');
      INSERT INTO trading_days VALUES
        ('A','2026-01-01',10,1000),('B','2026-01-01',20,1000),('A','2026-01-02',11,1000),
        ('B','2026-01-02',21,1000),('A','2026-01-03',12,1000);
    """)
    source.commit(); source.close()
    side=sqlite3.connect(sidecar_path)
    side.executescript("""
      CREATE TABLE site_meta(key TEXT PRIMARY KEY,value TEXT);
      INSERT INTO site_meta VALUES('sidecar_version','10');
      INSERT INTO site_meta VALUES('last_refresh','2026-01-04T00:00:00Z');
      INSERT INTO site_meta VALUES('db_fingerprint','fixture-fingerprint');
      CREATE TABLE site_holder_history(id INTEGER PRIMARY KEY,ins_code TEXT,date TEXT,id_scheme TEXT,shareholder_id INTEGER,
        shares_change REAL,change_type TEXT,change_calculation_status TEXT,corporate_action TEXT,corporate_action_ratio REAL,
        anomaly_flags TEXT,data_available INTEGER,previous_date TEXT,gap_trading_days INTEGER);
      INSERT INTO site_holder_history VALUES
        (1,'A','2026-01-01','share_id',1,NULL,'new','first_observation',NULL,1,NULL,1,NULL,NULL),
        (2,'B','2026-01-01','share_id',1,NULL,'new','first_observation',NULL,1,NULL,1,NULL,NULL),
        (3,'A','2026-01-01','share_id',2,NULL,'new','first_observation',NULL,1,NULL,1,NULL,NULL),
        (4,'C','2026-01-01','ondate_share_id',1,NULL,'new','first_observation',NULL,1,NULL,1,NULL,NULL),
        (5,'D','2026-01-01','holder_id',99,NULL,'new','first_observation',NULL,1,NULL,1,NULL,NULL),
        (6,'A','2026-01-02','share_id',1,20,'increase','consecutive_observations',NULL,1,NULL,1,'2026-01-01',1),
        (7,'B','2026-01-02','share_id',1,-20,'decrease','consecutive_observations',NULL,1,NULL,1,'2026-01-01',1),
        (8,'A','2026-01-02','share_id',2,10,'increase','consecutive_observations',NULL,1,NULL,1,'2026-01-01',1),
        (9,'C','2026-01-02','share_id',2,NULL,'unknown','missing_observation',NULL,1,NULL,1,NULL,9),
        (10,'A','2026-01-03','share_id',3,NULL,'new','first_observation',NULL,1,NULL,1,NULL,NULL);
    """)
    side.commit(); side.close()
    sectors=tmp_path/"sectors.json"
    sectors.write_text(json.dumps({"schema_version":1,"instruments":{
      "A":{"ins_code":"A","cSecVal":"01","lSecVal":"Agriculture"},"B":{"ins_code":"B","cSecVal":"02","lSecVal":"Mining"},
      "C":{"ins_code":"C","cSecVal":"03","lSecVal":"Other"},"D":{"ins_code":"D","cSecVal":"04","lSecVal":"Other"}}}),encoding="utf-8")
    return source_path,sidecar_path,sectors

def _build(tmp_path,as_of_date=None):
    source,sidecar,sectors=_databases(tmp_path); output=tmp_path/"features.sqlite"
    result=build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(output),
      sector_registry_path=str(sectors),as_of_date=as_of_date,code_version="test")
    return source,sidecar,output,result

def test_builds_exact_date_values_diversification_and_versioned_snapshots(tmp_path):
    _,_,output,result=_build(tmp_path)
    assert result["status"]=="completed" and result["feature_set_version"]=="1.0.0"
    with sqlite3.connect(output) as conn:
      conn.row_factory=sqlite3.Row
      row=conn.execute("SELECT * FROM feature_snapshots WHERE investor_key='share_id:1' AND as_of_date='2026-01-01'").fetchone()
      assert row["visible_assets_value"]==pytest.approx(5000)
      assert (row["position_count"],row["company_count"],row["sector_count"])==(3,3,3)
      assert row["mean_position_value"]==pytest.approx(2500) and row["median_position_value"]==pytest.approx(2500)
      assert row["observed_dates_count"]==1
      later=conn.execute("SELECT * FROM feature_snapshots WHERE investor_key='share_id:1' AND as_of_date='2026-01-02'").fetchone()
      assert later["visible_assets_value"]==pytest.approx(5100) and later["observed_dates_count"]==2
      assert (later["positions_increased_count"],later["positions_decreased_count"],later["shares_change_observation_count"])==(1,1,2)
      assert later["shares_change_coverage_ratio"]==pytest.approx(1) and later["identity_confidence_mean"]==pytest.approx(1)
      assert conn.execute("SELECT COUNT(*) FROM feature_set_registry").fetchone()[0]==1
      assert conn.execute("SELECT status FROM feature_runs WHERE run_id=?",(result["run_id"],)).fetchone()[0]=="completed"

def test_no_forward_fill_and_missing_price_is_unknown_not_zero(tmp_path):
    _,_,output,_=_build(tmp_path)
    with sqlite3.connect(output) as conn:
      assert conn.execute("SELECT COUNT(*) FROM feature_snapshots WHERE investor_key='share_id:1' AND as_of_date='2026-01-03'").fetchone()[0]==0
      row=conn.execute("""SELECT visible_assets_value,value_coverage_ratio,priced_position_count,position_count
        FROM feature_snapshots WHERE investor_key='share_id:2' AND as_of_date='2026-01-02'""").fetchone()
      assert row[0]==pytest.approx(660) and row[1]==pytest.approx(.5) and row[2:]==(1,2)

def test_unresolved_ondate_and_holder_ids_are_not_merged_by_numeric_equality(tmp_path):
    _,_,output,_=_build(tmp_path)
    with sqlite3.connect(output) as conn:
      assert conn.execute("SELECT COUNT(*) FROM feature_snapshots WHERE investor_key='share_id:1'").fetchone()[0]==2
      assert conn.execute("""SELECT COUNT(*) FROM source_observation_audit WHERE disposition='excluded'
        AND reason='missing_or_duplicate_xref'""").fetchone()[0]==1
      assert conn.execute("SELECT investor_key FROM position_observations WHERE source_id_scheme='ondate_share_id'").fetchone()[0]=="share_id:1"

def test_corporate_actions_and_gaps_do_not_become_share_change_signals(tmp_path):
    source,sidecar,sectors=_databases(tmp_path)
    with sqlite3.connect(sidecar) as conn:
      conn.execute("""UPDATE site_holder_history SET corporate_action='capital_increase'
        WHERE ins_code='A' AND date='2026-01-02' AND id_scheme='share_id' AND shareholder_id=1""")
      conn.execute("""UPDATE site_holder_history SET change_calculation_status='missing_observation',change_type='unknown'
        WHERE ins_code='B' AND date='2026-01-02' AND id_scheme='share_id' AND shareholder_id=1""")
      conn.commit()
    output=tmp_path/"features.sqlite"
    build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(output),sector_registry_path=str(sectors))
    with sqlite3.connect(output) as conn:
      row=conn.execute("""SELECT positions_increased_count,positions_decreased_count,shares_change_observation_count
        FROM feature_snapshots WHERE investor_key='share_id:1' AND as_of_date='2026-01-02'""").fetchone()
      assert row==(0,0,0)
      statuses={r[0] for r in conn.execute("""SELECT shares_change_status FROM position_observations
        WHERE investor_key='share_id:1' AND as_of_date='2026-01-02'""")}
      assert {"corporate_action","missing_observation"}<=statuses

def test_append_only_runs_keep_previous_snapshots(tmp_path):
    source,sidecar,sectors=_databases(tmp_path); output=tmp_path/"features.sqlite"
    a=build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(output),sector_registry_path=str(sectors))
    b=build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(output),sector_registry_path=str(sectors))
    assert a["run_id"]!=b["run_id"]
    with sqlite3.connect(output) as conn:
      assert conn.execute("SELECT COUNT(*) FROM feature_runs WHERE status='completed'").fetchone()[0]==2
      assert conn.execute("SELECT COUNT(*) FROM feature_snapshots").fetchone()[0]==10

def test_source_and_sidecar_schema_are_not_modified(tmp_path):
    source,sidecar,sectors=_databases(tmp_path); before=[]
    for path in (source,sidecar):
      with sqlite3.connect(path) as conn: before.append(conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0])
    build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(tmp_path/"features.sqlite"),sector_registry_path=str(sectors))
    after=[]
    for path in (source,sidecar):
      with sqlite3.connect(path) as conn: after.append(conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0])
    assert before==after

def test_as_of_cutoff_is_inclusive_and_invalid_cutoff_rejected(tmp_path):
    source,sidecar,sectors=_databases(tmp_path); output=tmp_path/"features.sqlite"
    result=build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(output),
      sector_registry_path=str(sectors),as_of_date="2026-01-01")
    with sqlite3.connect(output) as conn:
      assert conn.execute("SELECT MAX(as_of_date) FROM feature_snapshots WHERE run_id=?",(result["run_id"],)).fetchone()[0]=="2026-01-01"
    with pytest.raises(ValueError):
      build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(tmp_path/"bad.sqlite"),as_of_date="not-a-date")

def test_ambiguous_same_date_price_is_not_valued(tmp_path):
    source,sidecar,sectors=_databases(tmp_path)
    with sqlite3.connect(source) as conn:
      conn.execute("INSERT INTO trading_days VALUES('A','2026-01-01',99,1000)"); conn.commit()
    output=tmp_path/"features.sqlite"
    build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(output),sector_registry_path=str(sectors))
    with sqlite3.connect(output) as conn:
      assert conn.execute("""SELECT market_value,price_status FROM position_observations
        WHERE investor_key='share_id:1' AND ins_code='A' AND as_of_date='2026-01-01'""").fetchone()==(None,"ambiguous_same_date_price")

def test_duplicate_source_natural_key_is_excluded_not_double_counted(tmp_path):
    source,sidecar,sectors=_databases(tmp_path)
    with sqlite3.connect(source) as conn:
      conn.execute("""INSERT INTO shareholder_holdings(ins_code,date,id_scheme,shareholder_id,shares,identity_status)
        VALUES('A','2026-01-01','share_id',1,100,'source_id')"""); conn.commit()
    output=tmp_path/"features.sqlite"
    build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(output),sector_registry_path=str(sectors))
    with sqlite3.connect(output) as conn:
      assert conn.execute("""SELECT position_count,visible_assets_value FROM feature_snapshots
        WHERE investor_key='share_id:1' AND as_of_date='2026-01-01'""").fetchone()==(2,4000.0)
      assert conn.execute("SELECT COUNT(*) FROM source_observation_audit WHERE reason='duplicate_natural_key'").fetchone()[0]==2

def test_feature_set_definition_is_immutable_within_a_version(tmp_path):
    from investor_feature_store import builder
    source,sidecar,sectors=_databases(tmp_path); output=tmp_path/"features.sqlite"
    build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(output),sector_registry_path=str(sectors))
    original=builder.FEATURE_DEFINITION_HASH; builder.FEATURE_DEFINITION_HASH="different-hash"
    try:
      with pytest.raises(FeatureStoreContractError,match="immutable"):
        build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(output),sector_registry_path=str(sectors))
    finally: builder.FEATURE_DEFINITION_HASH=original


def test_inferred_holder_link_keeps_reduced_identity_confidence(tmp_path):
    source,sidecar,sectors=_databases(tmp_path)
    with sqlite3.connect(source) as conn:
      conn.execute("""INSERT INTO shareholder_holdings VALUES(11,'D','2026-01-01','holder_id',22,10,'source_id')""")
      conn.execute("""INSERT INTO shareholder_id_xref VALUES('D','holder_id',22,'share_id',2,'inferred_exact_match')""")
      conn.commit()
    with sqlite3.connect(sidecar) as conn:
      conn.execute("""INSERT INTO site_holder_history VALUES
        (11,'D','2026-01-01','holder_id',22,NULL,'new','first_observation',NULL,1,NULL,1,NULL,NULL)""")
      conn.commit()
    output=tmp_path/"features.sqlite"
    build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(output),sector_registry_path=str(sectors))
    with sqlite3.connect(output) as conn:
      confidence=conn.execute("""SELECT identity_confidence FROM position_observations
        WHERE source_id_scheme='holder_id' AND source_shareholder_id=22""").fetchone()[0]
      assert confidence==pytest.approx(0.85)
      snapshot=conn.execute("""SELECT identity_confidence_mean FROM feature_snapshots
        WHERE investor_key='share_id:2' AND as_of_date='2026-01-01'""").fetchone()[0]
      assert snapshot==pytest.approx(0.925)


def test_two_source_ids_resolving_to_same_instrument_position_are_quarantined(tmp_path):
    source,sidecar,sectors=_databases(tmp_path)
    with sqlite3.connect(source) as conn:
      conn.execute("""INSERT INTO shareholder_holdings VALUES(11,'A','2026-01-01','holder_id',11,5,'source_id')""")
      conn.execute("""INSERT INTO shareholder_id_xref VALUES('A','holder_id',11,'share_id',1,'verified_same_source_row')""")
      conn.commit()
    with sqlite3.connect(sidecar) as conn:
      conn.execute("""INSERT INTO site_holder_history VALUES
        (11,'A','2026-01-01','holder_id',11,NULL,'new','first_observation',NULL,1,NULL,1,NULL,NULL)""")
      conn.commit()
    output=tmp_path/"features.sqlite"
    build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(output),sector_registry_path=str(sectors))
    with sqlite3.connect(output) as conn:
      row=conn.execute("""SELECT position_count,visible_assets_value FROM feature_snapshots
        WHERE investor_key='share_id:1' AND as_of_date='2026-01-01'""").fetchone()
      assert row==(2,4000.0)
      assert conn.execute("""SELECT COUNT(*) FROM source_observation_audit
        WHERE reason='multiple_source_identities_resolve_to_same_investor_instrument_date'""").fetchone()[0]==2


def test_duplicate_or_conflicting_xref_is_not_used_for_identity(tmp_path):
    source,sidecar,sectors=_databases(tmp_path)
    with sqlite3.connect(source) as conn:
      conn.execute("""INSERT INTO shareholder_holdings VALUES(11,'D','2026-01-01','holder_id',77,10,'source_id')""")
      conn.execute("""INSERT INTO shareholder_id_xref VALUES
        ('D','holder_id',77,'share_id',77,'verified_same_source_row'),
        ('D','holder_id',77,'share_id',78,'verified_same_source_row')""")
      conn.commit()
    with sqlite3.connect(sidecar) as conn:
      conn.execute("""INSERT INTO site_holder_history VALUES
        (11,'D','2026-01-01','holder_id',77,NULL,'new','first_observation',NULL,1,NULL,1,NULL,NULL)""")
      conn.commit()
    output=tmp_path/"features.sqlite"
    build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),output_db_path=str(output),sector_registry_path=str(sectors))
    with sqlite3.connect(output) as conn:
      assert conn.execute("""SELECT COUNT(*) FROM position_observations
        WHERE source_id_scheme='holder_id' AND source_shareholder_id=77""").fetchone()[0]==0
      assert conn.execute("""SELECT COUNT(*) FROM source_observation_audit
        WHERE raw_shareholder_id=77 AND reason='missing_or_duplicate_xref'""").fetchone()[0]==1


def test_feature_store_refuses_to_overwrite_an_input_database(tmp_path):
    source,sidecar,sectors=_databases(tmp_path)
    with pytest.raises(FeatureStoreContractError,match="separate"):
      build_feature_store(source_db_path=str(source),sidecar_path=str(sidecar),
        output_db_path=str(source),sector_registry_path=str(sectors))
