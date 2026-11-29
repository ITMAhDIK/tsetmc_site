# Phase 6 — CRM and Support Service

## Canonical owner

Customer relationship management and Support (tickets, conversations,
internal notes and FAQ) are owned exclusively by the independent **CRM
Service**. Support is not mounted inside the SaaS API and has no separate SaaS
ticket repository in the running application.

- Application: `crm_service.api:app`
- Database: `CRM_DATABASE_URL`, separate from SaaS, Identity, Commerce and
  Analytics.
- Migrations: `crm_service/schema/001_crm_core.sql` and
  `002_support_tickets.sql`.
- Caddy routes `/api/v1/crm/*` and `/api/v1/support/*` to `crm-api`.

## CRM behavior

CRM owns its customer projection, lifecycle stage, staff assignment,
append-only interaction timeline, follow-ups and audit records. When an
authenticated user reaches CRM, CRM introspects the session through Identity
and upserts only non-secret customer attributes (stable user UUID, username,
display name, active status, verification flags and creation timestamp) into
its own database. It has no Identity database connection and no cross-service
foreign keys. Assignment eligibility is checked against Identity's private
role contract, so CRM never maintains a second authority for staff roles.

## Support behavior

- Public FAQ reads expose published articles only.
- Customers can create a ticket, list their own tickets, inspect their own
  conversations and reply.
- Ticket and initial message are created in one CRM transaction.
- A per-user 24-hour creation quota is serialized with a PostgreSQL
  transaction-scoped advisory lock.
- Staff with `tickets.manage` can list the queue, inspect conversations,
  assign tickets to active support/admin/superadmin users, change status,
  reply publicly and add private internal notes.
- `faq.manage` gates FAQ creation, editing and publication.
- Staff operations require recent MFA and produce CRM audit records.
- Customer queries have an explicit SQL predicate excluding internal notes.
  Message/FAQ content is plain text and must not be rendered as trusted HTML.

## API surface

- `GET /support/faq`
- `GET /support/tickets`, `POST /support/tickets`
- `GET /support/tickets/{ticket_id}`,
  `POST /support/tickets/{ticket_id}/messages`
- `GET /support/manage/tickets`,
  `GET /support/manage/tickets/{ticket_id}`
- `POST /support/manage/tickets/{ticket_id}/assign`
- `PATCH /support/manage/tickets/{ticket_id}/status`
- `POST /support/manage/tickets/{ticket_id}/messages`
- `POST /support/manage/tickets/{ticket_id}/internal-notes`
- `GET /support/manage/faq`, `POST /support/manage/faq`,
  `PATCH /support/manage/faq/{article_id}`
- CRM directory, interaction and follow-up APIs remain under `/crm/*`.

## Safe migration from legacy SaaS tables

`scripts/migrate_legacy_support.py` supports explicit `--dry-run` and
`--apply`. It verifies source/target database identities, commits its
connection checks before starting transactions, forces the source snapshot
read-only, preserves ticket/message/FAQ IDs and ticket numbers, checks copied
row parity and sequence state, and never deletes or modifies source rows.
Review the dry-run inventory and take a backup before applying in a controlled
maintenance window. Existing CRM customer/profiles/interactions/follow-ups
can be migrated with `scripts/migrate_legacy_crm.py`; it is also dry-run first.

## Not included

Attachments, automated email/SMS delivery, SLA timers, canned responses,
customer satisfaction surveys, staff/customer frontend and advanced
device/IP spam scoring are not included. These do not change the service
ownership boundary.

## Validation

CRM has independent unit/API/architecture checks and PostgreSQL-backed
Support tests for customer scoping, atomic ticket creation, per-user quota,
MFA/RBAC, FAQ publication, audit records and internal-note confidentiality.
A cross-service test checks CRM/Support alongside the independent Market
service and verifies the Market database remains read-only.
