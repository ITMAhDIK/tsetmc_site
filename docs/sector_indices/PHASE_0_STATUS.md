# Phase 0 — Data Audit Status

**Branch:** `own_index`  
**Status:** Audit tooling is implemented; current exact-47 workbook validation must be refreshed. Live production SQLite acceptance remains pending.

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

## Remaining acceptance gate

The actual production Tloomberg SQLite database has not yet been audited in this run. Therefore Phase 0 is **not accepted as complete for production data integration** until its real database report has been reviewed.

Historical group membership, full market coverage (including all intended TSE/IFB/ETF/commodity/energy instruments), daily price completeness, share-count provenance, and cash-dividend completeness still require source-level confirmation.


## Current authorized workbook scope (2026-12-09)

The sole authorized workbook sample is exactly 47 files, pinned identically in `tests/fixtures/sector_index_phase123_47_manifest.json` and `tests/fixtures/sector_index_phase0_workbooks.tsv`, from dataset commit `679ecac29ecf182da00c64c2400ef84664947ab2`. The appended 48th workbook is excluded. The 47-file CI rerun is the evidence required for this task; no 249-workbook audit is authorized by this scope.
