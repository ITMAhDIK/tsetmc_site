# Phase 5 — Signal Definitions

## Implemented: repeated_click_burst

- **Code:** `repeated_click_burst`
- **Observed event:** `click`
- **Producer:** existing semantic click collector in `docs/analytics.js`, tightened to accept only browser events where `isTrusted === true`.
- **Target:** one registered `target_id` from Phase 2; no DOM text, label, href or coordinate matching.
- **Source marker:** `metadata.source=user_action`; server validation restricts the key and value. This remains a client claim, not cryptographic proof.
- **Chronology:** Phase 1 schema v1, trusted timestamp, one `client_instance_id`, monotonic client sequence and no gap/untrusted row within the segment.
- **Threshold:** at least 3 clicks on the same target within a maximum 2.0-second window.
- **Classification:** `candidate`.
- **Severity:** `low`.
- **Evidence:** exact Phase 3 timeline entry references; optional Phase 4 loop IDs are contextual only.
- **Deduplication:** deterministic evidence hash and UUIDv5 finding ID.
- **False-positive risks:** deliberate double/triple activation, assistive technology or browser-generated trusted activation semantics, client-side source spoofing, and repeated clicks caused by normal UI design. The output is not labeled anger or frustration.

## Deferred: dead_click_candidate

No registered expected-outcome contract or click-to-outcome correlation is available. A missing event cannot be treated as a failed outcome. Do not emit this signal.

## Deferred: repeated_validation_error

The API recognizes the event name, but no actual UI producer or enumerated reason-code registry was found. Form values and error text remain prohibited. Do not synthesize validation events.

## Deferred: repeated_failed_search

Search submit has no reliable correlated outcome/result category in the current producer. Query text is prohibited. Zero results alone are not necessarily friction.

## Deferred: filter_adjustment_without_outcome

Filter application is recorded, but safe state delta and correlated result/task completion are absent. Do not infer failed exploration.

## Deferred: loading_delay

No actual timeout producer or correlated loading start/completion contract exists. Do not infer timeouts from unrelated event gaps.

## Deferred: navigation_abandonment

Phase 3 sessions remain `open_unknown`. No inactivity timeout is approved. No fabricated session end or abandonment finding is emitted.

## Context only: loop_associated_friction

Phase 4 confirmed loops may be attached to a repeated-click candidate only when the loop's valid occurrence interval contains the click sequence on the same client instance. A loop alone never creates or upgrades a friction finding.
