import json
import tempfile
import unittest
from pathlib import Path

from tools.resolve_sector_reference_from_tsetmc import resolve_dataset, resolve_instrument


class TsetmcSectorResolverTests(unittest.TestCase):
    def test_accepts_only_exact_instrument_identity_with_explicit_sector(self):
        def fetch(url):
            return {
                "instrumentInfo": {
                    "insCode": "12345678901234567",
                    "sector": {"cSecVal": "27", "lSecVal": "فلزات اساسی"},
                }
            }
        result = resolve_instrument("12345678901234567", fetch)
        self.assertEqual(result["cSecVal"], "27")
        self.assertTrue(result["identity_verified"])

    def test_rejects_mismatched_or_unverified_identity(self):
        def fetch(url):
            if "GetInstrumentInfo" in url:
                return {"instrumentInfo": {"insCode": "0", "sector": {"cSecVal": "27", "lSecVal": "فلزات اساسی"}}}
            return {"instrumentIdentity": {"insCode": "99999999999999999", "sector": {"cSecVal": "27", "lSecVal": "فلزات اساسی"}}}
        result = resolve_instrument("12345678901234567", fetch)
        self.assertNotIn("cSecVal", result)
        self.assertEqual(result["status"], "unresolved")

    def test_enriches_only_missing_reference_rows_and_writes_audit(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dataset = root / "dataset"
            dataset.mkdir()
            (dataset / "نماد_12345678901234567.xlsx").touch()
            reference = root / "reference.json"
            reference.write_text(json.dumps({"instruments": {
                "11111111111111111": {"cSecVal": "27", "lSecVal": "فلزات"}
            }}), encoding="utf-8")
            output, audit_path = root / "enriched.json", root / "audit.json"

            def fetch(url):
                return {"instrumentInfo": {
                    "insCode": "12345678901234567",
                    "sector": {"cSecVal": "31", "lSecVal": "ماشین آلات"},
                }}

            audit = resolve_dataset(
                dataset, reference, output, audit_path,
                fetch_json=fetch, request_delay=0,
            )
            enriched = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(enriched["instruments"]["12345678901234567"]["cSecVal"], "31")
            self.assertEqual(audit["resolved_count"], 1)
            self.assertEqual(audit["unresolved_count"], 0)
            self.assertTrue(audit_path.is_file())


if __name__ == "__main__":
    unittest.main()
