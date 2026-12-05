# Phase 5 — Pre-Implementation Audit

## Repository and branch

- Repository: `ITMAhDIK/tsetmc_site`
- Required branch: `database-optimizer`
- Starting HEAD read immediately before implementation: `6ee5cb91e3665ed245f7637bc2dead1c9e2e23e0`
- `main` HEAD observed at audit time: `00353b48c99bbe0eb4aef8a1f9fb3e66a8b176f1`
- No branch was created and no PR or merge was requested.
- All implementation writes are prepared against the target branch only; final ref verification is required after commit.

## Existing architecture verified

- Phase 1 event-time ingestion: `analytics_service/event_time_api.py`, `analytics_service/ingestion.py`, schema 002.
- Phase 2 semantic registry and validation: `analytics_service/semantic_registry.py`, `analytics_service/service.py`, schema 003, `docs/analytics.js`.
- Phase 3 timeline and durable reconstruction: `analytics_service/timeline.py`, schema 004, `analytics_timeline_entries`, `analytics_reconstruction_checkpoints`.
- Phase 4 loop detector and worker: `analytics_service/loop_detection.py`, `analytics_service/loop_worker.py`, schema 005.
- Consent, Identity verification, event retention and deletion remain owned by existing Analytics service modules.
- Migration runner sorts and checksum-locks forward-only migrations; Phase 5 uses additive migration 006.

## Evidence gaps found in actual producers

1. The browser SDK's semantic click path had a registered `target_id`, but it did not check `Event.isTrusted` and did not persist a source marker. The generic click path has no registered semantic target.
2. The SDK and backend accept `loading_timeout` and `form_validation_error` event names, but Phase 2's instrumentation catalog says there is no real UI producer for either event.
3. `search_submit` records an interaction ID and safe count only; there is no correlated search outcome code or result category producer.
4. `filter_apply` records a safe filter code and optional count, but no reliable resulting-state delta or task outcome.
5. Phase 3 deliberately leaves session end `open_unknown`; no approved inactivity timeout or authoritative Analytics logout/end event exists.
6. Click events have no expected-outcome contract or outcome correlation. Missing click outcomes therefore cannot establish dead clicks.
7. Phase 4 acceptance remains `BLOCKED`. Phase 5 may consume a specific loop occurrence only when the job, generation, algorithm/policy versions, chronology and all supporting timeline entries validate. Loop context cannot upgrade a friction candidate.

## Scope decision

Implement one complete signal using evidence that can be produced and validated now: `repeated_click_burst`. It requires a registered target, Phase 1 trusted client chronology, one client instance, no sequence gap, a bounded two-second window, and the explicit SDK source marker emitted only for trusted browser click events. The result remains a low-severity `candidate`, never a diagnosis or confirmed technical failure.

All other signal families are explicitly documented as deferred until their event contracts and actual producers exist. No synthetic events are invented.

## Phase 4 integration boundary

Phase 5 reads Phase 4 output read-only. A loop occurrence is contextual evidence only if:
- Phase 4 job is completed for the current Phase 3 checkpoint generation;
- detection source generation and timeline version match the current session;
- algorithm, normalization and policy versions match the audited implementation;
- classification and chronology are confirmed/trusted;
- every occurrence evidence row is trusted, observed, gap-free, and from one client instance.

Phase 4's global acceptance state is not changed by Phase 5.
