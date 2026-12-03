import os
import sqlite3

import pytest

from investor_capital_classifier.classifier import (
    CapitalClassifierContractError,
    build_capital_classification,
)


def _make_inputs(tmp_path, values=None):
    source = tmp_path / "source.sqlite"
    feature = tmp_path / "features.sqlite"
    output = tmp_path / "capital.sqlite"
    values = values or {"share_id:1": 100.0, "share_id:2": 200.0, "share_id:3": 300.0}

    with sqlite3.connect(source) as conn:
        conn.execute(
            """
            CREATE TABLE equity_universe (
                ins_code TEXT, market TEXT, kind TEXT, decision TEXT
            )
            """
        )
        conn.executemany(
            "INSERT INTO equity_universe VALUES(?,?,?,?)",
            [
                ("TSE_A", "TSE", "ordinary_equity", "eligible"),
                ("IFB_B", "IFB", "ordinary_equity", "eligible"),
                ("BASE_C", "IFB_BASE", "ordinary_equity", "eligible"),
                ("OPT", "OTHER", "call_option", "excluded"),
                ("FUND", "TSE", "investment_fund", "excluded"),
                ("RIGHT", "IFB", "subscription_right", "excluded"),
            ],
        )

    stat = source.stat()
    fingerprint = f"{stat.st_size}:{int(stat.st_mtime)}"
    dates = ("2026-03-01", "2026-03-02", "2026-03-03")

    with sqlite3.connect(feature) as conn:
        conn.execute(
            """
            CREATE TABLE feature_runs (
                run_id TEXT PRIMARY KEY, feature_set_id TEXT,
                feature_set_version TEXT, status TEXT, completed_at TEXT,
                source_fingerprint TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE position_observations (
                run_id TEXT, investor_key TEXT, as_of_date TEXT,
                ins_code TEXT, market_value REAL, price_status TEXT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO feature_runs VALUES(
                'feature-run-1','investor_profile','1.0.0','completed',
                '2026-03-03T00:00:00Z',?
            )
            """,
            (fingerprint,),
        )
        rows = []
        for investor_key, value in values.items():
            for day in dates:
                rows.append(
                    (
                        "feature-run-1", investor_key, day, "TSE_A",
                        value, "valid_same_date_price",
                    )
                )
                # These very large values must not enter the equity classifier.
                rows.append(
                    (
                        "feature-run-1", investor_key, day, "OPT",
                        9_000_000_000.0, "valid_same_date_price",
                    )
                )
                rows.append(
                    (
                        "feature-run-1", investor_key, day, "FUND",
                        8_000_000_000.0, "valid_same_date_price",
                    )
                )
        # Two observations are not enough to assign a tier.
        for day in dates[:2]:
            rows.append(
                (
                    "feature-run-1", "share_id:4", day, "IFB_B",
                    400.0, "valid_same_date_price",
                )
            )
        # Three observed dates, but no valid same-date prices.
        for day in dates:
            rows.append(
                (
                    "feature-run-1", "share_id:5", day, "BASE_C",
                    None, "missing_same_date_price",
                )
            )
        conn.executemany(
            "INSERT INTO position_observations VALUES(?,?,?,?,?,?)", rows
        )

    return source, feature, output


def _build(source, feature, output):
    return build_capital_classification(
        feature_store_path=str(feature),
        source_db_path=str(source),
        output_db_path=str(output),
        as_of_date="2026-03-03",
        window_days=90,
        min_valid_snapshots=3,
        min_value_coverage=0.5,
        min_population=3,
        code_version="test",
    )


def test_classifies_three_relative_tiers_and_preserves_unknowns(tmp_path):
    source, feature, output = _make_inputs(tmp_path)
    result = _build(source, feature, output)

    assert result["status"] == "completed"
    assert result["metrics"]["classified_investors"] == 3
    assert result["metrics"]["unknown_investors"] == 2

    with sqlite3.connect(output) as conn:
        tiers = dict(
            conn.execute(
                """
                SELECT investor_key,tier_code
                FROM investor_capital_tiers WHERE run_id=?
                """,
                (result["run_id"],),
            ).fetchall()
        )
        assert tiers["share_id:1"] == "tier_3_small"
        assert tiers["share_id:2"] == "tier_2_medium"
        assert tiers["share_id:3"] == "tier_1_large"
        assert tiers["share_id:4"] == "unknown"
        assert tiers["share_id:5"] == "unknown"

        reasons = dict(
            conn.execute(
                """
                SELECT investor_key,reason
                FROM investor_capital_tiers WHERE run_id=?
                """,
                (result["run_id"],),
            ).fetchall()
        )
        assert reasons["share_id:4"] == "insufficient_valid_snapshots"
        assert reasons["share_id:5"] == "insufficient_valid_snapshots"


def test_only_tse_ifb_and_ifb_base_ordinary_equities_are_counted(tmp_path):
    source, feature, output = _make_inputs(tmp_path)
    result = _build(source, feature, output)

    with sqlite3.connect(output) as conn:
        rows = conn.execute(
            """
            SELECT eligible_position_count,visible_equity_value_rial
            FROM capital_classification_inputs
            WHERE run_id=? AND investor_key='share_id:1'
            ORDER BY as_of_date
            """,
            (result["run_id"],),
        ).fetchall()
        assert rows == [(1, 100.0), (1, 100.0), (1, 100.0)]


def test_equal_population_values_are_unknown_not_arbitrarily_split(tmp_path):
    values = {
        "share_id:1": 100.0,
        "share_id:2": 100.0,
        "share_id:3": 100.0,
    }
    source, feature, output = _make_inputs(tmp_path, values)
    result = _build(source, feature, output)

    assert result["metrics"]["thresholds_collapsed"] is True
    with sqlite3.connect(output) as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT tier_code,reason
            FROM investor_capital_tiers
            WHERE run_id=? AND investor_key IN ('share_id:1','share_id:2','share_id:3')
            """,
            (result["run_id"],),
        ).fetchall()
        assert rows == [
            ("unknown", "cross_sectional_thresholds_not_separable")
        ]


def test_runs_are_append_only(tmp_path):
    source, feature, output = _make_inputs(tmp_path)
    first = _build(source, feature, output)
    second = _build(source, feature, output)

    assert first["run_id"] != second["run_id"]
    with sqlite3.connect(output) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM classification_runs WHERE status='completed'"
        ).fetchone()[0] == 2
        assert conn.execute(
            "SELECT COUNT(*) FROM investor_capital_tiers"
        ).fetchone()[0] == 10


def test_source_and_feature_inputs_remain_unchanged(tmp_path):
    source, feature, output = _make_inputs(tmp_path)
    before = []
    for path, table in ((source, "equity_universe"), (feature, "position_observations")):
        with sqlite3.connect(path) as conn:
            before.append(
                (
                    conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0],
                    conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0],
                )
            )

    _build(source, feature, output)

    after = []
    for path, table in ((source, "equity_universe"), (feature, "position_observations")):
        with sqlite3.connect(path) as conn:
            after.append(
                (
                    conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0],
                    conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0],
                )
            )
    assert before == after


def test_mismatched_source_fingerprint_blocks_classification(tmp_path):
    source, feature, output = _make_inputs(tmp_path)
    with sqlite3.connect(source) as conn:
        conn.execute(
            "INSERT INTO equity_universe VALUES('NEW','TSE','ordinary_equity','eligible')"
        )
    stat = source.stat()
    os.utime(source, (stat.st_atime, stat.st_mtime + 5))
    with pytest.raises(CapitalClassifierContractError, match="fingerprint"):
        _build(source, feature, output)


def test_output_cannot_overwrite_either_input(tmp_path):
    source, feature, output = _make_inputs(tmp_path)
    with pytest.raises(CapitalClassifierContractError, match="separate"):
        build_capital_classification(
            feature_store_path=str(feature),
            source_db_path=str(source),
            output_db_path=str(source),
        )
    with pytest.raises(CapitalClassifierContractError, match="separate"):
        build_capital_classification(
            feature_store_path=str(feature),
            source_db_path=str(source),
            output_db_path=str(feature),
        )


def test_invalid_configuration_is_rejected(tmp_path):
    source, feature, output = _make_inputs(tmp_path)
    with pytest.raises(ValueError, match="window_days"):
        build_capital_classification(
            feature_store_path=str(feature),
            source_db_path=str(source),
            output_db_path=str(output),
            window_days=0,
        )
