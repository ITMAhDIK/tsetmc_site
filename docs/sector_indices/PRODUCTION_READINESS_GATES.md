# Sector Index Production Readiness Gates

**Status date:** 2026-12-10  
**Publication rule:** readiness is assigned per group, per series and per date range. There is no single green flag for all four series.

## 1. Allowed status values

| Status | Meaning |
|---|---|
| verified | All required input, methodology, audit and validation gates for this series/date range have passed with retained evidence. |
| provisional | A controlled calculation is possible, but one or more material production/data/methodology gates remain open. Must be labelled provisional in API/UI. |
| blocked | Required data or methodology evidence is absent or failed. Do not expose a value as a usable series. |
| unavailable | No usable series or eligible observations exist for the group/date range. |
| pending_methodology_alignment | Numerical comparison or benchmark-dependent analytics are withheld until definitions are aligned. |

Legacy status active is not an acceptance state. The read API treats historical active rows without explicit evidence as provisional.

## 2. Per-series release gates

| Gate | sector_cap_price | sector_equal_price | sector_cap_total_return | sector_equal_total_return |
|---|---|---|---|---|
| Eligible ordinary equity universe and explicit group list | Required | Required | Required | Required |
| Effective-dated historical membership | Required for verified historical performance; current snapshot permits provisional only | Same | Same | Same |
| Raw price history and valid unit | Required | Required | Required | Required |
| Point-in-time issued shares | Required: directly observed as-of each applied price date | Not an input to equal weighting | Required | Not an input to equal weighting |
| Event/divisor continuity | Required for relevant price adjustments and non-market share changes | Required for relevant price adjustments | Required | Required |
| Verified cash-dividend history | Not required | Not required | Required and complete over the period | Required and complete over the period |
| Approved dividend reinvestment convention | Not required | Not required | Required | Required |
| Official benchmark parity | Not a direct prerequisite for calculation, but required for any official parity claim | Same | Same | Same |
| Production identity and staging/API safety | Required | Required | Required | Required |
| Deployed API/UI truthful state | Required | Required | Required | Required |

A group can be Price Return provisional/verified while its Total Return remains blocked. A current-snapshot calculation is provisional even when the arithmetic tests pass.

## 3. Phase acceptance gates

### Phase 0 — data and runtime audit

Accept only when:

- The live source DB path is tied to a running collector/exporter process and actual host mount.
- The API Sidecar path is tied to the deployed API process and actual host mount.
- Any index writer/backfill process is explicitly identified; its target physical identity is compared with the API reader target.
- Schema, primary keys, unique constraints, indexes, FKs, rows, invalids, nulls, duplicate keys, date ranges, universe, classification, price/share/event/dividend coverage and data gaps are reported.
- Read-only audit preserved database device/inode, file size and appropriate before/after evidence; no write, migration, WAL checkpoint or journal-mode change was attempted.
- Current eligible ordinary equity universe and every group/instrument state are reconciled with ins_code.
- Scoped snapshot is WAL-consistent, bounded, passes snapshot integrity_check, and has retained origin lineage.
- Exact 47-workbook tests are limited to the current manifest; no 249 corpus is run without explicit owner authorization.

**Current status:** repository tools are prepared; owner-run production measurements pending.

### Phase 1 — calculation engine

Accept only when:

- Formula/unit contracts are explicit and deterministic.
- Four distinct series identifiers use approved weighting/share/return methodology.
- Base value is 1000; base date and differing history starts are explicit.
- Capital weights use correct prior-session capitalization.
- Equal weighting follows monthly rebalancing unless owner approves another schedule.
- No future shares, sample shares or current fallbacks are used as observed historical data.
- Missing/invalid prices do not silently become zero returns.
- Price and Total Return readiness gates are independent.
- Formula and edge tests pass, including event continuity, future-share rejection and missing/stale behavior.

**Current status:** engine and readiness-gate regressions passed in the exact-47 Phase 1–3 workflow (48396535206). Eleven of 20 sampled groups completed all four series; nine correctly failed closed on price gaps. This is controlled sample evidence only; production inputs, historical membership, units and methodology remain unverified.

### Phase 2 — membership and corporate events

Accept only when:

- Every membership interval has source provenance and effective-date evidence.
- Overlapping/conflicting intervals are rejected or explicitly resolved.
- New listing, removal, group transfer and all supported event categories have deterministic treatment.
- Old/new share counts, ratio, cash amount, effective date and source document are retained when applicable.
- Unverified raw actions cannot enter the verified event stream.
- Divisor continuity tests pass per supported event type.

**Current status:** models/adapters exist; actual historical membership and complete event evidence remain blocked.

### Phase 3 — historical backfill

Accept only when:

- Input fingerprints include price, shares, membership, action/dividend evidence, algorithm version and readiness gates.
- Repeated runs are idempotent.
- Restart resumes from valid checkpoint only.
- Changed historical prefix is detected.
- Rebuild is atomic for all enabled series on each date.
- Expanding Price-only history to four series requires a full-origin rebuild; no mixed partial checkpoints.
- Failed sessions do not advance checkpoints.
- Weight sums, applied dates and event transitions pass.
- Real run is staged, checkpointed, restartable and independently reconciled; synthetic 5x memory is not physical scale evidence.

**Current status:** checkpoint/backfill and workbook-adapter regressions passed in exact-47 workflow 48396535206. The run confirmed fail-closed handling and idempotent resume for nine data-blocked groups. A production-source backfill remains blocked pending live source audit, historical membership, complete dividend evidence and physical SQLite-scale validation.

### Phase 4 — official benchmark validation (mandatory)

Accept only when:

- Exact official index code, name and category are preserved.
- Raw official history and retrieval timestamp are archived with SHA-256.
- Base date/value, weighting, share basis, return convention, membership, corporate action, rebalancing, currency and price units are available.
- The comparator rejects methodology mismatch.
- Differences use common observation dates and include daily/cumulative/index-level deviations, missing dates, tolerance and root cause.
- Owner has approved the methodology alignment evidence.

Synthetic benchmark tests are not official parity.

**Current status:** pending_methodology_alignment; no archived official histories/parity proof is available to this audit.

### Phase 5 — storage/API

Accept only when:

- Index definitions use group-qualified stable IDs.
- Daily values and weights commit transactionally and idempotently.
- API reads from the intended production Sidecar.
- HTTP GET opens SQLite mode=ro and query_only=ON; it performs no schema initialization/migration or journal change.
- Missing Sector Index tables return unavailable/503, not schema creation.
- Blocked/unavailable Total Return values are not included in history, rankings, comparison or latest-value cards.
- Old unqualified active rows are never promoted to verified.
- API reader/writer physical DB identity is verified on the deployed host.

**Current status:** route-level read-only code/test added; current CI and production identity report pending.

### Phase 6 — dashboard

Accept only when:

- Persian شاخص‌ها navigation and existing site behavior remain intact.
- Every series/group shows status and date range.
- Unavailable values are not rendered as zero or placeholder data.
- Provisional current-snapshot values are explicitly labelled and not presented as official historical performance.
- Blocked Total Return and incompatible benchmark comparisons remain unavailable.
- Loading/error/empty states and mobile/browser smoke tests pass against intended deployment API.

**Current status:** status-aware UI changes implemented; current Node tests and deployed browser verification pending.

### Phase 7 — advanced analytics

Accept only when:

- Momentum/volatility/drawdown use defined exchange-observation windows and annualization.
- Breadth excludes missing/invalid returns from unchanged counts.
- Concentration uses the correct applied previous-period weights.
- Relative Strength uses compatible verified benchmark and sector series.
- Sector Rotation is unavailable if the official benchmark is unavailable or methodologically incompatible.
- Historical window completeness and data-quality status accompany rankings.
- Synthetic tests and live staged-data reconciliation pass.

**Current status:** calculations exist; official benchmark and verified histories remain blockers.

## 4. Group and date-range readiness matrix

For each group and each series, record:

- Group code/name and ins_code member list.
- Eligible constituent count; included/excluded/unresolved states and reasons.
- Membership status: verified, partially_verified, current_snapshot_only, unavailable.
- Price date coverage, instruments with data, invalid/conflicting price count, start/end dates.
- Point-in-time observed shares coverage by price date, observation basis and age distribution (min/p50/p90/max).
- Corporate-action rows grouped by source and verification; verified-action coverage.
- Dividend notices separately from verified cash-dividend events; Ex-date/DPS coverage and explicit completeness evidence.
- Missing/stale counts and reasons, without inferring calendar states from absence.
- Methodology ID, source snapshot ID/schema hash, manifest/checksum references.
- Status and exact reasons for every series.

The JSON schema is stored at docs/sector_indices/schemas/sector_index_readiness.schema.json. The read-only staging readiness tool emits per-group Price/Total Return status; it is evidence about the isolated staging import, not production.

## 5. Global publication stop conditions

Do not publish any series when:

- The live source DB or Sidecar path is ambiguous.
- Reader/writer targets cannot be proven to be the intended physical file.
- Export bundle checksum/origin/row-count validation fails.
- The staged database is not physically distinct from the operational Sidecar.
- The price field or unit is ambiguous.
- Required point-in-time shares are absent for cap series.
- The membership basis is presented as historical when only a current snapshot exists.
- Required event/dividend evidence is unverified or incomplete.
- The benchmark methodology is incompatible but the UI presents an official comparison.
- API read path has write/migration side effects.
- A test/CI pass is being substituted for any production evidence gate.

## 6. Current readiness summary (repository evidence only)

| Area | Current state |
|---|---|
| Source contract/export and scoped snapshot tools | Implemented; production source audit/export not run |
| Current exact 47 workbook scope | Exact-47 Phase 1–3 workflow 48396535206 succeeded: 47/47 structurally valid and mapped, 20 groups exercised; 11 full-series groups and 9 data-blocked groups. Controlled test only. |
| Price Return calculation | Provisional path is supported; actual instrument/group coverage not yet established |
| Cap-weighted Price Return | Blocked for groups/date ranges without complete directly observed as-of shares |
| Equal-weight Price Return | Provisional where group price history exists; historical membership and units remain unverified |
| Cap-weighted Total Return | Blocked: no complete verified dividend stream and no approved reinvestment convention |
| Equal-weight Total Return | Blocked for the same dividend/methodology reasons |
| Phase 4 official benchmark | pending_methodology_alignment |
| Production API reader/writer identity | Blocked pending host/container reports |
| Deployed dashboard | Not verified |
