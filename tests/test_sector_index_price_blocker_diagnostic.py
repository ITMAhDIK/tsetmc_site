import unittest

from tools.sector_index_price_blocker_diagnostic import summarize_price_rows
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


if __name__ == "__main__":
    unittest.main()
