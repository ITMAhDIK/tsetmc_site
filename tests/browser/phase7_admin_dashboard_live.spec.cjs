const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { chromium } = require("playwright");

const identityUrl = process.env.PHASE7_LIVE_IDENTITY_URL;
const analyticsUrl = process.env.PHASE7_LIVE_ANALYTICS_URL;
const adminToken = process.env.PHASE7_LIVE_ADMIN_TOKEN;

if (!identityUrl || !analyticsUrl || !adminToken) {
  throw new Error("live Identity, Analytics and admin-session environment is required");
}

(async () => {
  const server = spawn("python", ["-m", "http.server", "8000", "--directory", "."], {
    stdio: "ignore",
  });
  let browser;
  try {
    await new Promise(resolve => setTimeout(resolve, 700));
    browser = await chromium.launch({ headless: true });
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const dashboardCalls = [];

    await page.route("**/api/v1/**", async route => {
      const request = route.request();
      const incoming = new URL(request.url());
      const path = incoming.pathname.replace(/^\/api\/v1/, "");

      if (path === "/admin/dashboard") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ summary: {} }),
        });
      }

      let upstreamBase;
      if (path.startsWith("/analytics/admin/dashboard/")) {
        upstreamBase = analyticsUrl;
        dashboardCalls.push({ path, period: incoming.searchParams.get("period") });
      } else {
        upstreamBase = identityUrl;
      }

      const upstream = await route.fetch({
        url: upstreamBase + path + incoming.search,
        headers: {
          ...request.headers(),
          authorization: "Bearer " + adminToken,
        },
      });
      if (path.startsWith("/analytics/admin/dashboard/")) {
        dashboardCalls[dashboardCalls.length - 1].status = upstream.status();
      }
      await route.fulfill({ response: upstream });
    });

    await page.goto("http://127.0.0.1:8000/docs/saas/admin.html", {
      waitUntil: "domcontentloaded",
    });
    await page.getByText("سوپرادمین").first().waitFor({ timeout: 30000 });
    await page.getByRole("button", { name: "تحلیل محصول" }).click();
    await page.getByText("جلسات مشاهده‌شده").waitFor({ timeout: 30000 });

    const expectedPaths = [
      "/analytics/admin/dashboard/overview",
      "/analytics/admin/dashboard/engagement",
      "/analytics/admin/dashboard/features",
      "/analytics/admin/dashboard/navigation",
      "/analytics/admin/dashboard/friction",
      "/analytics/admin/dashboard/data-quality",
    ];
    const observed = dashboardCalls.filter(call => expectedPaths.includes(call.path));
    assert.deepEqual(
      observed.map(call => call.path).sort(),
      [...expectedPaths].sort(),
      "the real dashboard must request all six independently rendered sections",
    );
    assert.ok(
      observed.every(call => call.status === 200 && call.period === "30d"),
      JSON.stringify(observed),
    );

    const body = await page.locator("#content").innerText();
    assert.match(body, /جلسات مشاهده‌شده/);
    assert.equal(
      /owner_user_id|analytics_session_id|source_event_id|phase7-live-session-/.test(
        await page.locator("body").innerText()
      ),
      false,
      "the real rendered dashboard must not expose internal IDs or session tokens",
    );

    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await page.locator("#content").isVisible(), true);

    console.log(JSON.stringify({
      status: "passed",
      mode: "live_identity_and_analytics_http",
      dashboardPanels: observed.length,
      endpointStatuses: observed.map(call => call.status),
      period: "30d",
      mobileViewport: "390x844",
      internalIdentifiersRendered: false,
    }));
  } finally {
    if (browser) await browser.close();
    server.kill("SIGTERM");
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
