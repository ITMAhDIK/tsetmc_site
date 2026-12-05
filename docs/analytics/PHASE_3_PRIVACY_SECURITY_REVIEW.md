# Phase 3 — Privacy and Security Review

- Identity remains authoritative through the existing introspection dependency. No Identity tables or browser-supplied identity/role/session claims are used.
- Self timeline queries bind user_id from the verified principal. Session lookups are user-scoped. Admin reads reuse the existing permission, superadmin and MFA gate and append audit evidence.
- Timeline rows reference raw source IDs but do not copy metadata, paths, payloads, free text, URLs, filenames or private record identifiers. Descriptions are fixed codes.
- Consent withdrawal removes pending jobs, checkpoints and session projections before raw events. The worker rechecks consent under a shared row lock in its projection transaction.
- Retention deletes raw events; FK cascade removes their timeline entries. Affected live session slices are requeued; empty projections and jobs are removed.
- No fingerprinting, new browser identity, public timeline page or static GitHub Pages exposure is introduced.
- Residual policy gap: inactivity timeout is not approved and no Analytics logout event exists; session ends remain unknown.
