# Notification Service — Phase 11

## Scope and ownership

The Notification Service is an independently deployable FastAPI API and delivery worker.
It owns notification inbox records, delivery preferences, idempotency keys, delivery
attempts, retry/dead-letter state and notification audit events in its own PostgreSQL
database. It does not own user credentials or contact details.

Identity remains the source of truth for sessions and verified contact channels.
The Notification API introspects user sessions using the regular private Identity
service credential. The worker retrieves only verified phone/email destinations from
`GET /internal/notification-contact/{user_id}`, protected by the separate
`NOTIFICATION_IDENTITY_SERVICE_TOKEN` credential. The endpoint never returns
unverified contact destinations or account contacts for inactive users.

## Delivery model

Notification creation is asynchronous. Internal services call
`POST /internal/notifications` with `X-Notification-Token`; the route is hidden
from OpenAPI and blocked by the public Caddy edge. Requests have a bounded recipient
list, allowlisted template key, JSON payload, explicit channels and mandatory
idempotency key. Reusing a key with a different request returns HTTP 409.

A database-backed worker claims due work with PostgreSQL
`FOR UPDATE SKIP LOCKED` and a five-minute lease. Only failures known to have
happened before provider acceptance, or provider-declared safe rejections, are
retried with bounded exponential backoff. Permanent rejections move to `dead`.
An outcome that may have been accepted by an external provider moves to
`uncertain`; expired worker leases are also quarantined as `uncertain` rather
than automatically reclaimed. This prevents a worker crash after provider
acceptance from causing a blind second send. An operator must reconcile the
provider's delivery log before explicitly moving an uncertain row back to
`pending`; a PostgreSQL trigger records that replay in the notification audit log.

SMS requests always carry the stable delivery UUID as the `Idempotency-Key`
header. The generic webhook adapter does **not** assume that the endpoint honors
it. Automatic retry after an ambiguous SMS outcome is disabled by default and
is enabled only when `NOTIFICATION_SMS_WEBHOOK_IDEMPOTENCY_SUPPORTED=true` is
set after verifying the upstream provider's documented contract and performing
a duplicate-request sandbox test. A configuration flag is an operator attestation,
not proof supplied by CI. Without that verified contract, an ambiguous SMS
attempt becomes `uncertain`.

SMTP receives a deterministic Message-ID and X-Tloomberg-Delivery-ID for
correlation only; neither header makes SMTP idempotent. A connection loss while
sending DATA is treated as an unknown outcome and is not automatically retried.
Do not promise exactly-once delivery for SMTP or for an SMS endpoint whose
idempotency behavior has not been verified.

Supported channels:
- **In-app:** durable inbox, read receipts and per-user opt-out.
- **Email:** SMTP with STARTTLS and verified Identity email only.
- **SMS:** HTTPS bearer-token webhook adapter and verified Identity phone only.
  The webhook hostname must exactly match one of
  `NOTIFICATION_SMS_WEBHOOK_ALLOWED_HOSTS`. Each DNS lookup used for connection
  setup validates every A/AAAA answer as globally routable, then pins the TCP
  connection to the selected IP. TLS SNI and certificate hostname verification
  continue to use the original allowlisted hostname; the HTTP Host header also
  retains that hostname. No second DNS lookup is used by the socket connect,
  and redirects are never followed. Configure the hostname allowlist in the
  protected deployment environment alongside the URL.

The initial allowlisted templates are welcome, security alert, payment receipt,
subscription expiry and product update. User-controlled template HTML is not accepted;
template variables are allowlisted and HTML-escaped. Marketing delivery is opt-in
and no marketing template is enabled by default.

## API

- `GET /notifications` — authenticated user's own inbox.
- `PATCH /notifications/{id}/read` — mark own visible inbox item read.
- `GET /notifications/preferences` and `PUT /notifications/preferences`.
- Private `POST /internal/notifications` — trusted service enqueue.

The public API is routed at `/api/v1/notifications/*`; the service internally
serves `/notifications/*`. Internal enqueue is reachable only on the backend network.

## Deployment and migration

- Dedicated database: `tloomberg_notifications`.
- Dedicated migration runner with checksum verification and explicit expected DB name.
- Low-privilege runtime role, separate API and worker containers, non-root UID 10010.
- Production containers are read-only, have no Linux capabilities, and run on the
  private backend network.
- Configure SMTP and SMS provider credentials in the protected deployment secret store.
  Set `NOTIFICATION_SMS_WEBHOOK_ALLOWED_HOSTS` to the exact comma-separated public
  hostnames used by the SMS URL. Keep
  `NOTIFICATION_SMS_WEBHOOK_IDEMPOTENCY_SUPPORTED=false` unless the actual SMS
  provider has a documented, verified idempotency contract; the repository
  example file contains placeholders only.

## Verification

The Notification workflow applies/checks the isolated PostgreSQL schema, tests
idempotency, concurrent queue claims, stale-lease rejection, transient provider retry,
channel opt-outs, per-user inbox isolation, in-app delivery, forged internal-token
rejection, DNS/redirect SSRF guards, Identity contact boundaries, provider transport
requirements and local/production Compose validity. The repository security workflow also scans Notification code,
audits dependencies, builds the non-root image and validates the production edge route.

## Cutover notes

The existing Identity OTP outbox/SMS worker remains a separate component; this phase
does not silently move login/verification OTP into the Notification Service. That
Kavenegar worker is independently hardened: it sends a persisted Kavenegar `localid`
on each attempt, uses the documented provider-side duplicate suppression contract,
pins HTTPS to a validated public IP while verifying TLS against
`api.kavenegar.com`, refuses redirects and quarantines expired leases as
`uncertain`. Its separate Identity and legacy SaaS migrations must be applied by
their own migration runners. Business-event messages continue to use the Notification
Service's generic HTTPS webhook adapter and its separate opt-in idempotency contract. Likewise, business-event publishers (payment,
subscription, CRM and account lifecycle) must be enabled with their own service tokens
and stable event IDs before those events are sent to customers. The Notification API
and worker are ready to receive those events, but no production provider or real
customer message is activated by CI.


## Delivery outcome operations

The worker has three materially different terminal outcomes:

- `sent`: the provider returned a successful response and the result was persisted.
- `dead`: a permanent rejection occurred, or retryable known failures exhausted their retry budget.
- `uncertain`: provider acceptance cannot be determined, or a worker lease expired while a send was in flight.

Never replay `uncertain` deliveries just to clear the queue. First use the configured provider's delivery lookup/logs to determine whether the stable delivery UUID was accepted. Only after that reconciliation should an operator explicitly update the row from `uncertain` to `pending`; the database trigger writes an audit event recording the database operator, delivery ID, channel and preceding error. Keep the provider's evidence reference with the incident/change record.

The Notification adapter currently exposes a generic HTTPS SMS webhook and SMTP. The repository does not establish which real SMS gateway is deployed for this worker, nor does it prove that a configured upstream gateway deduplicates repeated `Idempotency-Key` values. Do not enable provider-idempotent retries based only on the presence of the header.
