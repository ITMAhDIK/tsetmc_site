# Sector Index Data Source Integration Audit

**Status:** implementation foundation in progress; live-production acceptance blocked.  
**Contract:** v1.0 (compressed UTF-8 CSV + JSON + SHA-256).  
**Branch restrictions observed:** holders feature/sector-index-export-integration; site own_index.

## 1. Repository and branch baseline

The integration session read and verified the repository branches and source code through GitHub.

| Repository | Baseline at start of implementation | Target branch |
|---|---|---|
| ITMAhDIK/tsetmc_holders | main HEAD 6edc8b60fc8701b40a322454e0dd27a07bf490c0 | feature/sector-index-export-integration, created from that main |
| ITMAhDIK/tsetmc_site | own_index HEAD 632712211332635dca9fbec6319218eb073ce179 | own_index only |

No branch was merged, reset, rebased or force-pushed. No changes were made to either repository's main. The existing feature/sector-index-data-readiness branch in holders was inspected for its implemented contract but was not merged.

Current branch heads at final review:

- holders `feature/sector-index-export-integration`: `7cbf9f65bd37ab933bbaf32ded2b4f7e44727f1f` (latest commit is documentation-only; latest executable/tested code commit is `3684e5d31ddf62b60909265dd18e2544d7154879`).
- site `own_index`: latest executable adapter/test commit `70221257973f778277d42967991b5099a822d477`; the subsequent commits in this report update the audit documentation only.
- holders `main` remained at `6edc8b60fc8701b40a322454e0dd27a07bf490c0`.
- site `main` remained at `d2505d1214ad86edde0fec27e43665f4f849bfd0`.

The connected GitHub API exposes committed branch contents, branch refs, PRs and Actions, but no user-local clone or shell was mounted in this session. Therefore `git status --short` and local working-tree cleanliness were not independently inspected; no claim is made about a separate local workstation working tree.

## 2. Live paths and database identity

**BLOCKED — no fresh runtime SSH/host shell was available in this session.**

A prior owner-supplied read-only report named:

- Source DB: /srv/tloomberg/source/tsetmc_holdings.sqlite.
- Host-reported Site Sidecar: /opt/tloomberg/app/site_data.sqlite.
- Compose/container-referenced Sidecar path: /var/lib/tloomberg/site_data.sqlite.

Those are historical report values, not fresh live verification. The integration session could not inspect the active container, docker inspect mounts, process arguments, live environment, bind mounts or filesystem inode/device IDs. It therefore cannot certify whether /opt/tloomberg/app/site_data.sqlite and /var/lib/tloomberg/site_data.sqlite refer to the same physical file, nor certify whether the currently active Site Sidecar is distinct from any other database path.

No production DB was opened, queried, snapshotted, integrity-checked or modified in this session. No Sidecar was opened or modified. Runtime database identity and distinct-file proof remain BLOCKED.

## 3. Operational universe and prior measurements

The following are previously reported values, not fresh live results:

- Source database size: 11,003,727,872 bytes.
- Reported journal mode: WAL.
- Reported page count: 2,686,457; page size: 4,096; freelist count: 0.
- companies: 4,161 rows; equity_universe: 4,161 rows.
- trading_days: 161,459 rows; company_daily: 176,368 rows.
- Previously reported eligible ordinary equities: 1,184:
  - TSE: 657
  - IFB: 390
  - IFB_BASE: 137

No current live row-count, date-range, distinct-ID, data-quality, null-rate, duplicate-key or integrity-check result is claimed. The new scoped snapshot utility and export-time reconciliation can produce current counts only after the runtime source path is independently verified and a guarded production read is approved.

## 4. Current-classification reconciliation

The historical reference comparisons supplied in the prior owner report were:

| Comparison | Matched IDs | Eligible IDs missing from reference | Reference IDs not in eligible universe |
|---|---:|---:|---:|
| Eligible universe vs 724-ID reference | 600 | 584 | 124 |
| Eligible universe vs 794-ID enriched reference | 656 | 528 | 138 |

These counts are not freshly reproduced against the live database in this session. The new export provides the full universe, separate classifications, and an exact unresolved_classification ID register so the live difference can be recomputed without ticker matching or inference.

Current classification is not historical membership. No valid_from/valid_to intervals were invented or imported.

## 5. Source repository audit — verified from repository code

The source schema and repository methods were inspected on the holders main baseline. Canonical source tables and semantics used by the exporter:

| Dataset | Canonical persisted source | Important contract semantics |
|---|---|---|
| Prices | trading_days | Raw TSETMC daily price fields; original price scale retained |
| Dated shares | company_share_counts | Primary key (ins_code,date); basis distinguishes dated observations, bracketed samples and unavailable |
| Universe | equity_universe | Stored market, kind, decision and classification evidence |
| Current industry metadata | instrument_classifications | c_sec_val, l_sec_val, c_so_sec_val, l_so_sec_val and raw source provenance |
| Corporate actions | corporate_actions | Feed and dated-share-derived events may coexist; source schemas vary |
| Price-adjustment evidence | price_adjustment_observations | Raw adjusted/unadjusted price evidence, not automatically a verified event |
| Dividend notices | dividend_notices | CODAL notice discovery; Ex-date and verified event economics may be absent |
| Collection coverage | collection_coverage | Per-instrument endpoint/request status |
| Data gaps | data_gaps | Explicit missing/unavailable source observations |

The existing collectors are reused, not duplicated: collectors/prices.py, collectors/total_shares.py, collectors/industry.py, collectors/corporate_actions.py, collectors/dividends.py. The exporter has no HTTP client and makes no acquisition requests.

## 6. Site input contract — verified from repository code

The existing sector_index_service/adapters/sqlite_adapter.py reads trading_days and company_daily. It reads current classification from equity_universe (or an explicitly supplied reference) and only uses historical membership when an effective-dated sector_index_constituents table exists.

The new Site staging adapter maps:

- trading_days → Site staging trading_days.
- Positive dated observed shares as-of each price date → engine-facing company_daily.
- All share observations including sampled/unavailable rows → sector_index_source_share_counts.
- Per-price as-of states, source date and session age → sector_index_source_share_asof.
- instrument_classifications → current-only staging classification.
- unresolved_classification → explicit unresolved-ID staging table.
- Raw corporate actions, raw price adjustments and CODAL notices → separate sector_index_source_* evidence tables.
- collection_coverage and data_gaps → separate Site staging quality tables.

It does not create sector_index_constituents, sector_index_events, verified dividends, or published index series.

## 7. Export and staging implementation

Implemented in holders:

- sector_index_export.py
- tools/create_sector_index_snapshot.py
- main.py CLI gates
- docs/SECTOR_INDEX_EXPORT_INTEGRATION.md
- tests/test_sector_index_export.py
- tests/test_sector_index_snapshot.py
- .github/workflows/sector-index-export-integration.yml

Implemented in Site:

- sector_index_service/adapters/export_contract_adapter.py
- tests/test_sector_index_export_contract_adapter.py
- .github/workflows/sector-index-export-adapter.yml

The source export uses gzip CSV and JSON without adding a Parquet dependency. The adapter checks manifest version, checksums, file/path safety, required columns, record counts, date/number/ID rules, share basis and as-of share semantics. Staging uses a new explicit path, source-evidence tables, unique constraints, and a final SQLite integrity check. Existing staging targets are never replaced.

### Precision and units limitation

The holder repository's utils.numbers.db_num() converts non-integral Decimal values to Python float before SQLite persistence. The exporter preserves the stored value and adds no further rounding, but cannot reconstruct upstream precision already lost. Currency is not independently verified by this source contract. Manifest unit_verification_status is unverified; Site staging records price_currency_verified=false.

## 8. Data status matrix

| Area | Current evidence status | What remains |
|---|---|---|
| Historical price coverage | Prior report only: 161,459 trading_days rows | Fresh live dates, distinct instrument coverage, holes and no-trade/suspension reconciliation |
| Issued-share observations | Source table and basis semantics verified from code; live counts unavailable | Fresh observed/bracketed/unavailable counts, age distribution and missing-as-of register |
| Historical sector membership | No effective-dated source export supplied | Official effective dates and source evidence |
| Corporate actions | Raw/derived/price-adjustment distinctions verified in code | Production verification-state counts and instrument/date evidence |
| Dividends | CODAL notice-discovery implementation verified in code | Complete verified DPS + Ex-date + effective-date coverage; legacy attachment formats and pagination limitations |
| Official benchmarks | Site documentation describes sources/importer | Archived official series and full methodology alignment |
| Currency and native price-unit certification | Unverified in the new contract | Explicit authoritative unit/currency confirmation |

Total Return remains blocked while verified cash-dividend events are missing. Phase 4 remains methodology-gated; synthetic behavioral tests do not establish numerical parity with official history.

## 9. Test evidence

### Source repository — tsetmc_holders

Latest completed CI on the current feature branch:

- Run [48383274388](https://github.com/ITMAhDIK/tsetmc_holders/actions/runs/48383274388), commit `3684e5d31ddf62b60909265dd18e2544d7154879`: **10 focused snapshot/export tests passed**; **500 full project tests passed**.
- The focused set covers WAL-scoped snapshot behavior, read-only source access, preservation of the main database and WAL byte hashes, sidecar-size preservation, source-lineage metadata, manifest/checksum export, source row-basis preservation, safe no-overwrite publication and related guards.
- The test uses a small synthetic SQLite fixture. It is not a production database audit.

Intermediate failed CI attempts during development exposed and corrected:
1. A shares date predicate incorrectly qualified the alias twice (s.s.date).
2. The synthetic source fixture did not explicitly set the expected SQLite user_version.
3. A previous immutable=1 journal-mode probe did not expose the persistent WAL state as expected; that probe was removed.
4. The snapshot rejection test expected an outdated error message after the implementation changed to refuse missing/unreadable WAL/SHM sidecars before opening SQLite.
5. A test compared snapshot size to only the SQLite main file and ignored the fixture's separate WAL bytes; that size comparison was replaced with source/WAL content-hash checks.

The final successful run is after those corrections. The snapshot helper requires readable pre-existing WAL and SHM sidecars, opens the source with SQLite mode=ro and query_only, verifies journal mode, pins a read transaction, checks elapsed-read and WAL-growth limits, preserves source lineage in the scoped snapshot, and creates a new destination only. The fixture verifies that the source main DB and WAL hashes do not change, and that source sidecar sizes remain unchanged. This fixture result is not evidence about the production server.
### Site repository — tsetmc_site

Latest completed export-contract adapter CI:

- Run [48383299203](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48383299203), commit `70221257973f778277d42967991b5099a822d477`: **6 export-contract tests passed** and **24 existing sector-index engine tests passed**.
- The workflow compiles the adapter, validates and stages a synthetic bundle, requires scoped-snapshot origin lineage, checks duplicate-key rejection and no-overwrite publication, and loads staged inputs through the existing SQLite read adapter.
- The current `own_index` branch head is ahead of this test commit due to documentation-only updates; no later executable adapter/test change is present after the passing run.

Existing Phase 0–5 and Phase 4 regression workflows on `own_index` also passed on earlier commits (including Phase 0–5 run [48377791757](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48377791757) and Phase 4 run [48377791781](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48377791781)). Those are code/fixture regression results, not proof of live source coverage or benchmark methodology alignment.

### Designated workbook workflows

The first Site adapter commit in this task, `9498e39e2a118a45d35eff2287179fbeca2e5745`, changed a file under `sector_index_service/**`. The broad existing push-path rules therefore automatically triggered the two designated-data workflows below. I did not manually dispatch them:

- 48-designated-workbook integration: [48377791889](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48377791889), completed successfully. This workflow uses 48 designated workbooks.
- Full 249-workbook / scale / security / UI validation: [48377791811](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48377791811), status last checked: pending.
- A separate earlier 249-workbook run on commit `11d153b4e0565dca9fbec6319218eb073ce179`: [48369986494](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48369986494), completed successfully; it predates the adapter commit listed above and is not attributed to this integration.

The 48-file workflow is not the user's designated 47-file test set and is **not** counted as a verification result for this integration. The two 249-workbook runs are likewise not counted as production database coverage; one completed successfully and another remains in progress at the last check. This was an unintended CI side effect and did not comply with the selected-47-only testing constraint. The available GitHub connection in this session did not provide a cancel-run action, so already queued/running jobs could not be cancelled from here.

The six heavy push/PR workflows now explicitly exclude changes to `sector_index_service/adapters/export_contract_adapter.py` and its focused test from their broad adapter-path triggers. This prevents future adapter-only edits from automatically launching the designated-data jobs; it does not retroactively cancel existing runs.

All integration-specific CI evidence in this section is VERIFIED FROM FIXTURE or VERIFIED FROM REPOSITORY TESTS. None of it is VERIFIED LIVE production coverage.

## 10. Safety and operational outcome

- Source production DB writes: none.
- Operational Site Sidecar writes: none.
- Migrations run on source DB: none.
- Deployment or merge: none.
- Production index publication: none.
- Full historical collection or live provider requests: none.
- Scoped snapshot utility: implemented; not run against Production.
- Export: synthetic SQLite fixtures only; no production export generated.
- Site import: synthetic staging DB only; no operational Sidecar import.

The snapshot helper uses a read-only WAL-mode source connection and a bounded read transaction to copy only the relevant tables/rows, monitors elapsed read time and WAL growth, checks destination space, and writes a new scoped snapshot. It has not been invoked against the live host.

## 11. Required next gated tasks

1. Live runtime audit: use the authorized operator/Muse host session to confirm active source and Sidecar paths, actual bind mounts, database_list, WAL/SHM sizes, current load, disk space and inodes.
2. Universe reconciliation: create a scoped snapshot only after the operator approves the host/load/WAL/time limits; recompute actual counts and produce the ID-level unresolved classification register.
3. Price and shares coverage: report date ranges, unique instrument counts, missing price rows and observed/bracketed/unavailable share counts; compute as-of ages.
4. Historical membership: acquire official effective-dated classification evidence; do not infer dates from current metadata.
5. Corporate actions and dividends: acquire/verify source documents, old/new shares, adjustment factors, Ex-date and cash-per-share events. Keep raw evidence separate until certified.
6. Benchmark: archive exact official TSETMC benchmark codes, history, constituent membership and methodology, then complete Phase 4 alignment.
7. Separate production approval: only after the above evidence and restore/rollback review may any future process write to index storage. This task does not authorize that step.

**Overall acceptance:** not complete. The code-level, synthetic, read-only integration foundation is implemented; fresh live-source verification and the data requirements needed for certified historical indices remain blocked.


## 12. Follow-up repository remediation checkpoint (2026-12-09)

The audit was extended after the earlier report:

- The exact authorized workbook set is now 47 files; Phase 0 TSV and Phase 1–3 JSON manifest are aligned. Prior 48-file figures are historical only.
- The 249-workbook/full-dataset workflows are now manual-dispatch only. No full-dataset run is authorized by this task.
- A read-only runtime DB identity script, isolated staging CLI, per-group staging readiness report and readiness JSON schema were added on Site `own_index`.
- Source audit now includes full eligible-instrument price registers, current group counts, unresolved and conflicting classification IDs, share-count evidence/basis, price-date share joins, corporate-action source/verification counts and dividend-notice field coverage. JSON and Markdown outputs are non-overwriting.
- Site index HTTP GET was changed to SQLite `mode=ro` + `query_only=ON` and fails closed when the read model is absent. It does not run the generic Sidecar schema initializer.
- Price Return and Total Return gates are now independent. Price-only calculations may proceed provisionally; TR remains blocked unless complete dividend coverage is explicitly certified and each evidence row has a valid authoritative effective/Ex-date, positive amount and verified status.
- Backfill readiness gates are included in input fingerprints. Adding TR after a price-only checkpoint requires a full-origin rebuild.
- Benchmark candidate validation is offline-only, records source/raw-file hashes and retrieval time, rejects Fundai-calculated references and always keeps publication blocked pending independent official-code/methodology review.

**Current CI state:** a Provider audit CLI test mismatch and one Site fixture assertion were found in the first CI pass and corrected. The latest changes still require fresh reruns. No production DB/Sidecar has been read or modified; no scoped production snapshot or live export has been generated.
