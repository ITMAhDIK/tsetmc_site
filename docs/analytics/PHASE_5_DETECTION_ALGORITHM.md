# Phase 5 — Detection Algorithm

## Pipeline

`Phase 3 timeline + allow-listed source marker → trusted per-client segments → registered target click groups → two-second burst windows → deterministic finding → optional validated Phase 4 context`

Raw event payloads are not copied. The worker joins the source event only to read the allow-listed `metadata.source` value; it persists timeline-entry references, not metadata.

## Segment boundaries

Rows are partitioned by actual `client_instance_id` and ordered by `client_sequence`. A segment is broken by:
- non-trusted chronology;
- non-observed/incomplete entry;
- explicit sequence gap;
- missing or non-increasing sequence;
- missing or non-monotonic event time.

Client sequence values are never compared across instances.

## Repeated-click rule

Within each complete segment:
1. Keep only `click` events with `metadata.source=user_action`.
2. Require a registered Phase 2 `target_id`.
3. Deduplicate by source event ID.
4. Group by target.
5. Greedily form maximal non-overlapping windows whose first-to-last event time is no more than 2.0 seconds.
6. Emit one `candidate` when a window contains at least 3 clicks.

No raw pointer coordinates, text, URL, DOM data or user-entered values are used. A click burst does not establish a failed task or user emotion.

## Phase 4 contextual association

The worker queries Phase 4 only when the friction job records a loop generation equal to the current Phase 3 checkpoint. It then requires a completed Phase 4 job, matching source generation and timeline version, expected algorithm/normalization/policy versions, `confirmed` classification, trusted chronology, and occurrence evidence that is gap-free, observed and from one client instance.

A valid occurrence is associated only when the entire click burst sequence interval lies within that occurrence's sequence interval on the same client instance. The associated loop is stored as contextual evidence; classification remains `candidate`.

## Determinism and bounds

- Same input, source generation, algorithm and policy yield the same finding key and UUIDv5 ID.
- Maximum timeline entries: 100,000 per session.
- Maximum findings: 2,000 per session by default (hard upper configuration bound 5,000).
- Maximum event evidence per finding: 100.
- Maximum detector processing time: 30 seconds by default (configurable 0.1–120 seconds).
- Minimum clicks: 3 (configurable 3–10).
- Window: 2 seconds by default (configurable 0.1–10 seconds).
- Limit violations fail the durable job visibly; partial output is never marked complete.
