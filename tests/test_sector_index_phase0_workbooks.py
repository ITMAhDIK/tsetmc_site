import tempfile
import unittest
from pathlib import Path

from tools.sector_index_phase0_workbook_audit import audit


class Phase0WorkbookSampleTests(unittest.TestCase):
    def test_selected_real_workbooks_are_downloadable_and_readable(self):
        manifest = Path("tests/fixtures/sector_index_phase0_workbooks.tsv")
        with tempfile.TemporaryDirectory() as tmp:
            report = audit(str(manifest), str(Path(tmp) / "report.json"), str(Path(tmp) / "files"))
        self.assertEqual(report["selected_count"], 48)
        self.assertEqual(len(report["workbooks"]), 48)
        self.assertTrue(all(item["sheets"] for item in report["workbooks"]))
        self.assertTrue(all(len(item["sha256"]) == 64 for item in report["workbooks"]))


if __name__ == "__main__":
    unittest.main()
