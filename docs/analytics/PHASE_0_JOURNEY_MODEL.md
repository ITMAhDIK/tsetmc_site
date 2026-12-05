# Phase 0 — Session, Navigation and Interaction Model

## Definitions

- Identity session: authentication lifecycle owned by Identity; current API principal exposes session_id.
- Client instance: random UUID for one browser tab/runtime, used only to order that instance's events.
- Analytics session: behavioral activity window owned by Analytics; not the Identity session.
- Navigation: logical route/tab/panel context within an Analytics session.
- Interaction: one user action and correlated outcomes such as click → tab change → feature view.

## Lifecycle proposal

Analytics session starts on first accepted event after explicit consent and authenticated Identity introspection. Proposed inactivity timeout is 30 minutes; this is a conventional starting point, not measured for this product, and is NEEDS_REVIEW before implementation. Reload does not automatically end the behavioral session. A new tab gets a new client_instance_id; it may share an analytics session only under the approved user/inactivity policy. Never use fingerprinting to join browser instances.

Identity logout/revocation ends the authenticated collection context. Default recommendation is a new behavioral session after re-login unless product/legal approves continuation. Consent withdrawal disables SDK listeners, clears pending events and triggers deletion. SPA route change changes navigation_id; reload starts a new navigation context.

## ID ownership

| ID | Producer | Scope |
|---|---|---|
| client_event_id | SDK | event, stable across retries |
| client_instance_id | SDK random UUID | one tab/runtime |
| client_sequence | SDK | monotonic within client instance |
| analytics_session_id | Analytics | behavioral session |
| navigation_id | SDK/router | logical navigation |
| interaction_id | SDK/UI adapter | action plus resulting events |

Never accept user_id, Identity session_id, roles or permissions from browser payload. Missing analytics session is resolved by server session builder, not trusted client identity.

## Ordering

Within one instance use validated client time and sequence. Across tabs, timestamps are best-effort; receive time/event_order are server evidence. Missing sequence numbers are gaps and are not renumbered. Correlate action and resulting transition with interaction_id.

## Lifecycle diagram

```
stateDiagram-v2
 [*] --> ConsentUnknown
 ConsentUnknown --> ConsentDenied: no opt-in
 ConsentUnknown --> AuthRequired: opt-in requested
 AuthRequired --> Collecting: Identity valid + consent current
 AuthRequired --> Disabled: Identity unavailable
 Collecting --> Collecting: event/navigation/interaction
 Collecting --> Idle: inactivity
 Idle --> Collecting: next accepted event
 Collecting --> Disabled: withdrawal/logout/revocation
 Disabled --> AuthRequired: fresh opt-in + login
```

## Logical ER diagram

```
erDiagram
 ANALYTICS_SESSION ||--o{ ANALYTICS_EVENT : groups
 CLIENT_INSTANCE ||--o{ ANALYTICS_EVENT : orders
 ANALYTICS_SESSION ||--o{ NAVIGATION : contains
 NAVIGATION ||--o{ ANALYTICS_EVENT : contextualizes
 INTERACTION ||--o{ ANALYTICS_EVENT : correlates
 ANALYTICS_CONSENT ||--o{ CONSENT_HISTORY : records
```

Diagrams are target logical models; current schema has not created these separate tables.
