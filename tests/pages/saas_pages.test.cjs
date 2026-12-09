const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.resolve(__dirname, '..', '..');
const read = relative => {
  const content = fs.readFileSync(path.join(root, relative), 'utf8');
  if (relative === 'docs/index.html') {
    const sourcePath = path.join(root, 'frontend', 'dashboard.jsx');
    if (fs.existsSync(sourcePath)) return content + '\n' + fs.readFileSync(sourcePath, 'utf8');
  }
  return content;
};
const inlineScripts = html => [...html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/gi)]
  .map(match => match[1].trim())
  .filter(Boolean);

test('login and admin pages contain valid inline JavaScript', () => {
  for (const page of ['docs/saas/index.html', 'docs/saas/admin.html']) {
    const scripts = inlineScripts(read(page));
    assert.ok(scripts.length > 0, page + ' has an inline app script');
    scripts.forEach((script, index) => {
      assert.doesNotThrow(() => new vm.Script(script), page + ' script ' + index);
    });
  }
});

test('browser auth uses same-origin API and never falls back to demo authentication', () => {
  const html = read('docs/saas/index.html');
  assert.match(html, /name="tloomberg-auth-api" content="same-origin"/);
  assert.match(html, /window\.location\.hostname\.endsWith\('\.github\.io'\) \? '' : window\.location\.origin/);
  assert.match(html, /const DEMO_OTP_MODE = false/);
  assert.doesNotMatch(html, /const DEMO_OTP_MODE = true/);
  assert.match(html, /maxlength="6"/);
  assert.match(html, /\/api\/v1\/auth\/phone\/request/);
  assert.match(html, /\/api\/v1\/auth\/phone\/verify/);
  assert.match(html, /PRIVACY_VERSION/);
  assert.match(html, /ثبت‌نام تا زمان انتشار نسخهٔ نهایی/);
});

test('market dashboard has indices to the right of market, value sorting and a native named-group selector', () => {
  const html = read('docs/index.html');
  assert.match(html, /\{ id: 'indices', label: 'شاخص‌ها' \},\s*\{ id: 'market', label: 'نمای کلی بازار' \}/);
  assert.match(html, /function IndicesPage\(\)/);
  assert.match(html, /\{page === 'indices' && <IndicesPage \/>\}/);
  assert.match(html, /const initialSortBy = .*: 'market_value';/);
  assert.match(html, /qs\.set\('group_code', selectedSector\)/);
  assert.match(html, /aria-label="دسته‌بندی بر اساس گروه بورسی"/);
  assert.match(html, /<option value="">همهٔ گروه‌ها<\/option>/);
  assert.doesNotMatch(html, /جستجو و دسته‌بندی بر اساس گروه بورسی/);
  assert.doesNotMatch(html, /watchGroupQuery|matchingWatchGroups/);
  assert.match(html, /className="market-index-shortcut" onClick=\{onOpenIndices\}/);
});

test('Pro personal portfolio and watchlist navigation is visible before entitlement resolves', () => {
  const html = read('docs/index.html');
  assert.match(html, /\{ id: 'my-portfolio', label: 'پورتفوی من' \}/);
  assert.match(html, /\{ id: 'watchlist-pro', label: 'واچ‌لیست' \}/);
  const nav = html.match(/const NAV_PAGES = \[([\s\S]*?)\];/);
  assert.ok(nav, 'main navigation is present');
  const navIds = [...nav[1].matchAll(/\{ id: '([^']+)', label:/g)].map((match) => match[1]);
  assert.deepEqual(navIds, ['indices', 'market', 'stock', 'shareholders', 'portfolio', 'investor-history', 'investor-network', 'my-portfolio', 'watchlist-pro', 'account']);
  assert.match(html, /NAV_PAGES\.map\(n => \(/);
  assert.doesNotMatch(html, /NAV_PAGES\.filter\(n => !\['my-portfolio','watchlist-pro'\]/);
  assert.match(html, /page === 'my-portfolio' && \(proEntitled \?/);
  assert.match(html, /page === 'watchlist-pro' && \(proEntitled \?/);
});

test('custom search suggestion lists support Up, Down, Enter and Escape keyboard navigation', () => {
  const html = read('docs/index.html');
  assert.match(html, /function handleSearchDropdownKeyDown\(/);
  assert.match(html, /event\.key === 'ArrowDown' \|\| event\.key === 'ArrowUp'/);
  assert.match(html, /event\.key === 'Enter'/);
  assert.match(html, /event\.key === 'Escape'/);
  assert.match(html, /activeQuickSearchIndex/);
  assert.match(html, /activeSectorGroupIndex/);
  assert.match(html, /activeSuggestionIndex/);
  assert.match(html, /aria-activedescendant=/);
  assert.match(html, /role="listbox"/);
  assert.match(html, /role="option"/);
});



test('production dashboard uses prebuilt same-origin assets without browser-time compilers or third-party script CDNs', () => {
  const html = fs.readFileSync(path.join(root, 'docs/index.html'), 'utf8');
  assert.match(html, /rel="preload" href="\.\/assets\/fonts\/vazirmatn-variable\.woff2" as="font"/);
  assert.match(html, /href="\.\/assets\/app\.css"/);
  assert.match(html, /defer src="\.\/assets\/vendor\/react\.production\.min\.js"/);
  assert.match(html, /defer src="\.\/assets\/vendor\/react-dom\.production\.min\.js"/);
  assert.match(html, /defer src="\.\/assets\/dashboard\.js"/);
  assert.doesNotMatch(html, /cdn\.tailwindcss\.com|@babel\/standalone|type="text\/babel"|Vazirmatn-font-face\.css|unpkg\.com/);
  assert.match(read('docs/ui-refresh.css'), /Light theme:/);
  assert.match(read('frontend/dashboard.jsx'), /loadScriptOnce\('\.\/assets\/vendor\/lightweight-charts/);
  assert.match(read('frontend/dashboard.jsx'), /loadScriptOnce\('\.\/assets\/vendor\/vis-network/);
});

test('subscription purchase requires the authenticated account phone to be verified', () => {
  const html = read('docs/index.html');
  assert.match(html, /function AccountAndPlansPage\(\{ authUser \}\)/);
  assert.match(html, /id="subscription-phone"[^>]*required/);
  assert.match(html, /const phoneVerified = Boolean\(authUser\?\.user\?\.phone_verified_at\)/);
  assert.match(html, /normalizedPurchasePhone === verifiedPhone/);
  assert.ok(html.includes("return_to: '../?purchase=1'"));
  const commerce = read('commerce_service/payments/repository.py');
  assert.ok(commerce.includes('if not user["phone_e164"] or not user["phone_verified_at"]'));
});

test('GitHub Pages login clearly reports missing API and Google OAuth stays disabled', () => {
  const html = read('docs/saas/index.html');
  assert.match(html, /فقط فایل‌های استاتیک را میزبانی می‌کند/);
  assert.match(html, /id="googleButton"[^>]*disabled/);
  assert.match(html, /ورود با گوگل به‌زودی/);
  assert.match(html, /const requestedPhone = authPageParams\.get\('phone'\)/);
  assert.match(html, /candidate\.origin === window\.location\.origin/);
  assert.match(html, /window\.location\.replace\(safeReturnUrl\)/);
});

test('admin console is same-origin, MFA-first and points to real API route families', () => {
  const html = read('docs/saas/admin.html');
  assert.match(html, /name="tloomberg-admin-api" content="same-origin"/);
  assert.match(html, /window\.location\.hostname\.endsWith\('\.github\.io'\) \? '' : window\.location\.origin/);
  assert.match(html, /\/auth\/mfa\/setup/);
  assert.match(html, /\/auth\/mfa\/confirm/);
  assert.match(html, /\/auth\/mfa\/verify/);
  for (const route of [
    '/admin/dashboard', '/admin/users', '/admin/plans',
    '/admin/subscriptions', '/admin/payments/orders',
    '/admin/withdrawals', '/admin/referrals', '/admin/audit-logs',
    '/support/manage/tickets', '/support/manage/faq',
  ]) {
    assert.ok(html.includes(route), 'admin UI must call ' + route);
  }
  assert.match(html, /credentials:'include'/);
});

test('legal pages are both present and explicitly identify unapproved placeholders', () => {
  const terms = read('docs/saas/terms.html');
  const privacy = read('docs/saas/privacy.html');
  assert.match(terms, /متن نهایی قوانین هنوز/);
  assert.match(privacy, /متن نهایی هنوز/);
  assert.match(privacy, /noindex,nofollow/);
  assert.doesNotMatch(read('docs/saas/index.html'), /href="\.\.\/index\.html"/);
  assert.match(read('docs/saas/index.html'), /https:\/\/itmahdik\.github\.io\/tsetmc_site\//);
});

test('Caddy serves static SaaS pages and proxies only the versioned API prefix', () => {
  const caddy = read('Caddyfile.saas');
  assert.match(caddy, /root \* \/srv\/saas/);
  assert.match(caddy, /handle_path \/api\/v1\/\*/);
  assert.match(caddy, /reverse_proxy saas-api:8000/);
  assert.match(caddy, /@private path \/api\/v1\/internal\/\* \/api\/v1\/notifications\/internal\/\* \/internal\/\*/);
  assert.match(caddy, /handle @private \{\s*respond 404\s*\}/);
  assert.match(caddy, /@identity path \/api\/v1\/auth \/api\/v1\/auth\/\*/);
  assert.match(caddy, /reverse_proxy identity-api:8000/);
  assert.doesNotMatch(caddy, /internal\/metrics/);
});

test('edge image bundles login, admin and both legal pages', () => {
  const docker = read('Dockerfile.saas-edge');
  for (const name of ['index.html', 'admin.html', 'terms.html', 'privacy.html']) {
    assert.ok(docker.includes(name), 'edge image must package ' + name);
  }
});

test('main dashboard Workspace requests use the configured public API gateway, not visitor loopback', () => {
  const html = read('docs/index.html');
  assert.match(html, /<meta name="tloomberg-api-base" content="same-origin"/);
  assert.match(html, /const API_BASE_SETTING = .*tloomberg-api-base/);
  assert.match(html, /API_BASE_SETTING === 'same-origin'/);
  assert.match(html, /credentials: 'include'/);
  assert.match(html, /const LOCAL_DEV_HOSTS = new Set\(\['localhost', '127\.0\.0\.1', '::1'\]\)/);
  assert.ok(html.includes("API_BASE_SETTING.replace(/\\/+$/, '')"));
  assert.doesNotMatch(html, /const API_BASE = window\.location\.protocol[\s\S]{0,120}127\.0\.0\.1/);
});
