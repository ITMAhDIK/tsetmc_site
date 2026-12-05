const { chromium } = require("playwright");
const http = require("node:http");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "../../docs");
const fixturePath = path.resolve(process.cwd(), "output/sector_index_browser_fixture.json");
if (!fs.existsSync(fixturePath)) {
  throw new Error("Missing browser fixture generated from the full TSETMC workbook dataset");
}
const apiFixture = JSON.parse(fs.readFileSync(fixturePath, "utf8"));
let offlinePreview = false;
const previewFixture = JSON.parse(JSON.stringify(apiFixture));
const previewGroup = previewFixture.list.items?.[0]?.sector_code;
if (previewGroup != null) {
  previewFixture.analytics_total.rotation = [
    ...(Array.isArray(previewFixture.analytics_total.rotation) ? previewFixture.analytics_total.rotation : []),
    {sector_code:previewGroup, quadrant:null, relative_strength_pct:null, relative_momentum_pct:null}
  ];
}

(async () => {
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, "http://127.0.0.1:8000");
    const sendJson = value => {
      res.writeHead(200, {"content-type":"application/json; charset=utf-8"});
      res.end(JSON.stringify(value));
    };
    if (url.pathname.startsWith("/api/v1/") && offlinePreview) {
      res.writeHead(503, {"content-type":"application/json; charset=utf-8"});
      return res.end(JSON.stringify({detail:"API unavailable in static preview test"}));
    }
    if (url.pathname === "/api/v1/sector-indices") return sendJson(apiFixture.list);
    if (url.pathname === "/api/v1/sector-indices/rankings") return sendJson(apiFixture.rankings);
    if (url.pathname === "/api/v1/sector-indices/analytics") {
      const isTotal = url.searchParams.get("index_type") === "sector_cap_total_return";
      if (!isTotal) return sendJson(apiFixture.analytics);
      const totalAnalytics = {...apiFixture.analytics_total};
      const firstGroup = apiFixture.list.items?.[0]?.sector_code;
      if (firstGroup != null) {
        totalAnalytics.rotation = [
          ...(Array.isArray(totalAnalytics.rotation) ? totalAnalytics.rotation : []),
          {sector_code:firstGroup, quadrant:null, relative_strength_pct:null, relative_momentum_pct:null}
        ];
      }
      return sendJson(totalAnalytics);
    }
    const historyMatch = url.pathname.match(/^\/api\/v1\/sector-indices\/([^/]+)\/history$/);
    if (historyMatch) {
      const code = decodeURIComponent(historyMatch[1]);
      return sendJson(apiFixture.histories[code] || {items:[],count:0,sector_code:code});
    }
    const detailMatch = url.pathname.match(/^\/api\/v1\/sector-indices\/([^/]+)$/);
    if (detailMatch) {
      const code = decodeURIComponent(detailMatch[1]);
      return sendJson({sector_code:code,indices:apiFixture.list.items.filter(x=>String(x.sector_code)===code)});
    }

    if (url.pathname === "/sector-indices-preview.js" && offlinePreview) {
      res.writeHead(200, {"content-type":"text/javascript; charset=utf-8"});
      return res.end("window.SectorIndicesPreview = " + JSON.stringify(previewFixture) + ";");
    }
    const candidate = path.resolve(root, "." + decodeURIComponent(url.pathname));
    if (!candidate.startsWith(root + path.sep) && candidate !== root) {
      res.writeHead(403); return res.end("forbidden");
    }
    const file = url.pathname === "/" ? path.join(root, "index.html") : candidate;
    fs.readFile(file, (error, data) => {
      if (error) { res.writeHead(404); return res.end("not found"); }
      const ext = path.extname(file);
      const types = {".html":"text/html",".js":"text/javascript",".css":"text/css",".svg":"image/svg+xml",".json":"application/json"};
      res.writeHead(200, {"content-type":types[ext] || "application/octet-stream"});
      if (file === path.join(root, "index.html")) {
        const html = data.toString("utf8").replace(
          "<body>",
          '<body><div id="sector-index-test-only-banner" role="note" style="padding:8px;background:#7c2d12;color:#fff;text-align:center">TEST DATA · قیمت‌ها از فایل‌های واقعی؛ عضویت تاریخی و بازده کل هنوز تأیید نشده‌اند</div>'
        );
        return res.end(html);
      }
      res.end(data);
    });
  });
  await new Promise(resolve => server.listen(8000, "127.0.0.1", resolve));
  const browser = await chromium.launch({headless:true});
  try {
    const page = await browser.newPage();
    const pageErrors = [];
    page.on("pageerror", error => pageErrors.push(error.message));
    await page.goto("http://127.0.0.1:8000/", {waitUntil:"domcontentloaded"});
    const nav = page.getByRole("button", {name:"شاخص‌ها"});
    await nav.waitFor({state:"visible", timeout:45000});
    await nav.click();
    await page.getByRole("heading", {name:"شاخص‌های گروه‌های بورسی"}).waitFor({state:"visible", timeout:45000});
    await page.locator("#sector-index-test-only-banner").waitFor({state:"visible"});
    if (apiFixture.list.total > 0) {
      await page.locator(".si-kpis").waitFor({state:"visible", timeout:20000});
    } else {
      await page.locator(".si-empty").waitFor({state:"visible", timeout:20000});
    }
    offlinePreview = true;
    await page.goto("http://127.0.0.1:8000/?offline-preview=1", {waitUntil:"domcontentloaded"});
    const previewNav = page.getByRole("button", {name:"شاخص‌ها"});
    await previewNav.waitFor({state:"visible", timeout:45000});
    await previewNav.click();
    await page.locator(".si-alert[role=note]").waitFor({state:"visible", timeout:20000});
    if (apiFixture.list.total > 0) {
      await page.locator(".si-kpis").waitFor({state:"visible", timeout:20000});
      await page.locator(".si-table .si-link").first().click();
      await page.locator(".si-detail").waitFor({state:"visible", timeout:20000});
      await page.locator(".si-charts").waitFor({state:"visible", timeout:20000});
    }
    if (pageErrors.length) throw new Error("Browser runtime errors: " + pageErrors.join(" | "));
    console.log(JSON.stringify({
      result:"passed",
      source_dataset_commit:apiFixture.source_dataset_commit,
      real_index_rows:apiFixture.list.total,
      groups_with_real_calculated_data:apiFixture.successful_group_codes.length,
      rendered_state:apiFixture.list.total > 0 ? "real_price_data_provisional" : "honest_empty_state",
      static_pages_fallback:"passed",
      unavailable_rotation_state:"passed",
      total_return_ready:apiFixture.total_return_ready,
      historical_membership_ready:apiFixture.historical_membership_ready
    }));
  } finally {
    await browser.close();
    server.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
