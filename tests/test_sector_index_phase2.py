import sqlite3
import unittest

from sector_index_service.models.constituent import Constituent
from sector_index_service.models.constituent_history import IndexConstituent, IndexEvent
from sector_index_service.repositories.constituent_repository import ConstituentRepository
from sector_index_service.api import calculate_sector_indices
from sector_index_service.engine.index_calculator import DailyObservation
from sector_index_service.adapters.phase2_event_adapter import apply_phase2_events


class SectorIndexPhase2Tests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.repo = ConstituentRepository(self.db)
        self.repo.initialize()

    def tearDown(self):
        self.db.close()

    def member(self, index_id="sector:10:cap_price", code="A", group="10",
               start="2026-01-01", end=None, weight=1.0, factor=1.0):
        return IndexConstituent(index_id, code, group, start, end, weight, factor)

    def test_membership_is_index_scoped_and_asof(self):
        self.repo.add_membership(self.member(end="2026-01-31"))
        self.repo.add_membership(self.member(index_id="sector:10:eq_price", end=None))
        self.assertEqual([x.ins_code for x in self.repo.constituents_on("sector:10:cap_price", "2026-01-15")], ["A"])
        self.assertEqual(self.repo.constituents_on("sector:10:cap_price", "2026-02-01"), ())
        self.assertEqual(len(self.repo.constituents_on("sector:10:eq_price", "2026-02-01")), 1)
        removed = self.repo.events_on("sector:10:cap_price", "2026-02-01")
        self.assertEqual([event.event_type for event in removed], ["membership_removed"])

    def test_rejects_overlapping_membership_periods(self):
        self.repo.add_membership(self.member(end="2026-02-01"))
        with self.assertRaisesRegex(ValueError, "overlapping"):
            self.repo.add_membership(self.member(start="2026-02-01"))

    def test_close_membership_is_effective_dated_and_validated(self):
        self.repo.add_membership(self.member())
        with self.assertRaisesRegex(ValueError, "precede"):
            self.repo.close_membership("sector:10:cap_price", "A", "2025-12-31")
        self.repo.close_membership("sector:10:cap_price", "A", "2026-01-20")
        self.assertEqual(len(self.repo.constituents_on("sector:10:cap_price", "2026-01-20")), 1)
        self.assertEqual(self.repo.constituents_on("sector:10:cap_price", "2026-01-21"), ())

    def test_weights_are_date_scoped_sum_to_one_and_match_membership(self):
        self.repo.add_membership(self.member())
        self.repo.add_membership(self.member(code="B", weight=0.0))
        self.repo.record_weights("sector:10:cap_price", "2026-01-01", {"A": 0.7, "B": 0.3})
        self.assertEqual(self.repo.weights_on("sector:10:cap_price", "2026-01-01"), {"A": 0.7, "B": 0.3})
        with self.assertRaisesRegex(ValueError, "sum to 1"):
            self.repo.record_weights("sector:10:cap_price", "2026-01-02", {"A": 0.6, "B": 0.3})
        with self.assertRaisesRegex(ValueError, "exactly match"):
            self.repo.record_weights("sector:10:cap_price", "2026-01-02", {"A": 1.0})

    def test_event_log_tracks_capital_dividend_and_source_reference(self):
        event = IndexEvent("A", "capital_increase", "2026-01-15", "sector:10:cap_price",
                           adjustment_factor=1.5, source_reference="CODAL-123",
                           metadata={"old_shares": 100, "new_shares": 150, "verified": True})
        event_id = self.repo.append_event(event)
        loaded = self.repo.events_on("sector:10:cap_price", "2026-01-15")[0]
        self.assertGreater(event_id, 0)
        self.assertEqual(loaded.adjustment_factor, 1.5)
        self.assertEqual(loaded.source_reference, "CODAL-123")
        self.assertEqual(loaded.metadata["new_shares"], 150)

    def test_cash_dividend_is_explicitly_series_scoped(self):
        event = IndexEvent("A", "cash_dividend", "2026-01-15", "sector:10:cap_total_return",
                           source_reference="DIV-1", metadata={"cash_per_share": 25, "verified": True})
        self.repo.append_event(event)
        self.assertEqual(self.repo.events_on("sector:10:cap_price", "2026-01-15"), ())
        self.assertEqual(len(self.repo.events_on("sector:10:cap_total_return", "2026-01-15")), 1)

    def test_phase2_adapter_preserves_verified_stale_price_provenance(self):
        observation = DailyObservation(
            "A", "2026-01-02", 100, 100,
            eligible=True, stale=True, carried_forward=True, source_gap_verified=True,
        )
        rows, actions, warnings = apply_phase2_events(
            self.db, "10", {"A"}, [observation], ()
        )
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0].stale)
        self.assertTrue(rows[0].carried_forward)
        self.assertTrue(rows[0].source_gap_verified)
        self.assertEqual(actions, ())

    def test_explicit_suspension_overrides_no_price_gap_allowance(self):
        self.repo.append_event(IndexEvent(
            "A", "suspension", "2026-01-02", "sector:10:sector_cap_price",
            source_reference="HALT-VERIFIED",
        ))
        observation = DailyObservation(
            "A", "2026-01-02", 100, 100,
            eligible=True, stale=True, carried_forward=True, source_gap_verified=True,
        )
        rows, _, _ = apply_phase2_events(
            self.db, "10", {"A"}, [observation], ()
        )
        self.assertTrue(rows[0].stale)
        self.assertFalse(rows[0].carried_forward)
        self.assertFalse(rows[0].source_gap_verified)

    def test_suspension_state_persists_until_resumption(self):
        self.repo.append_event(IndexEvent("A", "suspension", "2026-01-10", "sector:10:cap_price", source_reference="HALT-10"))
        self.assertFalse(self.repo.is_suspended("sector:10:cap_price", "A", "2026-01-09"))
        self.assertTrue(self.repo.is_suspended("sector:10:cap_price", "A", "2026-01-10"))
        self.repo.append_event(IndexEvent("A", "resumption", "2026-01-15", "sector:10:cap_price", source_reference="RESUME-15"))
        self.assertTrue(self.repo.is_suspended("sector:10:cap_price", "A", "2026-01-14"))
        self.assertFalse(self.repo.is_suspended("sector:10:cap_price", "A", "2026-01-15"))

    def test_legacy_phase1_group_rows_are_migrated_without_loss(self):
        legacy_db = sqlite3.connect(":memory:")
        legacy_db.executescript("""
            CREATE TABLE sector_index_constituents (
                instrument_id TEXT NOT NULL, group_code TEXT NOT NULL, effective_from TEXT NOT NULL,
                effective_to TEXT, eligible INTEGER NOT NULL, exclusion_reason TEXT,
                PRIMARY KEY(instrument_id, group_code, effective_from)
            );
            INSERT INTO sector_index_constituents VALUES
                ('OLD','10','2025-01-01','2025-12-31',1,NULL);
        """)
        migrated = ConstituentRepository(legacy_db)
        migrated.initialize()
        self.assertEqual(len(migrated.list_group("10")), 1)
        self.assertEqual(migrated.list_group("10")[0].instrument_id, "OLD")
        columns = {row["name"] for row in legacy_db.execute("PRAGMA table_info(sector_index_constituents)")}
        self.assertIn("index_id", columns)
        self.assertIn("ins_code", columns)
        self.assertEqual(legacy_db.execute(
            "SELECT COUNT(*) FROM sector_index_constituents_legacy"
        ).fetchone()[0], 1)
        legacy_db.close()

    def test_group_transfer_preserves_old_membership_and_starts_new_interval(self):
        self.repo.add_membership(self.member(index_id="sector:10", code="A", start="2026-01-01"))
        self.repo.transfer_membership("A", "10", "20", "2026-01-15", "TSETMC-GROUP-CHANGE-77")
        self.assertEqual([x.ins_code for x in self.repo.constituents_on("sector:10", "2026-01-14")], ["A"])
        self.assertEqual(self.repo.constituents_on("sector:10", "2026-01-15"), ())
        self.assertEqual(self.repo.constituents_on("sector:20", "2026-01-14"), ())
        self.assertEqual([x.ins_code for x in self.repo.constituents_on("sector:20", "2026-01-15")], ["A"])
        old = self.repo.constituents_on("sector:10", "2026-01-14")[0]
        self.assertEqual(old.valid_to, "2026-01-14")
        self.assertEqual(len(self.repo.events_on("sector:10", "2026-01-15")), 1)
        self.assertEqual(len(self.repo.events_on("sector:20", "2026-01-15")), 1)

    def test_invalid_event_and_factor_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "unsupported"):
            IndexEvent("A", "mystery", "2026-01-01", "idx")
        with self.assertRaisesRegex(ValueError, "non-unit"):
            IndexEvent("A", "capital_increase", "2026-01-01", "idx", source_reference="CAP-INVALID")



    def test_calculated_daily_weights_are_persisted_for_each_series(self):
        self.repo.add_membership(self.member(index_id="sector:10", code="A", weight=None))
        self.repo.add_membership(self.member(index_id="sector:10", code="B", weight=None))
        observations = [
            DailyObservation("A", "2026-01-01", 100, 100),
            DailyObservation("B", "2026-01-01", 100, 50),
            DailyObservation("A", "2026-01-02", 110, 100),
            DailyObservation("B", "2026-01-02", 90, 50),
        ]
        members = [Constituent("A", "10", "2026-01-01"), Constituent("B", "10", "2026-01-01")]
        series = calculate_sector_indices("10", observations, members)
        for item in series.values():
            self.repo.record_series_weights(item)
            key = f"sector:10:{item.definition.code}"
            first = self.repo.weights_on(key, "2026-01-01")
            second = self.repo.weights_on(key, "2026-01-02")
            self.assertAlmostEqual(sum(first.values()), 1.0)
            self.assertAlmostEqual(sum(second.values()), 1.0)
            self.assertEqual(set(first), {"A", "B"})

    def test_cash_dividend_cannot_be_attached_to_price_index(self):
        with self.assertRaisesRegex(ValueError, "total_return"):
            self.repo.append_event(IndexEvent("A", "cash_dividend", "2026-01-01",
                                              "sector:10:sector_cap_price", source_reference="DIV-BAD",
                                              metadata={"cash_per_share": 2, "verified": True}))



    def test_daily_weight_history_includes_new_constituents_on_admission_date(self):
        self.repo.add_membership(self.member(index_id="sector:10", code="A", start="2026-01-01", weight=None))
        self.repo.add_membership(self.member(index_id="sector:10", code="B", start="2026-01-02", weight=None))
        observations = [
            DailyObservation("A", "2026-01-01", 100, 100),
            DailyObservation("A", "2026-01-02", 110, 100),
            DailyObservation("B", "2026-01-02", 100, 50),
            DailyObservation("A", "2026-01-03", 110, 100),
            DailyObservation("B", "2026-01-03", 105, 50),
        ]
        members = [Constituent("A", "10", "2026-01-01"),
                   Constituent("B", "10", "2026-01-02")]
        series = calculate_sector_indices("10", observations, members)
        for item in series.values():
            self.repo.record_series_weights(item)
            key = f"sector:10:{item.definition.code}"
            weights = self.repo.weights_on(key, "2026-01-02")
            self.assertEqual(set(weights), {"A", "B"})
            self.assertAlmostEqual(sum(weights.values()), 1.0)


if __name__ == "__main__":
    unittest.main()
