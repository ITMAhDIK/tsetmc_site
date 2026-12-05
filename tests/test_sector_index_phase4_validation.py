import sqlite3
import unittest

from sector_index_service.engine.index_calculator import (
    DailyObservation, IndexCalculationError, calculate_index, build_four_indices,
)
from sector_index_service.models.constituent import Constituent
from sector_index_service.models.corporate_action import CorporateAction, CorporateActionType
from sector_index_service.models.index import IndexDefinition, IndexPoint, ReturnMethod, WeightingMethod
from sector_index_service.repositories.index_repository import IndexRepository
from sector_index_service.validation.official_benchmark import (
    OfficialIndexObservation, compare_official_index,
)


class SectorIndexPhase4BehaviorTests(unittest.TestCase):
    def setUp(self):
        self.members = (Constituent("A", "10", "2026-01-01"),
                        Constituent("B", "10", "2026-01-01"))

    def rows(self, days):
        return [DailyObservation(symbol, day, close, shares)
                for day, values in days.items()
                for symbol, close, shares in values]

    def test_equal_percentage_price_change_produces_equal_index_returns(self):
        obs = self.rows({"2026-01-01": [("A", 100, 1000), ("B", 100, 10)],
                         "2026-01-02": [("A", 110, 1000), ("B", 110, 10)]})
        series = build_four_indices("10", obs, self.members)
        cap, equal = series["sector_cap_price"].points[-1], series["sector_equal_price"].points[-1]
        self.assertAlmostEqual(cap.daily_return, .10)
        self.assertAlmostEqual(equal.daily_return, .10)
        self.assertAlmostEqual(cap.value, equal.value)

    def test_small_company_move_has_larger_effect_on_equal_weight_index(self):
        obs = self.rows({"2026-01-01": [("A", 100, 1000), ("B", 100, 10)],
                         "2026-01-02": [("A", 100, 1000), ("B", 200, 10)]})
        series = build_four_indices("10", obs, self.members)
        cap = series["sector_cap_price"].points[-1].daily_return
        equal = series["sector_equal_price"].points[-1].daily_return
        self.assertGreater(equal, cap)
        self.assertAlmostEqual(equal, .50)
        self.assertLess(cap, .02)

    def test_large_company_move_has_larger_effect_on_cap_weighted_index(self):
        obs = self.rows({"2026-01-01": [("A", 100, 1000), ("B", 100, 10)],
                         "2026-01-02": [("A", 200, 1000), ("B", 100, 10)]})
        series = build_four_indices("10", obs, self.members)
        cap = series["sector_cap_price"].points[-1].daily_return
        equal = series["sector_equal_price"].points[-1].daily_return
        self.assertGreater(cap, equal)
        self.assertGreater(cap, .98)
        self.assertAlmostEqual(equal, .50)

    def test_capital_increase_does_not_create_artificial_price_index_jump(self):
        member = (Constituent("A", "10", "2026-01-01"),)
        obs = [DailyObservation("A", "2026-01-01", 100, 100),
               DailyObservation("A", "2026-01-02", 200 / 3, 150)]
        action = CorporateAction("A", "2026-01-02", CorporateActionType.CAPITAL_INCREASE,
                                 share_multiplier=1.5, verified=True, source="fixture", reference="CAP-1")
        result = calculate_index(IndexDefinition("sector_cap_price", "10",
            WeightingMethod.CAPITALIZATION, ReturnMethod.PRICE), obs, member, (action,))
        self.assertAlmostEqual(result.points[-1].daily_return, 0.0, places=10)
        self.assertAlmostEqual(result.points[-1].value, 1000.0, places=8)

    def test_cash_dividend_separates_price_and_total_return_series(self):
        member = (Constituent("A", "10", "2026-01-01"),)
        obs = [DailyObservation("A", "2026-01-01", 100, 100),
               DailyObservation("A", "2026-01-02", 90, 100)]
        action = CorporateAction("A", "2026-01-02", CorporateActionType.CASH_DIVIDEND,
                                 cash_per_share=10, verified=True, source="fixture", reference="DIV-1")
        result = build_four_indices("10", obs, member, (action,))
        self.assertAlmostEqual(result["sector_cap_price"].points[-1].daily_return, -.10)
        self.assertAlmostEqual(result["sector_cap_total_return"].points[-1].daily_return, 0.0)
        self.assertAlmostEqual(result["sector_equal_total_return"].points[-1].value, 1000.0)

    def test_suspended_or_stale_continuing_member_fails_closed_instead_of_fake_flat_return(self):
        member = (Constituent("A", "10", "2026-01-01"),)
        obs = [DailyObservation("A", "2026-01-01", 100, 100),
               DailyObservation("A", "2026-01-02", 100, 100, stale=True)]
        definition = IndexDefinition("sector_cap_price", "10",
            WeightingMethod.CAPITALIZATION, ReturnMethod.PRICE)
        with self.assertRaisesRegex(IndexCalculationError, "stale prices require an explicit policy"):
            calculate_index(definition, obs, member)

    def test_new_constituent_enters_on_effective_date_without_backfilled_return(self):
        members = (Constituent("A", "10", "2026-01-01"),
                   Constituent("B", "10", "2026-01-02"))
        obs = self.rows({"2026-01-01": [("A", 100, 100)],
                         "2026-01-02": [("A", 110, 100), ("B", 100, 100)],
                         "2026-01-03": [("A", 110, 100), ("B", 110, 100)]})
        series = build_four_indices("10", obs, members)
        cap, equal = series["sector_cap_price"].points, series["sector_equal_price"].points
        self.assertAlmostEqual(cap[1].daily_return, .10)
        self.assertEqual(cap[1].metadata["entrants"], ["B"])
        self.assertEqual(set(cap[1].metadata["active_constituents"]), {"A", "B"})
        self.assertAlmostEqual(cap[1].metadata["weights"]["A"], 11000 / 21000)
        self.assertAlmostEqual(cap[1].metadata["weights"]["B"], 10000 / 21000)
        self.assertAlmostEqual(equal[1].metadata["weights"]["A"], 0.5)
        self.assertAlmostEqual(equal[1].metadata["weights"]["B"], 0.5)
        self.assertAlmostEqual(cap[2].daily_return, 10000 / 21000 * .10)
        self.assertAlmostEqual(equal[2].daily_return, .05)

    def test_rerunning_persistence_is_idempotent_without_duplicate_daily_rows(self):
        member = (Constituent("A", "10", "2026-01-01"),)
        obs = [DailyObservation("A", "2026-01-01", 100, 100),
               DailyObservation("A", "2026-01-02", 101, 100)]
        series = build_four_indices("10", obs, member)
        db = sqlite3.connect(":memory:")
        repo = IndexRepository(db)
        repo.initialize()
        for item in series.values():
            repo.save_series(item)
            repo.save_series(item)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM sector_index_points").fetchone()[0], 8)
        for code, item in series.items():
            self.assertEqual(repo.load_series(code, "10"), item)
        db.close()


class OfficialBenchmarkComparisonTests(unittest.TestCase):
    def methodology(self, **overrides):
        result = {"index_type": "industry", "weighting": "capitalization",
            "return_method": "price", "base_date": "2026-01-01", "base_value": 1000.0,
            "membership_basis": "effective_dated", "shares_basis": "total_shares",
            "adjustment_method": "verified_divisor_and_actions",
            "rebalance_frequency": "not_applicable", "currency": "IRR"}
        result.update(overrides)
        return result

    def test_compatible_reference_reports_difference_without_calling_it_engine_failure(self):
        calc = [IndexPoint("2026-01-01", 1000, None), IndexPoint("2026-01-02", 1010, .01),
                IndexPoint("2026-01-03", 1020, 1010 / 1000 - 1)]
        official = [OfficialIndexObservation("2026-01-01", 1000),
                    OfficialIndexObservation("2026-01-02", 1009),
                    OfficialIndexObservation("2026-01-03", 1018)]
        report = compare_official_index(calc, official, self.methodology(), self.methodology())
        self.assertEqual(report.status, "comparable")
        self.assertEqual(report.common_dates, 3)
        self.assertGreater(report.max_absolute_level_difference, 0)
        self.assertGreater(report.max_absolute_return_difference, 0)

    def test_methodology_mismatch_blocks_numeric_comparison(self):
        calc = [IndexPoint("2026-01-01", 1000, None), IndexPoint("2026-01-02", 1010, .01)]
        official = [OfficialIndexObservation("2026-01-01", 1000),
                    OfficialIndexObservation("2026-01-02", 1010)]
        report = compare_official_index(calc, official, self.methodology(),
            self.methodology(return_method="total_return"))
        self.assertEqual(report.status, "incomparable")
        self.assertIn("return_method", report.reason)
        self.assertIsNone(report.max_absolute_level_difference)

    def test_insufficient_common_dates_is_not_reported_as_comparable(self):
        report = compare_official_index([IndexPoint("2026-01-01", 1000, None)],
            [OfficialIndexObservation("2026-01-01", 1000)], self.methodology(), self.methodology())
        self.assertEqual(report.status, "insufficient_overlap")

    def test_tsetmc_catalogue_and_history_import_preserves_provenance(self):
        from sector_index_service.validation.official_reference_loader import (
            load_tsetmc_sourced_fundai_reference,
        )
        catalogue = {"data": [{"key": "32097828799138957", "name": "شاخص کل",
                               "market": "bourse", "source": "tsetmc"}]}
        history = {"data": [{"date": "2026-01-02", "value": 1010, "change_pct": 1.0},
                            {"date": "2026-01-01", "value": 1000, "change_pct": None}]}
        result = load_tsetmc_sourced_fundai_reference(catalogue, history, "32097828799138957")
        self.assertEqual(result.source, "tsetmc")
        self.assertEqual([x.date for x in result.observations],
                         ["2026-01-01", "2026-01-02"])
        self.assertEqual(len(result.catalogue_payload_sha256), 64)
        self.assertEqual(len(result.history_payload_sha256), 64)

    def test_fundai_calculated_industry_series_cannot_be_mislabeled_as_official(self):
        from sector_index_service.validation.official_reference_loader import (
            load_tsetmc_sourced_fundai_reference,
        )
        catalogue = {"data": [{"key": "industry-metal", "name": "فلزات اساسی",
                               "market": None, "source": "fundai"}]}
        history = {"data": [{"date": "2026-01-01", "value": 1000}]}
        with self.assertRaisesRegex(ValueError, "not TSETMC-sourced"):
            load_tsetmc_sourced_fundai_reference(catalogue, history, "industry-metal")

    def test_duplicate_official_history_dates_are_rejected(self):
        from sector_index_service.validation.official_reference_loader import (
            load_tsetmc_sourced_fundai_reference,
        )
        catalogue = {"data": [{"key": "IDX", "name": "Industry", "market": "bourse",
                               "source": "tsetmc"}]}
        history = {"data": [{"date": "2026-01-01", "value": 1000},
                            {"date": "2026-01-01", "value": 1001}]}
        with self.assertRaisesRegex(ValueError, "duplicate official history date"):
            load_tsetmc_sourced_fundai_reference(catalogue, history, "IDX")


if __name__ == "__main__":
    unittest.main()
