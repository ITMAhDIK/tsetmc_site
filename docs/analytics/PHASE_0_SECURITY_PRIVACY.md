# Phase 0 — Security and Privacy Specification

## Classification

Credentials, password hashes, OTP, session tokens, MFA secrets, payment/bank data, typed text, clipboard and full form contents are prohibited. Direct user UUID and Identity session UUID are linkable pseudonymous identifiers. Semantic UI keys and coarse viewport/scroll measures remain consent-governed behavioral data. Consent history and admin audit are restricted evidence.

## Prohibited collection

Never collect passwords, OTP, payment/bank info, full form contents, typed text, clipboard, sensitive DOM text, URL query strings/fragments, auth tokens, cookies, browser fingerprint, IP or raw user-agent. SDK must not inspect textContent, href, input values, arbitrary DOM attributes or form payloads. No mousemove/keystroke stream.

## Consent lifecycle

1. Initial state unknown/denied; no capture/transmission.
2. Explicit opt-in records version, timestamp and source in Analytics.
3. Consent version change makes prior opt-in stale; require fresh explicit consent.
4. Capture only after server confirms current consent and Identity session.
5. Withdrawal immediately disables SDK, stops listeners, clears pending queue and sends server withdrawal.
6. Server records withdrawal and deletes identifiable raw event and rate-limit records atomically.
7. Future workers check deletion state before derived writes; tombstones prevent resurrection.
8. Current consent history is append-only. Retention of evidence after withdrawal requires legal/policy approval.
9. If server withdrawal fails, local capture stays off and UI reports that server deletion is unconfirmed; never claim deletion succeeded.
10. No guest collection.

## Admin access

Aggregate reports require analytics.read. Individual timeline/path/consent access requires analytics.users.read, superadmin, enabled MFA and verification within 15 minutes. Identity is authority for claims; malformed/missing claims deny. Bound time range/page size; audit every user-level access. Least privilege: no default user-level access for support/general admins. Audit read access itself is restricted.

## Threat/test matrix

| Threat | Required control/test |
|---|---|
| BOLA/IDOR | cross-user timeline/session ID denial |
| Unauthorized timeline | role/permission/MFA matrix |
| Session isolation | cross-subject session denial |
| Replay | duplicate retry and same-key/different-payload conflict |
| Event spoofing | ignore client identity/roles |
| Rate bypass | concurrent multi-process limit test |
| Payload abuse | body/batch/metadata size-depth limits |
| Withdrawal race | concurrent ingest vs withdrawal |
| Data deletion | raw + derived deletion and anti-resurrection |
| Secret leakage | logs/errors/traces/CI artifact scans |
| SQL injection | parameterized filters and path IDs |
| Cross-service auth | wrong token, timeout, malformed claims |
| Cohort inference | threshold 5 and complementary suppression |
| SSRF | no user-controlled URL fetching |
| Queue abuse | bounded backlog/backpressure/poison event |

## Retention and cohort privacy

Current raw retention defaults to 365 days and allows 30–730 days. Current consent history and audit logs are immutable. These are separate retention classes; legal/privacy approval is required before production. Derived user profiles must be deleted on withdrawal/account erasure or irreversibly anonymized only under an approved standard. Rebuild jobs consult deletion markers. Keep aggregate minimum cohort at 5; do not lower without privacy review. Add complementary suppression and query-composition controls to reduce differencing risk.

## Operations

Production requires TLS verify-full, HTTPS origins, trusted hosts, dedicated DB, private Identity token, non-root image, bounded pool and request limits. Secret rotation, backup/restore rehearsal, incident response and independent privacy/security review remain release gates.
