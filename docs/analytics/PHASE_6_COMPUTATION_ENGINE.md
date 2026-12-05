# Phase 6 — Computation Engine

## Modules
- models.py: validated feature definition and value contracts.
- registry.py: central versioned feature definitions.
- calculator.py: deterministic session and semantic-scope calculations over Phase 3 timeline rows.
- availability.py and quality.py: canonical availability states and separate quality metadata.
- worker.py: durable PostgreSQL job claim, bounded source read, generation validation, lease heartbeat, consent recheck and atomic publication.
- api.py: self-scoped feature reads and definition discovery.
- backfill.py: bounded date-range scans, dry-run, checkpointed progress, resume/cancel and current-version job enqueueing.

## Ordering and determinism
Rows are partitioned by client_instance_id and ordered by client_sequence/event_order. Sequence values are never compared across instances. Adjacent transitions require contiguous sequence values; a gap breaks adjacency and lowers quality. Only registered semantic identifiers are accepted. The registry rejects unknown source requirements, unsupported scopes/types/groups/aggregations/windows and invalid lifecycle metadata. Stable integer counts avoid floating-point rounding in the currently materialized set.

## Source boundaries
The calculator reads analytics_timeline_entries only. It never reads analytics_events, raw metadata, page paths, URLs or user-entered values. Phase 5 findings are read-only and generation-checked. Phase 4 loops are not consumed while Phase 4 acceptance remains BLOCKED.

## Incremental work
The worker discovers sessions whose current timeline generation and completed Phase 5 generation have no matching job, claims with FOR UPDATE SKIP LOCKED, and publishes versioned snapshots. A Phase 5 completion causes a new job generation variant to be queued. Late-event/source-generation changes are exposed as stale and session retention invalidates dependent snapshots. Bounded operational backfill is implemented; user-level rollups and arbitrary mid-session point-in-time checkpoints remain incomplete.
