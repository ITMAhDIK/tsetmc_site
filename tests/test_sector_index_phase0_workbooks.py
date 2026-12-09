import unittest
from pathlib import Path

from tools.sector_index_phase0_workbook_audit import audit


class Phase0WorkbookSampleTests(unittest.TestCase):
    def test_selected_real_workbooks_are_downloadable_readable_and_schema_valid(self):
        manifest = Path("tests/fixtures/sector_index_phase0_workbooks.tsv")
        output = Path("output/sector_index_phase0/workbook_sample_audit.json")
        downloads = Path("output/sector_index_phase0/workbooks")
        report = audit(str(manifest), str(output), str(downloads))
        self.assertEqual(report["selected_count"], 47)
        self.assertEqual(len(report["workbooks"]), 47)
        self.assertTrue(report["all_workbooks_schema_valid"])
        self.assertTrue(all(item["sheets"] for item in report["workbooks"]))
        self.assertTrue(all(len(item["sha256"]) == 64 for item in report["workbooks"]))
        self.assertTrue(output.is_file())


if __name__ == "__main__":
    unittest.main()
