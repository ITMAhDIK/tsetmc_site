# User Journey Intelligence — Architecture and Implementation Status

## Goal and system boundary

Product Analytics reconstructs consented user journeys chronologically, derives session and user-level behavioral features, and preserves provenance, freshness and availability for downstream product analysis.

The Analytics service and its PostgreSQL database remain independent from Identity and the other product databases. Identity is consulted through the existing authentication/principal adapter; Analytics does not add cross-database joins or foreign keys.

This document records the implemented Phases 0–6 and their accepted limitations. It is not a claim that all proposed analytics, personalization, or administrative dashboard capabilities are complete.

## Implemented pipeline

The current architecture is an asynchronous, generation-aware pipeline:

1. **Consent and event ingestion (Phases 0–2):** consented browser events enter the Analytics service through bounded ingestion contracts. Semantic identifiers and event-time metadata are used where supplied by the instrumentation contract. Server receive time and database ordering remain separate from client occurrence/sequence information.
2. **Journey reconstruction (Phase 3):** events are projected into session timelines with chronology and reconstruction status. Reconstruction is asynchronous and generation-tracked; delayed/reordered arrivals can trigger a new projection generation.
3. **Behavioral loop evidence (Phase 4):** a separate worker derives loop evidence from reconstructed timelines. The methodology/acceptance gate remains blocked; downstream consumers must preserve loop-derived features as unavailable until that gate is resolved.
4. **UX friction evidence (Phase 5):** a separate worker records friction findings with classification and provenance. The currently accepted downstream signal is limited repeated-click candidate evidence; it must not be presented as confirmed user failure.
5. **Feature Store (Phase 6):** a versioned registry and asynchronous workers publish session/scope materializations and longitudinal user rollups. Session contributions are replaceable and generation-aware; incremental aggregate state and reference-counted dimensions avoid rebuilding all user totals on every contribution change.

The Phase 6 Feature Store consumes Phase 3 timeline and applicable Phase 5 projections. It does not duplicate or own event ingestion, timeline reconstruction, loop detection, or friction detection.

## Phase 6 Feature Store components

- `analytics_service/feature_store/registry.py`: versioned feature definitions and explicit availability policies.
- `analytics_service/feature_store/calculator.py`: session and semantic-scope calculations.
- `analytics_service/feature_store/worker.py`: durable session job processing, source-generation validation, leases and transactional publication.
- `analytics_service/feature_store/user_rollups.py`: session contribution upsert, generation-aware user jobs and user rollup publication.
- `analytics_service/feature_store/api.py`: self-scoped feature definition, user rollup and session feature reads.
- `analytics_service/retention_worker.py` and consent lifecycle: Analytics retention and consent-aware cleanup.

### Persistence

Migrations 007–014 define the versioned feature registry, jobs, materializations, feature values, backfill checkpoints, user session contributions, user rollup jobs, incremental aggregate state, dimension reference counts and trigger/generation corrections. The canonical table inventory and lifecycle are in `docs/analytics/PHASE_6_DATA_MODEL.md`.

### Generation and recovery guarantees

- Session jobs are keyed to source timeline/friction generations and are not allowed to publish when their source generation has changed.
- Workers claim jobs with database leases, renew leases, and reject publication after lease loss.
- Publication and job completion are transactional.
- User rollups wait for matching current-generation session contributions and for pending reconstruction to finish.
- Contribution replacement/deletion updates aggregate totals and dimension reference counts; maximum source generations are reconciled correctly.
- Late-arrival reconstruction invalidates downstream user freshness and triggers a new contribution/rollup path.
- Bounded backfill uses durable cursor checkpoints, cancellation and resume.

## Data quality, availability and privacy semantics

- Feature values carry definition and algorithm versions, source generations, source schema versions, quality, observation window and publication/freshness metadata.
- Unavailable, incomplete, ambiguous or stale values remain explicit; they are not silently converted to zero.
- Product Analytics consent is required. Withdrawal removes user-level derived materializations, contributions and jobs through the Analytics lifecycle.
- User reads are self-scoped through the authenticated Identity principal. The user-level Feature Store endpoint does not accept arbitrary user IDs.
- The internal Feature Store metrics endpoint is bearer-token protected and aggregate-only.
- The broader Analytics admin API has separate permission, superadmin and recent privileged-MFA checks for privileged user inspection; those routes are not the Phase 6 Feature Store API.
- Do not infer a production privacy/retention guarantee beyond the configured Analytics lifecycle and documented tests.

## Accepted limitations and upstream dependencies

1. **User-level historical point-in-time:** not implemented. The user endpoint returns the current consented-lifetime rollup. Session-level point-in-time reads are separate and use both `as_of` and `known_at`.
2. **Phase 4 loop-derived features:** unavailable while the upstream methodology/acceptance gate is blocked. Phase 6 must preserve unavailable status rather than invent loop counts.
3. **Phase 5 friction:** the user rollup currently includes limited repeated-click candidate evidence, not a confirmed failure classification. It is unavailable when required session-level coverage is incomplete.
4. **Active duration:** producer-dependent active-time measures remain unavailable or partial where reliable telemetry coverage is missing. Wall-clock elapsed time is not a substitute for active time.
5. **Performance evidence:** the completed 100/1k/10k/100k PostgreSQL matrix measures the user-rollup stage over pre-seeded synthetic session contributions. It is not an end-to-end raw-event-to-feature benchmark and does not establish production capacity.
6. **Production monitoring:** Prometheus configuration and rules pass CI validation, but live production scraping and alert delivery have not been exercised.

## Current API surface

The Phase 6 Feature Store API is mounted under `/analytics/features`:

- `GET /definitions`: feature definition metadata.
- `GET /me`: current self-scoped user rollup.
- `GET /me/sessions/{session_id}`: self-scoped session materialization or ephemeral session point-in-time view.

There is no user-level historical PIT endpoint and no administrative Feature Store inspection/backfill HTTP API in this scope. See `docs/analytics/PHASE_6_API_CONTRACT.md`.

## Roadmap boundary

### Phase 6 — accepted with limitations

Phase 6 is technically accepted for downstream UI work that respects feature availability, provenance, freshness and the Phase 4/5 restrictions. This is not production deployment sign-off.

### Phase 7 — Admin Analytics Dashboard (implementation in progress)

Phase 7 is a read-only aggregate presentation/aggregation layer. It consumes current, published, fresh Phase 6 Feature Store materializations and existing Feature Store job-health state. It does not create a duplicate ingestion pipeline, reconstruction engine, friction/loop detector, or Feature Store.

The current implementation adds admin dashboard endpoints under `/analytics/admin/dashboard/*` and connects the existing Product Analytics tab in `docs/saas/admin.html` to those endpoints. Dashboard authorization is enforced server-side through Identity introspection, `analytics.read`, an admin/superadmin role, and recent privileged MFA. Dashboard reads and denied/suppressed access attempts use the existing append-only Analytics audit log.

Behavioral aggregates require at least five distinct users. Complementary suppression and a serialized 24-hour overlapping-window guard protect against straightforward differencing. The dashboard does not expose individual user timelines, session identifiers, raw events or payloads.

Accepted Phase 6 limitations remain authoritative: user rollups are lifetime-scoped and are not used as historical date-filtered metrics; Phase 4 loop measures and active duration remain unavailable; Phase 5 repeated-click evidence remains candidate-only. Phase 7 must preserve these states rather than fill them with zeros or inferred values.

Implementation and acceptance evidence is tracked in `docs/analytics/PHASE_7_*.md`. Phase 7 is not marked accepted until API, PostgreSQL, security/privacy, browser/end-to-end and performance gates have actual passing evidence.

### Explicitly out of scope here

Personalization profiles, automatic UI adaptation, financial/market analytics, portfolio/ownership/investor-network features, sector indices, screener and payment workflows are not part of this User Journey Intelligence implementation contract.


## Phase 7 implementation status — in progress

Phase 7 now has an initial read-only Admin Analytics Dashboard implementation. It consumes current-generation Phase 6 Feature Store materializations and does not add a new event-ingestion, timeline, loop-detection, friction-detection or user-feature pipeline.

The Analytics API exposes aggregate-only sections for overview, engagement, semantic feature/surface views, navigation, Phase 5 candidate friction, data quality and metric metadata. Each route independently checks the Identity principal, `admin`/`superadmin` role, `analytics.read` permission and recent MFA (15-minute policy). Access, denial and suppression decisions are written to the existing append-only Analytics audit log.

Privacy controls include server-side k=5 distinct-user suppression, complementary suppression, and a global 24-hour overlapping-reporting-window guard. Only supported UTC reporting presets are enabled. Individual timelines, raw events, user/session identifiers and exports are not exposed.

Migration 015 adds a safe preflight for duplicate current session materializations, a partial unique index on the current session/scope/entity/computation-version invariant, and partial reporting-window indexes. Dashboard reads filter to the current Feature Store computation version. Request-local PostgreSQL settings bound query memory and disable per-query parallel workers.

A real Chromium dashboard smoke test verifies six panels, shared reporting periods, suppressed/unavailable states, denied API responses, privacy-safe rendering and a 390x844 viewport using mocked aggregate APIs. Full browser end-to-end from actual consent/event ingestion through the rendered dashboard, deployed Identity/MFA integration, broader privacy/query-composition review and concurrent dashboard load testing remain required. Phase 7 is not accepted yet.
