import sqlite3
import unittest

from sector_index_service.engine.index_calculator import DailyObservation
from sector_index_service.jobs.checkpointed_backfill import (
    BackfillStateError, run_historical_backfill,
)
from sector_index_service.models.constituent import Constituent
from sector_index_service.repositories.backfill_checkpoint_repository import BackfillCheckpointRepository
from sector_index_service.repositories.constituent_repository import ConstituentRepository
from sector_index_service.repositories.index_repository import IndexRepository


class CheckpointedBackfillTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.index_repo = IndexRepository(self.db)
        self.index_repo.initialize()
        self.constituent_repo = ConstituentRepository(self.db)
        self.constituent_repo.initialize()
        self.checkpoints = BackfillCheckpointRepository(self.db)
        self.checkpoints.initialize()
        self.members = (
            Constituent("A", "10", "2026-01-01"),
            Constituent("B", "10", "2026-01-01"),
        )

    def tearDown(self):
        self.db.close()

    @staticmethod
    def observations(days):
        rows = []
        for day, a, b in days:
            rows.extend((
                DailyObservation("A", day, a, 100),
                DailyObservation("B", day, b, 50),
            ))
        return tuple(rows)

    def run_job(self, rows, *, rebuild_from_date=None, algorithm_version="sector-index-phase3-v1"):
        return run_historical_backfill(
            ["10"],
            lambda group: rows,
            lambda group: self.members,
            lambda group: (),
            self.index_repo,
            constituent_repository=self.constituent_repo,
            checkpoint_repository=self.checkpoints,
            rebuild_from_date=rebuild_from_date,
            algorithm_version=algorithm_version,
            historical_membership_ready=True,
            total_return_ready=True,
        )["10"]

    def point_count(self, code):
        return self.db.execute(
            "SELECT COUNT(*) FROM sector_index_points WHERE index_code=?",
            (f"sector:10:{code}",),
        ).fetchone()[0]

    def checkpoint_count(self, code):
        return self.db.execute(
            "SELECT COUNT(*) FROM sector_index_backfill_checkpoints WHERE group_code='10' AND series_code=?",
            (code,),
        ).fetchone()[0]

    def test_initial_run_and_exact_rerun_are_idempotent(self):
        rows = self.observations([
            ("2026-01-01", 100, 100),
            ("2026-01-02", 110, 90),
        ])
        first = self.run_job(rows)
        second = self.run_job(rows)
        self.assertEqual(set(first), {
            "sector_cap_price", "sector_equal_price",
            "sector_cap_total_return", "sector_equal_total_return",
        })
        for code in first:
            self.assertEqual(len(first[code].points), 2)
            self.assertEqual(len(second[code].points), 2)
            self.assertEqual(self.point_count(code), 2)
            self.assertEqual(self.checkpoint_count(code), 2)

    def test_appending_a_new_session_resumes_without_rewriting_prefix(self):
        initial = self.observations([
            ("2026-01-01", 100, 100),
            ("2026-01-02", 110, 90),
        ])
        before = self.run_job(initial)
        old_value = before["sector_cap_price"].points[1].value
        extended = self.observations([
            ("2026-01-01", 100, 100),
            ("2026-01-02", 110, 90),
            ("2026-01-05", 115, 95),
        ])
        after = self.run_job(extended)
        self.assertEqual(after["sector_cap_price"].points[1].value, old_value)
        self.assertEqual(len(after["sector_cap_price"].points), 3)
        self.assertEqual(self.point_count("sector_cap_price"), 3)
        self.assertEqual(self.checkpoint_count("sector_cap_price"), 3)

    def test_historical_correction_requires_controlled_rebuild(self):
        original = self.observations([
            ("2026-01-01", 100, 100),
            ("2026-01-02", 110, 90),
            ("2026-01-05", 115, 95),
        ])
        self.run_job(original)
        corrected = self.observations([
            ("2026-01-01", 100, 100),
            ("2026-01-02", 105, 90),
            ("2026-01-05", 115, 95),
        ])
        with self.assertRaisesRegex(BackfillStateError, "historical inputs changed"):
            self.run_job(corrected)
        rebuilt = self.run_job(corrected, rebuild_from_date="2026-01-02")
        self.assertEqual(len(rebuilt["sector_cap_price"].points), 3)
        self.assertEqual(rebuilt["sector_cap_price"].points[0].value, 1000.0)
        self.assertNotEqual(
            rebuilt["sector_cap_price"].points[1].value,
            1000.0 * (110 / 100 * 0.6666666667 + 90 / 100 * 0.3333333333),
        )
        self.assertEqual(self.point_count("sector_cap_price"), 3)

    def test_rebuild_boundary_cannot_preserve_a_changed_prefix(self):
        original = self.observations([
            ("2026-01-01", 100, 100),
            ("2026-01-02", 110, 90),
            ("2026-01-05", 115, 95),
        ])
        self.run_job(original)
        corrected = self.observations([
            ("2026-01-01", 99, 100),
            ("2026-01-02", 110, 90),
            ("2026-01-05", 115, 95),
        ])
        with self.assertRaisesRegex(BackfillStateError, "too late"):
            self.run_job(corrected, rebuild_from_date="2026-01-02")

    def test_missing_active_symbol_is_logged_and_does_not_advance_checkpoint(self):
        incomplete = (
            DailyObservation("A", "2026-01-01", 100, 100),
            DailyObservation("B", "2026-01-01", 100, 50),
            DailyObservation("A", "2026-01-02", 110, 100),
        )
        with self.assertRaisesRegex(ValueError, "missing active constituent"):
            self.run_job(incomplete)
        self.assertEqual(self.checkpoint_count("sector_cap_price"), 1)
        errors = self.checkpoints.errors("10")
        self.assertEqual(errors[-1]["error_date"], "2026-01-02")
        self.assertIn("B", errors[-1]["message"])
        self.assertEqual(errors[-1]["instrument_id"], "B")

    def test_algorithm_version_change_requires_rebuild_from_origin(self):
        rows = self.observations([
            ("2026-01-01", 100, 100),
            ("2026-01-02", 110, 90),
        ])
        self.run_job(rows)
        with self.assertRaisesRegex(BackfillStateError, "algorithm version changed"):
            self.run_job(rows, algorithm_version="sector-index-phase3-v2")
        rebuilt = self.run_job(
            rows, rebuild_from_date="2026-01-01",
            algorithm_version="sector-index-phase3-v2",
        )
        self.assertEqual(len(rebuilt["sector_cap_price"].points), 2)


    def test_backfill_refuses_uncertified_historical_membership_or_dividends(self):
        rows = self.observations([("2026-01-01", 100, 100)])
        with self.assertRaisesRegex(BackfillStateError, "historical effective-dated group membership"):
            run_historical_backfill(
                ["10"], lambda group: rows, lambda group: self.members,
                lambda group: (), self.index_repo,
                constituent_repository=self.constituent_repo,
                checkpoint_repository=self.checkpoints,
                total_return_ready=True,
            )
        with self.assertRaisesRegex(BackfillStateError, "cash-dividend history"):
            run_historical_backfill(
                ["10"], lambda group: rows, lambda group: self.members,
                lambda group: (), self.index_repo,
                constituent_repository=self.constituent_repo,
                checkpoint_repository=self.checkpoints,
                historical_membership_ready=True,
            )
        self.assertEqual(self.point_count("sector_cap_price"), 0)

    def test_failed_daily_bundle_rolls_back_all_four_series_and_checkpoints(self):
        rows = self.observations([("2026-01-01", 100, 100)])
        original = self.constituent_repo._write_series_weights
        calls = {"count": 0}

        def fail_second_series(*args, **kwargs):
            calls["count"] += 1
            if calls["count"] == 2:
                raise RuntimeError("simulated weight persistence failure")
            return original(*args, **kwargs)

        self.constituent_repo._write_series_weights = fail_second_series
        with self.assertRaisesRegex(RuntimeError, "simulated weight persistence failure"):
            self.run_job(rows)
        self.constituent_repo._write_series_weights = original
        for code in (
            "sector_cap_price", "sector_equal_price",
            "sector_cap_total_return", "sector_equal_total_return",
        ):
            self.assertEqual(self.point_count(code), 0)
            self.assertEqual(self.checkpoint_count(code), 0)

    def test_legacy_points_without_checkpoints_require_explicit_rebuild(self):
        rows = self.observations([("2026-01-01", 100, 100)])
        self.run_job(rows)
        self.db.execute(
            "DELETE FROM sector_index_backfill_checkpoints WHERE group_code='10'"
        )
        self.db.commit()
        with self.assertRaisesRegex(BackfillStateError, "without Phase 3 checkpoints"):
            self.run_job(rows)
        rebuilt = self.run_job(rows, rebuild_from_date="2026-01-01")
        self.assertEqual(len(rebuilt["sector_cap_price"].points), 1)

    def test_clean_rebuild_is_deterministic_independent_of_input_order(self):
        rows = self.observations([
            ("2026-01-01", 100, 100),
            ("2026-01-02", 110, 90),
            ("2026-01-05", 115, 95),
        ])
        first = self.run_job(rows)
        other_db = sqlite3.connect(":memory:")
        try:
            other_index = IndexRepository(other_db)
            other_index.initialize()
            other_constituents = ConstituentRepository(other_db)
            other_constituents.initialize()
            other_checkpoints = BackfillCheckpointRepository(other_db)
            other_checkpoints.initialize()
            second = run_historical_backfill(
                ["10"],
                lambda group: tuple(reversed(rows)),
                lambda group: self.members,
                lambda group: (),
                other_index,
                constituent_repository=other_constituents,
                checkpoint_repository=other_checkpoints,
                historical_membership_ready=True,
                total_return_ready=True,
            )["10"]
            for code in first:
                self.assertEqual(first[code].definition, second[code].definition)
                self.assertEqual(first[code].points, second[code].points)
        finally:
            other_db.close()

if __name__ == "__main__":
    unittest.main()
