# Tloomberg — Verified Backend API Integration Map

This document describes the backend contracts used by this frontend after integration. Routes were checked against the current `ITMAhDIK/tsetmc_site` repository, including `Caddyfile.market`, `Caddyfile.saas`, service API modules, `site_api/dispatch.py`, `server.py`, and the Workspace/Commerce service code. A service being present in the repository does not by itself mean that its production host, data source, secrets, or CORS settings are already deployed.

## 1. Separate API origins and credentials

| Frontend target | Setting | Routes | Browser credentials |
|---|---|---|---|
| Market | `VITE_API_BASE` / `tloomberg-api-base` | Market overview/watch, stock detail, screener, Market Data, Ownership, Portfolio, admin read paths | `omit` |
| Identity + Commerce + SaaS Account | `VITE_AUTH_API_BASE` / `tloomberg-auth-api` | `/api/v1/auth/*`, `/api/v1/account/*`, `/api/v1/plans`, `/api/v1/subscriptions`, `/api/v1/payments/*`, `/api/v1/wallet/*` | `include` |
| Workspace | `VITE_WORKSPACE_API_BASE` / `tloomberg-workspace-api` | `/api/v1/workspace/*` | `include` |

Workspace defaults to the Identity/SaaS origin because `Caddyfile.saas` routes the versioned Workspace prefix on that edge. `Caddyfile.market` also has a Workspace route, but do not split Identity and Workspace across unrelated sites unless the cookie domain, SameSite behavior, CORS allowlists and CSRF checks have been configured and tested together.

The Market Data, Ownership and Portfolio FastAPI services set `allow_credentials=False`; the Market/Ownership/Portfolio/Screener requests therefore deliberately omit cookies. Identity and Workspace require the HttpOnly `tloomberg_session` cookie and credentialed CORS.

## 2. Vite development proxy

Set `MARKET_API_PROXY_TARGET` to the Market API or Market Caddy origin and `SAAS_API_PROXY_TARGET` to the SaaS Caddy origin. The Vite proxy sends auth, Account, Commerce and normally Workspace prefixes to the SaaS edge; other `/api/v1/*` calls go to Market. `WORKSPACE_API_PROXY_TARGET` can override Workspace routing. The local session proxy rewrites an upstream cookie Domain to `localhost` for development only. Add `http://localhost:3000` to the Identity, SaaS Core, Commerce and Workspace development Origin checks for cookie-authenticated mutations. In production, set `VITE_*` origins at build time instead of depending on Vite proxy behavior.

## 3. Market and instruments

| Method | Path | Backend owner |
|---|---|---|
| GET | `/api/v1/market/overview` | Market |
| GET | `/api/v1/market/watch` | Market |
| GET | `/api/v1/market/instruments` | Market Data (`q`, `market`, `limit`, `offset`; returns stable `ins_code`) |
| GET | `/api/v1/market/instruments/{symbol}` | Market Data |
| GET | `/api/v1/stocks/search` | Market Data |
| GET | `/api/v1/stocks/{symbol}` | Market |
| GET | `/api/v1/stocks/{symbol}/prices` | Market Data |
| GET | `/api/v1/stocks/{symbol}/corporate-actions` | Market |
| GET | `/api/v1/stocks/{symbol}/data-quality` | Market |

`market/watch` supports search, market, sort, pagination and the official `group_code` filter. The current rebuilt market page exposes search and market tabs, but does not yet expose a sector-group selector. Prices and stock search are routed to Market Data by `Caddyfile.market`.

## 4. Ownership and shareholder intelligence

| Method | Path | Backend owner |
|---|---|---|
| GET | `/api/v1/stocks/{symbol}/shareholders` | Ownership |
| GET | `/api/v1/stocks/{symbol}/ownership-series` | Ownership |
| GET | `/api/v1/shareholders/search` | Ownership |
| GET | `/api/v1/shareholders/observation-history` | Ownership |

Preserve `group_key`, `id_scheme`, `shareholder_id`, resolution basis and all returned source fields. Display names are not stable identities. The frontend must not deduplicate records by shareholder name or recompute identity resolution.

## 5. Portfolio reconstruction and investor network

| Method | Path | Parameters |
|---|---|---|
| GET | `/api/v1/portfolios/investors` | `q`, `limit`, `sort_by` |
| GET | `/api/v1/portfolios/{investor_id}` | `as_of_date` |
| GET | `/api/v1/portfolios/{investor_id}/history` | `ins_code`, `as_of_date`, `limit`, `offset` |
| GET | `/api/v1/investor-network` | `days`, `limit`, `min_score` |

The network endpoint returns Sidecar-backed `nodes`, `edges`, `groups`, counts, truncation and methodology information. Render returned nodes/edges and evidence; never fabricate links or infer proven common control from shared disclosures.

## 6. Screener and saved filters

| Method | Path | Contract |
|---|---|---|
| POST | `/api/v1/screener/query` | `{ logic, conditions, sort_by, sort_dir }` |
| POST | `/api/v1/screener/export` | Same AST; binary XLSX response |
| GET | `/api/v1/screener/saved-filters` | `{ filters: [{ id, name, filter_ast_json }] }` |
| POST | `/api/v1/screener/saved-filters` | `{ name, filter_ast }` |

Important correction: the legacy Market API expects `filter_ast` when creating a saved filter and returns `filter_ast_json` when listing saved filters. It does not use `{ name, filter }` / `filter_json`. The implementation now reads and writes the backend field names. Saved-filter persistence may be unavailable in deployments where `MARKET_PUBLIC_READ_ONLY=true`; the query and XLSX endpoints are separately allowed as side-effect-free screening operations. Errors from unavailable saved-filter operations should remain visible and must not be hidden with fixtures.

## 7. Legacy default watchlist vs Pro Workspace

| Method | Path | Notes |
|---|---|---|
| GET | `/api/v1/watchlists/default` | Market Sidecar list |
| POST | `/api/v1/watchlists/default/symbols` | Sidecar mutation |
| DELETE | `/api/v1/watchlists/default/symbols/{symbol}` | Sidecar mutation |

The default watchlist routes are not included in the public-read allowlist in `site_api/dispatch.py`; deployments with `MARKET_PUBLIC_READ_ONLY=true` reject even the default-list read. Therefore the rebuilt frontend redirects the legacy `/watchlist` URL to `/watchlist-pro` and uses authenticated Pro Workspace lists for durable personal watchlists.

## 8. Pro Workspace — authenticated and server-entitled

All calls below use the Workspace base and include the session cookie. The service checks the Identity principal and Pro entitlement server-side.

| Method | Path | Body / response |
|---|---|---|
| GET | `/api/v1/workspace/summary` | counts for lists, symbols and followed entities |
| GET / POST | `/api/v1/workspace/watchlists` | POST `{ name, description }` |
| GET / DELETE | `/api/v1/workspace/watchlists/{list_id}` | detail `{ watchlist, items }` or delete |
| POST / DELETE | `/api/v1/workspace/watchlists/{list_id}/symbols` and `.../{instrument_key}` | POST `{ instrument_key, symbol, note }` |
| GET / POST | `/api/v1/workspace/entities` | follow `{ entity_type, display_name, id_scheme, shareholder_id, instrument_key, note }` |
| DELETE | `/api/v1/workspace/entities/{entity_id}` | unfollow |
| GET | `/api/v1/workspace/entities/{entity_id}/dossier` | investor dossier; company dossier currently returns 501 |
| GET | `/api/v1/workspace/entities/{entity_id}/history` | `{ snapshots: [...] }` |
| GET / POST | `/api/v1/workspace/alerts` | POST `{ scope, scope_id, event_type, threshold, comparison_window, cooldown_seconds, channels, is_enabled }` |
| GET | `/api/v1/workspace/alert-events` | `limit`, `offset` |

Investor identity is `(id_scheme, shareholder_id)`. Company identity uses the instrument key expected by the current Workspace API. Workspace-owned records are private to the authenticated user. A 401 means no valid session; a 403 can mean the account does not have the required Pro entitlement.

## 9. Identity and Commerce

`Caddyfile.saas` strips `/api/v1` for the Identity and Commerce prefixes and uses `handle_path` to strip it for SaaS Core account routes. The browser paths remain versioned while the underlying FastAPI routes use unversioned prefixes.

| Method | Browser path | Actual Identity/Commerce route |
|---|---|---|
| POST | `/api/v1/auth/login` | `POST /auth/login` (username/password) |
| GET | `/api/v1/auth/me` | `GET /auth/me` |
| GET | `/api/v1/account/preferences` | `GET /account/preferences` (SaaS Core) |
| PATCH | `/api/v1/account/preferences` | `PATCH /account/preferences` (SaaS Core) |
| GET | `/api/v1/account/features` | `GET /account/features` (SaaS Core) |
| POST | `/api/v1/auth/logout` | `POST /auth/logout` |
| POST | `/api/v1/auth/phone/request` | `POST /auth/phone/request` |
| POST | `/api/v1/auth/phone/verify` | `POST /auth/phone/verify` |
| GET | `/api/v1/plans` | `GET /plans` |
| GET | `/api/v1/subscriptions` | `GET /subscriptions` |
| POST | `/api/v1/payments/orders` | `POST /payments/orders` |
| POST | `/api/v1/payments/orders/{id}/checkout` | `POST /payments/orders/{id}/checkout` |
| GET | `/api/v1/payments/orders/{id}` | `GET /payments/orders/{id}` |
| GET | `/api/v1/wallet/referrals` | `GET /wallet/referrals` |

Password login calls `/api/v1/auth/login` with `{ username, password }`. Phone login calls `phone/request` with `purpose: login`, then `phone/verify` with `{ phone, purpose: login, otp }` containing six ASCII digits. Successful verification sets the HttpOnly `tloomberg_session` cookie. `GET /auth/me` returns role, user, roles, permissions and MFA flags; it does not return commercial entitlements. The frontend now calls the authenticated SaaS Core `GET /api/v1/account/features` route, which returns server-resolved `{ features: { premium_analytics, ownership_graphs, investor_history } }`. The chart and Investor History UI gates use these values and fail closed when that route is unavailable. Workspace separately enforces `premium_analytics` on every Workspace API call. However, the inspected Market, Ownership and Portfolio read endpoints are unauthenticated at their service routes. The frontend entitlement gate is therefore only a UI gate for those routes; it does not secure direct HTTP access. Add service-side session/entitlement enforcement before treating market/ownership/portfolio data as subscriber-only.

Plan titles, codes, durations and Toman prices come from `GET /plans`; subscriptions come from the caller-scoped `GET /subscriptions`. Order creation body is `{ plan_code }` and requires an `Idempotency-Key` header. Checkout body is `{ provider: snappay | digipay }`.

**Payment limitation:** The current Commerce repository explicitly keeps SnapPay and DigiPay adapters disabled (`PaymentNotConfigured`) until official merchant integration packs, credentials and sandbox verification exist. The frontend sends a real server request and shows the server's 503 response; it never simulates successful payment.

## 10. Administration and protected routes

The baseline Market API exposes read paths `/api/v1/admin/overview`, `/manifests`, `/errors` and `/identity/queue`, but the documented baseline dispatcher does not receive a user/session and these endpoints are a security blocker unless the deployment protects them elsewhere. The rebuilt Admin page therefore does not call these legacy endpoints. When `MARKET_PUBLIC_READ_ONLY=true`, admin paths are hidden with 404. Do not treat frontend visibility as authorization. Ingestion trigger and identity resolve mutation routes intentionally return HTTP 501.

## 11. Indices

The inspected backend does not currently expose a production sector-index API. The indices page therefore remains an explicit integration-ready status view. No client-generated index values, returns or historical charts are shown.

## 12. CORS, cookies and deployment requirements

For a separate frontend origin, add its exact HTTPS origin to the appropriate service allowlists: `MARKET_ALLOWED_ORIGINS`, `MARKET_DATA_ALLOWED_ORIGINS`, `OWNERSHIP_ALLOWED_ORIGINS`, `PORTFOLIO_ALLOWED_ORIGINS`, `SCREENER_ALLOWED_ORIGINS`, `IDENTITY_ALLOWED_ORIGINS`, `SAAS_ALLOWED_ORIGINS`, `COMMERCE_ALLOWED_ORIGINS`, and `WORKSPACE_ALLOWED_ORIGINS`. Each service's `*_TRUSTED_HOSTS` setting must contain the API hostnames that actually reach the service (typically the Market or SaaS Caddy/API hosts), not the frontend Origin copied blindly. Identity/Workspace credentialed CORS must specify the exact frontend Origin.

The Identity cookie is HttpOnly, Secure and SameSite=Lax. For sibling subdomains, set `IDENTITY_COOKIE_DOMAIN` only to the actual verified parent domain and include the app hostname in `IDENTITY_TRUSTED_HOSTS`. A Cloud Run `*.run.app` hostname is cross-site relative to a separately hosted SaaS custom domain; CORS alone does not resolve SameSite cookie restrictions. Prefer serving the frontend through the SaaS Caddy origin or a sibling subdomain under the same registrable domain.
