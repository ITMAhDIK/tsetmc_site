# Phase 4 — Detection Algorithm

## Pipeline

`Phase 3 timeline entries → per-client sequence segments → semantic state normalization → exact repeated-block candidates → canonical cycle deduplication → classification and metrics`

No raw event table is used as the primary source.

## Sequence construction

1. Bound input to at most 100,000 timeline entries.
2. Partition by the actual `client_instance_id`; null/legacy instances are not joined.
3. Order each partition by its monotonic client sequence and stable server tie-breaks.
4. Split on missing/non-monotonic sequence, explicit sequence gaps, legacy status, clock-skew-suspect status, ambiguous chronology or incomplete entry status.
5. Retain Phase 3 best-effort segments only as ambiguous; never promote them to confirmed.
6. Normalize only registered page/tab/panel keys.
7. Collapse adjacent identical semantic states.

## Exact matching

For each width from 2 through the configured maximum (default 8), a dictionary maps an exact tuple of semantic states to its start positions. Candidate occurrences are selected greedily as non-overlapping windows. A block with fewer than two complete occurrences is not a candidate.

The detector verifies exact tuple equality; hashes are used only for stable persisted identity and never as a substitute for equality.

## Canonicalization and redundancy

- Exact primitive repetitions inside a candidate are collapsed to their shortest primitive root.
- Cyclic rotations are mapped to a stable lexicographically minimal rotation before hashing.
- If a shorter candidate is an aligned contiguous part of the same repeated longer occurrences, only the longer candidate is retained.
- Candidate order is deterministic by canonical pattern and length.
- No fuzzy matching or semantic similarity is used.

## Complexity and operational bounds

Let (n) be the number of states and (L) the maximum pattern length. Candidate generation is bounded by (O(nL)) window work per sequence segment. The implementation uses a per-width exact-window index, with peak auxiliary memory proportional to the number and width of distinct windows for that width. The default limits are:

| Bound | Default |
|---|---:|
| Timeline entries per session | 100,000 |
| Maximum pattern length | 8 |
| Maximum candidate patterns | 500 |
| Maximum window work units | 1,000,000 |
| Minimum complete repetitions for confirmation | 3 |
| Worker lease | 120 seconds |
| Retry attempts | 8 |
| Worker poll interval | 3 seconds |

A bound violation raises a stable error and marks the durable job failed; the worker does not persist a silently truncated complete result.

## Duration convention

Each occurrence has a start at its first semantic state and an end at its last semantic state. Total elapsed time is last occurrence end minus first occurrence start. Cycle duration samples are the differences between consecutive occurrence start times; average/minimum/maximum are computed from those samples. If a boundary timestamp is absent, non-monotonic or otherwise unusable, duration fields are null with a reason code.

## Determinism

Identical timeline entries, algorithm version, normalization version and policy version yield the same canonical pattern hash, loop UUID, occurrence order and metrics. The hash includes only normalization version and canonical semantic state sequence; it excludes user/session IDs, source IDs, timestamps and free-form data.
