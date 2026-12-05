# Phase 4 — Formal Behavioral Loop Definition

## Semantic state

A state is the ordered tuple:

`(page_key, tab_key, panel_key)`

Only registered identifiers from Phase 2 are accepted. Null tab/panel dimensions are retained as null. URL, query string, visible label, DOM text, user input, stock symbol, investor ID, arbitrary metadata and raw event payloads are never read by the detector.

## Eligible observations

Phase 4 consumes only `analytics_timeline_entries` from one Phase 3 Analytics session.

- `tab_change`: explicit user selection according to the Phase 2 event contract. It may contribute to a confirmed loop when its chronology and client sequence are trusted.
- `page_view`, `navigation`, `panel_view`: semantic observations whose source provenance is not retained by Phase 3. Repetition may be described as ambiguous, but is not confirmed as user-driven.
- Other event types are not navigation states.
- Consecutive identical states are collapsed; a repeated event without a state transition does not create another cycle step.

## Exact loop

A loop candidate is an exact ordered state block of length 2 or more that occurs at least twice as non-overlapping complete blocks in one contiguous sequence segment.

The default confirmation threshold is three complete occurrences. Two occurrences remain a candidate. A repeated path is not a diagnosis and does not establish intent, confusion, frustration or dissatisfaction.

## Classifications

- `candidate`: two complete exact occurrences, but below the three-occurrence confirmation threshold.
- `confirmed`: at least three complete occurrences, trusted per-instance chronology, and every observation is an explicit `tab_change`.
- `ambiguous`: source provenance or chronology is not sufficient for confirmation, including Phase 3 best-effort cross-instance sessions.
- `incomplete`: a candidate segment is bounded by missing/invalid chronology or a sequence gap.
- `insufficient_evidence`: reserved for a future report surface; a single occurrence is not persisted as a loop.
- `suppressed`: reserved for future explicit, versioned suppression rules; no implicit suppression rules are active.

## Repetition boundaries

- Analytics session: hard boundary. The worker loads one session ID at a time; no pattern is combined across sessions or users.
- Client instance: hard sequence partition. Client sequence values are never compared across instances.
- Sequence gaps, legacy events, clock-skew-suspect chronology and ambiguous ordering split or downgrade evidence; missing entries are not reconstructed by Phase 4.
- Consent withdrawal and source deletion cascade to loop jobs, detections and supporting occurrence references.
- Timeline generation changes supersede the prior result set through a new job generation.
- No inactivity timeout is applied. Phase 0's 30-minute proposal remains unapproved.
- Algorithm, normalization and policy versions are stored on every result.

## Nested and overlapping patterns

- Matching is exact and deterministic.
- Overlapping windows are counted only when complete occurrences do not overlap.
- Cyclic rotations share a canonical pattern identity.
- A shorter pattern is omitted when it is an aligned contiguous component of the same longer repeated occurrences.
- The shortest primitive root of a repeated block is used to avoid representing `A,B,A,B` as a distinct four-state cycle when `A,B` is the actual repeated unit.
- Candidate and work limits fail visibly; no truncated result is represented as complete.

## Scope

Within-session detection is implemented. Cross-session repeated pattern aggregation is deferred because it would require a separately approved identity, consent, authorization and aggregation policy.
