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
    const url = new URL(req.url, "http://127.0.0.1:8000");
    if (url.pathname === "/api/v1/sector-indices") {
      res.writeHead(200, {"content-type":"application/json"});
      return res.end(JSON.stringify(fixture));
    }
    if (url.pathname === "/api/v1/sector-indices/rankings") {
      res.writeHead(200, {"content-type":"application/json"});
      return res.end(JSON.stringify({rankings:{}}));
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
      const types = {".html":"text/html",".js":"text/javascript",".css":"text/css",".svg":"image/svg+xml",".json":"application/json"};
      res.writeHead(200, {"content-type":types[ext] || "application/octet-stream"});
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
    await page.getByText("فلزات اساسي", {exact:false}).first().waitFor({state:"visible", timeout:15000});
    if (pageErrors.length) throw new Error("Browser runtime errors: " + pageErrors.join(" | "));
    console.log("Browser rendered Sector Indices from API fixture; navigation, page heading and sector data are visible");
  } finally {
    await browser.close();
    server.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
