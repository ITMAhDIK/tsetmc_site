# Sector Index — Phase 0 audit on selected GitHub test data

## Scope and execution boundary

Phase 0 is evaluated against the selected workbook collection in
ITMAhDIK/tsetmc-affinity-test-data, checked out by GitHub Actions. The test
runner does not access a developer laptop, local SQLite databases, the
production database, or the Sidecar.

The audit is read-only. It scans every instrument workbook and the
instrument_classification.xlsx workbook. It does not import or execute
sector_index_service calculation modules. This workflow is a Phase 0 data
audit only; Phase 1 implementation and tests are not part of its job.

## Confirmed repository inventory

The test-data repository's latest published inventory audit reports:

- 148 Excel files: 147 instrument workbooks and one classification workbook.
- 147 workbooks each contain metadata, company_history, holdings_history,
  corporate_actions, data_gaps, errors, reconciliation, and shareholders.
- 78,593 non-empty company_history rows.
- 293,533 non-empty holdings_history rows.
- 181 non-empty corporate_actions rows.
- The classification workbook contains Eligible_TSE and Eligible_IFB sheets.
  These are treated as the dataset's declared eligible lists; the auditor
  reports row-level eligibility-decision values rather than silently
  reinterpreting them.

These counts describe the selected research dataset, not the complete
exchange-wide universe.

## What the Phase 0 test-data auditor measures

1. Workbook inventory, readable files, required sheets, and missing instrument
   identifiers.
2. Classification records, markets, group codes, and reconciliation between
   selected workbooks and the classification workbook.
3. Dated positive company_history.total_company_shares observations.
4. Dated positive holdings_history.price observations only where
   valuation_status=ok.
5. Same-instrument date overlap between price and shares observations.
6. Conflicting same-day price/share observations.
7. Corporate-action row counts, raw action_type values and verification_status
   values, without guessing event semantics.

The gate requires the selected workbooks to be readable, their required sheets
and identifiers to exist, at least one classified instrument to match, at
least one matched instrument to have two or more aligned dates, and no
conflicting same-day price/share observations.

## Explicit limitations preserved by the audit

- holdings_history.price is a valuation price from the workbook. The dataset
  does not independently establish that it is an exchange-wide official daily
  close series.
- Dated company_history.total_company_shares values are observations; the
  audit does not assume they form a complete daily issued-shares ledger.
- Corporate-action rows are inventoried but not automatically classified as
  cash dividends, splits, bonus shares, or other capital events.
- The selected dataset does not establish a validated cash-dividend-per-share
  ledger or dividend reinvestment convention.
- Historical sector membership, complete listing/delisting/suspension history,
  official index methodology, and official benchmark history are not inferred
  from these workbooks.
- A successful Phase 0 dataset gate means only that the selected dataset
  supports the audited observations and reconciliation checks. It is not a
  claim that the full TSE/IFB universe or production history is covered.

## Run

GitHub Actions workflow: .github/workflows/sector-index-testdata.yml.

It runs only tests/sector_index_phase0 and
tools/audit_sector_index_testdata.py. The JSON report is uploaded as the
sector-index-phase0-testdata-audit artifact. It does not run Phase 1
calculator tests.

## Phase 1 boundary

No Phase 1 code, models, repositories, API, jobs, or calculator behavior is
implemented or changed by this audit task. Phase 1 remains explicitly not
started by this workflow.

## First completed GitHub Actions audit result

Snapshot from the selected test-data repository's main branch at the time of
the run; the full JSON is retained as a workflow artifact.

- GitHub Actions run: https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47156604412
- Workflow conclusion: success.
- Inventory: 148 XLSX files (147 instrument workbooks plus classification);
  all 147 instrument workbooks were scanned.
- Required sheets: present in all 147; zero unreadable workbooks and zero
  missing instrument identifiers.
- Classification: 1,173 declared instruments across 25 group codes:
  TSE=659, IFB=362 and IFB_BASE=152.
- Reconciliation: 114 of 147 selected workbook identifiers matched the
  declared eligible classification; 33 selected workbook identifiers were
  not present in those lists. Conversely, 1,059 classified instruments are
  outside this selected workbook sample. This is a sample boundary, not a
  claim that the full universe is present.
- Price/share alignment: all 114 matched instruments have at least two aligned
  dates. The observed range is 5 to 1,292 aligned dates per instrument, with
  a median of 79.5. Aligned observations span 2020-02-09 through 2026-11-11.
- Conflict checks: zero same-day price conflicts and zero same-day issued-share
  observation conflicts in the matched set.
- Group coverage: 14 of the 25 classification groups are represented among
  the 114 matched instruments.
- Corporate actions: 161 rows across matched instruments: 44
  capital_increase, 10 issued_shares_increase, 1 issued_shares_decrease and
  106 price_adjustment. Verification labels are preserved as supplied.
  These rows do not establish a cash-dividend series or an approved universal
  event taxonomy.

**Phase 0 selected-dataset gate: PASS.** This is a data-readiness pass for the
selected sample and audited fields only. It does not certify price-field
equivalence to official daily closes, daily completeness of shares outstanding,
historical group membership, total-return dividends, or complete universe
coverage. Phase 1 remains not started by this task.
