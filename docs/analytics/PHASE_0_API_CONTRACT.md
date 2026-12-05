# Phase 0 — Analytics API Contract

## Existing endpoints

| Method/path | Authentication/authorization | Request/result | Controls |
|---|---|---|---|
| GET /health | none | liveness | no sensitive detail |
| GET /ready | DB/schema | readiness | 503 on missing DB/schema |
| GET /analytics/consent | Identity session | current consent | missing row defaults deny |
| PUT /analytics/consent | Identity session | product_analytics boolean | versioned; withdrawal erases identifiable raw events/rate state |
| POST /analytics/events | Identity session + current consent | 1–50 events | 64 KiB body; per-user rate limit; client UUID idempotency |
| GET /analytics/admin/overview | analytics.read | days 1–730 | cohort >=5 |
| GET /analytics/admin/pages | analytics.read | days + limit 1–100 | cohort >=5 |
| GET /analytics/admin/heatmap | analytics.read | normalized page path + days | cohort >=5 |
| GET /analytics/admin/funnel | analytics.read | 2–5 steps + days | cohort >=5 |
| GET /analytics/admin/retention | analytics.read | days 1–730 | cohort >=5 |
| GET /analytics/admin/paths | analytics.read | bounded sequence params | cohort >=5 |
| GET /analytics/admin/users/{user_id}/events | analytics.users.read + superadmin + MFA <=15m | UUID + limit 1–200 | audited |
| GET /analytics/admin/users/{user_id}/paths | same privileged scope | UUID + bounded params | audited |
| DELETE /analytics/admin/retention/expired | analytics.retention.manage + superadmin + MFA <=15m | purge | actor/action audit |

Public edge prefix is /api/v1/analytics; service paths above omit the edge prefix.

## Target contracts (design only)

| Method | Proposed route | Authorization | Contract |
|---|---|---|---|
| POST | /analytics/v1/events:batch or versioned current route | Identity + current consent | canonical batch; accepted/duplicate/rejected result |
| GET | /analytics/admin/journeys/users/{subject}/timeline | analytics.users.read + superadmin + recent MFA | bounded range, cursor, timeline and next cursor |
| GET | /analytics/admin/journeys/sessions/{id} | same privileged scope | session timeline; verify subject ownership |
| GET | /analytics/admin/navigations | analytics.read | page/tab/date aggregates |
| GET | /analytics/admin/events/{id}/context | privileged timeline scope | previous/current/next, same subject/session |
| GET | /analytics/admin/funnels | analytics.read | versioned bounded funnel |
| GET | /analytics/admin/loops | analytics.read | derived loop metrics |
| GET | /analytics/admin/features/adoption | analytics.read | aggregate feature adoption |
| GET | /analytics/admin/retention/cohorts | analytics.read | cohort metrics |
| GET | /analytics/admin/friction | analytics.read | aggregate friction classes |
| GET | /analytics/admin/consent/{subject} | analytics.users.read + MFA | consent status/history |
| POST | /analytics/admin/retention/jobs | analytics.retention.manage + MFA | dry-run/apply job |
| GET | /analytics/admin/jobs/{id} | analytics.read | job status |
| GET | /analytics/admin/audit | audit.read or dedicated permission | filtered cursor audit |

These routes are proposals, not implemented endpoints. Extend existing routes where semantics match; do not create duplicates without API review.

## Validation, responses and pagination

Use 200 for query/accepted ingestion and 202 for queued jobs. Errors: 400 malformed framing, 401 missing/invalid session, 403 consent/permission, 409 idempotency conflict, 413 oversized body, 422 schema/semantic validation, 429 rate limit with Retry-After, 503 dependency unavailable. Never expose SQL, stack traces, tokens or private payloads.

Existing event batch max is 50; body cap 64 KiB. Existing user events endpoint has bounded limit but no cursor. Target timelines use stable cursor pagination over trusted time status, instance, sequence, received_at, event_order and event_id. Enforce max date range, page size and DB statement timeout. Admin/report quotas need benchmarks and are NEEDS_REVIEW.

Audit every user-level timeline/path/consent read, retention/deletion action, export and privileged config change. Record actor, target, action, request ID, time and policy reason code. Do not record event payload or secrets. Audit failure should fail closed for privileged reads/mutations.
