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


## Real workbook sample validation — 2026-12-04

A deterministic real-data sample was added from `ITMAhDIK/tsetmc-affinity-test-data`:

- Selection: the 47 smallest `.xlsx` files by Git tree blob size, plus the explicitly requested `وسپهر3_7938050719939504.xlsx` because that workbook is not among the 47 smallest (rank 140 by size).
- Total selected: **48 workbooks**, **8,484,284 bytes** (about 8.1 MiB).
- The manifest is pinned at `tests/fixtures/sector_index_phase0_workbooks.tsv`; the selection is deterministic for the inspected dataset commit.
- All 48 workbooks downloaded and opened successfully with openpyxl.
- All 48 passed the required worksheet and header contract checks for `company_history`, `shareholders`, `holdings_history`, `corporate_actions`, `reconciliation`, `data_gaps`, `errors`, and `metadata`.
- Workbook-level quality summaries include date ranges, duplicate instrument/date and instrument/date/holder keys, missing/nonpositive share observations, action types, reconciliation severities, and data-gap categories.
- GitHub Actions run **47410336874** completed successfully on `own_index` commit `92f765e4077829f91689058472de48e4d348a372`. The five synthetic SQLite audit tests passed, the audit modules compiled, and all 48 workbook schema/data-quality audits completed. The JSON report is uploaded as the `sector-index-phase0-workbook-audit` workflow artifact.

### What the sample reveals

Across the 48 workbooks, the audit counted:

- `company_history`: 11,084 data rows; 1,625 rows have missing `total_company_shares`.
- `holdings_history`: 30,407 data rows; 4,410 rows have missing `shares`; 2,317 rows have missing `total_company_shares`.
- `corporate_actions`: 17 records in total, with action labels including `capital_increase`, `issued_shares_increase`, and `price_adjustment`. These labels and their verification fields must be reviewed before treating them as fully verified corporate-action history.
- `reconciliation`: 28,920 records.
- `data_gaps`: 9,136 records.
- `errors`: 3,899 records.

For the explicitly requested `وسپهر3` workbook alone, the sample contains 1,657 company-history rows, 4,173 holder-history rows, one corporate-action row, 5,114 reconciliation rows, and 406 data-gap rows. Its data-gap sheet includes missing holder snapshots, price/market-value observations, and share observations. The workbook therefore supplies useful real historical share/holder evidence, but it also demonstrates material incompleteness that must remain visible.

### Remaining Phase 0 blockers

**Acceptance remains NOT PASSED.** This workbook sample is not a substitute for the live Tloomberg database audit. It does not establish the complete instrument universe or TSE/IFB/ETF/commodity/energy coverage, complete daily adjusted price history, point-in-time shares for every instrument/date, historical group membership, or complete verified cash-dividend history. The real SQLite audit and its reconciliation/coverage evidence are still required before Phase 0 can pass or any index formulas can be implemented.


**Pinned-source rerun:** The workbook downloader now pins dataset source commit `679ecac29ecf182da00c64c2400ef84664947ab2` rather than following the moving `main` branch. The complete workflow passed again in GitHub Actions run **47410528430** on project commit `253cefdf1ee5ee12df1139ebee7a8a6f5825a53c`.


**Final integration-test run:** After moving the workbook check into an explicit unittest integration test, GitHub Actions run **47410703235** completed successfully on commit `0ed4f2f1cdced018981565f32253fb1e8cf86999`. Both the five synthetic SQLite tests and the 48-workbook integration test passed; the workbook report was uploaded as a workflow artifact.
