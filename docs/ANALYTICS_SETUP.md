# Analytics Service setup

## Ownership and privacy boundary

Analytics Service owns analytics consent, event ingestion, retention and analytics reporting/audit. SaaS API may compose browser-facing account and admin pages, but it must not write Analytics tables or keep a parallel analytics event/consent store. Identity remains the source of authentication and account identity. CRM customer support records and Commerce financial ledgers are not analytics event stores.

The public Analytics route family is /api/v1/analytics/*. Caddy routes that prefix to the independent Analytics Service and strips the prefix before forwarding. The Analytics service therefore handles its own /consent and /events endpoints. Keep the service host and internal token private.

## Browser SDK defaults

The public browser SDK lives in docs/analytics.js and reads docs/analytics-config.js. The checked-in configuration deliberately sets apiBase to an empty string, so the SDK remains disabled and no browser events are sent to a production endpoint by default.

Do not enable collection by putting a private API key or service token in the public JavaScript. When an approved public HTTPS API origin is provisioned, set only that public origin in apiBase, for example https://api.your-approved-domain.tld. The SDK appends /api/v1/analytics; do not repeat that path in the configured origin.

Before enabling the SDK, verify:
- the endpoint is publicly reachable over HTTPS through the approved edge route;
- the browser's authentication/session mechanism and CSRF/origin protections match the deployed Caddy/API configuration;
- the Analytics Service enforces consent before accepting non-essential events;
- anonymous identifiers are not used to bypass a denied or withdrawn consent state;
- event properties are minimized and do not include passwords, OTPs, session tokens, bank/payment credentials, private ticket content or unnecessary direct identifiers.

## Consent and event lifecycle

Consent belongs to Analytics Service. The application must obtain/update consent using the service's consent contract before recording non-essential product events. Withdrawal must be propagated to Analytics and respected by subsequent SDK calls. The SDK should remain disabled until the public endpoint, consent workflow, privacy notice and retention policy are approved together.

Use a minimal allow-listed event schema. Avoid arbitrary DOM snapshots, keystrokes, form values, full URLs containing query strings, and free-form customer text. Do not send financial transaction details or support message content. The Analytics Service owns retention/deletion according to the approved privacy policy.

## Deployment and testing

- Deploy Analytics with its own image, PostgreSQL database, migration role/runtime role and private service credentials.
- The SaaS BFF/Gateway forwards only the browser route and required identity context; it does not share the SaaS database connection with Analytics.
- Run Analytics Service API/database tests and the browser SDK tests separately.
- Run python tools/validate_pages_preview.py before publishing the static Pages artifact. It fails if local assets are broken, private material is found, JavaScript syntax/tests fail, or apiBase is not empty.
- Production activation requires an approved HTTPS origin, tested consent/withdrawal flow, privacy notice, retention and deletion controls, and a real external release review. A green browser/unit test is not approval to begin collection.
