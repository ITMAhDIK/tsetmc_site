# Pro Workspace

The Pro Workspace is a private user service.

- Product requirements: [PRODUCT_SPEC.md](PRODUCT_SPEC.md)
- Delivery gates: [ROADMAP.md](ROADMAP.md)
- Security model: [THREAT_MODEL.md](../../user_workspace_service/THREAT_MODEL.md)
- Database schema: [001_workspace_core.sql](../../user_workspace_service/schema/001_workspace_core.sql)

## Implemented in this branch

- Workspace-owned PostgreSQL schema, migration runner and isolated runtime container.
- Identity session introspection and Commerce `premium_analytics` entitlement check on API requests.
- User-scoped watchlist and followed-identity CRUD APIs.
- Pro watchlist and "پورتفوی من" UI navigation/pages.
- Follow star in both shareholder tables inside the stock detail page, keyed by exact `id_scheme + shareholder_id`.
- Investor dossier proxy to the existing read-only Portfolio API, with separate confirmed/probable values and positions.
- Caddy same-origin route and production Compose service definitions.

## Explicitly incomplete

- Company dossier/valuation endpoint (returns HTTP 501).
- Portfolio service deployment: set `PORTFOLIO_SERVICE_URL` to the actual private Portfolio API origin; the current SaaS Compose file does not define `portfolio-api`.
- Relationship graph/overlap scoring and UI.
- Alert evaluator/worker, Notification ingest, delivery state and user-facing alert controls beyond creating/listing rules/events.
- Following stars on every investor/holder page outside the stock detail tables.
- Browser rendering, backend integration tests, database migration execution, staging and production release verification.

## Deployment prerequisites

1. Provision a dedicated PostgreSQL database and a pre-created low-privilege role; set `WORKSPACE_MIGRATION_DATABASE_URL`, `WORKSPACE_DATABASE_URL`, `WORKSPACE_EXPECTED_DATABASE_NAME` and `WORKSPACE_APP_DATABASE_ROLE`.
2. Build and publish `Dockerfile.workspace`, then set an immutable `WORKSPACE_API_IMAGE`.
3. Set Identity and Commerce private service origins/tokens; tokens must be independently provisioned and at least 32 characters.
4. Set `PORTFOLIO_SERVICE_URL` to the real Portfolio service endpoint if investor dossier reads should work.
5. Validate Compose/Caddy configuration, apply migrations in staging, run auth/tenant tests and browser smoke tests before enabling production.

The UI's Pro gate is a convenience. The Workspace API independently validates Identity session and active Commerce entitlement for every private endpoint.
