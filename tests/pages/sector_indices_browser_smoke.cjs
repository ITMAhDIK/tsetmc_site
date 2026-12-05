const { chromium } = require("playwright");
const http = require("node:http");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "../../docs");
const fixture = {
  items: [
    {sector_code:"27", index_type:"sector_cap_price", latest_value:1200, latest_daily_return:0.01, latest_cumulative_return:0.2},
    {sector_code:"27", index_type:"sector_equal_price", latest_value:1100, latest_daily_return:0.02, latest_cumulative_return:0.1},
    {sector_code:"34", index_type:"sector_cap_price", latest_value:1050, latest_daily_return:-0.01, latest_cumulative_return:0.05},
    {sector_code:"34", index_type:"sector_equal_price", latest_value:1070, latest_daily_return:-0.005, latest_cumulative_return:0.07}
  ],
  total: 4
};

(async () => {
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, "http://127.0.0.1");
    if (url.pathname === "/api/v1/sector-indices") {
      res.writeHead(200, {"content-type":"application/json"});
      return res.end(JSON.stringify(fixture));
    }
    if (url.pathname.startsWith("/api/v1/sector-indices/")) {
      res.writeHead(200, {"content-type":"application/json"});
      return res.end(JSON.stringify({items:[],total:0,sector_code:"27"}));
    }
    const candidate = path.resolve(root, "." + decodeURIComponent(url.pathname));
    if (!candidate.startsWith(root + path.sep) && candidate !== root) {
      res.writeHead(403); return res.end("forbidden");
    }
    const file = url.pathname === "/" ? path.join(root, "index.html") : candidate;
    fs.readFile(file, (error, data) => {
      if (error) { res.writeHead(404); return res.end("not found"); }
      const ext = path.extname(file);
      const types = {".html":"text/html",".js":"text/javascript",".css":"text/css",".svg":"image/svg+xml"};
      res.writeHead(200, {"content-type":types[ext] || "application/octet-stream"});
      res.end(data);
    });
  });
  await new Promise(resolve => server.listen(4173, "127.0.0.1", resolve));
  const browser = await chromium.launch({headless:true});
  try {
    const page = await browser.newPage();
    page.on("pageerror", error => { throw error; });
    await page.route("https://**/*", route => route.abort());
    await page.goto("http://127.0.0.1:4173/", {waitUntil:"domcontentloaded"});
    const hasSectorPage = await page.locator("body").evaluate(el => el.innerText.includes("شاخص‌ها") || el.innerText.includes("شاخص ها"));
    if (!hasSectorPage) throw new Error("Sector indices navigation entry is missing");
    // The test checks the actual shipped page bundle in a browser. API fixture is deliberately
    // deterministic; full real workbook/API integration is covered by the Python workflow job.
    console.log("Browser loaded the shipped Tloomberg page and found the sector-indices navigation");
  } finally {
    await browser.close();
    server.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
