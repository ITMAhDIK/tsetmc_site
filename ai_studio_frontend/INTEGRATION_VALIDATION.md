# Tloomberg Frontend — Integration & Verification Report

## Scope completed

The Google AI Studio React/TypeScript frontend has been wired to the API contracts already present in `ITMAhDIK/tsetmc_site`. This is a frontend integration only; it does not create or change backend databases, market data, calculations, or microservices.

## API integration corrections

- Added separate Market, Identity/SaaS and Workspace API origins.
- Kept Market/Ownership/Portfolio/Screener requests cookie-free (`credentials: omit`) and Identity/Workspace requests session-cookie authenticated (`credentials: include`).
- Matched the Caddy route prefixes and account/commerce paths to the current backend.
- Saved screener filters now send `filter_ast` and read `filter_ast_json`.
- Pro Workspace watchlist additions use the stable `instrument_key` returned as `ins_code`, not a display symbol as identity.
- Account feature gates read `/api/v1/account/features` from the authenticated SaaS edge.
- Wallet referral rendering reads the server field `code`.
- Disabled legacy admin API calls in the frontend because the corresponding baseline routes are not endpoint-level protected by Identity role checks. Admin remains a safe, explicit unavailable/blocked screen until the backend adds the required authorization boundary.
- Legacy `/watchlist` now redirects to `/watchlist-pro`, because the Sidecar default-watchlist routes are not in the public-read allowlist on a read-only Market deployment.

## Tests actually run in the preparation environment

- TypeScript parser validation: 32 `.ts` / `.tsx` files parsed, 0 syntax diagnostics.
- API client + formatter tests: 15 passed, 0 failed.
- Smoke test script syntax: `node --check scripts/smoke-test-api.mjs` passed.
- ZIP integrity: `unzip -t` passed.

## Build limitation in the preparation environment

A local production build could not be completed because the package registry was unreachable during installation (`EAI_AGAIN` while resolving `registry.npmjs.org`). The GitHub Actions workflow added for the `main` branch installs dependencies on a GitHub-hosted runner, runs the frontend tests, builds Vite, creates the SPA `404.html` fallback and deploys the Pages artifact. The actual workflow result is authoritative for production build status.

## Live service verification still required

The Market API and SaaS API domains were not supplied in the integration task. The smoke test is ready but has not been run against live production origins. Browser CORS, cookie, sign-in and entitlement behavior must also be tested from the deployed frontend origin with a real test account.

## Backend capabilities not silently simulated

- Sector index API: not present in the inspected backend; the page remains an explicit status/placeholder view.
- SnapPay and DigiPay: Commerce returns `PaymentNotConfigured`/503 until merchant credentials and provider integration are configured.
- Workspace company dossier: backend currently returns 501.
- Premium entitlements: Workspace enforces them server-side; UI-only gates do not protect public Market/Ownership/Portfolio endpoints. The backend needs per-service enforcement if those reads must be subscriber-only.
- Admin: no unprotected legacy admin requests are made from this frontend.

## Deployment environment configuration

The GitHub Pages workflow reads optional repository Variables (not Secrets) named `VITE_API_BASE`, `VITE_AUTH_API_BASE`, and `VITE_WORKSPACE_API_BASE`. These values must be HTTPS origins only. Do not put API passwords, session secrets or provider credentials in `VITE_*` variables.
