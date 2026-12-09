import json
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from sector_index_service.adapters.workbook_dataset_adapter import (
    load_workbook_dataset,
)


def make_workbook(path, ins_code, rows, *, action_status="source_feed", share_rows=None, data_gaps=None, prices_rows=None):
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

    if prices_rows is not None:
        prices = workbook.create_sheet("prices")
        prices.append([
            "ins_code", "date_gregorian", "date_jalali", "p_closing",
            "is_trading_day", "price_basis", "source_endpoint", "data_status",
        ])
        for row in prices_rows:
            prices.append([ins_code, *row])

    company = workbook.create_sheet("company_history")
    company.append(["symbol", "date_gregorian", "total_company_shares"])
    for day, shares in (share_rows or [
        ("2026-01-01", 1000),
        ("2026-01-02", 1000),
        ("2026-01-05", 1000),
    ]):
        company.append(["SYM", day, shares])

    actions = workbook.create_sheet("corporate_actions")
    actions.append([
        "symbol", "action_type", "effective_date_gregorian",
        "verification_status", "share_ratio_new_over_old", "source_url",
    ])
    actions.append(["SYM", "capital_increase", "2026-01-05", action_status, 1.5, "CODAL-REF"])
    if data_gaps is not None:
        gaps = workbook.create_sheet("data_gaps")
        gaps.append([
            "symbol", "date_from", "date_to", "field", "id_scheme",
            "shareholder_id", "reason", "attempted_resolution", "data_available", "endpoint",
        ])
        for row in data_gaps:
            gaps.append(row)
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
        effective_dates = {item.instrument_id: item.effective_from for item in group.constituents}
        self.assertEqual(effective_dates, {self.ids[0]: "2026-01-01", self.ids[1]: "2026-01-02"})
        self.assertEqual(len(group.observations), 5)
        self.assertEqual(
            {(row.instrument_id, row.date, row.close) for row in group.observations},
            {
                (self.ids[0], "2026-01-01", 100.0),
                (self.ids[0], "2026-01-02", 110.0),
                (self.ids[0], "2026-01-05", 115.0),
                (self.ids[1], "2026-01-02", 200.0),
                (self.ids[1], "2026-01-05", 210.0),
            },
        )
        self.assertFalse(group.historical_membership_ready)
        self.assertFalse(group.total_return_ready)
        self.assertEqual(group.membership_basis, "current_sector_reference_snapshot_with_staggered_history_starts")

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

    def test_explicit_workbook_csecval_fills_missing_reference_mapping(self):
        make_workbook(
            self.dataset / f"A_{self.ids[0]}.xlsx", self.ids[0],
            [("2026-01-01", 100), ("2026-01-02", 110)],
        )
        make_workbook(
            self.dataset / f"B_{self.ids[1]}.xlsx", self.ids[1],
            [("2026-01-01", 200), ("2026-01-02", 210)],
        )
        from openpyxl import load_workbook
        path = self.dataset / f"B_{self.ids[1]}.xlsx"
        wb = load_workbook(path)
        wb["metadata"].append(["cSecVal", "10"])
        wb.save(path)
        payload = json.loads(self.reference.read_text(encoding="utf-8"))
        payload["instruments"].pop(self.ids[1])
        self.reference.write_text(json.dumps(payload), encoding="utf-8")

        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        self.assertEqual({item.instrument_id for item in group.constituents}, set(self.ids))
        self.assertTrue(any("explicit workbook metadata field" in warning for warning in group.warnings))
        self.assertIn("metadata", group.membership_basis)

    def test_group_with_non_overlapping_histories_uses_staggered_provisional_starts(self):
        make_workbook(
            self.dataset / f"A_{self.ids[0]}.xlsx", self.ids[0],
            [("2026-01-01", 100), ("2026-01-02", 110)],
        )
        make_workbook(
            self.dataset / f"B_{self.ids[1]}.xlsx", self.ids[1],
            [("2026-01-05", 200), ("2026-01-06", 210)],
        )
        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        self.assertEqual(
            {item.instrument_id: item.effective_from for item in group.constituents},
            {self.ids[0]: "2026-01-01", self.ids[1]: "2026-01-05"},
        )
        self.assertEqual(len(group.observations), 4)
        self.assertTrue(any("staggered" in warning for warning in group.warnings))

    def test_explicit_no_price_gap_uses_previous_close_and_is_marked_verified_stale(self):
        make_workbook(
            self.dataset / f"A_{self.ids[0]}.xlsx", self.ids[0],
            [("2009-10-08", 100), ("2009-10-12", 110)],
            share_rows=[("2009-10-08", 1000), ("2009-10-12", 1000)],
            data_gaps=[(
                "A", "1388/07/17", "1388/07/17", "price/market_value", None, None,
                "no_price_record_for_date",
                "no price record; prev_close_price is provided separately",
                False, "closing_price_daily_list",
            )],
        )
        make_workbook(
            self.dataset / f"B_{self.ids[1]}.xlsx", self.ids[1],
            [("2009-10-08", 200), ("2009-10-09", 205), ("2009-10-12", 210)],
            share_rows=[("2009-10-08", 1000), ("2009-10-09", 1000), ("2009-10-12", 1000)],
        )
        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        carried = next(
            row for row in group.observations
            if row.instrument_id == self.ids[0] and row.date == "2009-10-09"
        )
        self.assertEqual(carried.close, 100.0)
        self.assertTrue(carried.stale)
        self.assertTrue(carried.carried_forward)
        self.assertTrue(carried.source_gap_verified)

    def test_verified_gap_adapter_materializes_at_most_three_group_sessions(self):
        make_workbook(
            self.dataset / f"A_{self.ids[0]}.xlsx", self.ids[0],
            [("2026-01-01", 100), ("2026-01-06", 110)],
            share_rows=[("2026-01-01", 1000), ("2026-01-06", 1000)],
            data_gaps=[(
                "A", "1404/10/12", "1404/10/15", "price/market_value", None, None,
                "no_price_record_for_date",
                "no price record; prev_close_price is provided separately",
                False, "closing_price_daily_list",
            )],
        )
        make_workbook(
            self.dataset / f"B_{self.ids[1]}.xlsx", self.ids[1],
            [(f"2026-01-0{day}", 200 + day) for day in range(1, 7)],
            share_rows=[("2026-01-01", 1000), ("2026-01-06", 1000)],
        )
        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        carried_days = sorted(
            row.date for row in group.observations
            if row.instrument_id == self.ids[0] and row.source_gap_verified
        )
        self.assertEqual(carried_days, ["2026-01-02", "2026-01-03", "2026-01-04"])
        self.assertNotIn(
            (self.ids[0], "2026-01-05"),
            {(row.instrument_id, row.date) for row in group.observations},
        )
        self.assertTrue(any("only the first 3 are carried" in warning for warning in group.warnings))

    def test_shareholder_snapshot_gap_is_never_misclassified_as_a_price_gap(self):
        make_workbook(
            self.dataset / f"A_{self.ids[0]}.xlsx", self.ids[0],
            [("2026-01-01", 100), ("2026-01-02", 110)],
            data_gaps=[(
                "A", "1404/01/10", "1404/01/10", "shareholders_on_date", None, None,
                "snapshot returned no holders (data not available for this date; trading day)",
                "requested Shareholder/{insCode}/{dEven}", False, "shareholders_on_date",
            )],
        )
        make_workbook(
            self.dataset / f"B_{self.ids[1]}.xlsx", self.ids[1],
            [("2026-01-01", 200), ("2026-01-02", 210)],
        )
        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        self.assertFalse(any(
            row.instrument_id == self.ids[0] and row.source_gap_verified
            for row in group.observations
        ))
        self.assertFalse(any(
            row.instrument_id == self.ids[0] and row.stale
            for row in group.observations
        ))

    def test_instrument_without_valid_price_share_overlap_is_explicitly_excluded(self):
        make_workbook(
            self.dataset / f"A_{self.ids[0]}.xlsx", self.ids[0],
            [("2026-01-01", 100)],
        )
        make_workbook(
            self.dataset / f"B_{self.ids[1]}.xlsx", self.ids[1],
            [("2026-01-02", 200)],
        )
        from openpyxl import load_workbook
        path = self.dataset / f"B_{self.ids[1]}.xlsx"
        wb = load_workbook(path)
        ws = wb["company_history"]
        if ws.max_row > 1:
            ws.delete_rows(2, ws.max_row - 1)
        wb.save(path)
        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        self.assertEqual(len(group.constituents), 1)
        self.assertEqual(len(group.observations), 1)
        self.assertTrue(any("no price date has an unambiguous as-of issued-share count" in warning for warning in group.warnings))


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

    def test_issued_shares_are_carried_forward_asof_each_price_date(self):
        for index, ins_code in enumerate(self.ids):
            path = self.dataset / f"SYM{index}_{ins_code}.xlsx"
            make_workbook(
                path, ins_code,
                [("2026-01-01", 100 + index), ("2026-01-02", 110 + index), ("2026-01-05", 115 + index)],
            )
            from openpyxl import load_workbook
            wb = load_workbook(path)
            ws = wb["company_history"]
            # Keep only the first dated issued-share snapshot; prices remain daily.
            for row_number in range(ws.max_row, 2, -1):
                ws.delete_rows(row_number)
            wb.save(path)
        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        self.assertEqual(len(group.observations), 6)
        self.assertEqual(
            {(row.instrument_id, row.date, row.shares) for row in group.observations},
            {
                (self.ids[0], "2026-01-01", 1000.0),
                (self.ids[0], "2026-01-02", 1000.0),
                (self.ids[0], "2026-01-05", 1000.0),
                (self.ids[1], "2026-01-01", 1000.0),
                (self.ids[1], "2026-01-02", 1000.0),
                (self.ids[1], "2026-01-05", 1000.0),
            },
        )

    def test_conflicting_share_snapshot_invalidates_asof_count_until_resolved(self):
        path = self.dataset / f"SYM_{self.ids[0]}.xlsx"
        make_workbook(
            path, self.ids[0],
            [("2026-01-01", 100), ("2026-01-02", 110), ("2026-01-05", 115)],
        )
        from openpyxl import load_workbook
        wb = load_workbook(path)
        wb["company_history"].append(["SYM", "2026-01-02", 1200])
        wb.save(path)
        payload = json.loads(self.reference.read_text(encoding="utf-8"))
        payload["instruments"][self.ids[1]]["cSecVal"] = "20"
        self.reference.write_text(json.dumps(payload), encoding="utf-8")
        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        self.assertEqual(
            [row.date for row in group.observations if row.instrument_id == self.ids[0]],
            ["2026-01-01", "2026-01-05"],
        )
        self.assertTrue(any("conflicting issued-share counts" in warning for warning in group.warnings))


    def test_dedicated_prices_sheet_is_primary_and_no_trade_references_are_not_fresh_closes(self):
        official_basis = "raw_unadjusted_official_close"
        endpoint = "ClosingPrice/GetClosingPriceDailyList"
        make_workbook(
            self.dataset / f"A_{self.ids[0]}.xlsx", self.ids[0],
            [("2026-01-01", 999)],  # Legacy holder-row value must not override official prices.
            prices_rows=[
                ("2026-01-01", "1404/10/11", 100, True, official_basis, endpoint, "observed"),
                ("2026-01-02", "1404/10/12", 110, True, official_basis, endpoint, "observed"),
                ("2026-01-02", "1404/10/12", 110, True, official_basis, endpoint, "observed"),
                ("2026-01-03", "1404/10/13", 115, False, official_basis, endpoint, "no_trade_reference"),
                ("2026-01-05", "1404/10/15", 120, True, official_basis, endpoint, "observed"),
                ("2026-01-06", "1404/10/16", 130, True, "adjusted_close", endpoint, "observed"),
            ],
        )
        make_workbook(
            self.dataset / f"B_{self.ids[1]}.xlsx", self.ids[1],
            [("2026-01-01", 200), ("2026-01-02", 210), ("2026-01-05", 220)],
        )

        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        a_rows = {
            row.date: row.close for row in group.observations
            if row.instrument_id == self.ids[0]
        }
        self.assertEqual(a_rows, {
            "2026-01-01": 100.0,
            "2026-01-02": 110.0,
            "2026-01-05": 120.0,
        })
        self.assertNotIn("2026-01-03", a_rows)  # no_trade_reference is not a fresh close
        self.assertNotIn("2026-01-06", a_rows)  # adjusted basis is not silently mixed
        self.assertTrue(any("no_trade_reference" in warning for warning in group.warnings))
        self.assertTrue(any("unsupported_price_basis" in warning for warning in group.warnings))

    def test_conflicting_dedicated_daily_prices_are_excluded(self):
        official_basis = "raw_unadjusted_official_close"
        endpoint = "ClosingPrice/GetClosingPriceDailyList"
        make_workbook(
            self.dataset / f"A_{self.ids[0]}.xlsx", self.ids[0],
            [("2026-01-01", 100), ("2026-01-02", 110)],
            prices_rows=[
                ("2026-01-01", "1404/10/11", 100, True, official_basis, endpoint, "observed"),
                ("2026-01-02", "1404/10/12", 110, True, official_basis, endpoint, "observed"),
                ("2026-01-02", "1404/10/12", 110, True, official_basis, endpoint, "observed"),
                ("2026-01-02", "1404/10/12", 111, True, official_basis, endpoint, "observed"),
            ],
        )
        make_workbook(
            self.dataset / f"B_{self.ids[1]}.xlsx", self.ids[1],
            [("2026-01-01", 200), ("2026-01-02", 210)],
        )
        group = load_workbook_dataset(self.dataset, self.reference)["10"]
        a_dates = {
            row.date for row in group.observations if row.instrument_id == self.ids[0]
        }
        self.assertEqual(a_dates, {"2026-01-01"})
        self.assertTrue(any("conflicting same-day close" in warning for warning in group.warnings))

if __name__ == "__main__":
    unittest.main()
