# Phase 4 — Payments and subscriptions (Commerce Service)

The historical SaaS payment implementation has been retired from runtime.
**Commerce Service is the only owner** of payment orders, gateway attempts,
gateway events, subscriptions, refunds, payment reconciliation and plan
pricing. Caddy routes the public payment and subscription API prefixes to
`commerce-api`; the SaaS application does not mount payment or Wallet routers
and does not read/write Commerce financial tables.

- App: `commerce_service.api:app`
- PostgreSQL: `COMMERCE_DATABASE_URL`
- Migrations: `commerce_service/schema/001_commerce_core.sql`,
  `002_wallet_subscription_checkout.sql`, `003_commerce_admin.sql`
- Identity: session and verified-phone truth comes from private Identity
  introspection; Commerce persists only a non-secret same-UUID projection.

## Lifecycle

1. Commerce creates an order using the server-side plan price and snapshots
   both the amount and duration.
2. A verified phone and active Identity account are required before purchase.
3. A payment attempt is persisted before any provider network call; unknown
   outcomes are retained and block switching to Wallet until reconciled.
4. A callback/return is only a notification. Commerce verifies the payment
   directly with the provider using the official contract.
5. Exact provider event replays are idempotent. Reuse of an event ID with
   different order/payload data is rejected.
6. The order-paid transition, payment attempt, gateway event and subscription
   activation are committed atomically. Renewals extend from the latest active
   subscription end date instead of truncating previously paid time.

## Routes

- `POST /payments/orders`
- `POST /payments/orders/{order_id}/checkout`
- `GET /payments/orders/{order_id}`
- `POST /payments/providers/{provider}/return`
- `GET /plans`, `GET /subscriptions`
- Financial administration is in Commerce under `/admin/*`.

## Provider status

SnapPay and DigiPay remain fail-closed with `PaymentNotConfigured`. API
endpoints, signature algorithms, callback fields and refund requests are not
guessed. Live adapters require the merchant's current official integration
pack, merchant onboarding, sandbox credentials and successful callback/
reconciliation tests. Refund execution, partial-refund policy and live
settlement reconciliation remain release work.

## Migration and tests

`scripts/migrate_saas_commerce.py` is dry-run by default. It verifies source
and target database names, reads the legacy SaaS database read-only, refuses
a non-empty target and verifies table counts and wallet bucket totals. It does
not delete source rows. Run only after backup, a reconciled dry run and an
approved maintenance window.

Commerce PostgreSQL/API tests cover server-priced order creation, verified
phone gating, gateway settlement/replay, ambiguous provider outcomes,
wallet fallback protection, subscription activation and financial admin
RBAC/MFA/audit. CI applies the independent checksummed Commerce migrations.
