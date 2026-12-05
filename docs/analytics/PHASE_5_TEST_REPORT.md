# Phase 5 — Test Report

## Coverage added

### Detector unit tests

- 3+ same-target user-action clicks within 2 seconds.
- Below-threshold and out-of-window clicks.
- Different targets and client instances.
- Missing/system source marker.
- Untrusted/incomplete chronology and sequence gaps.
- Missing/non-monotonic timestamps.
- Duplicate event delivery.
- Unregistered targets and automatic visibility events.
- Deterministic finding identity.
- Phase 4 context association without classification upgrade.
- Phase 4 rebuild invalidates old Phase 5 findings and triggers a new context-aware projection.
- Input/evidence/configuration bounds.

### Browser SDK

- Synthetic/programmatic `click` events (`isTrusted=false`) are ignored.
- Trusted semantic clicks emit only the registered target and `source=user_action`.
- No coordinates or DOM content are sent for this detector path.

### PostgreSQL integration

- Phase 3 timeline → Phase 4 valid loop projection → Phase 5 candidate finding.
- Same-instance sequence interval associates valid Phase 4 loop context.
- Candidate remains low and is not upgraded.
- Self-scoped API and cross-user 404.
- Retention invalidates findings and job state.
- Concurrent workers claim distinct jobs.
- Expired lease is reclaimed by a replacement worker.
- Consent erasure fixture includes Phase 5 tables.

## CI evidence

This report is completed after the new branch CI run. Test totals, migration evidence, benchmark results and failed-job logs must be copied from actual GitHub Actions execution; no result is assumed here.

## Not verified by automated tests

A real production deployment, alert delivery, browser automation across the full application, production DB query plans under load, and a process kill during a live PostgreSQL materialization transaction remain operational release gates.
