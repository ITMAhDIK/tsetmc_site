# Phase 8 — Shadow Build, Read-only Audit and Controlled Release Gate

**Status:** Shadow-build harness and synthetic integration coverage added on `fix/backend-stabilization`. No merge, deployment, production activation, or source-data write is performed.

## Existing gates before Phase 8

The latest Phase 0–7 CI run (`47125885966`) completed successfully:
- Full suite: **1,551 passed, 5 skipped**.
- Independent Investor Network Phase 6 integration and Phase 0–5 contracts: passed.
- Immutable 147-workbook job: passed, including workbook audit, analyzer, benchmark compatibility and Phase 4/6 service/API smoke test.

The 147-workbook result is useful but is not a production Source/Sidecar test:
- 147 workbooks, 153,674 eligible observations and 578 composite investor identities.
- Phase 6 isolated smoke result: 578 nodes and 411 co-investment edges.
- Only 59 of those 411 edges had any direct identity evidence; 352 were inferred-only.
- No manually approved equivalent-share-line families were active and corporate-action coverage was unavailable/unverified.
- The collection is unlabelled instrument-to-instrument research, not ground truth for investor-to-investor relationships. Its isolated Phase 2 contract fixture uses `shares=1` only as an existence sentinel, not a holding quantity.

These facts deliberately remain warnings. A successful test process does not turn inferred-only edges into verified relationships or certify production accuracy.

## Shadow Build runner

`tools/phase8_shadow_build.py` accepts a JSON manifest with one or more immutable input sets (one per model/input version). Every candidate is built into a separate output SQLite database under the supplied shadow output directory.

Example manifest:

```json
{
  "models": [
    {
      "model_id": "baseline-v1",
      "phase4_graph_path": "/readonly/phase4-baseline.sqlite",
      "feature_store_path": "/readonly/feature-store.sqlite",
      "phase5_report_path": "/readonly/phase5-baseline.json",
      "classification_store_path": "/readonly/classification.sqlite"
    },
    {
      "model_id": "candidate-v2",
      "phase4_graph_path": "/readonly/phase4-candidate.sqlite",
      "feature_store_path": "/readonly/feature-store.sqlite",
      "phase5_report_path": "/readonly/phase5-candidate.json",
      "classification_store_path": "/readonly/classification.sqlite"
    }
  ]
}
```

Run:

```bash
python tools/phase8_shadow_build.py \
  --manifest /secure/config/phase8-models.json \
  --output-dir /secure/shadow/investor-network \
  --min-nodes 1000 \
  --api-repeats 20
```

The runner:
1. Requires all declared inputs to exist and records SHA-256 fingerprints before each build.
2. Uses the existing Phase 6 read-only source adapters and writes only separate shadow output databases.
3. Fingerprints SQLite `-wal`, `-shm` and `-journal` companions as well as each database file; companion creation, deletion or mutation is detected. A WAL without its SHM companion is rejected before opening the source to avoid SQLite creating a new source-side file.
4. Refuses incomplete manifests and refuses to delete or overwrite an existing shadow database or report. Output paths must be separate from every protected input.
5. Checks every input fingerprint again after the build; any difference aborts the run.
6. Captures build duration, output size, node/edge counts, peak process RSS where supported, and output SHA-256.
7. Probes readiness, graph, tiers, communities, investor detail and investor connections through FastAPI TestClient, reporting p50/p95/max latency (nearest-rank percentile).
8. Compares node/edge deltas and output digests between the supplied input/model versions.
9. Blocks the release gate when node count is below the requested threshold or any candidate has `data_quality_status != ok`.

The report is written to `phase8-shadow-report.json` unless another report path is supplied. Exit code 2 means the release gate is blocked. A blocked report is an expected and safe outcome when the inputs still carry unresolved data-quality warnings.

## What this runner does not claim

- TestClient latency is in-process; it does not measure real network, TLS, reverse proxy, browser, or load-balancer latency. A deployed-but-isolated staging load test is still required.
- Process peak RSS is a process high-water mark, not a container/cgroup memory profile.
- The 147-workbook CI collection is not the actual production Phase 2 Source DB, Sidecar DB, ownership database, or portfolio database.
- The runner compares snapshots from explicitly supplied input/model versions. It does not claim statistical model superiority without labelled ground truth and a predeclared evaluation protocol.
- A file hash check detects mutation of declared input files; the production audit must also include any WAL/SHM companions and all protected source files/tables in the actual deployment environment.

## Remaining production shadow prerequisites

The repository CI cannot access the user's private production databases. To complete the real-data portion, run the harness in a controlled environment with read-only filesystem/database credentials and a manifest referencing the actual Phase 4 graph, Phase 2 feature store, Phase 5 report, optional Phase 3 classification store and optional event-affinity input. Store outputs outside every protected source directory.

Before considering release, additionally run:
- a network-level load test against an isolated staging instance with representative full-market inputs and thousands of investors;
- concurrent API throughput and p50/p95/p99 latency, timeout/error-rate and memory/cgroup measurements;
- browser E2E graph render, pan/zoom, search, filters and detail-panel latency at 1k/5k/20k nodes/edges;
- before/after hashes and table-level row/schema checksums for every protected DB, including SQLite WAL/SHM files where applicable;
- model-version evaluation on labelled/verified observations, including false-positive/false-discovery controls and identity-confidence strata.

**Release policy:** Phase 8 is not a deployment workflow. Even when all automated gates pass, release remains blocked until the human-reviewed real-data and operational evidence above is attached. No script in this phase publishes a run or changes production routing.
