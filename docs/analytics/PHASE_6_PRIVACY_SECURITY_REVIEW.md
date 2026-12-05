# Phase 6 — Privacy and Security Review

## Controls implemented
- Feature worker reads Phase 3 timeline projections, not raw event payloads.
- Semantic page/tab/panel/target IDs are checked against the existing allowlist.
- Identity is not queried directly; the API uses the existing current_user adapter.
- Session reads are self-scoped by authenticated user ID and session UUID.
- Consent is checked by the worker and locked FOR SHARE immediately before publication.
- Session materializations cascade when Phase 3 deletes the session.
- Consent withdrawal explicitly deletes all feature materializations owned by the user, including any user-scope rows.
- Retention deletion invalidates session materializations and cancels their pending feature jobs before Phase 3 reconstruction is queued.
- No search query, filter value, export filename/content, DOM text, URL, credentials or form contents are materialized.
- Logs contain job identifiers and stable status/error codes, not behavioral payloads.

## Not yet accepted
- User-level rollups are not produced. Consent withdrawal deletion is implemented defensively for user-scope rows, but no user-scope retention rollup exists or is enabled.
- API IDOR, consent-withdrawal race, source-deletion race and MFA/admin tests have not yet been executed for Phase 6.
- Backfill audit, cancellation and retention integration remain pending.
- No admin-level individual feature inspection endpoint is exposed.

The aggregate suppression threshold of five is unchanged; no aggregate-facing output is introduced.
