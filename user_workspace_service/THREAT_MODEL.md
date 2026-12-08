# Pro Workspace Threat Model

## Assets
- Private watchlists, folders, notes and followed-entity selections.
- Alert rules, event history, preferences and notification destinations.
- Authenticated user UUID and verified paid entitlement.
- Cached investor dossiers and valuation evidence.

## Trust boundaries
Browser → same-origin Edge → Workspace API → Identity / Commerce / Market read APIs / Notification.
Workspace PostgreSQL is independent from market projections. Browser inputs and display labels are untrusted.

## Threats and required controls
- IDOR / cross-tenant access: every data query is tenant-scoped; derive user UUID only from Identity introspection; test access with another user's UUID and resource IDs.
- Free-tier bypass: call Commerce entitlement endpoint server-side on every premium operation; do not accept `is_pro`, plan name or role from request.
- Session spoofing/replay: Identity session introspection, bounded token size, TLS, timeouts and fail-closed behavior.
- CSRF: same-origin secure HttpOnly cookie, SameSite=Lax, Origin/Referer validation on unsafe methods; bearer support for API clients.
- Injection: typed schemas, parameterized SQL, no dynamic identifiers; strict bounds on user strings, JSON payloads and arrays.
- Alert spam: per-user and per-rule limits, cooldown, quiet hours, deterministic event keys, source-snapshot dedupe, delivery quotas.
- Privacy leakage: no private Workspace rows in public JSON, static assets, logs or telemetry; redact notes and notification payloads.
- False inference: all graph edges contain source evidence and confidence ingredients; no names-only merge and no trade/coordination claim from co-disclosure.
- Resource exhaustion: pagination, SQL indexes, bounded downstream timeouts, capped concurrency and request body limits.
- Insider mutation: append-only audit for mutations and sensitive dossier/export reads; least-privilege DB role.

## Production gates
- Secret material injected out-of-band, each service token distinct and ≥32 chars.
- HTTPS-only allowed origins and explicit trusted hosts.
- PostgreSQL TLS verify-full in production.
- Migration checksums, backup/restore rehearsal and retention policy.
- SAST/dependency scan, authZ penetration testing, load/soak, failover tests.
- No production route enablement until Identity/Commerce integration, tenant isolation and staging verification pass.
