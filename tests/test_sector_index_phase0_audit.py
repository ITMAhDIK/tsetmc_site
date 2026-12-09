import json
import os
import sqlite3
import tempfile
import unittest

from tools.sector_index_phase0_audit import audit_database, write_reports


class SectorIndexPhase0AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.db = os.path.join(self.root, "fixture.sqlite")
        self.reference = os.path.join(self.root, "instrument_sectors.json")
        conn = sqlite3.connect(self.db)
        conn.executescript("""
            CREATE TABLE companies (
                ins_code TEXT PRIMARY KEY, symbol TEXT, total_shares_current INTEGER
            );
            CREATE TABLE equity_universe (
                ins_code TEXT PRIMARY KEY, market TEXT, cSecVal TEXT, lSecVal TEXT
            );
            CREATE TABLE trading_days (
                ins_code TEXT, date TEXT, p_closing REAL
            );
            CREATE TABLE company_daily (
                ins_code TEXT, date TEXT, total_company_shares INTEGER
            );
            CREATE TABLE corporate_actions (
                ins_code TEXT, date TEXT, effective_date TEXT, action_type TEXT,
                old_total_shares INTEGER, new_total_shares INTEGER, ratio REAL
            );
            INSERT INTO companies VALUES ('A','AAA',1000),('B','BBB',2000),('C','CCC',3000);
            INSERT INTO equity_universe VALUES
                ('A','TSE','27','فلزات اساسی'),
                ('B','IFB','34','خودرو و ساخت قطعات'),
                ('C','TSE',NULL,NULL);
            INSERT INTO trading_days VALUES
                ('A','2026-01-01',100),('A','2026-01-02',101),
                ('B','2026-01-01',200),('C','2026-01-02',50);
            INSERT INTO company_daily VALUES
                ('A','2026-01-01',900),('A','2026-01-02',1000),
                ('B','2026-01-01',1900);
            INSERT INTO corporate_actions VALUES
                ('A','2026-01-02','2026-01-02','capital_increase',900,1000,1.111);
        """)
        conn.commit()
        conn.close()
        with open(self.reference, "w", encoding="utf-8") as f:
            json.dump({"source": "fixture", "instruments": {
                "A": {"ins_code": "A", "symbol": "AAA", "cSecVal": "27", "lSecVal": "فلزات اساسی"},
                "B": {"ins_code": "B", "symbol": "BBB", "cSecVal": "34", "lSecVal": "خودرو و ساخت قطعات"},
                "R": {"ins_code": "R", "symbol": "RRR", "cSecVal": "56", "lSecVal": "سرمایه گذاریها"},
            }}, f, ensure_ascii=False)

    def tearDown(self):
        self.temp.cleanup()

    def test_universe_is_union_and_reference_only_is_not_silently_dropped(self):
        report = audit_database(self.db, self.reference)
        self.assertEqual(report["summary"]["database_universe_instruments"], 3)
        self.assertEqual(report["summary"]["matched"], 2)
        self.assertEqual(report["summary"]["reference_only"], 1)
        self.assertEqual(report["summary"]["database_only"], 1)
        self.assertIn("R", report["reconciliation"]["reference_only"])
        self.assertIn("C", report["reconciliation"]["unclassified"])
        self.assertEqual(report["summary"]["unclassified_instruments"], 1)

    def test_market_coverage_and_field_sources_are_reported(self):
        report = audit_database(self.db, self.reference)
        self.assertEqual(report["market_counts"]["TSE"], 2)
        self.assertEqual(report["market_counts"]["IFB"], 1)
        sources = {x["field"]: x for x in report["field_source_matrix"]}
        self.assertEqual(sources["daily close price"]["status"], "present_requires_completeness_validation")
        self.assertEqual(sources["cash dividends"]["status"], "candidate_source_requires_action_type_validation")
        self.assertIn("corporate_actions", sources["cash dividends"]["available_tables_or_files"])
        contract = report["phase1_input_contract"]
        self.assertTrue(contract["price_indices_structurally_loadable"])
        self.assertFalse(contract["total_return_structurally_loadable"])
        self.assertFalse(contract["total_return_history_certified"])
        self.assertFalse(contract["total_return_ready"])
        self.assertFalse(contract["membership_is_historical"])


    def test_dividend_schema_never_certifies_total_return_history(self):
        conn = sqlite3.connect(self.db)
        conn.execute("""CREATE TABLE dividends (
            ins_code TEXT, ex_date TEXT, cash_per_share REAL, verification_status TEXT
        )""")
        conn.execute("INSERT INTO dividends VALUES ('A','2026-01-02',5,'verified')")
        conn.commit()
        conn.close()
        report = audit_database(self.db, self.reference)
        contract = report["phase1_input_contract"]
        self.assertTrue(contract["dividend_source_schema_present"])
        self.assertTrue(contract["total_return_structurally_loadable"])
        self.assertFalse(contract["total_return_history_certified"])
        self.assertFalse(contract["total_return_ready"])

    def test_generic_dividend_date_column_is_not_a_structural_ex_date(self):
        conn = sqlite3.connect(self.db)
        conn.execute("""CREATE TABLE dividends (
            ins_code TEXT, date TEXT, cash_per_share REAL, verification_status TEXT
        )""")
        conn.commit()
        conn.close()
        report = audit_database(self.db, self.reference)
        contract = report["phase1_input_contract"]
        self.assertFalse(contract["dividend_source_schema_present"])
        self.assertFalse(contract["total_return_structurally_loadable"])
        self.assertFalse(contract["total_return_ready"])

    def test_history_coverage_reports_ranges_and_duplicates(self):
        report = audit_database(self.db, self.reference)
        prices = report["table_coverage"]["trading_days"]
        self.assertEqual(prices["row_count"], 4)
        self.assertEqual(prices["instrument_count"], 3)
        self.assertEqual(prices["min_date"], "2026-01-01")
        self.assertEqual(prices["max_date"], "2026-01-02")
        self.assertEqual(prices["duplicate_instrument_dates"], 0)

    def test_group_conflicts_are_visible_and_members_are_preserved(self):
        conn = sqlite3.connect(self.db)
        conn.execute("UPDATE equity_universe SET cSecVal='99', lSecVal='مغایر' WHERE ins_code='A'")
        conn.commit()
        conn.close()
        report = audit_database(self.db, self.reference)
        self.assertEqual(report["summary"]["group_metadata_conflicts"], 2)
        self.assertEqual(len(report["universe"]), 3)
        self.assertTrue(any(x["ins_code"] == "A" for x in report["universe"]))

    def test_reports_are_written(self):
        report = audit_database(self.db, self.reference)
        paths = write_reports(report, os.path.join(self.root, "out"))
        self.assertEqual(len(paths), 3)
        self.assertTrue(all(os.path.isfile(p) for p in paths))
        with open(paths[0], encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["summary"]["database_universe_instruments"], 3)


if __name__ == "__main__":
    unittest.main()
