import json
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from sector_index_service.adapters.workbook_dataset_adapter import (
    load_workbook_dataset,
)


def make_workbook(path, ins_code, rows, *, action_status="source_feed"):
    workbook = Workbook()
    metadata = workbook.active
    metadata.title = "metadata"
    metadata.append(["key", "value"])
    metadata.append(["ins_code", ins_code])

    holdings = workbook.create_sheet("holdings_history")
    holdings.append(["symbol", "date_gregorian", "price", "price_date"])
    for day, price in rows:
        holdings.append(["SYM", day, price, day])
        # Holder rows repeat the same official closing price; they must deduplicate.
        holdings.append(["SYM", day, price, day])

    company = workbook.create_sheet("company_history")
    company.append(["symbol", "date_gregorian", "total_company_shares"])
    for day, shares in [
        ("2026-01-01", 1000),
        ("2026-01-02", 1000),
        ("2026-01-05", 1000),
    ]:
        company.append(["SYM", day, shares])

    actions = workbook.create_sheet("corporate_actions")
    actions.append([
        "symbol", "action_type", "effective_date_gregorian",
        "verification_status", "share_ratio_new_over_old", "source_url",
    ])
    actions.append(["SYM", "capital_increase", "2026-01-05", action_status, 1.5, "CODAL-REF"])
    workbook.save(path)


class WorkbookDatasetAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.dataset = self.root / "dataset"
        self.dataset.mkdir()
        self.reference = self.root / "instrument_sectors.json"
        self.ids = ("10000000000000001", "10000000000000002")
        payload = {
            "instruments": {
                self.ids[0]: {"ins_code": self.ids[0], "cSecVal": "10", "lSecVal": "گروه آزمایشی", "symbol": "A"},
                self.ids[1]: {"ins_code": self.ids[1], "cSecVal": "10", "lSecVal": "گروه آزمایشی", "symbol": "B"},
            }
        }
        self.reference.write_text(json.dumps(payload), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_deduplicates_same_day_prices_and_uses_common_group_start(self):
        make_workbook(
            self.dataset / f"A_{self.ids[0]}.xlsx", self.ids[0],
            [("2026-01-01", 100), ("2026-01-02", 110), ("2026-01-05", 115)],
        )
        make_workbook(
            self.dataset / f"B_{self.ids[1]}.xlsx", self.ids[1],
            [("2026-01-02", 200), ("2026-01-05", 210)],
        )
        groups = load_workbook_dataset(self.dataset, self.reference)
        group = groups["10"]
        self.assertEqual(len(group.constituents), 2)
        self.assertTrue(all(item.effective_from == "2026-01-02" for item in group.constituents))
        self.assertEqual(len(group.observations), 4)
        self.assertEqual(
            {(row.instrument_id, row.date, row.close) for row in group.observations},
            {
                (self.ids[0], "2026-01-02", 110.0),
                (self.ids[0], "2026-01-05", 115.0),
                (self.ids[1], "2026-01-02", 200.0),
                (self.ids[1], "2026-01-05", 210.0),
            },
        )
        self.assertFalse(group.historical_membership_ready)
        self.assertFalse(group.total_return_ready)
        self.assertEqual(group.membership_basis, "current_sector_reference_snapshot")

    def test_conflicting_same_day_prices_are_excluded_and_reported(self):
        make_workbook(
            self.dataset / f"A_{self.ids[0]}.xlsx", self.ids[0],
            [("2026-01-01", 100), ("2026-01-02", 110)],
        )
        make_workbook(
            self.dataset / f"B_{self.ids[1]}.xlsx", self.ids[1],
            [("2026-01-01", 200), ("2026-01-02", 210)],
        )
        # Add a conflicting holder-row price for A on 2026-01-02.
        from openpyxl import load_workbook
        path = self.dataset / f"A_{self.ids[0]}.xlsx"
        wb = load_workbook(path)
        wb["holdings_history"].append(["SYM", "2026-01-02", 111, "2026-01-02"])
        wb.save(path)
        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        self.assertTrue(any("conflicting daily prices" in warning for warning in group.warnings))
        self.assertNotIn(
            (self.ids[0], "2026-01-02"),
            {(row.instrument_id, row.date) for row in group.observations},
        )

    def test_unverified_corporate_actions_are_not_applied(self):
        make_workbook(
            self.dataset / f"A_{self.ids[0]}.xlsx", self.ids[0],
            [("2026-01-01", 100), ("2026-01-02", 110)],
            action_status="source_feed+confirmed_by_dated_counts",
        )
        make_workbook(
            self.dataset / f"B_{self.ids[1]}.xlsx", self.ids[1],
            [("2026-01-01", 200), ("2026-01-02", 210)],
        )
        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        self.assertEqual(group.actions, ())
        self.assertTrue(any("not independently verified" in warning for warning in group.warnings))

    def test_group_without_a_common_base_date_is_not_fabricated(self):
        make_workbook(
            self.dataset / f"A_{self.ids[0]}.xlsx", self.ids[0],
            [("2026-01-01", 100)],
        )
        make_workbook(
            self.dataset / f"B_{self.ids[1]}.xlsx", self.ids[1],
            [("2026-01-02", 200)],
        )
        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        self.assertEqual(group.observations, ())
        self.assertEqual(group.constituents, ())
        self.assertTrue(any("no common base session" in warning for warning in group.warnings))


    def test_verified_share_action_with_valid_ratio_is_preserved(self):
        make_workbook(
            self.dataset / f"A_{self.ids[0]}.xlsx", self.ids[0],
            [("2026-01-01", 100), ("2026-01-02", 110)],
            action_status="verified",
        )
        make_workbook(
            self.dataset / f"B_{self.ids[1]}.xlsx", self.ids[1],
            [("2026-01-01", 200), ("2026-01-02", 210)],
        )
        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        self.assertEqual(len(group.actions), 1)
        self.assertEqual(group.actions[0].instrument_id, self.ids[0])
        self.assertEqual(group.actions[0].share_multiplier, 1.5)

if __name__ == "__main__":
    unittest.main()
