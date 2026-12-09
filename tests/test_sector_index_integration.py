import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tools.sector_index_phase0_audit import audit_database
from sector_index_service.adapters.sqlite_adapter import DataAdapterError, calculate_loaded_indices, load_group_inputs
from sector_index_service.repositories.index_repository import IndexRepository
from sector_index_service.repositories.constituent_repository import ConstituentRepository
from sector_index_service.models.constituent_history import IndexConstituent
from sector_index_service.jobs.daily_calculation import run_loaded_calculation


class Phase0Phase1IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "source.sqlite"
        self.reference_path = self.root / "instrument_sectors.json"
        self.output_path = self.root / "out"
        with self.reference_path.open("w", encoding="utf-8") as handle:
            json.dump({"instruments": {
                "A": {"ins_code": "A", "symbol": "AAA", "cSecVal": "10", "lSecVal": "Group 10"},
                "B": {"ins_code": "B", "symbol": "BBB", "cSecVal": "10", "lSecVal": "Group 10"},
                "R": {"ins_code": "R", "symbol": "RRR", "cSecVal": "10", "lSecVal": "Group 10"},
            }}, handle)
        conn = sqlite3.connect(self.db_path)
        conn.executescript("""
            CREATE TABLE companies (ins_code TEXT PRIMARY KEY, symbol TEXT, total_shares_current INTEGER);
            CREATE TABLE equity_universe (ins_code TEXT PRIMARY KEY, market TEXT, cSecVal TEXT, lSecVal TEXT);
            CREATE TABLE trading_days (ins_code TEXT, date TEXT, p_closing REAL);
            CREATE TABLE company_daily (ins_code TEXT, date TEXT, total_company_shares INTEGER);
            CREATE TABLE corporate_actions (
                ins_code TEXT, effective_date TEXT, action_type TEXT,
                old_total_shares INTEGER, new_total_shares INTEGER,
                cash_per_share REAL, verification_status TEXT
            );
            INSERT INTO companies VALUES ('A','AAA',1000),('B','BBB',2000);
            INSERT INTO equity_universe VALUES ('A','TSE','10','Group 10'),('B','IFB','10','Group 10');
            INSERT INTO trading_days VALUES
                ('A','2026-01-01',100),('B','2026-01-01',200),
                ('A','2026-01-02',110),('B','2026-01-02',180),
                ('A','2026-01-03',120),('B','2026-01-03',180);
            INSERT INTO company_daily VALUES
                ('A','2025-12-31',100),('B','2025-12-31',50),
                ('A','2026-01-02',200),('B','2026-01-01',50);
            INSERT INTO corporate_actions VALUES
                ('A','2026-01-03','cash_dividend',200,200,5,'verified');
        """)
        conn.commit()
        conn.close()

    def tearDown(self):
        self.temp.cleanup()

    def test_phase0_audit_output_flows_into_phase1_and_persists_four_indices(self):
        audit = audit_database(str(self.db_path), str(self.reference_path))
        self.assertEqual(audit["summary"]["database_universe_instruments"], 2)
        self.assertEqual(audit["summary"]["group_count"], 1)
        self.assertEqual(audit["summary"]["unclassified_instruments"], 0)
        self.assertEqual(audit["summary"]["reference_only"], 1)
        self.assertTrue(audit["phase1_input_contract"]["price_indices_structurally_loadable"])
        self.assertTrue(audit["phase1_input_contract"]["total_return_structurally_loadable"])
        self.assertFalse(audit["phase1_input_contract"]["membership_is_historical"])

        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path), audit_report=audit,
                                   certify_total_return_history=True)
        self.assertEqual(len(inputs.constituents), 2)
        self.assertNotIn("R", {item.instrument_id for item in inputs.constituents})
        self.assertEqual(len(inputs.observations), 6)
        self.assertEqual(len(inputs.actions), 1)
        self.assertEqual(inputs.actions[0].verified, True)
        self.assertTrue(inputs.total_return_ready)
        self.assertIn("current sector snapshot", inputs.warnings[0])

        series = calculate_loaded_indices(inputs)
        self.assertEqual(set(series), {
            "sector_cap_price", "sector_equal_price",
            "sector_cap_total_return", "sector_equal_total_return",
        })
        self.assertEqual({code: len(value.points) for code, value in series.items()},
                         {code: 3 for code in series})

        db = sqlite3.connect(":memory:")
        repository = IndexRepository(db)
        repository.initialize()
        for item in series.values():
            repository.save_series(item)
        for code, item in series.items():
            self.assertEqual(repository.load_series(code), item)

    def test_share_count_is_asof_and_not_future_looked_up(self):
        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path))
        a_first = next(x for x in inputs.observations if x.instrument_id == "A" and x.date == "2026-01-01")
        a_second = next(x for x in inputs.observations if x.instrument_id == "A" and x.date == "2026-01-02")
        self.assertEqual(a_first.shares, 100)
        self.assertEqual(a_second.shares, 200)

    def test_duplicate_prices_fail_instead_of_double_counting(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("INSERT INTO trading_days VALUES ('A','2026-01-01',101)")
        conn.commit()
        conn.close()
        with self.assertRaisesRegex(DataAdapterError, "duplicate price"):
            load_group_inputs(str(self.db_path), "10", str(self.reference_path))

    def test_missing_historical_shares_fail_closed(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("DELETE FROM company_daily WHERE ins_code='B'")
        conn.commit()
        conn.close()
        with self.assertRaisesRegex(DataAdapterError, "no point-in-time share count"):
            load_group_inputs(str(self.db_path), "10", str(self.reference_path))

    def test_incomplete_dividend_source_allows_price_series_and_blocks_total_return(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("ALTER TABLE corporate_actions RENAME TO corporate_actions_old")
        conn.execute("""CREATE TABLE corporate_actions (
            ins_code TEXT, effective_date TEXT, action_type TEXT,
            old_total_shares INTEGER, new_total_shares INTEGER, verification_status TEXT
        )""")
        conn.commit()
        conn.close()
        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path))
        self.assertFalse(inputs.total_return_ready)
        calculated = calculate_loaded_indices(inputs)
        self.assertEqual(set(calculated), {"sector_cap_price", "sector_equal_price"})

    def test_separate_verified_dividend_table_is_supported_without_double_counting(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("""CREATE TABLE dividends (
            ins_code TEXT, ex_date TEXT, cash_per_share REAL, verification_status TEXT
        )""")
        conn.execute("INSERT INTO dividends VALUES ('A','2026-01-03',5,'verified')")
        conn.commit()
        conn.close()
        audit = audit_database(str(self.db_path), str(self.reference_path))
        self.assertTrue(audit["phase1_input_contract"]["total_return_structurally_loadable"])
        self.assertEqual(audit["phase1_input_contract"]["cash_dividend_source"]["table"], "dividends")
        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path), audit_report=audit,
                                   certify_total_return_history=True)
        self.assertTrue(inputs.total_return_ready)
        cash_events = [a for a in inputs.actions if a.action_type.value == "cash_dividend"]
        self.assertEqual(len(cash_events), 1)
        self.assertEqual(cash_events[0].source, "dividends")

    def test_unmapped_corporate_action_blocks_four_series(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("UPDATE corporate_actions SET action_type='unknown_event'")
        conn.commit()
        conn.close()
        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path))
        self.assertEqual(inputs.unmapped_action_count, 1)
        with self.assertRaisesRegex(DataAdapterError, "unmapped"):
            calculate_loaded_indices(inputs)

    def test_group_member_without_price_history_is_not_silently_omitted(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("INSERT INTO equity_universe VALUES ('C','TSE','10','Group 10')")
        conn.commit()
        conn.close()
        with self.assertRaisesRegex(DataAdapterError, "no price history"):
            load_group_inputs(str(self.db_path), "10", str(self.reference_path))

    def test_capital_action_without_share_transition_is_rejected(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("UPDATE corporate_actions SET old_total_shares=NULL, new_total_shares=NULL, action_type='capital_increase'")
        conn.commit()
        conn.close()
        with self.assertRaisesRegex(DataAdapterError, "lacks old/new total shares"):
            load_group_inputs(str(self.db_path), "10", str(self.reference_path))

    def test_unverified_cash_dividend_does_not_block_price_return_or_enable_total_return(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("UPDATE corporate_actions SET verification_status='pending'")
        conn.commit()
        conn.close()
        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path))
        calculated = calculate_loaded_indices(inputs)
        self.assertEqual(set(calculated), {"sector_cap_price", "sector_equal_price"})
        self.assertFalse(inputs.total_return_ready)



    def test_phase2_effective_membership_overrides_current_sector_snapshot(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("UPDATE equity_universe SET cSecVal='20', lSecVal='Group 20' WHERE ins_code='A'")
        conn.executescript("""
            CREATE TABLE sector_index_constituents (
                index_id TEXT NOT NULL, ins_code TEXT NOT NULL, group_code TEXT NOT NULL,
                valid_from TEXT NOT NULL, valid_to TEXT, initial_weight REAL,
                adjustment_factor REAL NOT NULL DEFAULT 1.0, eligible INTEGER NOT NULL DEFAULT 1,
                exclusion_reason TEXT, source_reference TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(index_id, ins_code, valid_from)
            );
            INSERT INTO sector_index_constituents
                (index_id, ins_code, group_code, valid_from, valid_to, initial_weight, adjustment_factor)
            VALUES
                ('sector:10','A','10','2026-01-01','2026-01-02',0.5,1.0),
                ('sector:10','B','10','2026-01-01',NULL,0.5,1.0);
        """)
        conn.commit()
        conn.close()

        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path))
        self.assertEqual(inputs.membership_basis, "effective_dated_history")
        members = {item.instrument_id: item for item in inputs.constituents}
        self.assertEqual(set(members), {"A", "B"})
        self.assertEqual(members["A"].effective_to, "2026-01-02")
        self.assertEqual(members["A"].effective_from, "2026-01-01")
        self.assertEqual(len(inputs.observations), 6)
        calculated = calculate_loaded_indices(inputs)
        for series in calculated.values():
            exit_point = next(point for point in series.points if point.date == "2026-01-03")
            self.assertEqual(exit_point.constituent_count, 1)
            self.assertEqual(exit_point.metadata["removed"], ["A"])
            self.assertEqual(set(exit_point.metadata["weights"]), {"B"})

    def test_phase2_history_does_not_fall_back_to_current_group_when_group_has_no_history(self):
        conn = sqlite3.connect(self.db_path)
        conn.executescript("""
            CREATE TABLE sector_index_constituents (
                index_id TEXT NOT NULL, ins_code TEXT NOT NULL, group_code TEXT NOT NULL,
                valid_from TEXT NOT NULL, valid_to TEXT, initial_weight REAL,
                adjustment_factor REAL NOT NULL DEFAULT 1.0, eligible INTEGER NOT NULL DEFAULT 1,
                exclusion_reason TEXT, source_reference TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(index_id, ins_code, valid_from)
            );
            INSERT INTO sector_index_constituents
                (index_id, ins_code, group_code, valid_from, valid_to)
            VALUES ('sector:10','A','10','2026-01-01',NULL);
        """)
        conn.commit()
        conn.close()
        with self.assertRaisesRegex(DataAdapterError, "no valid intervals"):
            load_group_inputs(str(self.db_path), "20", str(self.reference_path))



    def test_phase2_corporate_action_events_feed_calculation_inputs(self):
        from sector_index_service.models.constituent_history import IndexEvent
        from sector_index_service.repositories.constituent_repository import ConstituentRepository

        conn = sqlite3.connect(self.db_path)
        repository = ConstituentRepository(conn)
        repository.initialize()
        repository.append_event(IndexEvent(
            "A", "capital_increase", "2026-01-02", "sector:10:sector_cap_price",
            adjustment_factor=2.0, source_reference="CAP-2",
            metadata={"verified": True, "old_shares": 100, "new_shares": 200}
        ))
        repository.append_event(IndexEvent(
            "A", "cash_dividend", "2026-01-02", "sector:10:sector_cap_total_return",
            source_reference="DIV-2", metadata={"verified": True, "cash_per_share": 3}
        ))
        conn.close()

        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path))
        capital = [a for a in inputs.actions if a.source == "sector_index_events" and a.action_type.value == "capital_increase"]
        dividends = [a for a in inputs.actions if a.source == "sector_index_events" and a.action_type.value == "cash_dividend"]
        self.assertEqual(len(capital), 1)
        self.assertEqual(capital[0].share_multiplier, 2.0)
        self.assertTrue(capital[0].verified)
        self.assertEqual(len(dividends), 1)
        self.assertEqual(dividends[0].cash_per_share, 3.0)
        self.assertFalse(inputs.total_return_ready)  # Phase 2 events alone do not certify full dividend coverage.
        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path),
                                   certify_total_return_history=True)
        self.assertTrue(inputs.total_return_ready)

        conn = sqlite3.connect(self.db_path)
        conn.execute("UPDATE trading_days SET p_closing=50 WHERE ins_code='A' AND date='2026-01-02'")
        conn.execute("UPDATE company_daily SET total_company_shares=200 WHERE ins_code='A' AND date='2026-01-02'")
        conn.commit()
        conn.close()
        inputs = load_group_inputs(
            str(self.db_path), "10", str(self.reference_path),
            certify_total_return_history=True,
        )
        calculated = calculate_loaded_indices(inputs)
        self.assertAlmostEqual(calculated["sector_cap_price"].points[1].value, 950.0)
        self.assertAlmostEqual(calculated["sector_cap_total_return"].points[1].value, 980.0)

    def test_phase2_suspension_marks_observation_stale_until_resumption(self):
        from sector_index_service.models.constituent_history import IndexEvent
        from sector_index_service.repositories.constituent_repository import ConstituentRepository

        conn = sqlite3.connect(self.db_path)
        repository = ConstituentRepository(conn)
        repository.initialize()
        repository.append_event(IndexEvent("A", "suspension", "2026-01-02", "sector:10:sector_cap_price", source_reference="HALT-20260102"))
        repository.append_event(IndexEvent("A", "resumption", "2026-01-03", "sector:10:sector_cap_price", source_reference="RESUME-20260103"))
        conn.close()

        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path))
        states = {item.date: item.stale for item in inputs.observations if item.instrument_id == "A"}
        self.assertFalse(states["2026-01-01"])
        self.assertTrue(states["2026-01-02"])
        self.assertFalse(states["2026-01-03"])
        with self.assertRaisesRegex(ValueError, "stale prices"):
            calculate_loaded_indices(inputs)


    def test_phase0_phase1_phase2_pipeline_persists_all_four_series_and_daily_weights_atomically(self):
        source = sqlite3.connect(self.db_path)
        source.execute("UPDATE equity_universe SET cSecVal='20' WHERE ins_code='A'")
        source.executescript("""
            CREATE TABLE sector_index_constituents (
                index_id TEXT NOT NULL, ins_code TEXT NOT NULL, group_code TEXT NOT NULL,
                valid_from TEXT NOT NULL, valid_to TEXT, initial_weight REAL,
                adjustment_factor REAL NOT NULL DEFAULT 1.0, eligible INTEGER NOT NULL DEFAULT 1,
                exclusion_reason TEXT, source_reference TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(index_id, ins_code, valid_from)
            );
            INSERT INTO sector_index_constituents
                (index_id, ins_code, group_code, valid_from, valid_to, initial_weight, adjustment_factor)
            VALUES
                ('sector:10','A','10','2026-01-01','2026-01-02',0.5,1.0),
                ('sector:10','B','10','2026-01-01',NULL,0.5,1.0);
        """)
        source.commit()
        source.close()
        audit = audit_database(str(self.db_path), str(self.reference_path))
        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path), audit_report=audit,
                                   certify_total_return_history=True)
        self.assertEqual(inputs.membership_basis, "effective_dated_history")
        self.assertTrue(audit["phase2_input_contract"]["membership_history"]["ready"])

        db = sqlite3.connect(":memory:")
        index_repository = IndexRepository(db)
        constituent_repository = ConstituentRepository(db)
        index_repository.initialize()
        constituent_repository.initialize()
        for item in inputs.constituents:
            constituent_repository.add_membership(IndexConstituent(
                index_id="sector:10",
                ins_code=item.instrument_id,
                group_code=item.group_code,
                valid_from=item.effective_from,
                valid_to=item.effective_to,
                eligible=item.eligible,
                exclusion_reason=item.exclusion_reason,
            ))

        result = run_loaded_calculation(inputs, index_repository, constituent_repository)
        self.assertEqual(len(result), 4)
        for code, series in result.items():
            self.assertEqual(index_repository.load_series(code), series)
            weights = db.execute("""
                SELECT COUNT(*), COUNT(DISTINCT date), COUNT(DISTINCT ins_code)
                FROM sector_index_constituent_weights WHERE index_id=?
            """, (f"sector:10:{code}",)).fetchone()
            self.assertEqual(tuple(weights), (5, 3, 2))
            for point in series.points:
                saved = constituent_repository.weights_on(f"sector:10:{code}", point.date)
                self.assertEqual(set(saved), set(point.metadata["active_constituents"]))
                self.assertAlmostEqual(sum(saved.values()), 1.0)
        db.close()

    def test_phase0_phase1_phase2_bundle_rolls_back_all_series_when_weight_write_fails(self):
        audit = audit_database(str(self.db_path), str(self.reference_path))
        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path), audit_report=audit)

        db = sqlite3.connect(":memory:", isolation_level=None)
        index_repository = IndexRepository(db)
        constituent_repository = ConstituentRepository(db)
        index_repository.initialize()
        constituent_repository.initialize()
        for item in inputs.constituents:
            constituent_repository.add_membership(IndexConstituent(
                index_id="sector:10", ins_code=item.instrument_id, group_code=item.group_code,
                valid_from=item.effective_from, valid_to=item.effective_to,
            ))
        db.execute("""
            CREATE TRIGGER reject_phase2_weights BEFORE INSERT ON sector_index_constituent_weights
            WHEN NEW.index_id='sector:10:sector_equal_price'
            BEGIN SELECT RAISE(ABORT, 'forced weight persistence failure'); END
        """)
        db.commit()

        with self.assertRaisesRegex(sqlite3.IntegrityError, "forced weight persistence failure"):
            run_loaded_calculation(inputs, index_repository, constituent_repository)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM sector_index_points").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM sector_index_definitions").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM sector_index_constituent_weights").fetchone()[0], 0)
        db.close()




    def test_generic_event_date_is_not_promoted_to_dividend_ex_date(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("ALTER TABLE corporate_actions RENAME TO corporate_actions_old")
        conn.execute("""CREATE TABLE corporate_actions (
            ins_code TEXT, event_date TEXT, action_type TEXT, cash_per_share REAL,
            verification_status TEXT
        )""")
        conn.execute(
            "INSERT INTO corporate_actions VALUES ('A','2026-01-03','cash_dividend',5,'verified')"
        )
        conn.commit()
        conn.close()
        inputs = load_group_inputs(
            str(self.db_path), "10", str(self.reference_path),
            certify_total_return_history=True,
        )
        self.assertFalse(inputs.total_return_ready)
        self.assertFalse(any(a.action_type.value == "cash_dividend" for a in inputs.actions))
        self.assertTrue(any("no authoritative ex/effective-date column" in warning for warning in inputs.warnings))
        calculated = calculate_loaded_indices(inputs)
        self.assertEqual(set(calculated), {"sector_cap_price", "sector_equal_price"})

    def test_empty_separate_dividend_table_does_not_hide_other_verified_events(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("""CREATE TABLE cash_dividends (
            ins_code TEXT, ex_date TEXT, cash_per_share REAL, verification_status TEXT
        )""")
        conn.commit()
        conn.close()
        unconfirmed = load_group_inputs(str(self.db_path), "10", str(self.reference_path))
        self.assertFalse(unconfirmed.total_return_ready)
        confirmed = load_group_inputs(
            str(self.db_path), "10", str(self.reference_path),
            certify_total_return_history=True,
        )
        self.assertTrue(confirmed.total_return_ready)
        cash_events = [a for a in confirmed.actions if a.action_type.value == "cash_dividend"]
        # The fixture already contains a verified event in corporate_actions.
        # An empty separate cash_dividends table contributes no duplicate/new row.
        self.assertTrue(cash_events)
        self.assertTrue(all(a.source != "cash_dividends" for a in cash_events))
        self.assertTrue(all(a.verified for a in cash_events))

    def test_partial_separate_dividend_source_does_not_hide_other_corporate_action_dividends(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("INSERT INTO corporate_actions VALUES ('B','2026-01-02','cash_dividend',50,50,7,'verified')")
        conn.execute("""CREATE TABLE dividends (
            ins_code TEXT, ex_date TEXT, cash_per_share REAL, verification_status TEXT
        )""")
        conn.execute("INSERT INTO dividends VALUES ('A','2026-01-03',5,'verified')")
        conn.commit()
        conn.close()

        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path))
        cash = {(a.instrument_id, a.effective_date): (a.cash_per_share, a.source)
                for a in inputs.actions if a.action_type.value == "cash_dividend"}
        self.assertEqual(cash[("A", "2026-01-03")], (5.0, "dividends"))
        self.assertEqual(cash[("B", "2026-01-02")], (7.0, "corporate_actions"))
        self.assertEqual(len(cash), 2)

    def test_phase2_dividend_event_alone_does_not_certify_total_return_source(self):
        from sector_index_service.models.constituent_history import IndexEvent
        from sector_index_service.repositories.constituent_repository import ConstituentRepository

        conn = sqlite3.connect(self.db_path)
        conn.execute("DROP TABLE corporate_actions")
        conn.execute("""CREATE TABLE corporate_actions (
            ins_code TEXT, effective_date TEXT, action_type TEXT, verification_status TEXT
        )""")
        repository = ConstituentRepository(conn)
        repository.initialize()
        repository.append_event(IndexEvent(
            "A", "cash_dividend", "2026-01-02", "sector:10:sector_cap_total_return",
            source_reference="DIV-EVENT-ONLY",
            metadata={"verified": True, "cash_per_share": 3},
        ))
        conn.close()

        inputs = load_group_inputs(str(self.db_path), "10", str(self.reference_path))
        self.assertFalse(inputs.total_return_ready)
        calculated = calculate_loaded_indices(inputs)
        self.assertEqual(set(calculated), {"sector_cap_price", "sector_equal_price"})



    def test_incomplete_phase2_membership_schema_fails_closed(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("CREATE TABLE sector_index_constituents (index_id TEXT, ins_code TEXT)")
        conn.commit()
        conn.close()
        with self.assertRaisesRegex(DataAdapterError, "missing required Phase 2 columns"):
            load_group_inputs(str(self.db_path), "10", str(self.reference_path))

    def test_incomplete_phase2_event_schema_fails_closed(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("CREATE TABLE sector_index_events (event_id INTEGER, index_id TEXT)")
        conn.commit()
        conn.close()
        with self.assertRaisesRegex(ValueError, "missing required Phase 2 columns"):
            load_group_inputs(str(self.db_path), "10", str(self.reference_path))


if __name__ == "__main__":
    unittest.main()
