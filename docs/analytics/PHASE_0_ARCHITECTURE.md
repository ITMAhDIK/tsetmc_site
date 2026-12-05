# Phase 0 — Target Analytics Architecture

## Principles

Preserve the existing independent Analytics API and dedicated PostgreSQL DB. Keep ingestion fast and independent from journey mining. Identity remains authoritative. Browser instrumentation is semantic and allow-listed. Raw events are append-oriented; derived data is versioned and rebuildable. Reporting is bounded and paginated. Analytics failure must not block authentication, market browsing or financial calculations.

## Layers

| Layer | Responsibility; input → output | Owner | Failure/recovery |
|---|---|---|---|
| Browser SDK | consent + semantic UI → bounded event batches | Analytics client contract | disable on error; bounded queue |
| Consent manager | user decision/version → state + history | Analytics | default deny; stale version requires fresh opt-in |
| Ingestion API | authenticated batch → accepted/rejected result | Analytics API | validate, rate/body limits; no heavy processing |
| Identity adapter | session token → verified principal | Identity / Analytics adapter | timeout and fail closed |
| Event validation | envelope + metadata → normalized event | Analytics | reject unsupported schema |
| Raw event store | validated event → append row | Analytics DB | transactional batch insert/idempotency |
| Session builder | ordered events → behavioral sessions | Analytics worker | idempotent replay/checkpoint |
| Navigation builder | page/tab/panel → navigation records | Analytics worker | rebuild from raw events |
| Journey reconstruction | session/navigation events → timelines/sequences | Analytics worker | async bounded jobs |
| Behavioral intelligence | journeys → loop/friction candidates | Analytics worker | versioned rules |
| Feature store | derived features → versioned feature rows | Analytics DB | recompute by definition version |
| Aggregation workers | events/features → cohort-safe metrics | Analytics worker | bounded retries/dead-letter |
| Reporting API | projections → paginated response | Analytics API | auth, range and query limits |
| Admin UI | API → dashboards/timelines | Frontend | feature flag; no DB access |
| Personalization | approved features → reversible UI hints | separate consumer | read-only, opt-in, kill switch |
| Security/audit | actor/action → audit evidence | Identity + Analytics | privileged operations fail closed |
| Monitoring/retention | metrics/backups/purge → health/lifecycle | Analytics operations | alerts and restore rehearsal |

## Architecture diagram

```
flowchart TB
 subgraph Client
  CMP[Consent UI] --> SDK[Browser SDK]
  UI[Semantic UI IDs] --> SDK
 end
 SDK --> EDGE[Caddy Edge] --> API[Analytics Ingestion API]
 API --> IDP[Identity introspection]
 IDP --> IDB[(Identity DB)]
 API --> VALID[Validation + privacy]
 VALID --> RAW[(Raw event store)]
 API <--> CONSENT[(Consent + history)]
 RAW --> Q[Durable queue / outbox]
 Q --> SW[Session/navigation workers]
 SW --> JW[Journey reconstruction]
 JW --> FS[(Versioned feature store)]
 FS --> AGG[Aggregation workers]
 AGG --> REPORT[Reporting API]
 ADMIN[Admin UI] --> REPORT
 REPORT --> AUDIT[(Analytics audit)]
 FS -. read-only .-> PERSONAL[Personalization consumer]
 API --> ADB[(Analytics PostgreSQL)]
 SW --> ADB
 JW --> ADB
 AGG --> ADB
```

Queue/outbox, workers, feature store and Admin UI are target layers, not claims that they already exist.

## Boundaries

POST event ingestion validates and persists only; it must not wait for loop detection, timeline materialization or feature aggregation. A successful response means raw event durability only. Workers consume immutable event references/watermarks. Worker writes are idempotent by job type, source watermark and algorithm version. Reports query bounded projections. No Analytics process receives write access to Market, Ownership or Portfolio stores. Personalization cannot modify financial calculations.

## Failure and recovery

API/DB outages return controlled errors without affecting Identity. Identity outage denies Analytics auth only. Worker outage creates measurable lag and resumes from durable checkpoints. Queue saturation applies backpressure. Derived data is rebuildable from retained raw events. Deletion markers must prevent stale replay from resurrecting withdrawn data.
