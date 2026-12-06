# Phase 0 — Repository and Component Inventory

**Repository:** `ITMAhDIK/tsetmc_site`  
**Branch:** `Data_Pipeline`  
**Audit snapshot:** 2026-12-06  
**Starting HEAD:** `f50753476c89591b9aeb0dddd8a396fdb242a47c`  
**Method:** GitHub branch/tree and source inspection. No production host or database session was available.

## 1. Repository verification

- Repository identity verified through GitHub repository metadata.
- Target branch `Data_Pipeline` exists and its HEAD at audit start was `f50753476c89591b9aeb0dddd8a396fdb242a47c`.
- The repository default branch is `main`; no operation in this audit targeted it.
- Recursive tree at the starting commit: **422 entries** (359 files and 63 directories); the API reported `truncated=false`.
- No SQLite, SQLite3, `.db`, or Parquet database/data files are tracked in this tree.
- The three mandatory documents exist on this branch and were read:
  - [DATA_PIPELINE_MASTER_PLAN.md](../../../DATA_PIPELINE_MASTER_PLAN.md)
  - [AGENTS.md](../../../AGENTS.md)
  - [IMPLEMENTATION_STATUS.md](../IMPLEMENTATION_STATUS.md)

## 2. Component inventory

| Component | Location | Responsibility evidenced by implementation/docs | Current status from repository evidence | Dependencies | Data owned / accessed |
|---|---|---|---|---|---|
| Legacy Market API / composition root | `server.py`, `site_api/` | HTTP compatibility API; composes Market, Ownership, Portfolio and Analytics domain services | Implemented in source; production state not verified | Python stdlib, SQLite, local modules | Reads source holdings DB; writes Sidecar through refresh path; legacy watchlist/saved filters reside in Sidecar |
| Market Data API | `market_data_service/` | Read-only instrument reference and daily OHLCV endpoints | Implemented; deployment template present | FastAPI, SQLite source and Sidecar | Reads `companies`, `trading_days`, `site_watch`, `site_meta` |
| Ownership API | `ownership_service/` | Read-only shareholder snapshots, resolved ownership series, cross-company search and observation history | Implemented; deployment template present | FastAPI, `server.SiteApi`, `site_api.ownership_service`, SQLite | Reads shareholder source tables and Sidecar projections |
| Portfolio API | `portfolio_service/` | Portfolio/investor and historical valuation read endpoints | Source and deployment image present; live status not verified | Ownership/Market source data and Sidecar | Derived portfolio read results; source ownership and price data |
| Screener API | `screener_service/` | Independent screener HTTP capability and filtering/export | Source and deployment image present; live status not verified | Sidecar and analytics/screener domain code | Read-only market projection data |
| Refresh worker | `site_api/refresh_worker.py` | Rebuilds materialized Sidecar projections outside the HTTP listener | Implemented; production schedule/health not verified | `server.SiteApi.refresh()`, SQLite, process lock | Sole writer of rebuildable Sidecar projections |
| Identity Service | `identity_service/` | Credentials, sessions, MFA, roles and authorization | FastAPI implementation, schema and Compose migration/API definitions present | Dedicated Identity PostgreSQL; private service tokens | Identity PostgreSQL |
| Commerce Service | `commerce_service/` | Plans, subscriptions, payments, wallet and referrals | FastAPI implementation, schemas, migration/API definitions and tests present | Dedicated Commerce PostgreSQL; Identity API | Commerce PostgreSQL |
| Product Analytics Service | `analytics_service/` | Consent-aware product event collection and retention | API, schema, retention worker and tests present | Dedicated Analytics PostgreSQL; Identity API | Analytics PostgreSQL |
| CRM Service | `crm_service/` | Customer projections, lifecycle, interactions and follow-ups | API/schema/Compose/tests present | Dedicated CRM PostgreSQL; Identity API | CRM PostgreSQL |
| Notification Service | `notification_service/` | In-app notifications, preferences, delivery attempts and worker | API/schema/worker/Compose/tests present | Dedicated Notification PostgreSQL; Identity API | Notification PostgreSQL |
| SaaS Core | `saas_core/` | Remaining SaaS-owned composition and routes during service extraction | Code, schema and Compose definitions present | Dedicated SaaS PostgreSQL; Identity and Commerce APIs | SaaS PostgreSQL; not authoritative for extracted domains |
| Static sector registry | `data/`, `docs/data/` | Instrument-to-official-sector-code mapping and presentation category mapping | Versioned static artifacts committed; no refresh automation verified | TSETMC Instrument Identity source | Static JSON artifacts |
| CI | `.github/workflows/` | Python tests, security checks, Pages previews and service workflows | Workflow definitions present; no push run for the starting commit | GitHub Actions | Test artifacts/status only |
| Deployment / edge | `Dockerfile.*`, `docker-compose.*.yml`, `Caddyfile.*` | Separate Market and SaaS deployment stacks and HTTP routing | Templates present; actual production deployment not inspected | Docker/Compose, Caddy, external DBs and image registry | Deployment configuration |
| Backup operations | `scripts/*backup*`, `docs/ops/BACKUP_RESTORE.md`, `deploy/systemd/` | Encrypted PostgreSQL backup, remote verification and retention for documented services | Scripts/docs present for SaaS, Commerce and Analytics; full service coverage not established | PostgreSQL client tools, age, rclone, systemd | Backup artifacts outside repository |

## 3. Background processing and scheduling

| Process | Evidence | Behavior / limitation |
|---|---|---|
| Market initial refresh | `docker-compose.market.production.yml` service `market-initial-refresh` | One-shot refresh before dependent APIs become healthy |
| Market refresh worker | `site_api/refresh_worker.py`, Compose service `market-refresh-worker` | Default CLI interval is 10 minutes; process lock prevents concurrent worker instance; refresh has a separate Sidecar refresh lock |
| Analytics retention worker | `analytics_service/retention_worker.py`, SaaS Compose | Periodic retention worker; production cadence configured through environment |
| Identity SMS worker | `scripts/identity_sms_worker.py`, SaaS Compose | Background outbox delivery path |
| SaaS SMS worker | `scripts/saas_sms_worker.py`, SaaS Compose | Background SMS processing path |
| Notification worker | `notification_service/worker.py`, SaaS Compose | Delivery/retry/dead-letter processing |
| Offsite backup timers | `deploy/systemd/tloomberg-saas-offsite-backup*.timer` | Daily/weekly/monthly SaaS schedules documented; production installation not verified |

No Celery, Kafka, Redis queue, or general-purpose DAG orchestrator was established by the inspected Phase 0 evidence. Do not infer their absence from this limited inventory; no such dependency is visible in the reviewed Data Pipeline documents and deployment paths.

## 4. Deployment topology

- Market stack: compatibility Market API, Market Data API, Ownership API, Portfolio API, Screener API, initial refresh, recurring refresh worker and Caddy edge.
- SaaS stack: Identity, Commerce, Analytics, CRM, Notification and SaaS Core APIs; migration jobs; Analytics retention, SMS and Notification workers; Prometheus and Caddy edge.
- Market services share the upstream holdings SQLite source and Sidecar projection volume. The source is mounted read-only; the refresh worker owns projection writes.
- SaaS domain services use separate PostgreSQL database URLs, expected database names and low-privilege runtime roles in the production Compose template.
- These files prove intended deployment configuration, not that the services are currently running or that the host's runtime values match the templates.

## 5. Existing tests discovered

Relevant suites include:

- `tests/market_data/`
- `tests/architecture/test_market_data_microservice.py`
- `tests/test_ownership_service.py`
- `tests/architecture/test_ownership_microservice.py`
- `tests/test_portfolio_service.py`
- `tests/architecture/test_portfolio_microservice.py`
- `tests/architecture/test_screener_microservice.py`
- `tests/architecture/test_phase_0_1_2_integration.py`
- `tests/architecture/test_phase_1_2_3_integration.py`
- `tests/analytics_service/`
- `tests/identity/`
- `tests/commerce/`
- `tests/crm_service/`
- `tests/notification_service/`
- `tests/ops/`
- `tests/saas/`

The CI workflow contains targeted commands for these areas and a final `python -m pytest -q`. No test was executed as part of this audit session.

## 6. Important evidence limitations

1. The repository tree contains no live holdings SQLite, Sidecar SQLite, PostgreSQL dump, or Parquet data file.
2. The production source path is supplied externally through `MARKET_SOURCE_DB_PATH`; the example path is `/srv/tloomberg/source/tsetmc_holdings.sqlite`.
3. No production host, mounted volume, database credentials, or staging database was available to this audit.
4. GitHub Actions had no run associated with the starting commit and no push run for branch `Data_Pipeline`.
5. Therefore service runtime state, database row counts, table sizes, freshness, actual backup completion and live API latency remain unverified.

## 7. Evidence links

- [Data ownership contract](../../architecture/DATA_OWNERSHIP.md)
- [Market Data README](../../../market_data_service/README.md)
- [Ownership README](../../../ownership_service/README.md)
- [Market production Compose](../../../docker-compose.market.production.yml)
- [SaaS production Compose](../../../docker-compose.saas.production.yml)
- [Python test workflow](../../../.github/workflows/python-tests.yml)
- [Backup/restore runbook](../../ops/BACKUP_RESTORE.md)
