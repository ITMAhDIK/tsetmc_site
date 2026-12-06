# Phase 7 — Admin Authorization

## Principal source
Analytics uses `analytics_service.identity.current_user`, which introspects the caller's session through Identity's private service-authenticated endpoint. Analytics never queries Identity tables.

## Dashboard policy
The aggregate dashboard requires all of:
1. `analytics.read` in the Identity permission list;
2. role `admin` or `superadmin`;
3. `mfa_enabled = true`;
4. timezone-aware `mfa_verified_at` no older than 15 minutes.

Missing, malformed, naive, expired or implausibly future MFA timestamps are denied. A frontend route or hidden tab is not an authorization boundary.

## Scope
This policy is for aggregate dashboard reads only. Individual user/session inspection remains outside this dashboard and continues to use its existing stronger permission and audit policy. No individual drill-down is added.
