# Investor Network — Phase 6 Independent Service

**Status:** Implemented on `fix/backend-stabilization`; not deployed or merged.

## Service boundary

`investor_network_service` is an independent read-model service. It consumes:
- Phase 2 Feature Store (read-only; exact completed `investor_profile@1.0.0` run and source fingerprint required).
- Phase 3 capital-classification store (optional read-only revalidation; Phase 4's already-validated tier projection is retained if no separate path is supplied).
- Phase 4 `co_investment_overlap@1.0.0` graph (read-only).
- Phase 5 synthetic-control report (required; report identity and FPR/FDR/precision/recall metrics are retained as diagnostics, not probabilities).
- Optional legacy Investor Relationship database, read-only and stored under a separate `event_affinity` graph type.
- Optional 147-workbook affinity benchmark report, read-only and metadata-only.

It owns only its derived SQLite database, with immutable `network_runs`, graph nodes/edges, community partitions and an active-run pointer. Publishing uses a temporary copy, transaction, SQLite integrity check and atomic replacement. Earlier runs remain available. API connections use SQLite `mode=ro` and `PRAGMA query_only=ON`.

No connection is opened to Source DB or Sidecar. Ownership and Portfolio APIs are not called and their databases are not mounted. Phase 2/3/4 input stores are never modified.

## Phase integration contract

| Phase | Integration in service |
|---|---|
| 0 — baseline | Service/schema version and explicit graph semantics in run metadata |
| 1 — data contract | Only canonical `share_id` / `holder_id`; names and `ondate_share_id` never become identity |
| 2 — Feature Store | Exact completed run ID, feature-set version and source fingerprint validation |
| 3 — capital classifier | Tier metadata joined only with matching Phase 2 run and source fingerprint; never changes edge scores |
| 4 — graph | Only the versioned co-investment graph is accepted as the primary investor graph |
| 5 — false-positive controls | Required synthetic validation report; metrics are stored with explicit limitations |
| 6 — service | Versioned independent projection, read-only API, separate persistence and readiness checks |

## Graph semantics

Two optional graph types are supported and never blended:
- `co_investment_overlap`: Phase 4 evidence-strength score, not a probability.
- `event_affinity`: legacy event co-movement score, not a probability.

The same investor may appear in both graph types, but node identity, edges, communities, scores and query results remain partitioned by graph type. Community detection is deterministic connected-components over edges above a configured threshold. It is a graph partition, not evidence of friendship, coordination or a social group.

Capital tier is node metadata only. It cannot create an edge, change a score, or alter ranking.

## API

- `GET /api/v1/network/graph?graph_type=co_investment_overlap&min_score=20&limit=5000`
- `GET /api/v1/network/investors/{investor_id}` — use `share_id:123` or `holder_id:123`
- `GET /api/v1/network/investors/{investor_id}/connections?min_score=20&limit=100`
- `GET /api/v1/network/tiers?include_investors=false`
- `GET /api/v1/network/communities?min_members=2`
- `GET /healthz`
- `GET /readyz`

All API methods are GET-only. Unknown graph types and unstable identity namespaces are rejected. A missing or incomplete active snapshot returns 503; an unknown investor returns 404.

## Build a snapshot

Install runtime dependencies and run from repository root:

```powershell
python -m pip install -r requirements-investor-network.txt -r requirements-investor-relationships.txt
python -m investor_relationship_service.phase5_validation --synthetic --seed 20261203 --repetitions 20 --output output/phase5_synthetic_validation.json
python -m investor_network_service.graph_builder `
  --phase4-graph "PATH\TO\investor_co_investment.sqlite" `
  --feature-store "PATH\TO\investor_feature_store.sqlite" `
  --phase5-report "output\phase5_synthetic_validation.json" `
  --output "output\investor_network.sqlite"
```

Optional flags:
- `--classification-store` and `--classification-run-id` to re-read Phase 3 tiers and verify exact Phase 2 provenance.
- `--event-affinity-db` to include the legacy event graph in its own graph type.
- `--dataset-benchmark` to record the 147-workbook research diagnostics as metadata only.
- `--community-min-score` (default 20) to set the connected-component threshold.
- `--run-id` for deterministic, immutable run identity.

## Real 147-workbook test collection

The collection in `ITMAhDIK/tsetmc-affinity-test-data` is instrument-to-instrument co-holding research, not a labeled investor-to-investor Phase 4 graph. Its real-data audit/analyzer is executed in a dedicated CI job pinned to dataset commit `d6ea5a653bdb33725631d3c1e3aa4f3810ec8667`. The resulting JSON is validated by `investor_network_service.dataset_benchmark` and recorded in service metadata. Exact-legal-name candidates remain review leads and are never promoted to canonical investor identities or Phase 4 edges.

The CI job also runs `tools/phase6_real_dataset_smoke.py` against all 147 instrument workbooks. It selects positive, observed, numeric `share_id` rows, creates disposable Source-universe and Phase-2-contract SQLite fixtures, invokes the actual Phase 4 `rebuild_co_investment_database` repository builder, generates the Phase 5 synthetic-control report, builds the Phase 6 service-owned snapshot, and calls the real FastAPI endpoints through TestClient. It verifies the input database hashes remain unchanged and that name-only candidates are not promoted.

**Important test boundary:** the workbooks are not a real Phase 2 Source/Sidecar database. The harness uses `shares=1` solely as a positive-position existence sentinel, marks workbook instruments eligible only inside its disposable fixture, and does not fabricate prices, market values, or Phase 3 capital tiers. Therefore this is a real-observation Phase 4/6 compatibility and API smoke test, not a substitute for running the Phase 2 builder on genuine Source + Sidecar data. The separate Phase 3 classifier and lineage contract are exercised by disposable integration fixtures.

## Real-data family and identity sensitivity

The real-data smoke job also compares three diagnostic views:
- The normal Phase 4 build with only manually verified families from the configured registry.
- A **test-only heuristic family collapse** using the same symbol-root / ISIN / exact-title grouping as the independent workbook analyzer.
- A direct-identity-only sensitivity view that excludes `inferred_exact_match` observations.

The heuristic family view is never written to the approved family registry and is never substituted for the primary graph. It exists to reveal whether candidate edges depend on unverified symbol-family assumptions. The report also counts edges with direct identity evidence versus inferred-only evidence.

**Observed result on the pinned 147-workbook collection (2026-12-03):** the baseline Phase 4/6 smoke graph contained 578 investor nodes, 411 candidate edges, and 445 connected components. Of the 411 edges, 59 had at least some direct identity evidence and 352 were supported only by inferred identity evidence. A direct-identity-only sensitivity run, without family collapse, produced 33 edges. The independent heuristic family screen reproduced 100 groups across 147 instruments (93 instruments in multi-symbol families; classification matched 116/147 symbols); after applying this heuristic grouping in a test-only Phase 4 engine run, the edge count fell to **zero**. This is a strong sensitivity warning, not proof that all 411 baseline edges are false: the grouping is heuristic and is not approved issuer equivalence. The result means the current edge set is not robust to family assumptions and must not be presented as validated until equivalent share lines are manually reviewed and approved in the family registry.

Phase 6 copies the Phase 4 family-registry status, approved family-group count, corporate-action coverage, and direct-versus-inferred edge support into run metadata. When no verified families are active, corporate-action coverage is unavailable, or most edges rely on inferred identities, the graph API exposes explicit `data_quality_warnings`. `/readyz` remains HTTP-ready for operational availability but also returns `data_quality_status` and warnings; operational readiness does not certify graph quality.

## Tests

```powershell
python -m py_compile investor_network_service/*.py tools/phase6_real_dataset_smoke.py
python -m pytest -q tests/investor_network_service
```

For the real workbook integration job, install `affinity-test-data` from its pinned repository revision and run:

```powershell
python tools/phase6_real_dataset_smoke.py --dataset-root affinity-test-data --benchmark-report output/phase6_real_dataset_analysis.json --output-dir output/phase6-real-service
```

Tests cover all endpoints, identity rejection, read-only inputs, exact lineage, append-only snapshots, event graph separation, community isolation, readiness, data-quality warnings, dataset benchmark semantics, and failure-safe publication.

## Compose profile

The production Compose file contains an opt-in `investor-network` profile. Before starting it, ensure that the Phase 4 graph exists at `investor_relationship_data/investor_co_investment.sqlite`, that the Phase 2 Feature Store path is supplied through `INVESTOR_FEATURE_STORE_PATH`, and that the Phase 5 report path is supplied through `INVESTOR_NETWORK_PHASE5_REPORT_PATH`.

```powershell
docker compose -f docker-compose.market.production.yml --profile investor-network up -d --build investor-network-worker investor-network-api
```

The worker writes only to the dedicated `investor_network_data` volume. The API mounts that volume read-only. The Caddy route `/api/v1/network/*` proxies to `investor-network-api` when the profile is enabled. This profile is intentionally opt-in and does not change the default market stack.

## Operational notes

The API container mounts only the service-owned volume read-only. The one-shot builder mounts Phase 2/4/5 inputs read-only and the Investor Network volume read-write. Rebuilds append a new run and atomically switch the active-run pointer. Do not mount Source DB or Sidecar into this service. Do not deploy until the server has the corresponding immutable Phase 2/3/4/5 artifacts and the independent service volume has been backed up and restore-tested.
