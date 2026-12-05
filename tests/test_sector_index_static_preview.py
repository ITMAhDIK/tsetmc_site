import json
import tempfile
import unittest
from pathlib import Path

from tools.build_sector_indices_static_preview import build_preview


class StaticSectorPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.fixture = self.root / "fixture.json"
        self.reference = self.root / "reference.json"

    def tearDown(self):
        self.temp.cleanup()

    def write_inputs(self, fixture):
        self.fixture.write_text(json.dumps(fixture), encoding="utf-8")
        self.reference.write_text(json.dumps({
            "instruments": {
                "1": {"cSecVal": "10", "lSecVal": "خودرو"}
            }
        }), encoding="utf-8")

    def test_builds_preview_with_real_price_rows_and_explicit_gates(self):
        fixture = {
            "test_only": True,
            "source_dataset_commit": "abc123",
            "historical_membership_ready": False,
            "total_return_ready": False,
            "list": {"items": [{"sector_code": "10", "index_type": "sector_cap_price"}], "total": 1},
            "successful_group_codes": ["10"],
            "histories": {"10": {"items": [{"date": "2026-01-01", "close_value": 1000}]}},
        }
        self.write_inputs(fixture)
        preview = build_preview(self.fixture, self.reference)
        self.assertEqual(preview["names"]["10"], "خودرو")
        self.assertFalse(preview["historical_membership_ready"])
        self.assertFalse(preview["total_return_ready"])
        self.assertEqual(preview["list"]["total"], 1)

    def test_rejects_non_test_fixture(self):
        self.write_inputs({"test_only": False, "historical_membership_ready": False, "total_return_ready": False})
        with self.assertRaisesRegex(ValueError, "test_only"):
            build_preview(self.fixture, self.reference)

    def test_rejects_uncertified_total_return_rows(self):
        self.write_inputs({
            "test_only": True,
            "historical_membership_ready": False,
            "total_return_ready": False,
            "list": {"items": [{"index_type": "sector_cap_total_return"}], "total": 1},
        })
        with self.assertRaisesRegex(ValueError, "uncertified total-return"):
            build_preview(self.fixture, self.reference)


if __name__ == "__main__":
    unittest.main()
