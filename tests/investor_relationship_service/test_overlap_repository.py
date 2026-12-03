import json
import os
import sqlite3

import pytest

from investor_relationship_service.overlap_repository import (
    CoInvestmentDataUnavailable,
    rebuild_co_investment_database,
)


def _make_source(path, extra_universe=None):
    rows = [
        ("A", "A", "TSE", "ordinary_equity", "eligible"),
        ("B", "B", "IFB", "ordinary_equity", "eligible"),
        ("C_ACTION", "C_ACTION", "IFB_BASE", "ordinary_equity", "eligible"),
        ("OPT", "OPT", "TSE", "call_option", "excluded"),
        ("FUND", "FUND", "TSE", "investment_fund", "excluded"),
        ("A1", "A1", "TSE", "ordinary_equity", "eligible"),
        ("A2", "A2", "TSE", "ordinary_equity", "eligible"),
    ]
    rows.extend(extra_universe or [])
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE equity_universe (
                ins_code TEXT, symbol TEXT, market TEXT, kind TEXT, decision TEXT
            );
            CREATE TABLE shareholders (
                id_scheme TEXT, shareholder_id INTEGER, name TEXT, shareholder_type TEXT
            );
            CREATE TABLE corporate_actions (
                ins_code TEXT, effective_date TEXT, verification_status TEXT
            );
            """
        )
        conn.executemany("INSERT INTO equity_universe VALUES(?,?,?,?,?)", rows)
        conn.executemany(
            "INSERT INTO shareholders VALUES(?,?,?,?)",
            [
                ("share_id", 1, "Investor One", "legal"),
                ("share_id", 2, "Investor Two", "individual"),
                ("share_id", 3, "Investor Three", "legal"),
            ],
        )
        conn.execute(
            "INSERT INTO corporate_actions VALUES('C_ACTION','2026-01-03','verified')"
        )
        conn.commit()


def _make_feature_store(path, source_path, rows):
    stat = source_path.stat()
    fingerprint = f"{stat.st_size}:{int(stat.st_mtime)}"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE feature_runs (
                run_id TEXT PRIMARY KEY, feature_set_id TEXT,
                feature_set_version TEXT, status TEXT, started_at TEXT,
                completed_at TEXT, as_of_date TEXT, source_fingerprint TEXT
            );
            CREATE TABLE position_observations (
                run_id TEXT, investor_key TEXT, id_scheme TEXT, shareholder_id INTEGER,
                as_of_date TEXT, ins_code TEXT, source_id_scheme TEXT,
                source_shareholder_id INTEGER, shares REAL, market_value REAL,
                price_status TEXT, sector_code TEXT, sector_name TEXT,
                identity_status TEXT, identity_confidence REAL,
                shares_change REAL, shares_change_status TEXT,
                change_type TEXT, previous_date TEXT, gap_trading_days INTEGER,
                source_row_id TEXT
            );
            CREATE TABLE source_observation_audit (
                run_id TEXT, source_row_id TEXT, disposition TEXT, reason TEXT
            );
            """
        )
        conn.execute(
            """
            INSERT INTO feature_runs VALUES(
                'phase2-run-1','investor_profile','1.0.0','completed',
                '2026-01-06T00:00:00Z','2026-01-06T00:01:00Z',
                '2026-01-05',?
            )
            """,
            (fingerprint,),
        )
        normalized = []
        for investor_key, ins_code, observed, sector in rows:
            scheme, raw_id = investor_key.split(":")
            normalized.append(
                (
                    "phase2-run-1", investor_key, scheme, int(raw_id), observed,
                    ins_code, scheme, int(raw_id), 100, 1000.0,
                    "valid_same_date_price", sector, sector,
                    "stable_source_share_id", 1.0, None,
                    "sidecar_missing_or_duplicate", None, None, None,
                    f"{investor_key}|{ins_code}|{observed}",
                )
            )
        conn.executemany(
            "INSERT INTO position_observations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            normalized,
        )
        conn.executemany(
            "INSERT INTO source_observation_audit VALUES(?,?,?,?)",
            [
                ("phase2-run-1", "raw-1", "excluded", "missing_or_duplicate_xref"),
                ("phase2-run-1", "raw-2", "excluded", "untrusted_or_unstable_xref"),
            ],
        )
        conn.commit()


def _make_classification(path, source_path):
    source_stat = source_path.stat()
    source_fingerprint = f"{source_stat.st_size}:{int(source_stat.st_mtime)}"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE classification_runs (
                run_id TEXT PRIMARY KEY, model_id TEXT, model_version TEXT,
                status TEXT, completed_at TEXT, feature_run_id TEXT,
                source_fingerprint TEXT
            );
            CREATE TABLE investor_capital_tiers (
                run_id TEXT, investor_key TEXT, tier_code TEXT, tier_label_fa TEXT,
                reference_value_rial REAL, percentile_rank REAL, reason TEXT
            );
            """
        )
        conn.execute(
            """
            INSERT INTO classification_runs VALUES(
                'phase3-run-1','observed_equity_value_tier','1.0.0',
                'completed','2026-01-06T00:02:00Z','phase2-run-1',?
            )
            """,
            (source_fingerprint,),
        )
        conn.executemany(
            "INSERT INTO investor_capital_tiers VALUES(?,?,?,?,?,?,?)",
            [
                ("phase3-run-1", "share_id:1", "tier_1_large", "بزرگ", 10_000, 0.9, None),
                ("phase3-run-1", "share_id:2", "tier_3_small", "کوچک", 1_000, 0.1, None),
            ],
        )
        conn.commit()


def _base_rows():
    rows = []
    for investor in ("share_id:1", "share_id:2"):
        for instrument, sector in (("A", "S1"), ("B", "S2")):
            for observed in ("2026-01-01", "2026-01-05"):
                rows.append((investor, instrument, observed, sector))
        # Corporate-action day and the one-day guard boundary are deliberately present.
        rows.extend(
            [
                (investor, "C_ACTION", "2026-01-02", "S3"),
                (investor, "C_ACTION", "2026-01-03", "S3"),
                (investor, "C_ACTION", "2026-01-04", "S3"),
                (investor, "OPT", "2026-01-01", "S9"),
                (investor, "FUND", "2026-01-01", "S9"),
            ]
        )
    return rows


def _build(tmp_path, *, with_classification=False, rows=None, output_name="overlap.sqlite"):
    source = tmp_path / "source.sqlite"
    feature = tmp_path / "features.sqlite"
    output = tmp_path / output_name
    _make_source(source)
    _make_feature_store(feature, source, rows if rows is not None else _base_rows())
    docs = tmp_path / "docs"
    data = docs / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "instrument_sectors.json").write_text(
        json.dumps({"instruments": {}}, ensure_ascii=False),
        encoding="utf-8",
    )
    family_path = data / "instrument_families.json"
    family_path.write_text(
        json.dumps({"schema_version": 1, "families": {}}, ensure_ascii=False),
        encoding="utf-8",
    )
    classification = None
    if with_classification:
        classification = tmp_path / "classification.sqlite"
        _make_classification(classification, source)
    result = rebuild_co_investment_database(
        feature_store_path=str(feature),
        source_db_path=str(source),
        output_db_path=str(output),
        site_dir=str(docs),
        family_registry_path=str(family_path),
        classification_store_path=str(classification) if classification else None,
        as_of_date="2026-01-05",
        window_days=20,
        min_common_companies=2,
        min_shared_dates=2,
    )
    return source, feature, output, result


def test_rebuild_publishes_separate_overlap_edges_and_exact_company_date_evidence(tmp_path):
    source, feature, output, result = _build(tmp_path)

    assert result["status"] == "completed"
    assert result["metrics"]["investors"] == 2
    assert result["metrics"]["relationships"] == 1
    assert output.exists()

    with sqlite3.connect(output) as conn:
        conn.row_factory = sqlite3.Row
        edge = conn.execute("SELECT * FROM co_investment_edges").fetchone()
        assert edge["common_company_count"] == 2
        assert edge["shared_observation_dates"] == 2
        assert edge["shared_company_date_count"] == 4
        assert 0 < edge["score"] <= 100
        assert conn.execute(
            "SELECT COUNT(*) FROM co_investment_evidence"
        ).fetchone()[0] == 2
        evidence = conn.execute(
            """
            SELECT company_key,shared_dates_json,shared_observations_json
            FROM co_investment_evidence ORDER BY company_key
            """
        ).fetchall()
        assert [row["company_key"] for row in evidence] == ["instrument:A", "instrument:B"]
        assert json.loads(evidence[0]["shared_dates_json"]) == [
            "2026-01-01", "2026-01-05"
        ]
        witnesses = json.loads(evidence[0]["shared_observations_json"])
        assert witnesses[0]["investor_a"]["source_observations"][0]["source_row_id"] == (
            "share_id:1|A|2026-01-01"
        )
        assert witnesses[0]["investor_b"]["identity_status"] == "stable_source_share_id"
        metadata = dict(conn.execute("SELECT key,value FROM metadata"))
        assert metadata["graph_type"] == "co_investment_overlap"
        assert metadata["score_semantics"].startswith("0-100 deterministic co-investment")
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    with sqlite3.connect(source) as conn:
        assert conn.execute("SELECT COUNT(*) FROM equity_universe").fetchone()[0] == 7
    with sqlite3.connect(feature) as conn:
        assert conn.execute("SELECT COUNT(*) FROM position_observations").fetchone()[0] == len(_base_rows())
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 4


def test_options_and_funds_are_not_included_and_corporate_action_windows_are_visible(tmp_path):
    _, _, output, result = _build(tmp_path)

    assert result["metrics"]["excluded_corporate_action_window"] == 6
    with sqlite3.connect(output) as conn:
        codes = {
            row[0]
            for row in conn.execute(
                "SELECT instrument_codes_json FROM co_investment_evidence"
            )
        }
        assert all("OPT" not in item and "FUND" not in item for item in codes)
        assert all("C_ACTION" not in item for item in codes)
        metadata = dict(conn.execute("SELECT key,value FROM metadata"))
        action_meta = json.loads(metadata["corporate_action_metadata"])
        assert action_meta["status"] == "loaded"
        assert action_meta["dated_actions"] == 1


def test_phase3_capital_tiers_are_attached_without_changing_edge_scores(tmp_path):
    plain_dir = tmp_path / "plain"
    tiered_dir = tmp_path / "tiered"
    plain_dir.mkdir()
    tiered_dir.mkdir()
    _, _, plain_output, plain_result = _build(
        plain_dir, with_classification=False, output_name="plain.sqlite"
    )
    _, _, tiered_output, tiered_result = _build(
        tiered_dir, with_classification=True, output_name="tiered.sqlite"
    )

    with sqlite3.connect(plain_output) as conn:
        plain_scores = conn.execute(
            "SELECT investor_a,investor_b,score FROM co_investment_edges"
        ).fetchall()
    with sqlite3.connect(tiered_output) as conn:
        tiered_scores = conn.execute(
            "SELECT investor_a,investor_b,score FROM co_investment_edges"
        ).fetchall()
        tiers = dict(
            conn.execute(
                "SELECT investor_key,capital_tier_code FROM investor_nodes"
            ).fetchall()
        )
        metadata = dict(conn.execute("SELECT key,value FROM metadata"))
        assert tiers == {"share_id:1": "tier_1_large", "share_id:2": "tier_3_small"}
        assert metadata["capital_classification_changes_relationship_score"] == "false"
        classification_join = json.loads(metadata["capital_classification_join"])
        assert classification_join["capital_classification_run_id"] == "phase3-run-1"

    assert plain_scores == tiered_scores
    assert plain_result["metrics"]["relationships"] == tiered_result["metrics"]["relationships"] == 1


def test_family_registry_collapses_multiple_equivalent_share_lines(tmp_path):
    source = tmp_path / "source.sqlite"
    feature = tmp_path / "features.sqlite"
    output = tmp_path / "family.sqlite"
    _make_source(source)
    rows = []
    for investor in ("share_id:1", "share_id:2"):
        for observed in ("2026-01-01", "2026-01-05"):
            rows.extend(
                [
                    (investor, "A1", observed, "S1"),
                    (investor, "A2", observed, "S1"),
                    (investor, "B", observed, "S2"),
                ]
            )
    _make_feature_store(feature, source, rows)
    docs = tmp_path / "docs"
    (docs / "data").mkdir(parents=True)
    (docs / "data" / "instrument_sectors.json").write_text(
        '{"instruments":{}}', encoding="utf-8"
    )
    family_path = docs / "data" / "instrument_families.json"
    family_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "families": {
                    "FAMILY_A": {
                        "status": "verified_equivalent_share_line",
                        "ins_codes": ["A1", "A2"],
                        "effective_from": "2020-01-01",
                        "effective_to": None,
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    result = rebuild_co_investment_database(
        feature_store_path=str(feature),
        source_db_path=str(source),
        output_db_path=str(output),
        site_dir=str(docs),
        family_registry_path=str(family_path),
        as_of_date="2026-01-05",
        window_days=20,
    )
    assert result["metrics"]["relationships"] == 1
    with sqlite3.connect(output) as conn:
        assert conn.execute(
            "SELECT common_company_count FROM co_investment_edges"
        ).fetchone()[0] == 2
        family = conn.execute(
            """
            SELECT COUNT(*) FROM co_investment_evidence
            WHERE company_key='family:FAMILY_A'
            """
        ).fetchone()[0]
        assert family == 1


def test_conflicting_effective_family_membership_fails_closed(tmp_path):
    source = tmp_path / "source.sqlite"
    feature = tmp_path / "features.sqlite"
    output = tmp_path / "bad-family.sqlite"
    _make_source(source)
    _make_feature_store(feature, source, _base_rows())
    docs = tmp_path / "docs"
    (docs / "data").mkdir(parents=True)
    (docs / "data" / "instrument_sectors.json").write_text(
        '{"instruments":{}}', encoding="utf-8"
    )
    family_path = docs / "data" / "instrument_families.json"
    family_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "families": {
                    "FAMILY_A": {
                        "status": "verified_equivalent_share_line",
                        "ins_codes": ["A", "B"],
                    },
                    "FAMILY_B": {
                        "status": "verified_equivalent_share_line",
                        "ins_codes": ["A", "C_ACTION"],
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(CoInvestmentDataUnavailable, match="overlapping verified families"):
        rebuild_co_investment_database(
            feature_store_path=str(feature),
            source_db_path=str(source),
            output_db_path=str(output),
            site_dir=str(docs),
            family_registry_path=str(family_path),
        )


def test_source_fingerprint_mismatch_blocks_build_and_does_not_create_output(tmp_path):
    source = tmp_path / "source.sqlite"
    feature = tmp_path / "features.sqlite"
    output = tmp_path / "mismatch.sqlite"
    _make_source(source)
    _make_feature_store(feature, source, _base_rows())
    with sqlite3.connect(source) as conn:
        conn.execute(
            "INSERT INTO equity_universe VALUES('NEW','NEW','TSE','ordinary_equity','eligible')"
        )
        conn.commit()
    stat = source.stat()
    os.utime(source, (stat.st_atime, stat.st_mtime + 5))
    docs = tmp_path / "docs"
    (docs / "data").mkdir(parents=True)
    (docs / "data" / "instrument_sectors.json").write_text(
        '{"instruments":{}}', encoding="utf-8"
    )

    with pytest.raises(CoInvestmentDataUnavailable, match="fingerprint"):
        rebuild_co_investment_database(
            feature_store_path=str(feature),
            source_db_path=str(source),
            output_db_path=str(output),
            site_dir=str(docs),
        )
    assert not output.exists()


def test_candidate_pair_limit_refuses_to_replace_previous_graph(tmp_path):
    source = tmp_path / "source.sqlite"
    feature = tmp_path / "features.sqlite"
    output = tmp_path / "overlap.sqlite"
    rows = [
        (investor, instrument, observed, "S1")
        for investor in ("share_id:1", "share_id:2", "share_id:3")
        for instrument in ("A", "B")
        for observed in ("2026-01-01", "2026-01-05")
    ]
    _make_source(source)
    _make_feature_store(feature, source, rows)
    docs = tmp_path / "docs"
    (docs / "data").mkdir(parents=True)
    (docs / "data" / "instrument_sectors.json").write_text(
        '{"instruments":{}}', encoding="utf-8"
    )
    family_path = docs / "data" / "instrument_families.json"
    family_path.write_text('{"schema_version":1,"families":{}}', encoding="utf-8")
    output.write_bytes(b"previous graph snapshot")

    with pytest.raises(RuntimeError, match="refusing to publish"):
        rebuild_co_investment_database(
            feature_store_path=str(feature),
            source_db_path=str(source),
            output_db_path=str(output),
            site_dir=str(docs),
            family_registry_path=str(family_path),
            as_of_date="2026-01-05",
            window_days=20,
            min_common_companies=1,
            min_shared_dates=1,
            max_candidate_pairs=1,
        )
    assert output.read_bytes() == b"previous graph snapshot"


def test_output_path_must_not_overwrite_any_input_database(tmp_path):
    source, feature, output, _ = _build(tmp_path)
    with pytest.raises(CoInvestmentDataUnavailable, match="separate"):
        rebuild_co_investment_database(
            feature_store_path=str(feature),
            source_db_path=str(source),
            output_db_path=str(source),
            site_dir=str(tmp_path / "docs"),
        )



def test_phase3_classification_from_different_feature_run_is_rejected(tmp_path):
    source, feature, _, _ = _build(tmp_path, with_classification=False)
    classification = tmp_path / "classification-mismatched.sqlite"
    _make_classification(classification, source)
    with sqlite3.connect(classification) as conn:
        conn.execute(
            "UPDATE classification_runs SET feature_run_id='some-other-feature-run'"
        )
        conn.commit()

    output = tmp_path / "mismatched-classification-output.sqlite"
    with pytest.raises(
        CoInvestmentDataUnavailable,
        match="different Phase 2 feature run",
    ):
        rebuild_co_investment_database(
            feature_store_path=str(feature),
            source_db_path=str(source),
            output_db_path=str(output),
            site_dir=str(tmp_path / "docs"),
            family_registry_path=str(tmp_path / "docs" / "data" / "instrument_families.json"),
            classification_store_path=str(classification),
            as_of_date="2026-01-05",
            window_days=20,
        )
    assert not output.exists()
