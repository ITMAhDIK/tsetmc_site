# Phase 6 — Feature Store API Contract

## Route mounting

The Analytics application mounts the Feature Store router under `/analytics`; the Feature Store router itself uses the `/features` prefix. The paths below are therefore rooted at `/analytics/features`.

## Endpoints

### Feature definitions

`GET /analytics/features/definitions`

Returns the central versioned feature definitions and their metadata. This is public metadata and does not return user materialization data.

### Current user-level rollup

`GET /analytics/features/me`

Returns the authenticated principal's current user-scope Feature Store materialization, if the principal has active Product Analytics consent and a published materialization exists.

The response includes:

- `entity_scope` and the principal's entity identifier;
- observation window start/end;
- knowledge cutoff;
- computation and materialization versions;
- source generations and source schema versions;
- data-quality and freshness status;
- computed/published timestamps;
- feature key, definition/algorithm versions, value/type, availability/reason, quality, source-generation references and definition metadata.

The endpoint does not accept an arbitrary `user_id`. If consent or a published user materialization is absent, it returns 404. If the current rollup is stale or a newer requested generation is pending, feature values are returned as null with stale availability/reason metadata rather than exposing stale values as current.

**Point-in-time limitation:** this endpoint returns the current consented-lifetime rollup. It does not accept user-level `as_of`/`known_at` and does not provide historical user snapshots.

### Own session materialization and session point-in-time view

`GET /analytics/features/me/sessions/{session_id}`

Returns only the authenticated principal's own session Feature Store data. A session belonging to another principal is not disclosed and returns 404.

Optional query parameters:

- `as_of`: timezone-aware timestamp;
- `known_at`: timezone-aware timestamp.

The parameters must be supplied together. Supplying only one, or a naive timestamp, returns 422.

When both are supplied, the endpoint computes an ephemeral session point-in-time view from the bounded Phase 3 timeline projection. Events after `as_of` are excluded; events received after `known_at` are excluded. The timeline read is bounded at 100,000 rows; exceeding the bound returns 413. The result is not persisted as a historical user materialization.

Without the pair, the endpoint returns the latest eligible stored session materialization. Missing session/materialization data returns 404. Stale source generations are reported as stale and values are not represented as current.

## Authentication, authorization and data boundaries

- User-scope endpoints use the existing Analytics `current_user` dependency, which resolves the authenticated Identity principal through the Analytics identity adapter.
- The user and session read paths are self-scoped; callers cannot select another user through a query parameter.
- Product Analytics consent is required for materialized user/session reads.
- Feature definitions contain metadata only.
- Analytics and Identity remain separate databases; the API does not introduce cross-database joins.

## Related operational endpoint

`GET /analytics/internal/metrics` is an internal, non-OpenAPI endpoint protected by a dedicated `ANALYTICS_METRICS_TOKEN` bearer credential. It exports aggregate worker/backlog/staleness gauges only; it does not expose user or session identifiers. It is an operational metrics endpoint, not a user-facing Feature Store API.

## Not exposed by the Phase 6 Feature Store API

- User-level historical `as_of`/`known_at` snapshots.
- User history listing or arbitrary user lookup.
- Administrative Feature Store materialization inspection.
- A public backfill management API. Backfill is operated through the bounded CLI/worker path, not an exposed HTTP endpoint.
- An API that treats Phase 5 repeated-click candidates as confirmed user failures.

The separate Analytics admin APIs for aggregate product analytics and privileged user inspection are not Feature Store materialization endpoints and retain their own authorization/audit requirements.

## Error and availability semantics

- 404: unknown/not-owned session, consent unavailable, or requested materialization unavailable.
- 413: session point-in-time timeline exceeds the 100,000-row bound.
- 422: `as_of` and `known_at` are not supplied together or timestamps are not timezone-aware.
- Feature-level unavailability is represented in the response with explicit `availability_status`, `reason_code`, quality and source-generation metadata. A missing/unavailable feature is not converted to zero.
