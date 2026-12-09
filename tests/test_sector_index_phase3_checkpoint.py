import sqlite3
import unittest

from sector_index_service.engine.index_calculator import DailyObservation, IndexCalculationError
from sector_index_service.engine.incremental_calculator import (
    initialize_index_state, calculate_next_index_point,
)
from sector_index_service.models.index import IndexDefinition, WeightingMethod, ReturnMethod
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

    def run_job(self, rows, *, rebuild_from_date=None, algorithm_version="sector-index-phase3-v3"):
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

    def test_stale_price_provenance_change_invalidates_checkpoint_fingerprint(self):
        initial = self.observations([
            ("2026-01-01", 100, 100),
            ("2026-01-02", 110, 90),
        ])
        self.run_job(initial)
        changed = (
            DailyObservation("A", "2026-01-01", 100, 100),
            DailyObservation("B", "2026-01-01", 100, 50),
            DailyObservation("A", "2026-01-02", 110, 100),
            DailyObservation(
                "B", "2026-01-02", 90, 50,
                stale=True, carried_forward=True, source_gap_verified=True,
            ),
        )
        with self.assertRaisesRegex(BackfillStateError, "historical inputs changed"):
            self.run_job(changed)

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

    def test_checkpointed_backfill_persists_bounded_carried_close_and_resumes(self):
        rows = (
            DailyObservation("A", "2026-01-01", 100, 100),
            DailyObservation("B", "2026-01-01", 100, 50),
            DailyObservation("A", "2026-01-02", 110, 100),
            DailyObservation("A", "2026-01-05", 115, 100),
            DailyObservation("B", "2026-01-05", 105, 50),
        )
        first = self.run_job(rows)
        stale_point = first["sector_cap_price"].points[1]
        self.assertEqual(stale_point.metadata["stale_constituents"], ["B"])
        self.assertEqual(stale_point.metadata["stale_count"], 1)
        self.assertEqual(self.checkpoint_count("sector_cap_price"), 3)
        rerun = self.run_job(rows)
        self.assertEqual(rerun["sector_cap_price"], first["sector_cap_price"])
        self.assertEqual(self.point_count("sector_cap_price"), 3)

    def test_verified_gap_provenance_survives_backfill_checkpoint_resume(self):
        rows = [
            DailyObservation("A", "2026-01-01", 100, 100),
            DailyObservation("B", "2026-01-01", 100, 50),
        ]
        for day, close in (
            ("2026-01-02", 100),
            ("2026-01-05", 100),
            ("2026-01-06", 100),
        ):
            rows.append(DailyObservation("A", day, 105, 100))
            rows.append(DailyObservation(
                "B", day, close, 50,
                stale=True, carried_forward=True, source_gap_verified=True,
            ))
        first = self.run_job(tuple(rows))
        series = first["sector_cap_price"]
        self.assertEqual(series.points[1].metadata["source_gap_verified_constituents"], ["B"])
        self.assertEqual(series.points[-1].metadata["stale_count"], 1)
        self.assertEqual(self.checkpoint_count("sector_cap_price"), len(rows) // 2)
        self.assertEqual(series.points[-1].metadata["stale_count"], 1)
        resumed = self.run_job(tuple(rows))
        self.assertEqual(resumed["sector_cap_price"], series)
        self.assertEqual(self.point_count("sector_cap_price"), len(rows) // 2)

    def test_missing_active_symbol_is_logged_and_does_not_advance_checkpoint(self):
        incomplete = (
            DailyObservation("A", "2026-01-01", 100, 100),
            DailyObservation("B", "2026-01-01", 100, 50),
            DailyObservation("A", "2026-01-02", 110, 100),
            DailyObservation("A", "2026-01-05", 111, 100),
            DailyObservation("A", "2026-01-06", 112, 100),
            DailyObservation("A", "2026-01-07", 113, 100),
        )
        with self.assertRaisesRegex(ValueError, "stale-price limit"):
            self.run_job(incomplete)
        self.assertEqual(self.checkpoint_count("sector_cap_price"), 4)
        errors = self.checkpoints.errors("10")
        self.assertEqual(errors[-1]["error_date"], "2026-01-07")
        self.assertIn("B", errors[-1]["message"])
        self.assertEqual(errors[-1]["instrument_id"], "B")

    def test_incremental_checkpoint_preserves_verified_price_gap_provenance(self):
        definition = IndexDefinition(
            "sector_equal_price", "10", WeightingMethod.EQUAL, ReturnMethod.PRICE
        )
        initial_rows = {
            "A": DailyObservation("A", "2026-01-01", 100, 100),
            "B": DailyObservation("B", "2026-01-01", 100, 50),
        }
        _, state = initialize_index_state(
            definition, "2026-01-01", initial_rows, self.members
        )
        gap_rows = {
            "A": DailyObservation("A", "2026-01-02", 110, 100),
            "B": DailyObservation(
                "B", "2026-01-02", 100, 50,
                stale=True, carried_forward=True, source_gap_verified=True,
            ),
        }
        point, state = calculate_next_index_point(
            definition, state, "2026-01-02", gap_rows, self.members, ()
        )
        self.assertEqual(point.metadata["source_gap_verified_constituents"], ["B"])
        self.assertTrue(state["previous_rows"]["B"]["source_gap_verified"])

        next_rows = {
            "A": DailyObservation("A", "2026-01-05", 115, 100),
            "B": DailyObservation(
                "B", "2026-01-05", 100, 50,
                stale=True, carried_forward=True, source_gap_verified=True,
            ),
        }
        next_point, resumed_state = calculate_next_index_point(
            definition, state, "2026-01-05", next_rows, self.members, ()
        )
        self.assertEqual(next_point.metadata["source_gap_verified_constituents"], ["B"])
        self.assertEqual(resumed_state["stale_sessions"]["B"], 2)

    def test_incremental_engine_blocks_verified_gap_on_fourth_group_session(self):
        definition = IndexDefinition(
            "sector_equal_price", "10", WeightingMethod.EQUAL, ReturnMethod.PRICE
        )
        _, state = initialize_index_state(
            definition, "2026-01-01",
            {
                "A": DailyObservation("A", "2026-01-01", 100, 100),
                "B": DailyObservation("B", "2026-01-01", 100, 50),
            },
            self.members,
        )
        for day in ("2026-01-02", "2026-01-05", "2026-01-06"):
            _, state = calculate_next_index_point(
                definition, state, day,
                {
                    "A": DailyObservation("A", day, 105, 100),
                    "B": DailyObservation(
                        "B", day, 100, 50,
                        stale=True, carried_forward=True, source_gap_verified=True,
                    ),
                },
                self.members, (),
            )
        fourth_day = "2026-01-07"
        with self.assertRaisesRegex(IndexCalculationError, "stale-price limit \(3 sessions\)"):
            calculate_next_index_point(
                definition, state, fourth_day,
                {
                    "A": DailyObservation("A", fourth_day, 106, 100),
                    "B": DailyObservation(
                        "B", fourth_day, 100, 50,
                        stale=True, carried_forward=True, source_gap_verified=True,
                    ),
                },
                self.members, (),
            )

    def test_incremental_engine_rejects_unprovenanced_verified_gap_flag(self):
        definition = IndexDefinition(
            "sector_equal_price", "10", WeightingMethod.EQUAL, ReturnMethod.PRICE
        )
        _, state = initialize_index_state(
            definition,
            "2026-01-01",
            {
                "A": DailyObservation("A", "2026-01-01", 100, 100),
                "B": DailyObservation("B", "2026-01-01", 100, 50),
            },
            self.members,
        )
        invalid_rows = {
            "A": DailyObservation("A", "2026-01-02", 110, 100),
            "B": DailyObservation(
                "B", "2026-01-02", 105, 50,
                stale=False, carried_forward=False, source_gap_verified=True,
            ),
        }
        with self.assertRaisesRegex(IndexCalculationError, "must be stale and carried forward"):
            calculate_next_index_point(
                definition, state, "2026-01-02", invalid_rows, self.members, ()
            )

    def test_algorithm_version_change_requires_rebuild_from_origin(self):
        rows = self.observations([
            ("2026-01-01", 100, 100),
            ("2026-01-02", 110, 90),
        ])
        self.run_job(rows)
        with self.assertRaisesRegex(BackfillStateError, "algorithm version changed"):
            self.run_job(rows, algorithm_version="sector-index-phase3-v4")
        rebuilt = self.run_job(
            rows, rebuild_from_date="2026-01-01",
            algorithm_version="sector-index-phase3-v4",
        )
        self.assertEqual(len(rebuilt["sector_cap_price"].points), 2)


    def test_backfill_requires_explicit_opt_in_for_current_snapshot_membership(self):
        rows = self.observations([("2026-01-01", 100, 100)])
        with self.assertRaisesRegex(BackfillStateError, "historical effective-dated group membership"):
            run_historical_backfill(
                ["10"], lambda group: rows, lambda group: self.members,
                lambda group: (), self.index_repo,
                constituent_repository=self.constituent_repo,
                checkpoint_repository=self.checkpoints,
                total_return_ready=False,
            )
        result = run_historical_backfill(
            ["10"], lambda group: rows, lambda group: self.members,
            lambda group: (), self.index_repo,
            constituent_repository=self.constituent_repo,
            checkpoint_repository=self.checkpoints,
            allow_provisional_current_membership=True,
        )["10"]
        self.assertEqual(set(result), {"sector_cap_price", "sector_equal_price"})
        self.assertEqual(self.point_count("sector_cap_price"), 1)
        self.assertEqual(self.point_count("sector_equal_price"), 1)
        self.assertEqual(self.point_count("sector_cap_total_return"), 0)
        self.assertEqual(self.point_count("sector_equal_total_return"), 0)

    def test_enabling_total_return_after_price_only_requires_full_origin_rebuild(self):
        rows = self.observations([
            ("2026-01-01", 100, 100),
            ("2026-01-02", 110, 90),
        ])
        price_only = run_historical_backfill(
            ["10"], lambda group: rows, lambda group: self.members,
            lambda group: (), self.index_repo,
            constituent_repository=self.constituent_repo,
            checkpoint_repository=self.checkpoints,
            allow_provisional_current_membership=True,
            total_return_ready=False,
        )["10"]
        self.assertEqual(set(price_only), {"sector_cap_price", "sector_equal_price"})
        with self.assertRaisesRegex(BackfillStateError, "partial enabled-series checkpoint set"):
            run_historical_backfill(
                ["10"], lambda group: rows, lambda group: self.members,
                lambda group: (), self.index_repo,
                constituent_repository=self.constituent_repo,
                checkpoint_repository=self.checkpoints,
                historical_membership_ready=True,
                total_return_ready=True,
            )
        rebuilt = run_historical_backfill(
            ["10"], lambda group: rows, lambda group: self.members,
            lambda group: (), self.index_repo,
            constituent_repository=self.constituent_repo,
            checkpoint_repository=self.checkpoints,
            historical_membership_ready=True,
            total_return_ready=True,
            rebuild_from_date="2026-01-01",
        )["10"]
        self.assertEqual(set(rebuilt), {
            "sector_cap_price", "sector_equal_price",
            "sector_cap_total_return", "sector_equal_total_return",
        })
        for code in rebuilt:
            self.assertEqual(self.point_count(code), 2)
            self.assertEqual(self.checkpoint_count(code), 2)
        self.assertEqual(rebuilt["sector_cap_price"].definition.currency, "UNVERIFIED")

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


    def test_resume_survives_database_connection_restart(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "sector-index.sqlite"
            initial = self.observations([
                ("2026-01-01", 100, 100),
                ("2026-01-02", 110, 90),
            ])
            db1 = sqlite3.connect(database_path)
            try:
                index1 = IndexRepository(db1)
                index1.initialize()
                constituents1 = ConstituentRepository(db1)
                constituents1.initialize()
                checkpoints1 = BackfillCheckpointRepository(db1)
                checkpoints1.initialize()
                first = run_historical_backfill(
                    ["10"], lambda group: initial, lambda group: self.members,
                    lambda group: (), index1,
                    constituent_repository=constituents1,
                    checkpoint_repository=checkpoints1,
                    historical_membership_ready=True, total_return_ready=True,
                )["10"]
                prefix = {code: tuple(series.points) for code, series in first.items()}
            finally:
                db1.close()

            extended = self.observations([
                ("2026-01-01", 100, 100),
                ("2026-01-02", 110, 90),
                ("2026-01-05", 115, 95),
            ])
            db2 = sqlite3.connect(database_path)
            try:
                index2 = IndexRepository(db2)
                index2.initialize()
                constituents2 = ConstituentRepository(db2)
                constituents2.initialize()
                checkpoints2 = BackfillCheckpointRepository(db2)
                checkpoints2.initialize()
                resumed = run_historical_backfill(
                    ["10"], lambda group: extended, lambda group: self.members,
                    lambda group: (), index2,
                    constituent_repository=constituents2,
                    checkpoint_repository=checkpoints2,
                    historical_membership_ready=True, total_return_ready=True,
                )["10"]
                for code in resumed:
                    self.assertEqual(tuple(resumed[code].points[:2]), prefix[code])
                    self.assertEqual(len(resumed[code].points), 3)
                    self.assertEqual(
                        db2.execute(
                            "SELECT COUNT(*) FROM sector_index_backfill_checkpoints "
                            "WHERE group_code='10' AND series_code=?",
                            (code,),
                        ).fetchone()[0],
                        3,
                    )
            finally:
                db2.close()

    def test_failed_appended_day_preserves_published_prefix_and_checkpoint(self):
        initial = self.observations([
            ("2026-01-01", 100, 100),
            ("2026-01-02", 110, 90),
        ])
        before = self.run_job(initial)
        prefix = {code: tuple(series.points) for code, series in before.items()}
        extended = self.observations([
            ("2026-01-01", 100, 100),
            ("2026-01-02", 110, 90),
            ("2026-01-05", 115, 95),
        ])
        original = self.constituent_repo._write_series_weights

        def fail_on_new_day(series, *, replace=False):
            if series.points and series.points[0].date == "2026-01-05":
                raise RuntimeError("simulated failure while publishing appended session")
            return original(series, replace=replace)

        self.constituent_repo._write_series_weights = fail_on_new_day
        with self.assertRaisesRegex(RuntimeError, "appended session"):
            self.run_job(extended)
        self.constituent_repo._write_series_weights = original

        for code in prefix:
            stored = self.index_repo.load_series(code, group_code="10")
            self.assertEqual(tuple(stored.points), prefix[code])
            self.assertEqual(self.point_count(code), 2)
            self.assertEqual(self.checkpoint_count(code), 2)

        completed = self.run_job(extended)
        for code in completed:
            self.assertEqual(len(completed[code].points), 3)
            self.assertEqual(self.point_count(code), 3)
            self.assertEqual(self.checkpoint_count(code), 3)

if __name__ == "__main__":
    unittest.main()
