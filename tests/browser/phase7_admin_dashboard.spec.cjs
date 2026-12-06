const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { chromium } = require("playwright");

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
    let denyDashboard = false;

    const payloads = {
      overview: {
        metrics: {
          observed_sessions: { value: 12, availability_status: "available" },
          navigation_events: { value: 42, availability_status: "available" },
          suppressed_metric: { value: null, availability_status: "suppressed" },
        },
        metadata: {
          reporting_period: {
            start: "2026-11-07T00:00:00+00:00",
            end_exclusive: "2026-12-07T00:00:00+00:00",
          },
          data_as_of: "2026-12-06T12:00:00+00:00",
          freshness_status: "fresh",
        },
      },
      engagement: {
        metrics: {
          session_navigation_count: { value: 42, availability_status: "available" },
          active_duration_seconds: { value: null, availability_status: "unavailable" },
        },
        daily_sessions: [
          { date: "2026-12-05", value: 8, availability_status: "available" },
          { date: "2026-12-06", value: null, availability_status: "suppressed" },
        ],
      },
      features: {
        pages: [{ semantic_id: "market", value: 12, availability_status: "available" }],
        tabs: [],
        panels: [],
      },
      navigation: {
        metrics: { session_navigation_count: { value: 42, availability_status: "available" } },
        loop_evidence: { availability_status: "unavailable" },
      },
      friction: {
        targets: [],
        metrics: { repeated_click_candidates: { value: null, availability_status: "unavailable" } },
        classification: "candidate_only",
      },
      "data-quality": {
        session_feature_jobs: { pending: 0, running: 1, failed: 0, expired_leases: 0 },
        user_rollup_jobs: { pending: 0, running: 0, failed: 0, expired_leases: 0 },
        stale_or_invalidated_materializations: 0,
        limitations: ["فاز ۴ هنوز داده حلقه تأییدشده ندارد"],
      },
    };

    await page.route("**/api/v1/**", async route => {
      const request = route.request();
      const url = new URL(request.url());
      const path = url.pathname.replace("/api/v1", "");

      if (path === "/auth/me") {
        return route.fulfill({
          status: 200, contentType: "application/json",
          body: JSON.stringify({
            user: {
              id: "synthetic-admin",
              public_id: "admin-e2e",
              is_superadmin: true,
              roles: ["superadmin"],
            },
          }),
        });
      }
      if (path === "/auth/mfa/status") {
        return route.fulfill({
          status: 200, contentType: "application/json",
          body: JSON.stringify({ enabled: true, verified_for_session: true }),
        });
      }
      if (path === "/admin/dashboard") {
        return route.fulfill({
          status: 200, contentType: "application/json",
          body: JSON.stringify({ summary: {} }),
        });
      }
      if (path.startsWith("/analytics/admin/dashboard/")) {
        dashboardCalls.push({ path, period: url.searchParams.get("period") });
        if (denyDashboard) {
          return route.fulfill({
            status: 403, contentType: "application/json",
            body: JSON.stringify({ detail: "permission_denied" }),
          });
        }
        const section = path.split("/").pop();
        return route.fulfill({
          status: 200, contentType: "application/json",
          body: JSON.stringify(payloads[section] || {}),
        });
      }
      return route.fulfill({
        status: 200, contentType: "application/json",
        body: JSON.stringify({}),
      });
    });

    await page.goto("http://127.0.0.1:8000/docs/saas/admin.html", {
      waitUntil: "domcontentloaded",
    });
    await page.getByText("سوپرادمین · admin-e2e").waitFor({ timeout: 30000 });

    await page.getByRole("button", { name: "تحلیل محصول" }).click();
    await page.getByText("جلسات مشاهده‌شده").waitFor({ timeout: 30000 });
    await page.getByText("به‌دلیل حریم خصوصی پنهان شده").waitFor();
    await page.getByText("در دسترس نیست").first().waitFor();

    const expectedPaths = [
      "/analytics/admin/dashboard/overview",
      "/analytics/admin/dashboard/engagement",
      "/analytics/admin/dashboard/features",
      "/analytics/admin/dashboard/navigation",
      "/analytics/admin/dashboard/friction",
      "/analytics/admin/dashboard/data-quality",
    ];
    assert.deepEqual(
      dashboardCalls.slice(0, 6).map(call => call.path).sort(),
      [...expectedPaths].sort(),
      "all dashboard panels must request their dedicated aggregate endpoint",
    );
    assert.ok(dashboardCalls.slice(0, 6).every(call => call.period === "30d"));

    const period = page.locator("#content select");
    await period.selectOption("7d");
    await page.getByRole("button", { name: "به‌روزرسانی" }).click();
    await page.waitForFunction(() =>
      document.querySelector("#content .toolbar button")?.disabled === false
    );
    assert.ok(
      dashboardCalls.slice(6, 12).length === 6 &&
      dashboardCalls.slice(6, 12).every(call => call.period === "7d"),
      "the shared reporting-period selector must be applied to every dashboard panel",
    );

    assert.equal(await page.locator("body").evaluate(el =>
      /synthetic-admin|owner_user_id|analytics_session_id/.test(el.innerText)
    ), false, "the rendered dashboard must not expose internal or individual identifiers");

    denyDashboard = true;
    await page.getByRole("button", { name: "به‌روزرسانی" }).click();
    await page.getByText("permission_denied").waitFor();
    assert.ok(dashboardCalls.length >= 18, "denied API responses must not be silently ignored");

    await page.setViewportSize({ width: 390, height: 844 });
    assert.ok(
      await page.locator("#content").isVisible(),
      "dashboard must remain rendered at a mobile viewport",
    );

    console.log(JSON.stringify({
      status: "passed",
      page: "/docs/saas/admin.html",
      panels: expectedPaths.length,
      sharedPeriodPresets: ["30d", "7d"],
      deniedResponseVisible: true,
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
