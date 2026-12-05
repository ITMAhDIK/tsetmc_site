# Phase 5 — Privacy and Security Review

## Data minimization

The implemented detector uses:
- Phase 3 timeline event type, semantic target, client instance, client sequence, effective event time, chronology, gap and entry status;
- the single allow-listed source marker `metadata.source` from the linked raw event;
- optional validated Phase 4 loop occurrence references.

It never reads or persists raw event payloads, URL/query strings, DOM text/labels, pointer coordinates, typed text, search queries, form values, passwords, OTPs, payment data, clipboard data, cookies, credentials, filenames or financial identifiers.

## Consent and deletion

- Phase 3 job enqueue occurs only after the current timeline and checkpoint are materialized.
- Worker rechecks consent under a shared row lock before writing.
- Session deletion cascades jobs/findings/evidence.
- Retention deletes Phase 5 findings immediately and marks the job `source_timeline_invalidated` before rebuilding the remaining source timeline.
- Phase 4 loop references cascade when Phase 4 results are replaced/deleted.

## Authorization

All API reads derive user scope from Identity-verified `current_user`. Session IDs are always combined with verified user ID. No admin route or cross-user behavioral lookup is added. Responses exclude internal evidence IDs and raw metadata.

## Trust and inference limits

The SDK emits semantic click evidence only when the browser event's `isTrusted` property is true and sends `metadata.source=user_action`. A browser client can still forge requests; therefore the source marker is a client claim, not cryptographic attestation. Findings remain low-severity candidates and never become confirmed technical failures.

A repeated click burst is not proof of anger, frustration, confusion or dissatisfaction. Phase 4 loop evidence is contextual only and cannot upgrade classification.

## Residual gates

Independent browser automation, production security review, real deployment, alert routing and production-like PostgreSQL load testing remain unverified. No user-level admin access is introduced.
