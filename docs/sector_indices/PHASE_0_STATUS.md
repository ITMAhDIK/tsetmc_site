# Phase 0 — Data Audit Status

**Branch:** `own_index`  
**Status:** Audit tooling is implemented. The exact-47 Phase 1–3 real-workbook integration validation completed successfully (run 48396535206). The dedicated Phase 0 workbook audit has been re-triggered with a 60-minute limit (run 48408252376; in progress when this document was updated). Live production SQLite acceptance remains pending.

## Implemented

- Read-only SQLite audit using `mode=ro`, so committed WAL data can be read without opening the source for writes.
- Universe reconciliation across source tables and the sector reference snapshot.
- Explicit separation of matched, reference-only, database-only, unclassified, and group-conflict instruments.
- Price/share history coverage, duplicate keys, market labels, and corporate-action source inventory.
- JSON, Markdown, and CSV audit outputs.
- `phase1_input_contract` reports structural availability of price history, historical total shares, sector membership, corporate actions, and a verified cash-dividend source.
- `phase2_input_contract` separately reports structural readiness of effective-dated membership, corporate-event log, and daily constituent-weight tables; it does not mistake table presence for verified historical completeness.

## Verified test evidence

Latest Phase 0 workflow: [run 47423445594](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47423445594)

- 5 synthetic SQLite audit tests passed.
- Historical evidence only: a previous Phase 0 run downloaded and schema-validated 48 workbooks (8,484,284 bytes). That run is outside the current exact-47 scope and is not counted as current acceptance.
- The audit report was uploaded as artifact ID `15884216282`.

The selected workbook test confirms the supplied sample files are readable and structurally consistent. It does not claim that these workbooks contain a complete daily closing-price history or independently verified dividend series.

## Current exact-47 cross-phase workbook evidence (2026-12-09)

The Phase 1–3 real-workbook integration [run 48396535206](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48396535206) completed successfully against exactly the 47 files in the authorized manifest. It reported zero file-integrity failures, zero workbook-structure failures, all 47 instruments mapped, and 20 current sector groups exercised. Eleven groups completed all four series; nine groups were correctly blocked by source price gaps. See `PHASE_3_STATUS.md` for the detailed report and blocker table.

This is evidence that the 47 selected workbooks can be read and used by the Phase 1–3 integration pipeline. It does not replace the dedicated Phase 0 workbook-audit workflow, prove all-market universe coverage, certify effective-dated historical group membership, verify cash dividends, or audit the live production SQLite database.

## Latest dedicated Phase 0 workbook-audit execution (2026-12-10)

The prior dedicated Phase 0 workflow [run 48395825664](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48395825664) passed compilation and synthetic SQLite audit tests, but its exact-47 workbook audit step was cancelled. It is not counted as a completed real-workbook Phase 0 audit.

The workflow time limit was increased from 12 to 60 minutes in commit `f270abdf0c4c108fe2180899efeb72589912d817`. This change does not alter the manifest or audit logic. It automatically triggered [run 48408252376](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48408252376), restricted to the 47 entries in `sector_index_phase0_workbooks.tsv`. At the time of this document update, compilation and synthetic SQLite tests had passed and the real-workbook audit step was in progress. Its result is not counted as complete until GitHub Actions reports a final conclusion and the report artifact is available.

The Phase 1–3 exact-47 workflow [run 48396535206](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48396535206) remains a separate, successful cross-phase integration result; it does not substitute for this dedicated Phase 0 workbook audit or the live production SQLite audit.

## Remaining acceptance gate

The actual production Tloomberg SQLite database has not yet been audited in this run. Therefore Phase 0 is **not accepted as complete for production data integration** until its real database report has been reviewed.

Historical group membership, full market coverage (including all intended TSE/IFB/ETF/commodity/energy instruments), daily price completeness, share-count provenance, and cash-dividend completeness still require source-level confirmation.


## Current authorized workbook scope (2026-12-09)

The sole authorized workbook sample is exactly 47 files, pinned identically in `tests/fixtures/sector_index_phase123_47_manifest.json` and `tests/fixtures/sector_index_phase0_workbooks.tsv`, from dataset commit `679ecac29ecf182da00c64c2400ef84664947ab2`. The appended 48th workbook is excluded. The exact-47 Phase 1–3 integration run is now complete (48396535206); it is recorded as cross-phase workbook evidence and does not replace the dedicated Phase 0 or live-production audits. No 249-workbook audit is authorized by this scope.
