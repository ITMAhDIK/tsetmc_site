# Phase 6 — Versioning and Point-in-Time Semantics

## Versions
Every registry entry has feature_key, definition_version and algorithm_version. The database stores an immutable definition payload; a conflict where the same key/version has a changed formula fails the worker. Materializations record computation_version, materialization_version, source generations and source schema versions.

## Time dimensions
- effective_event_time: Phase 3 analytical occurrence time.
- received_at: Phase 1 server receive time.
- computed_at: feature calculation completion time.
- published_at: transactional publication time.
- observation_window_start/end: observed session boundaries; session end remains unknown unless Phase 3 records it.
- knowledge_cutoff: database time at publication.
- valid_from/valid_to: publication validity interval.

## API behavior
Historical session reads require both as_of (occurrence cutoff) and known_at (knowledge cutoff). A materialization is returned only when its observed window ends no later than as_of and it was published no later than known_at. If no such snapshot exists, API returns point_in_time_materialization_unavailable; it does not silently substitute the latest value.

## Limitations
The current worker publishes session-complete-to-last-observed-activity snapshots, not arbitrary event-time checkpoints. Mid-session historical reconstruction is not yet materialized. Late-arriving event recomputation and full version-specific backfill remain pending. The calculator itself supports occurrence and receive-time cutoffs for deterministic tests.
