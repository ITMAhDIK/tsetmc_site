# Phase 0 — Identity and Analytics Data Ownership

## Ownership matrix

| Data | Owner | Analytics access |
|---|---|---|
| Account, canonical user ID, email/phone identity | Identity | Verified claims only |
| Password hash, OTP, MFA secret, credentials | Identity | None; never copy |
| Auth sessions, refresh/session tokens, revocation | Identity | Introspection result only; never persist tokens |
| Roles, permissions, account status | Identity | Claims from private introspection |
| Authentication audit and legal acceptance | Identity | No direct access |
| Analytics consent and consent history | Analytics | Owns and writes |
| Raw behavior events and ingestion records | Analytics | Owns and writes |
| Behavioral sessions, navigation, interaction | Analytics | Owns and writes |
| Journey timelines, derived features, funnels, friction | Analytics | Owns and writes |
| Analytics audit and retention metadata | Analytics | Owns and writes |
| Prices, holdings, ownership and portfolio calculations | Market Data / Ownership / Portfolio | Read-only approved API context only |

## Current vs target

Current Analytics stores user_id UUID and Identity session_id UUID without cross-database foreign keys. This avoids direct DB coupling, but user_id remains linkable and must be treated as pseudonymous personal data. The optional anonymous_id column does not mean guest collection exists. SaaS also has a same-UUID non-secret user projection for local business foreign keys; it is SaaS-owned and must not become Analytics source data.

## Service interaction

```
flowchart LR
 Browser[Browser SDK] --> Edge[Caddy / API Edge]
 Edge --> Analytics[Analytics API]
 Analytics -->|private token + opaque session token| Identity[Identity API]
 Identity --> IdentityDB[(Identity PostgreSQL)]
 Analytics --> AnalyticsDB[(Analytics PostgreSQL)]
 Analytics --> Workers[Future Journey Workers]
 Admin[Admin UI] --> Analytics
 Analytics -. read-only context .-> Market[Market / Ownership APIs]
```

## Trust contract

- Analytics authenticates to Identity with a dedicated service token. The user's opaque session token is a separate credential.
- Identity validates the service token and resolves the caller's session.
- Analytics validates required principal fields, active status, UUID syntax, roles and permissions. Missing claims deny access.
- Identity timeout, malformed response or invalid service credential fails closed; no permissive local fallback.
- Private network policy restricts introspection to Analytics workloads.
- Never store service tokens, session tokens, passwords or credentials in Analytics.

## Guest policy

Decision: no guest/anonymous behavioral collection. Current routes require an authenticated Identity principal and current explicit product-analytics consent. Missing session, missing/stale consent or failed introspection means no event accepted. Future guest mode requires separate privacy review and explicit approval.

## Pseudonymous identifier decision

Do not copy email, phone, username, display name, credentials or session tokens. Current user UUID is pseudonymous but linkable. Before broader cross-session profiles, review a dedicated Analytics subject identifier or scoped signed claim, including user-level access and deletion mapping. This is NEEDS_REVIEW; keep the existing UUID only for compatibility until approved.

## Failure isolation

| Failure | Required behavior |
|---|---|
| Analytics API/DB down | Fail closed; do not block login or market navigation |
| Worker down | Durable raw events remain; monitor lag; no synchronous journey computation |
| Identity down | 503; no cached permissive identity |
| Invalid session | 401 |
| Consent missing/stale/withdrawn | Reject ingestion and stop SDK collection |
| Market API down | Analytics core remains available; contextual enrichment is optional |

Invariants: no cross-DB joins/FKs; all cross-service access uses authenticated versioned APIs; Analytics cannot mutate market/ownership/portfolio data; deletion covers all identifiable Analytics raw and derived stores.
