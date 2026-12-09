import unittest

from openpyxl import Workbook

from tools.sector_index_price_blocker_diagnostic import (
    summarize_official_prices_sheet,
    summarize_price_rows,
)
from sector_index_service.adapters.workbook_dataset_adapter import _jalali_to_iso


class PriceBlockerDiagnosticSyntheticTests(unittest.TestCase):
    def test_identical_rows_are_deduplicated_and_conflicts_are_not_selected(self):
        rows = [
            {"date": "", "date_gregorian": "2026-11-04", "price": 100, "price_date": "2026-11-04", "price_field": "pClosing"},
            {"date": "", "date_gregorian": "2026-11-04", "price": 100, "price_date": "2026-11-04", "price_field": "pClosing"},
            {"date": "", "date_gregorian": "2026-11-05", "price": 101, "price_date": "2026-11-05"},
            {"date": "", "date_gregorian": "2026-11-05", "price": 102, "price_date": "2026-11-05"},
        ]
        report = summarize_price_rows(rows, "2026-11-05")
        self.assertEqual(report["accepted_price_observation_count"], 1)
        self.assertEqual(report["earliest_valid_accepted_price_date"], "2026-11-04")
        self.assertEqual(report["latest_valid_accepted_price_date"], "2026-11-04")
        self.assertEqual(report["duplicate_same_day_same_value_rows_removed"], 1)
        self.assertEqual(report["conflicting_same_day_dates"], ["2026-11-05"])
        self.assertEqual(report["rows_on_conflicting_same_day_dates"], 2)

    def test_price_date_mismatch_and_invalid_values_are_not_accepted(self):
        rows = [
            {"date": "", "date_gregorian": "2026-11-04", "price": 100, "price_date": "2026-11-03"},
            {"date": "", "date_gregorian": "2026-11-05", "price": 0, "price_date": "2026-11-05"},
            {"date": "", "date_gregorian": "2026-11-06", "price": "not-a-number", "price_date": "2026-11-06"},
        ]
        report = summarize_price_rows(rows, "2026-11-05")
        self.assertEqual(report["accepted_price_observation_count"], 0)
        self.assertEqual(report["positive_price_rows_with_price_date_mismatch"], 1)
        self.assertEqual(report["invalid_or_nonpositive_nonempty_price_rows"], 2)

    def test_jalali_and_gregorian_dates_are_cross_checked(self):
        jalali = "1405/08/13"
        gregorian = _jalali_to_iso(jalali)
        self.assertIsNotNone(gregorian)
        report = summarize_price_rows([
            {"date": jalali, "date_gregorian": gregorian, "price": 100, "price_date": gregorian}
        ], gregorian)
        self.assertEqual(report["jalali_vs_gregorian_date_mismatch_rows"], 0)
        self.assertEqual(report["accepted_price_observation_count"], 1)

    def test_dedicated_prices_sheet_reports_official_closes_and_no_trade_status(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "prices"
        sheet.append(["ins_code", "date_gregorian", "p_closing", "is_trading_day",
                      "price_basis", "source_endpoint", "data_status"])
        sheet.append(["12345678", "2026-11-09", 1000, True,
                      "raw_unadjusted_official_close", "ClosingPrice/GetClosingPriceDailyList", "observed"])
        sheet.append(["12345678", "2026-11-10", 1010, True,
                      "raw_unadjusted_official_close", "ClosingPrice/GetClosingPriceDailyList", "observed"])
        sheet.append(["12345678", "2026-11-11", 1010, False,
                      "raw_unadjusted_official_close", "ClosingPrice/GetClosingPriceDailyList", "no_trade_reference"])
        report = summarize_official_prices_sheet(sheet, "2026-11-10")
        self.assertTrue(report["present"])
        self.assertEqual(report["status"], "parsed")
        self.assertEqual(report["accepted_price_observation_count"], 3)
        self.assertEqual(report["accepted_price_on_reported_stop"], 1010)
        self.assertEqual(report["accepted_price_dates_after_stop"], ["2026-11-11"])
        self.assertEqual(report["data_status_counts"], {"observed": 2, "no_trade_reference": 1})

    def test_missing_prices_sheet_is_explicit_not_inferred(self):
        report = summarize_official_prices_sheet(None, "2026-11-10")
        self.assertFalse(report["present"])
        self.assertEqual(report["status"], "missing_sheet")
        self.assertIsNone(report["accepted_price_on_reported_stop"])


if __name__ == "__main__":
    unittest.main()
