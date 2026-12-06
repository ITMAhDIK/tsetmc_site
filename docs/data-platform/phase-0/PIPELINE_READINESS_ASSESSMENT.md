# Phase 0 — Pipeline Readiness Assessment

**Repository:** `ITMAhDIK/tsetmc_site`  
**Branch:** `Data_Pipeline`  
**Audit date:** 2026-12-06  
**Overall result:** `BLOCKED` for Phase 1 authorization pending live-data and runtime evidence.

## 1. Status definitions

- `IMPLEMENTED_AND_VERIFIED`: implementation and runtime/test evidence both available.
- `IMPLEMENTED_BUT_UNVERIFIED`: implementation is present but no execution/runtime proof was available.
- `PARTIALLY_IMPLEMENTED`: some parts exist; material capabilities are absent or not covered.
- `MISSING`: no implementation evidence found in inspected scope.
- `NOT_APPLICABLE`: capability is not required for this platform component.

No capability is marked `IMPLEMENTED_AND_VERIFIED` solely because source code exists.

## 2. Capability matrix

| Area | Capability | Status | Evidence | Gap / required verification |
|---|---|---|---|---|
| Ingestion | Existing TSETMC source collection | `IMPLEMENTED_BUT_UNVERIFIED` | Source SQLite is upstream-owned; site consumes it via external mount | Collector repository/runtime not included in this audit; verify source adapter behavior, reliability and update schedule |
| Ingestion | Data Platform source registry and immutable raw archive | `MISSING` | Target architecture describes registry/raw archive; no implemented Data Platform registry found in branch tree | Phase 2 after Phase 1 contracts |
| Ingestion | Source hash/content identity | `PARTIALLY_IMPLEMENTED` | Sidecar file fingerprint uses size + mtime; static sector JSON has source/generated metadata | Durable content hash, version registry and raw payload retention not verified |
| Ingestion | Retry/rate-limit/timeout/idempotent ingestion | `IMPLEMENTED_BUT_UNVERIFIED` | Existing collector/source pipeline is referenced but implementation is outside this repository | Need upstream source audit and real failure/retry evidence |
| Normalization | Market/ownership canonical semantics | `PARTIALLY_IMPLEMENTED` | Existing domain services normalize symbols/dates and preserve explicit identity schemes | Cross-domain canonical contracts and schema version policy not established |
| Normalization | Instrument identity resolution | `IMPLEMENTED_BUT_UNVERIFIED` | `ins_code` used as instrument key; static sector registry keyed by instrument code | Reconcile source, Sidecar and static registry live coverage |
| Normalization | Shareholder identity semantics | `IMPLEMENTED_BUT_UNVERIFIED` | `(id_scheme, shareholder_id)` and xref status logic in source | Live duplicate/conflict audit and owner-approved canonical contract required |
| Processing | Sidecar projection refresh | `IMPLEMENTED_BUT_UNVERIFIED` | `site_api.refresh_worker`, process lock, readiness invalidation, batch insert | No runtime duration, recovery drill or live reproducibility test |
| Processing | Incremental processing / dependency DAG | `MISSING` | Existing source fingerprint skips unchanged full refresh; no generalized dependency graph was verified | Phase 3–5 after contracts and ingestion |
| Processing | Checkpoint/resume and late-arrival replay | `PARTIALLY_IMPLEMENTED` | Worker has bounded refresh loop and process locks; no durable job checkpoint/lease/replay model found in reviewed market worker | Phase 3; do not equate lock with durable checkpoint |
| Processing | Deterministic rebuild/versioning | `PARTIALLY_IMPLEMENTED` | Sidecar version and ownership resolver schema metadata; source fingerprint | Parser/code revision, content-addressed inputs and repeatable output comparison |
| Orchestration | Worker process and singleton refresh lock | `IMPLEMENTED_BUT_UNVERIFIED` | Refresh worker CLI, process lock, Compose service | No host-level running process/lock/alert evidence |
| Orchestration | Durable job state, queue, lease, dead-letter | `MISSING` | No general-purpose durable orchestration runtime verified in inspected tree | Phase 3; architecture decision before broker adoption |
| Orchestration | Scheduling | `PARTIALLY_IMPLEMENTED` | Compose refresh interval; Analytics/Notification workers; systemd backup timers | No unified scheduler, priorities, backpressure or market-session orchestration verified |
| Storage | Domain-owned databases and read-only market source | `IMPLEMENTED_BUT_UNVERIFIED` | `DATA_OWNERSHIP.md`, production Compose and service connection code | Verify live roles, grants, mounts and runtime DB identity |
| Storage | Immutable raw object archive | `MISSING` | Target architecture only; no raw archive implementation found | Phase 2 |
| Storage | Parquet / object storage | `MISSING` | No Parquet or object-storage client/configuration found in reviewed Data Platform path | Decide only after workload/retention measurement |
| Storage | Versioned materialized output and manifest | `PARTIALLY_IMPLEMENTED` | Sidecar schema/version/readiness metadata exists | No cross-dataset release manifest or atomic current pointer verified |
| Publishing | Quality-gated atomic release | `MISSING` | Target plan describes it; no release builder/current pointer implementation found | Phase 7 |
| Publishing | Rollback to prior immutable release | `MISSING` | No release rollback mechanism verified | Phase 7 |
| Serving | Market Data API | `IMPLEMENTED_BUT_UNVERIFIED` | GET-only FastAPI routes, pagination/date filters, health/readiness | No live endpoint latency, authorization and data freshness measurement |
| Serving | Ownership API | `IMPLEMENTED_BUT_UNVERIFIED` | GET-only FastAPI routes and explicit read-only runtime | No live endpoint contract/latency/permission test |
| Serving | Portfolio/Screener APIs | `IMPLEMENTED_BUT_UNVERIFIED` | Independent API modules and Compose services | No runtime deployment or end-to-end data contract proof |
| Serving | Public/private separation | `PARTIALLY_IMPLEMENTED` | Separate market/SaaS stacks and dedicated DBs; identity/service tokens | Need endpoint-by-endpoint exposure audit and real Caddy/network verification |
| Observability | Health/readiness and logs | `PARTIALLY_IMPLEMENTED` | Health/readiness routes and container health checks | No cross-pipeline metrics, trace lineage or alert delivery proof |
| Observability | Data freshness/quality dashboards | `PARTIALLY_IMPLEMENTED` | Sidecar metadata and product Analytics infrastructure | No Data Platform operational console/metrics proven |
| Security | Secret configuration and service tokens | `IMPLEMENTED_BUT_UNVERIFIED` | Example env files use placeholders; production config checks and private service tokens exist | Actual host secret files, permissions, rotation and active secret exposure scan not verified |
| Security | Least-privilege DB boundaries | `IMPLEMENTED_BUT_UNVERIFIED` | Dedicated DB URLs, migration roles and app roles in Compose/config | Verify actual grants and DB separation on live servers |
| Recovery | PostgreSQL backup and restore | `PARTIALLY_IMPLEMENTED` | Scripts/docs for SaaS, Commerce and Analytics | Identity, CRM, Notification and Market source/Sidecar durable state evidence missing |
| Recovery | Disaster recovery / RPO-RTO | `PARTIALLY_IMPLEMENTED` | SaaS backup runbook and restore verification procedure | Actual restore drills, RPO/RTO and other service coverage unverified |

## 3. Infrastructure / technology readiness

| Technology / component | Current usage evidenced | Planned role in master plan | Readiness | Recommendation |
|---|---|---|---|---|
| Python | Core backend, workers, tests | Adapters, workers and orchestration | Implemented, runtime unverified | Retain |
| FastAPI / Uvicorn | Market Data, Ownership, Identity, Commerce, Analytics, CRM, Notification APIs | Data Platform API / read APIs | Implemented in domain services | Reuse where contracts require |
| SQLite | Market source and Sidecar | Existing domain data and bounded projections | Implemented, live health unverified | Preserve source ownership; avoid centralizing writes |
| PostgreSQL | Separate SaaS/domain service stores | Control plane and relational operational data | Implemented in deployment/schema | Preserve DB boundaries |
| Polars / PyArrow / Parquet | No evidence in reviewed tree | Large batch transforms and analytical storage | Missing / not yet justified | Do not add until benchmark and ADR |
| Docker / Compose | Separate production stacks and service Dockerfiles | Deployable API/workers | Implemented in templates; host state unverified | Reuse |
| Worker processes | Refresh, retention, SMS and notification | Processing runtime | Partially implemented | Reuse existing domain workers; add durable job semantics in later phases |
| Scheduler / queue | Compose intervals and systemd timers | Unified scheduler / job orchestration | Partial | Avoid adding broker/orchestrator before requirements |
| Object storage | No verified client/bucket configuration in inspected Data Platform path | Raw archive and published releases | Missing / unverified | Phase 2/7 decision |
| Caching | In-process overview cache and SQLite page cache | Serving cache | Partial | Keep correctness independent of cache |
| Logging | Application logs and Docker json-file rotation | Pipeline observability | Partial | Add structured job/lineage fields later |
| Metrics / Prometheus | SaaS Prometheus config exists | Pipeline metrics and alerts | Partial | Verify target scraping and alert routing |
| Tracing | No distributed trace implementation verified | Source-to-release traceability | Missing | Decide later; first add correlation/lineage contract |
| CI/CD | GitHub workflows exist | Reproducible tests/build/deploy | Partial | Include Data_Pipeline in push CI or explicitly require PR validation |
| Secrets management | Environment variables and protected host files documented | Runtime secret delivery | Partial | Verify real host file ACLs/rotation; do not commit secrets |
| Backup / restore | Encrypted backup scripts and runbook for selected DBs | Durable recovery | Partial | Complete service and source-data coverage before production gate |

## 4. Architecture alignment and conflicts

### 4.1 Modular Data Platform target vs existing extracted services

The master plan prescribes a Modular Monolith plus independently managed background workers for the new Data Platform, while `DATA_OWNERSHIP.md` describes the existing Tloomberg deployment as an incremental microservices architecture with separately deployed domain APIs.

This is not necessarily a conflict in implementation: the Data Platform can be a modular processing control plane that consumes domain-owned contracts while existing domain APIs remain independently deployed. It must be documented explicitly so the Data Platform does not create duplicate domain services or bypass ownership boundaries.

### 4.2 Phase 0 deliverable naming mismatch

The supplied Phase 0 execution specification requests eight files under `docs/data-platform/phase-0/`. The master plan's Phase 0 section lists a different seven-file set at the `docs/data-platform/` root plus an ADR/ownership migration list. This audit preserves the supplied eight-file structure and records a mapping in the completion report; no master-plan architecture decision was silently changed.

### 4.3 API contract document provenance

`docs/architecture/API_CONTRACT.md` identifies itself as a compatibility contract from a baseline commit on `main`. It is not treated as authoritative evidence for current `Data_Pipeline` behavior; current branch code and the branch-specific ownership document take precedence for this audit.

## 5. Phase 1 gate decision

`BLOCKED`

Phase 1 must not begin until:

1. Live source/Sidecar schemas, ownership and safe access path are verified.
2. Current data counts, coverage and quality are measured or explicitly scoped as unavailable with named owners.
3. PostgreSQL DB ownership/roles and backup coverage are confirmed.
4. Data Platform boundaries and canonical data contracts are reconciled with existing domain services.
5. The CI path for this branch is made testable and a relevant baseline is recorded.
6. The owner accepts the audit evidence and unresolved conditions.

The next safe action is to obtain a read-only/staging snapshot and a production configuration inventory; no schema or production changes are authorized by this report.
