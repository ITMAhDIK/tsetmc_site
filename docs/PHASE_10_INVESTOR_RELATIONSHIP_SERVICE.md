# Phase 10 — Investor Relationship Service

## Purpose

Investor Relationship is an independent market-intelligence capability. It
builds an undirected, sparse graph of investors whose disclosed ownership
changes co-occur in the same instrument or official industry group. It is not
part of Portfolio or Ownership and does not write to the source market database
or the Ownership Sidecar.

## Data contract and limits

The TSETMC pipeline exposes dated disclosed-holder observations, not a complete
transaction ledger. The service models **inferred ownership-change episodes**,
never confirmed exchange executions.

Eligible events must have change_type equal to increase or decrease,
change_calculation_status equal to consecutive_observations, valid previous
and current observation dates, non-zero direction-consistent shares_change,
data_available equal to 1, no corporate action/anomaly flags, and a trusted
canonical identity (verified_same_source_row or inferred_exact_match)
resolving to stable share_id or holder_id.

First observations, unknown changes, changes spanning missing observations,
corporate actions, anomalies, unlinked ondate_share_id rows, and removals from
the disclosed-holder list are not treated as purchases or sales. Names are
display-only and never prove identity.

The service uses source shareholder_id_xref on each instrument to map source
IDs to a stable canonical key. It refuses to infer cross-company identity from
an unlinked, date-scoped ID.

## Scoring model (v1)

| Evidence | Increase / increase | Decrease / decrease | Opposite directions |
|---|---:|---:|---:|
| Same instrument | +1.00 | +0.60 | -0.35 |
| Same official sector, different instruments | +0.20 | +0.12 | -0.08 |

The amount of the ownership change is not a weight in v1. This avoids making
large disclosed holders dominate the network simply because of absolute size.

Each contribution is multiplied by temporal proximity
exp(-distance_days / 15), recency decay 2 ** (-age_days / 90), identity
confidence and observation-gap quality.

Adjacent same-direction observations for the same investor/instrument are
merged into one episode when the gap is at most five calendar days. Each
separate episode can add new evidence. Same-instrument evidence is not counted
again as same-sector evidence.

Raw affinity is unbounded. The display score is 100 * (1 - exp(-raw / 3)),
bounded to 0–100. The API also returns evidence confidence, identity
confidence, positive/opposing evidence and evidence counts. Confidence is not
a probability that investors are friends or coordinate.

Candidate expansion is bounded per event (defaults: 1,000 same-instrument and
20 same-sector candidates) to prevent dense sector buckets from producing
quadratic explosions. Dense candidate windows are sampled deterministically
across the time-sorted window. The caps are configurable and must be monitored
against production universe size; a dense bucket may not compare every
possible pair.

## Persistence and ownership

- Source of truth: existing TSETMC holdings SQLite.
- Read projection input: Ownership refresh-worker-owned site_holder_history
  Sidecar plus source identity xref and shareholder registry.
- New durable business records: none.
- Output: rebuildable SQLite graph snapshot owned exclusively by the
  Investor Relationship worker.
- API: read-only access to the graph snapshot.
- Refresh: rebuild when the completed Sidecar last_refresh marker changes;
  publish by atomic file replacement so readers never see a partial graph.
- No Portfolio, Ownership, Identity, Commerce or SaaS database is written.

## HTTP contract

| Method | Route | Purpose |
|---|---|---|
| GET | /api/v1/investor-relationships/summary | Snapshot counts, freshness and methodology |
| GET | /api/v1/investor-relationships/search?q=... | Search graph nodes by name or stable ID |
| GET | /api/v1/investor-relationships/{id_scheme}/{shareholder_id} | Investor profile and ranked neighbors |
| GET | /healthz | Process health |
| GET | /readyz | Published graph readiness |

Only share_id and holder_id are accepted in the cross-company route.
ondate_share_id is not accepted as a global identity.

## Runtime

- Image: Dockerfile.investor-relationships
- Worker: python -m investor_relationship_service.worker
- API: uvicorn investor_relationship_service.api:app
- Worker opens market input stores using SQLite read-only mode and
  query_only=ON; it writes only its own investor_relationship_data volume.
- API mounts the relationship volume read-only.
- Caddy routes /api/v1/investor-relationships/* to the independent API.

The worker defaults to a 15-minute polling interval, a 30-day proximity
window, a 15-day temporal decay constant, a 90-day recency half-life and a
five-day episode merge gap. All are configurable through environment
variables / CLI flags.

## Validation

Automated tests cover episode consolidation, independent re-entry, same
instrument/sector evidence without double counting, weaker simultaneous sell
evidence, opposite directions, temporal proximity, recency decay, bounded
normalization/candidate expansion, exclusion of first observations/corporate
actions/anomalies/unresolved IDs, per-instrument canonical xref resolution,
atomic projection creation, SQLite integrity and API validation.

### Initial audit of the 14 supplied workbooks

The 14 workbooks contain 3,548 holder-history rows. Their Gregorian observation
dates were paired with the previous Jalali observation date by matching the
same investor's prior row. This yielded 297 candidate change observations,
consolidated into 66 independent episodes for 32 investors. With available
official sector registry entries for 12 of the 14 instruments, the prototype
produced 33 relationships, supported by 85 same-instrument and 40 same-sector
episode-pair witnesses.

No investor ID appeared in more than one of the 14 workbook files. The sample
therefore validates within-instrument and same-sector matching, but does not
validate a single investor resolved across multiple company files. The two
instruments absent from the checked sector registry cannot contribute sector
evidence until their official group mapping is supplied.
