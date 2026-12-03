# Investor Network — Phase 0 Baseline

**Status:** Implemented as a repository and architecture baseline; no production activation.
**Baseline branch:** `fix/backend-stabilization`
**Baseline commit before this Phase 0 change:** `56d2332ac379e7a1e02ed1730da0cb1378f8ded2`
**Observed `main` commit:** `714ec3668e0fc2154af25c58705176c9d4df79e7`
**Branch relationship at baseline:** `fix/backend-stabilization` was 37 commits ahead and 1 commit behind `main`. The two histories were not reconciled as part of this phase.

## 1. Purpose

Freeze the current repository, service, identity, persistence and deployment boundaries before extending the investor graph. Phase 0 is not a new graph algorithm, a capital-tier classifier, a schema migration, a merge, or a production rollout.

The existing implementation is named **Investor Relationship Service**. Its current graph is a sparse, evidence-backed estimate of co-occurring disclosed ownership-change episodes. It is not a verified friendship graph, a beneficial-ownership registry, a coordination detector, or an exchange transaction tape.

## 2. Existing implementation inventory

The working branch already contains:

- `investor_relationship_service/engine.py`: event eligibility, episode consolidation, candidate generation and affinity scoring.
- `investor_relationship_service/repository.py`: read-only market input adapter and rebuildable graph snapshot writer.
- `investor_relationship_service/worker.py`: periodic rebuild worker.
- `investor_relationship_service/api.py`: read-only graph API.
- `Dockerfile.investor-relationships` and the Investor Relationship services in `docker-compose.market.production.yml`.
- Caddy routing in `Caddyfile.market`.
- Focused tests in `tests/investor_relationship_service/`.

This inventory is a baseline, not a claim that the service has passed production-scale validation on the full live market database.

## 3. Current semantics and known gaps

### Current relationship signal

The current engine consumes dated disclosed-holder history and derives eligible consecutive-observation increase/decrease episodes. It can score co-occurring episodes in the same instrument or official sector, with temporal proximity, recency, identity and source-quality weighting.

The amount of the ownership change is deliberately not a v1 score weight. The current score is an affinity/evidence ranking, not a calibrated probability.

### Explicit exclusions

The current implementation must continue to exclude or avoid interpreting as trades:

- first observations and unknown changes;
- missing-observation spans;
- corporate actions and flagged anomalies;
- unlinked date-scoped `ondate_share_id` records;
- a holder's disappearance from a disclosed-holder list;
- name-only identity matches.

Cross-company identity is restricted to stable canonical `share_id` or `holder_id` identities supported by the source identity resolver. Names are display metadata, not identity proof.

### Not implemented by this baseline

The requested three-level capital classification is **not yet implemented**. The current service does not establish that a disclosed position equals the cash originally used to purchase it. A future first classifier must explicitly define whether it ranks observed market value, cost basis, or a validated cash-flow measure.

A future model must not overwrite the current graph evidence or collapse all information into a tier label. Feature snapshots, classification runs, graph runs and model versions must be independently retained.

## 4. Data ownership and write boundaries

| Data | Authority / owner | Access in this capability |
|---|---|---|
| TSETMC holdings source SQLite | Upstream collector/pipeline | Read-only |
| Ownership Sidecar projections, including `site_holder_history` and `site_meta` | Market refresh worker | Read-only |
| Official instrument-sector registry | Reviewed repository artifact | Read-only |
| Investor Relationship graph SQLite | Investor Relationship worker | Worker writes; API reads only |
| Portfolio, Ownership, Identity, Commerce and SaaS stores | Their respective services | No writes and no direct database ownership |

The market source and Sidecar are opened with SQLite `mode=ro` and `PRAGMA query_only=ON`. The graph worker creates a temporary output in its own output directory, validates SQLite integrity, then atomically replaces only its graph snapshot. The API mounts the graph volume read-only.

No Phase 0 operation may run refresh, rebuild, VACUUM, schema migration, replacement, or write SQL against the source database or Sidecar.

## 5. Forward-compatible data preservation contract

Future phases must preserve the following logical layers separately. They may be stored in separate tables or versioned files, but must not be conflated.

1. **Source observations / provenance:** source row identifiers, original identity scheme and identifier, instrument, observation dates, values, availability, corporate-action/anomaly flags, and source refresh/fingerprint metadata.
2. **Identity evidence:** canonical identity, source identity, resolver status, evidence type, and confidence. Unresolved identities remain unresolved.
3. **Feature snapshots:** reusable investor features with feature-set version, as-of date, source refresh marker and coverage/quality fields.
4. **Model registry and runs:** model name/version, configuration, code/schema version, run timestamp, as-of date, source fingerprint and status.
5. **Classification outputs:** model-run ID, investor key, tier/label, score, threshold/rank and uncertainty/coverage. Different models own different outputs.
6. **Graph snapshots:** graph-run ID, node and edge records, edge score, confidence, evidence references, first/last evidence dates and method version.
7. **Evidence ledger:** explainable source observations supporting or opposing each edge. Do not retain only a final score.

Required invariants:

- Derived outputs are reproducible from preserved inputs and recorded versions.
- Rebuilding one model does not delete another model's outputs.
- A model's new run does not overwrite the prior run; retain history or an explicit immutable run record.
- Unknown/missing data is represented as unknown, not silently converted to zero.
- Raw market source and Ownership Sidecar remain upstream-owned and read-only.
- No social relationship, friendship, coordination or trade claim is made from co-occurrence alone.

## 6. Repository and release controls

- Work remains on the existing `fix/backend-stabilization` branch for this task; no branch is created.
- `main` and the Pages branch are not modified.
- No merge, rebase, deployment, Pages publication or production activation is authorized by Phase 0.
- Phase 0 changes are limited to baseline documentation and tests that protect the documented boundaries.
- A future phase must start from a freshly reviewed branch comparison; do not merge the stale `preview/investor-history-affinity` or `feat/investor-sector-affinity` branches blindly.

## 7. Phase 0 acceptance checks

- The baseline commit and branch divergence are recorded.
- Existing service components and current signal semantics are inventoried.
- Source/Sidecar read-only boundaries and graph-output ownership are verified by tests.
- The API's read-only route surface and stable identity schemes are verified.
- Future feature/model/classification/evidence layers are specified without prematurely implementing them.
- Focused Investor Relationship tests and the repository CI test workflow pass.
- No production source database or Sidecar is accessed or modified by this Phase 0 work.
