# Phase 0 — Implementation and execution status

**Branch:** `own_index`  
**Scope:** Read-only audit tooling and synthetic-fixture tests  
**Acceptance status:** **NOT PASSED — real database audit and test execution evidence are still required**

## Implemented

- `tools/sector_index_phase0_audit.py` opens the supplied SQLite database with `mode=ro&immutable=1`; it does not write to the source database.
- Builds the audited universe from the union of `companies`, `equity_universe`, and instruments found in the recognized historical tables. It does not use the 724-row reference as the universe.
- Reconciles database IDs with `data/instrument_sectors.json` and reports matched, reference-only, database-only, unclassified, and group-code/name conflicts.
- Exports group/member listings and instrument IDs, including unclassified instruments.
- Reports table row counts, instrument counts, date ranges, distinct dates, duplicate instrument/date keys, null/nonpositive close values, and null/negative share quantities when corresponding columns exist.
- Reports raw market labels and instrument status values only when those fields exist; it does not infer a market segment or status from missing data.
- Reports corporate-action types and treats `corporate_actions` as only a candidate dividend source until action types and completeness are validated.
- Writes JSON, Markdown, and CSV audit outputs.

## Tests added

`tests/test_sector_index_phase0_audit.py` contains synthetic SQLite tests for:
- reference/database reconciliation and retention of unclassified instruments;
- TSE/IFB market counts and source-matrix reporting;
- historical date ranges and duplicate counts;
- conflicting official group metadata;
- writing all report artifacts.

A GitHub Actions workflow was added at `.github/workflows/sector-index-phase0.yml` to run these tests and compile the module on changes to the audit code.

**Execution evidence:** No GitHub Actions run was returned for the commits created in this session. Therefore the tests are implemented but are not claimed as executed or passing.

## Why the real audit is still pending

The repository's `.gitignore` excludes `*.sqlite`, `*.sqlite3`, and `*.db`. The live Tloomberg database is therefore not available in the GitHub repository contents, and this session cannot inspect the user's local database file. The reference file is present, but that alone cannot establish real coverage.

Run the audit from the project root on the machine that has the live database:

```powershell
python tools/sector_index_phase0_audit.py --db "E:\path\to\tsetmc_holdings.sqlite" --reference "data\instrument_sectors.json" --output-dir "output\sector_index_phase0"
```

Then run the tests:

```powershell
python -m unittest discover -s tests -p "test_sector_index_phase0_audit.py" -v
python -m py_compile tools/sector_index_phase0_audit.py
```

Replace the example database path with the actual read-only source database path. Do not copy the live database into Git.

## Important limits of the current audit

- The current reference file is a point-in-time snapshot, not historical group membership.
- A present `corporate_actions` table is not proof of complete cash-dividend history.
- Market coverage can only be confirmed for market labels actually represented in source data. Commodity and energy coverage must remain unresolved unless their universe is present in a source table.
- Listing, suspension, delisting, and group-change histories require dated source fields/tables; a current status field cannot reconstruct historical states.
- The script is an audit/report generator, not an index calculator. No index formula has been implemented.

## Phase 0 exit gate

Do not start index formulas until the real-database report is generated, every database-only/reference-only/unclassified instrument is explained, market-segment coverage is reconciled, source-field completeness is reviewed, and the synthetic tests plus real-data validation have been executed successfully.
