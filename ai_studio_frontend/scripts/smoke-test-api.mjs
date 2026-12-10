#!/usr/bin/env node
/**
 * Unauthenticated smoke checks for the existing Tloomberg Market and SaaS edges.
 * This verifies DNS/TLS, edge routing, JSON responses and expected auth guards.
 * It does not test browser CORS, session cookies, Pro entitlements with a real user,
 * payment settlement, or data correctness.
 *
 * Usage:
 *   TLOOMBERG_MARKET_API_URL=https://market.example.com \
 *   TLOOMBERG_SAAS_API_URL=https://app.example.com \
 *   node scripts/smoke-test-api.mjs
 */

const marketBase = normalizeBase(process.env.TLOOMBERG_MARKET_API_URL);
const saasBase = normalizeBase(process.env.TLOOMBERG_SAAS_API_URL);

if (!marketBase || !saasBase) {
  console.error('Set both TLOOMBERG_MARKET_API_URL and TLOOMBERG_SAAS_API_URL.');
  process.exit(2);
}

function normalizeBase(value) {
  if (!value) return '';
  try {
    const url = new URL(value);
    if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password || url.search || url.hash || (url.pathname !== '/' && url.pathname !== '')) {
      throw new Error('Expected an HTTP(S) origin without path, query, or credentials.');
    }
    return url.origin;
  } catch (error) {
    console.error(`Invalid API origin "${value}": ${error.message}`);
    process.exit(2);
  }
}

const checks = [
  { name: 'Market overview', base: marketBase, path: '/api/v1/market/overview', statuses: [200], validate: (x) => x && typeof x.summary === 'object' && Array.isArray(x.top_ownership_changes) },
  { name: 'Market watch', base: marketBase, path: '/api/v1/market/watch?limit=1&offset=0', statuses: [200], validate: (x) => x && Array.isArray(x.rows) && typeof x.total === 'number' },
  { name: 'Instrument search', base: marketBase, path: '/api/v1/stocks/search?limit=1', statuses: [200], validate: (x) => x && Array.isArray(x.results) },
  { name: 'Shareholder search', base: marketBase, path: '/api/v1/shareholders/search?limit=1&offset=0', statuses: [200], validate: (x) => x && Array.isArray(x.rows) },
  { name: 'Investor search', base: marketBase, path: '/api/v1/portfolios/investors?limit=1', statuses: [200], validate: (x) => x && Array.isArray(x.investors) },
  { name: 'Commerce plan catalogue', base: saasBase, path: '/api/v1/plans', statuses: [200], validate: (x) => x && Array.isArray(x.plans) },
  { name: 'Identity session guard', base: saasBase, path: '/api/v1/auth/me', statuses: [200, 401], validate: (x) => x && (typeof x.authenticated === 'boolean' || typeof x.user === 'object' || typeof x.detail === 'string') },
  { name: 'SaaS feature guard', base: saasBase, path: '/api/v1/account/features', statuses: [401, 403], validate: (x) => x && typeof (x.detail || x.features) !== 'undefined' },
  { name: 'Workspace session/entitlement guard', base: saasBase, path: '/api/v1/workspace/summary', statuses: [401, 403], validate: (x) => x && typeof x.detail !== 'undefined' },
];

let failures = 0;
for (const check of checks) {
  const url = `${check.base}${check.path}`;
  try {
    const response = await fetch(url, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal: AbortSignal.timeout(12_000),
      redirect: 'manual',
    });
    const contentType = response.headers.get('content-type') || '';
    let payload = null;
    if (contentType.includes('application/json')) payload = await response.json().catch(() => null);
    const statusOk = check.statuses.includes(response.status);
    const shapeOk = statusOk && (!check.validate || check.validate(payload));
    if (!shapeOk) failures++;
    console.log(`${shapeOk ? 'PASS' : 'FAIL'} ${check.name.padEnd(38)} HTTP ${response.status} (expected ${check.statuses.join('/')}; ${payload === null ? 'non-JSON response' : 'JSON'})`);
    if (!shapeOk && payload?.detail) console.log(`     ${String(payload.detail).slice(0, 220)}`);
  } catch (error) {
    failures++;
    console.log(`FAIL ${check.name.padEnd(38)} ${error instanceof Error ? error.message : String(error)}`);
  }
}

console.log(`\n${checks.length - failures}/${checks.length} smoke checks passed.`);
if (failures) process.exit(1);
