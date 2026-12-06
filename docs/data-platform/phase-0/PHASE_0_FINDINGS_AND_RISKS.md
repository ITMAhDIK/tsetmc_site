# Phase 0 — Consolidated Findings and Risks

**Repository:** `ITMAhDIK/tsetmc_site`  
**Branch:** `Data_Pipeline`  
**Audit date:** 2026-12-06  
**Overall status:** `BLOCKED`

## 1. Findings register

| ID | Severity | Finding | Evidence | Impact | Resolution | Target |
|---|---|---|---|---|---|---|
| F0-001 | HIGH | Live market source and Sidecar were not accessible for audit | External `MARKET_SOURCE_DB_PATH`; no DB file in 422-entry tree | Actual schemas, row counts, history, freshness and quality unknown | Obtain approved read-only snapshot and run bounded inventory/profiling | Phase 0 gate |
| F0-002 | HIGH | PostgreSQL runtime databases were not accessible | Six dedicated service DB URLs in Compose/env examples; no DB sessions | Table sizes, roles, grants, health and actual backup status unknown | Obtain read-only catalog access for each service DB | Phase 0 gate |
| F0-003 | MEDIUM | Python test workflow does not run on push to `Data_Pipeline` | `.github/workflows/python-tests.yml` push branches are `main` and `refactor/architecture-stabilization-phase0` | Direct commits to target branch have no automatic push test baseline | Add `Data_Pipeline` to push branch filter or require explicit PR/test dispatch; only after approval | Phase 0 verification |
| F0-004 | MEDIUM | No GitHub Actions run exists for starting HEAD | Actions runs query for branch `Data_Pipeline` returned zero; commit workflow runs for `f50753476c89591b9aeb0dddd8a396fdb242a47c` returned empty | No CI evidence for this branch snapshot | Run a supported test workflow on this branch and record result | Phase 0 verification |
| F0-005 | MEDIUM | Master-plan Phase 0 deliverables differ from supplied execution prompt | Master plan lists `00_CURRENT_STATE_AUDIT.md` through `06_TARGET_GAPS_AND_RISKS.md`; supplied spec requests eight files in `phase-0/` | Risk of incompatible audit artifact expectations | Keep requested eight files; map them to master-plan outputs and request owner acceptance | Phase 0 documentation |
| F0-006 | MEDIUM | Backup evidence does not cover every durable store in tracked repo | Backup scripts for SaaS, Commerce, Analytics; no dedicated Identity/CRM/Notification or Market source backup script found | Recovery readiness cannot be established | Service owners provide host-level backup and restore evidence; do not alter production backup config in Phase 0 | Phase 0 / Phase 12 |
| F0-007 | MEDIUM | Source fingerprint is file size + integer mtime | `server.py`, `market_data_service/repository.py` | Not a durable content identity; same-size/same-mtime changes could evade the check | Design content-addressed source version separately from cheap freshness probe | Phase 1/2 |
| F0-008 | MEDIUM | Static sector registry is not a historical membership dataset | 724 records, 47 top-level codes, 105 subgroup codes, generated 2026-11-24 | Cannot prove past group membership or current active universe | Define point-in-time sector membership source and update contract | Phase 1/2 |
| F0-009 | MEDIUM | Dashboard sector presentation mapping is empty | `categories=[]`, empty group/subsector maps | No populated presentation taxonomy from this artifact | Define reviewed mapping owner; preserve official codes as calculation keys | Phase 1 |
| F0-010 | LOW | Sector registry/category JSON duplicated in `data/` and `docs/data/` | Matching Git blob SHAs | Future edits may drift or confuse canonical source | Declare canonical path and generated copy policy | Phase 1 |
| F0-011 | MEDIUM | Durable user state is colocated in rebuildable Sidecar DB | `watchlist` and `saved_filters` are written by site endpoints and lack user/tenant key | Rebuild/replacement policy could accidentally destroy durable state; they are global today | Preserve current semantics; separate/migrate only with approved ownership and migration plan | Phase 1/9 |
| F0-012 | MEDIUM | No general Data Platform source registry, raw archive, durable DAG/job state or release publisher was found | Target plan vs current branch tree | New pipeline capabilities are not ready to process/publish versioned datasets end-to-end | Implement only in the ordered future phases after contracts | Phases 1–7 |
| F0-013 | MEDIUM | Current API contract doc is explicitly tied to a baseline commit on `main` | `docs/architecture/API_CONTRACT.md` header | It may not describe current branch routes or auth behavior | Reconcile/update as a separate documented contract task; do not use as proof of Data_Pipeline runtime | Phase 1 |
| F0-014 | HIGH | Ownership data quality and historical continuity are unmeasured | Resolver and Sidecar schemas exist, but no source DB available | Investor Network, Portfolio and ownership analytics could consume incomplete/unresolved history | Profile by instrument/date/ID scheme on a protected snapshot; publish aggregate metrics only | Phase 0 gate |

## 2. Highest-priority blockers

### B0-01 — No live database evidence

Cannot establish dataset completeness, date coverage, actual instrument universe, referential integrity, table sizes or freshness. Repository source inspection is not a substitute for live catalog/data profiling.

### B0-02 — No test execution evidence

The local Git clone attempt failed because the execution environment could not resolve `github.com`; the target branch has no Actions run at the starting HEAD. No pytest suite was run. Existing workflow commands were inspected but not executed.

### B0-03 — Recovery evidence incomplete

The repository has detailed backup/restore evidence for selected PostgreSQL stores, but not all service-owned DBs or the external market source/Sidecar durable state. The production host may have external backup tooling, but this was not verifiable.

### B0-04 — Phase 0 artifact contract reconciliation

The master plan and supplied Phase 0 prompt have different deliverable names/locations. This report keeps the supplied eight requested deliverables and records the mapping; owner acceptance is still required.

## 3. Architecture / ownership risks

1. Do not move source holdings tables into a central shared PostgreSQL database.
2. Do not create a second source of truth for instrument, shareholder, identity, payment or user data.
3. Preserve identity key `(id_scheme, shareholder_id)`; do not collapse identities by display name.
4. Treat Sidecar projections as rebuildable but preserve `watchlist` and `saved_filters` as durable state under current documented semantics.
5. Do not treat the static 724-instrument registry as a live universe or historical membership timeline.
6. Do not treat the current market refresh process lock as a durable job queue, checkpoint or replay mechanism.
7. Do not add Kafka, Redis, Kubernetes, Polars, PyArrow or object storage without workload evidence and an ADR.

## 4. Technical debt / dependencies

- Market source collection and source DB are external to this repository; a source-owner interface is needed.
- Sidecar full refresh currently rebuilds large materialized tables; runtime memory/duration and safe publication behavior need measurement.
- Data Platform needs a source registry, raw archive, versioned schemas, lineage, durable jobs, incremental dependency graph and atomic release publisher in later phases.
- Service DB backup/restore coverage needs owner sign-off.
- CI branch filters and test evidence must be fixed/established before claiming a tested baseline.
- Point-in-time instrument/sector membership and corporate-action coverage need explicit contracts.

## 5. Recommended resolution order

1. Obtain approved read-only copies/credentials for Market source, Sidecar and each PostgreSQL service DB; identify service owners.
2. Run bounded catalog inventory and aggregate profiling; no production writes.
3. Obtain backup catalog and isolated restore evidence for every durable store.
4. Reconcile Phase 0 artifact mapping and API contract provenance with the owner.
5. Ensure a relevant test workflow runs for `Data_Pipeline`; execute targeted suites and then the full approved baseline.
6. Complete eight deliverables with measured live results; update status only after acceptance gate review.
7. Only then authorize Phase 1 data contracts.

## 6. Explicitly not done

- No production database was connected, modified or migrated.
- No data backfill, rebuild, delete or deployment was performed.
- No branch switch, branch creation, cherry-pick, merge, PR or force-push was performed.
- No Phase 1+ implementation was started.
- No live data counts or historical coverage were invented.
