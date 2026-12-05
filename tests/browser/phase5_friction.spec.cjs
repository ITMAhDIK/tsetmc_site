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
    const acceptedEvents = [];

    // Point the real page SDK at a deterministic test API. No real user data
    // or production endpoint is contacted by this browser test.
    await page.route("**/analytics-config.js", route => route.fulfill({
      status: 200,
      contentType: "application/javascript",
      body: 'window.TLOOMBERG_ANALYTICS_CONFIG = Object.freeze({apiBase:"http://127.0.0.1:8000",flushIntervalMs:60000,activeTickMs:60000,maxQueueSize:200});',
    }));
    await page.route("**/api/v1/**", async route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.pathname === "/api/v1/analytics/consent") {
        return route.fulfill({
          status: 200, contentType: "application/json",
          body: JSON.stringify({ consent: { product_analytics: true } }),
        });
      }
      if (url.pathname === "/api/v1/analytics/events" && request.method() === "POST") {
        acceptedEvents.push(request.postDataJSON());
        return route.fulfill({
          status: 200, contentType: "application/json",
          body: JSON.stringify({ received: request.postDataJSON().events.length, inserted: request.postDataJSON().events.length, duplicates: 0 }),
        });
      }
      return route.fulfill({
        status: 200, contentType: "application/json",
        body: JSON.stringify({ rows: [], results: [], items: [] }),
      });
    });

    await page.goto("http://127.0.0.1:8000/docs/index.html", { waitUntil: "domcontentloaded" });
    const marketNav = page.locator('.app-nav [data-analytics-target="nav_market"]');
    await marketNav.waitFor({ state: "visible", timeout: 30000 });
    await page.waitForFunction(() => Boolean(window.TloombergAnalytics));

    // Exercise the real rendered application control with trusted browser input.
    for (let i = 0; i < 3; i += 1) {
      await marketNav.click();
    }

    // A synthetic dispatch must not be accepted as user-originated evidence.
    await marketNav.evaluate(el => el.dispatchEvent(new MouseEvent("click", {
      bubbles: true, cancelable: true, view: window,
    })));
    await page.evaluate(() => window.TloombergAnalytics.flush());

    const events = acceptedEvents.flatMap(batch => batch.events || []);
    const repeated = events.filter(event =>
      event.event_name === "click" &&
      event.target_id === "nav_market" &&
      event.metadata && event.metadata.source === "user_action"
    );
    assert.equal(repeated.length, 3, "three trusted clicks must be recorded exactly once");
    assert.ok(repeated.every(event => event.client_instance_id && event.client_sequence > 0));
    assert.equal(events.filter(event =>
      event.event_name === "click" && event.target_id === "nav_market"
    ).length, 3, "untrusted programmatic click must be ignored");

    console.log(JSON.stringify({
      status: "passed",
      page: "/docs/index.html",
      control: "nav_market",
      trustedClicks: repeated.length,
      syntheticClicksAccepted: 0,
    }));
  } finally {
    if (browser) await browser.close();
    server.kill("SIGTERM");
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
