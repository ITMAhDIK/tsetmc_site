import sqlite3
from datetime import date, timedelta
import unittest
from sector_index_service.api import calculate_sector_indices
from sector_index_service.engine.index_calculator import DailyObservation, calculate_index, IndexCalculationError
from sector_index_service.engine.divisor_adjustment import adjust_divisor, index_level
from sector_index_service.engine.equal_weight import equal_weights, rebalance_key
from sector_index_service.models.index import IndexDefinition, WeightingMethod, ReturnMethod
from sector_index_service.models.constituent import Constituent
from sector_index_service.models.corporate_action import CorporateAction, CorporateActionType
from sector_index_service.repositories.index_repository import IndexRepository
from sector_index_service.repositories.constituent_repository import ConstituentRepository
from sector_index_service.jobs.daily_calculation import run_daily_calculation

class SectorIndexEngineTests(unittest.TestCase):
    def members(self, symbols=("A", "B")):
        return [Constituent(s, "10", "2026-01-01") for s in symbols]

    def observations(self):
        return [DailyObservation("A", "2026-01-01", 100, 100), DailyObservation("B", "2026-01-01", 100, 50),
                DailyObservation("A", "2026-01-02", 110, 100), DailyObservation("B", "2026-01-02", 90, 50)]

    def test_four_series_are_separate_and_base_at_1000(self):
        result = calculate_sector_indices("10", self.observations(), self.members())
        self.assertEqual(set(result), {"sector_cap_price", "sector_equal_price", "sector_cap_total_return", "sector_equal_total_return"})
        self.assertTrue(all(s.points[0].value == 1000 for s in result.values()))
        self.assertAlmostEqual(result["sector_cap_price"].points[-1].value, 1033.3333333333, places=6)
        self.assertAlmostEqual(result["sector_equal_price"].points[-1].value, 1000, places=6)
        self.assertIsNot(result["sector_cap_price"], result["sector_cap_total_return"])

    def test_total_return_adds_verified_cash_distribution(self):
        rows = [DailyObservation("A", "2026-01-01", 100, 10), DailyObservation("A", "2026-01-02", 95, 10)]
        event = CorporateAction("A", "2026-01-02", CorporateActionType.CASH_DIVIDEND, cash_per_share=5, verified=True)
        price = calculate_index(IndexDefinition("p", "10", WeightingMethod.CAPITALIZATION, ReturnMethod.PRICE), rows, self.members(("A",)))
        total = calculate_index(IndexDefinition("tr", "10", WeightingMethod.CAPITALIZATION, ReturnMethod.TOTAL_RETURN), rows, self.members(("A",)), [event])
        self.assertAlmostEqual(price.points[-1].value, 950)
        self.assertAlmostEqual(total.points[-1].value, 1000)

    def test_verified_share_count_increase_is_divisor_neutral(self):
        rows = [DailyObservation("A", "2026-01-01", 100, 10),
                DailyObservation("A", "2026-01-02", 50, 20)]
        event = CorporateAction("A", "2026-01-02", CorporateActionType.CAPITAL_INCREASE,
                                share_multiplier=2, verified=True)
        series = calculate_index(IndexDefinition("p", "10", WeightingMethod.CAPITALIZATION, ReturnMethod.PRICE),
                                 rows, self.members(("A",)), [event])
        self.assertAlmostEqual(series.points[-1].value, 1000.0)
        self.assertAlmostEqual(series.points[-1].divisor, 1.0)

    def test_unverified_action_is_rejected(self):
        rows = [DailyObservation("A", "2026-01-01", 100, 10), DailyObservation("A", "2026-01-02", 95, 10)]
        event = CorporateAction("A", "2026-01-02", CorporateActionType.CASH_DIVIDEND, cash_per_share=5, verified=False)
        with self.assertRaisesRegex(ValueError, "unverified"):
            calculate_index(IndexDefinition("tr", "10", WeightingMethod.CAPITALIZATION, ReturnMethod.TOTAL_RETURN), rows, self.members(("A",)), [event])

    def test_split_does_not_create_price_return(self):
        rows = [DailyObservation("A", "2026-01-01", 100, 10), DailyObservation("A", "2026-01-02", 50, 20)]
        event = CorporateAction("A", "2026-01-02", CorporateActionType.STOCK_SPLIT, share_multiplier=2, verified=True)
        series = calculate_index(IndexDefinition("p", "10", WeightingMethod.CAPITALIZATION, ReturnMethod.PRICE), rows, self.members(("A",)), [event])
        self.assertAlmostEqual(series.points[-1].value, 1000)

    def test_equal_weights_drift_between_monthly_rebalances(self):
        rows = [DailyObservation("A", "2026-01-01", 100, 10), DailyObservation("B", "2026-01-01", 100, 10),
                DailyObservation("A", "2026-01-02", 200, 10), DailyObservation("B", "2026-01-02", 100, 10),
                DailyObservation("A", "2026-01-03", 200, 10), DailyObservation("B", "2026-01-03", 200, 10)]
        series = calculate_index(IndexDefinition("eq", "10", WeightingMethod.EQUAL, ReturnMethod.PRICE),
                                 rows, self.members())
        # Day 2 return is +50%; weights then drift to 2/3 A and 1/3 B.
        # Day 3 return is therefore +1/3, not +1/2 (which daily rebalance would give).
        self.assertAlmostEqual(series.points[-1].value, 2000.0, places=6)

    def test_new_constituent_enters_without_artificial_first_day_return(self):
        rows = [DailyObservation("A", "2026-01-01", 100, 10),
                DailyObservation("A", "2026-01-02", 110, 10), DailyObservation("B", "2026-01-02", 100, 10),
                DailyObservation("A", "2026-01-03", 110, 10), DailyObservation("B", "2026-01-03", 110, 10)]
        members = [Constituent("A", "10", "2026-01-01"), Constituent("B", "10", "2026-01-02")]
        series = calculate_index(IndexDefinition("eq", "10", WeightingMethod.EQUAL, ReturnMethod.PRICE), rows, members)
        self.assertAlmostEqual(series.points[1].value, 1100.0)
        self.assertAlmostEqual(series.points[2].value, 1155.0)
        self.assertEqual(series.points[1].metadata["entrants"], ["B"])
        self.assertEqual(series.points[1].constituent_count, 2)

    def test_missing_active_member_uses_bounded_stale_close_and_marks_point(self):
        rows = [DailyObservation("A", "2026-01-01", 100, 10), DailyObservation("B", "2026-01-01", 100, 10),
                DailyObservation("A", "2026-01-02", 101, 10),
                DailyObservation("A", "2026-01-05", 102, 10), DailyObservation("B", "2026-01-05", 101, 10)]
        series = calculate_index(
            IndexDefinition("eq", "10", WeightingMethod.EQUAL, ReturnMethod.PRICE),
            rows, self.members(), max_stale_sessions=2,
        )
        self.assertEqual(series.points[1].metadata["stale_constituents"], ["B"])
        self.assertEqual(series.points[1].metadata["stale_count"], 1)
        self.assertAlmostEqual(series.points[1].metadata["constituent_returns"]["B"], 0.0)
        self.assertEqual(series.points[2].metadata["stale_constituents"], [])

    def test_verified_no_price_record_gap_allows_only_three_flagged_sessions(self):
        rows = [
            DailyObservation("A", "2026-01-01", 100, 10),
            DailyObservation("B", "2026-01-01", 100, 10),
        ]
        for offset in range(1, 4):
            day = (date(2026, 1, 1) + timedelta(days=offset)).isoformat()
            rows.append(DailyObservation("A", day, 100 + offset, 10))
            rows.append(DailyObservation(
                "B", day, 100, 10, stale=True, carried_forward=True, source_gap_verified=True
            ))
        final_day = (date(2026, 1, 1) + timedelta(days=4)).isoformat()
        rows.extend([
            DailyObservation("A", final_day, 105, 10),
            DailyObservation("B", final_day, 105, 10),
        ])
        series = calculate_index(
            IndexDefinition("eq", "10", WeightingMethod.EQUAL, ReturnMethod.PRICE),
            rows, self.members(), max_stale_sessions=3,
        )
        self.assertEqual(series.points[1].metadata["stale_constituents"], ["B"])
        self.assertEqual(series.points[1].metadata["source_gap_verified_constituents"], ["B"])
        self.assertEqual(series.points[3].metadata["stale_count"], 1)
        self.assertEqual(series.points[3].metadata["source_gap_verified_constituents"], ["B"])
        self.assertEqual(series.points[4].metadata["stale_count"], 0)

    def test_source_gap_verified_flag_cannot_be_set_on_a_fresh_price(self):
        rows = [
            DailyObservation("A", "2026-01-01", 100, 10),
            DailyObservation("B", "2026-01-01", 100, 10),
            DailyObservation("A", "2026-01-02", 101, 10),
            DailyObservation(
                "B", "2026-01-02", 101, 10,
                stale=False, carried_forward=False, source_gap_verified=True,
            ),
        ]
        with self.assertRaisesRegex(IndexCalculationError, "must be stale and carried forward"):
            calculate_index(
                IndexDefinition("eq", "10", WeightingMethod.EQUAL, ReturnMethod.PRICE),
                rows, self.members(),
            )

    def test_verified_no_price_record_gap_blocks_after_three_sessions(self):
        rows = [
            DailyObservation("A", "2026-01-01", 100, 10),
            DailyObservation("B", "2026-01-01", 100, 10),
        ]
        for offset in range(1, 5):
            day = (date(2026, 1, 1) + timedelta(days=offset)).isoformat()
            rows.append(DailyObservation("A", day, 100 + offset, 10))
            rows.append(DailyObservation(
                "B", day, 100, 10, stale=True, carried_forward=True, source_gap_verified=True
            ))
        with self.assertRaisesRegex(IndexCalculationError, "stale-price limit \\(3 sessions\\)"):
            calculate_index(
                IndexDefinition("eq", "10", WeightingMethod.EQUAL, ReturnMethod.PRICE),
                rows, self.members(), max_stale_sessions=3,
            )

    def test_stale_price_limit_blocks_after_configured_consecutive_sessions(self):
        rows = [DailyObservation("A", "2026-01-01", 100, 10), DailyObservation("B", "2026-01-01", 100, 10),
                DailyObservation("A", "2026-01-02", 101, 10)]
        with self.assertRaisesRegex(IndexCalculationError, "stale-price limit"):
            calculate_index(
                IndexDefinition("eq", "10", WeightingMethod.EQUAL, ReturnMethod.PRICE),
                rows, self.members(), max_stale_sessions=0,
            )

    def test_total_return_series_does_not_expose_price_divisor(self):
        rows = [DailyObservation("A", "2026-01-01", 100, 10), DailyObservation("A", "2026-01-02", 101, 10)]
        series = calculate_index(IndexDefinition("tr", "10", WeightingMethod.CAPITALIZATION, ReturnMethod.TOTAL_RETURN), rows, self.members(("A",)))
        self.assertIsNone(series.points[-1].divisor)

    def test_equal_weight_rebalance_frequency_keys(self):
        self.assertEqual(equal_weights(["B", "A"]), {"A": .5, "B": .5})
        self.assertEqual(rebalance_key("2026-04-15", "monthly"), "2026-04")
        self.assertEqual(rebalance_key("2026-04-15", "quarterly"), "2026-Q2")

    def test_empty_base_date_membership_is_rejected(self):
        rows = [DailyObservation("A", "2026-01-01", 100, 10)]
        with self.assertRaisesRegex(IndexCalculationError, "no eligible constituents"):
            calculate_index(IndexDefinition("p", "different-group", WeightingMethod.EQUAL, ReturnMethod.PRICE),
                            rows, self.members(("A",)))

    def test_missing_and_stale_observations_fail_closed(self):
        rows = [DailyObservation("A", "2026-01-01", 100, 10), DailyObservation("A", "2026-01-02", 100, 10, stale=True)]
        with self.assertRaisesRegex(IndexCalculationError, "stale prices require an explicit policy"):
            calculate_index(
                IndexDefinition("p", "10", WeightingMethod.EQUAL, ReturnMethod.PRICE),
                rows, self.members(("A",)), max_stale_sessions=0,
            )

    def test_divisor_continuity_helpers(self):
        divisor = adjust_divisor(1000, 120000)
        self.assertEqual(divisor, 120)
        self.assertEqual(index_level(120000, divisor), 1000)

    def test_backfill_replacement_rolls_back_on_insert_failure(self):
        db = sqlite3.connect(":memory:")
        repository = IndexRepository(db)
        repository.initialize()
        original = calculate_sector_indices("10", self.observations(), self.members())["sector_cap_price"]
        repository.save_series(original)
        db.execute("""CREATE TRIGGER reject_second_day BEFORE INSERT ON sector_index_points
                      WHEN NEW.date='2026-01-02' BEGIN SELECT RAISE(ABORT, 'forced failure'); END""")
        db.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            repository.replace_series(original)
        self.assertEqual(repository.load_series("sector_cap_price"), original)

    def test_daily_job_rebuilds_from_common_base_and_replaces_series(self):
        db = sqlite3.connect(":memory:")
        repository = IndexRepository(db)
        repository.initialize()
        first = calculate_sector_indices("10", self.observations(), self.members())
        for series in first.values():
            repository.save_series(series)
        rows = self.observations() + [
            DailyObservation("A", "2026-01-03", 120, 100),
            DailyObservation("B", "2026-01-03", 80, 50),
        ]
        result = run_daily_calculation("10", rows, self.members(), [], repository)
        for code, series in result.items():
            stored = repository.load_series(code)
            self.assertEqual(stored, series)
            self.assertEqual(stored.points[0].value, 1000)
            self.assertEqual(len(stored.points), 3)

    def test_sqlite_repositories_round_trip(self):
        db = sqlite3.connect(":memory:")
        indices, constituents = IndexRepository(db), ConstituentRepository(db)
        indices.initialize(); constituents.initialize()
        result = calculate_sector_indices("10", self.observations(), self.members())
        indices.save_series(result["sector_cap_price"])
        loaded = indices.load_series("sector_cap_price")
        self.assertEqual(loaded, result["sector_cap_price"])
        historical = Constituent("OLD", "10", "2025-01-01", "2025-12-31")
        constituents.replace_group("10", [historical])
        constituents.replace_group("10", self.members())
        self.assertEqual(len(constituents.list_group("10")), 3)
        indices.replace_series(result["sector_cap_price"])
        self.assertEqual(indices.load_series("sector_cap_price"), result["sector_cap_price"])


    def test_daily_job_refuses_empty_history_without_deleting_existing_indices(self):
        db = sqlite3.connect(":memory:")
        repository = IndexRepository(db)
        repository.initialize()
        original = calculate_sector_indices("10", self.observations(), self.members())
        for series in original.values():
            repository.save_series(series)
        with self.assertRaisesRegex(ValueError, "non-empty history"):
            run_daily_calculation("10", [], self.members(), [], repository)
        for code, series in original.items():
            self.assertEqual(repository.load_series(code), series)



    def test_index_repository_isolates_identical_series_codes_across_groups(self):
        db = sqlite3.connect(":memory:")
        repository = IndexRepository(db)
        repository.initialize()
        group10 = calculate_sector_indices("10", self.observations(), self.members())["sector_cap_price"]
        group20_members = [Constituent("A", "20", "2026-01-01"), Constituent("B", "20", "2026-01-01")]
        group20 = calculate_sector_indices("20", self.observations(), group20_members)["sector_cap_price"]
        repository.save_series(group10)
        repository.save_series(group20)

        self.assertEqual(db.execute("SELECT COUNT(*) FROM sector_index_definitions").fetchone()[0], 2)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM sector_index_points").fetchone()[0], 4)
        self.assertEqual(repository.load_series("sector_cap_price", group_code="10"), group10)
        self.assertEqual(repository.load_series("sector_cap_price", group_code="20"), group20)
        self.assertEqual(repository.load_series("sector:10:sector_cap_price"), group10)
        with self.assertRaisesRegex(ValueError, "multiple groups"):
            repository.load_series("sector_cap_price")
        db.close()

    def test_index_repository_migrates_legacy_group_agnostic_keys_without_losing_points(self):
        db = sqlite3.connect(":memory:", isolation_level=None)
        db.executescript("""
            CREATE TABLE sector_index_definitions (
                code TEXT PRIMARY KEY, group_code TEXT NOT NULL, weighting TEXT NOT NULL,
                return_method TEXT NOT NULL, base_value REAL NOT NULL,
                rebalance_frequency TEXT NOT NULL, shares_basis TEXT NOT NULL,
                currency TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE sector_index_points (
                index_code TEXT NOT NULL REFERENCES sector_index_definitions(code) ON DELETE CASCADE,
                date TEXT NOT NULL, value REAL NOT NULL, daily_return REAL,
                divisor REAL, constituent_count INTEGER NOT NULL, metadata_json TEXT NOT NULL,
                PRIMARY KEY(index_code, date)
            );
            INSERT INTO sector_index_definitions
            (code, group_code, weighting, return_method, base_value, rebalance_frequency, shares_basis, currency)
            VALUES ('sector_cap_price','10','capitalization','price',1000,'monthly','total_shares','IRR');
            INSERT INTO sector_index_points
            VALUES ('sector_cap_price','2026-01-01',1000,NULL,NULL,1,'{"base":true}');
        """)
        repository = IndexRepository(db)
        repository.initialize()
        loaded = repository.load_series("sector_cap_price", group_code="10")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.points[0].value, 1000)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM sector_index_definitions WHERE code='sector_cap_price'"
        ).fetchone()[0], 0)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM sector_index_points WHERE index_code='sector:10:sector_cap_price'"
        ).fetchone()[0], 1)
        db.close()



    def test_index_repository_reinitialize_preserves_group_qualified_history(self):
        db = sqlite3.connect(":memory:")
        repository = IndexRepository(db)
        repository.initialize()
        original = calculate_sector_indices("10", self.observations(), self.members())["sector_cap_price"]
        repository.save_series(original)

        # A fresh service/repository instance initializes the same persisted DB.
        reopened_repository = IndexRepository(db)
        reopened_repository.initialize()

        loaded = reopened_repository.load_series("sector_cap_price", group_code="10")
        self.assertEqual(loaded, original)
        codes = [
            row[0] for row in db.execute(
                "SELECT code FROM sector_index_definitions ORDER BY code"
            )
        ]
        self.assertEqual(codes, ["sector:10:sector_cap_price"])
        self.assertEqual(
            db.execute(
                "SELECT COUNT(*) FROM sector_index_points "
                "WHERE index_code='sector:10:sector_cap_price'"
            ).fetchone()[0],
            2,
        )

if __name__ == "__main__":
    unittest.main()
