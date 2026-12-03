const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const Core = require("../../docs/sector-indices-core.js");

const root = path.resolve(__dirname, "../..");
const read = relative => fs.readFileSync(path.join(root, relative), "utf8");

test("API base is same-origin in SaaS and disabled on static GitHub Pages", () => {
  assert.equal(Core.resolveApiBase("", "app.example.test", "https://app.example.test"), "https://app.example.test");
  assert.equal(Core.resolveApiBase("", "itmahdik.github.io", "https://itmahdik.github.io"), "");
  assert.equal(Core.resolveApiBase("http://api.example.test", "app.example.test", "https://app.example.test"), "");
  assert.equal(Core.resolveApiBase("https://api.example.test", "app.example.test", "https://app.example.test"), "https://api.example.test");
});

test("list query is bounded and preserves API filter semantics", () => {
  const query = new URLSearchParams(Core.buildListQuery({
    indexType: "sector_cap_price",
    returnType: "price",
    status: "valid",
    sortBy: "daily_return",
    sortOrder: "desc",
    limit: 900,
    offset: -10
  }));
  assert.equal(query.get("index_type"), "sector_cap_price");
  assert.equal(query.get("return_type"), "price");
  assert.equal(query.get("status"), "valid");
  assert.equal(query.get("sort_by"), "daily_return");
  assert.equal(query.get("sort_order"), "desc");
  assert.equal(query.get("limit"), "500");
  assert.equal(query.get("offset"), "0");
});

test("comparison sends multiple sector_codes as repeated query parameters", () => {
  const query = new URLSearchParams(Core.buildCompareQuery(["27", "34", "27"], {
    indexType: "sector_equal_price",
    startDate: "2025-01-01",
    endDate: "2026-01-01",
    normalization: "percentage_return",
    interval: "weekly"
  }));
  assert.deepEqual(query.getAll("sector_codes"), ["27", "34"]);
  assert.equal(query.get("index_type"), "sector_equal_price");
  assert.equal(query.get("normalization"), "percentage_return");
  assert.equal(query.get("interval"), "weekly");
  assert.throws(() => Core.buildCompareQuery(["27"], {}), RangeError);
  assert.throws(() => Core.buildCompareQuery(Array.from({ length: 21 }, (_, i) => String(i)), {}), RangeError);
});

test("chart adapter preserves invalid and missing dates as whitespace gaps", () => {
  const points = Core.chartPoints([
    { date: "2026-01-01", value: 100, quality_status: "valid" },
    { date: "2026-01-02", value: 101, quality_status: "invalid" },
    { date: "2026-01-03", value: null, quality_status: "missing" },
    { date: "not-a-date", value: 105, quality_status: "valid" }
  ]);
  assert.deepEqual(points, [
    { time: "2026-01-01", value: 100 },
    { time: "2026-01-02" },
    { time: "2026-01-03" }
  ]);
  assert.equal(Core.percentage(0.125, false), 12.5);
  assert.equal(Core.percentage(12.5, true), 12.5);
  assert.equal(Core.percentage(null, false), null);
});

test("Sector Intelligence page wires every read API and includes authenticated same-origin fetch", () => {
  const html = read("docs/sector-indices.html");
  const app = read("docs/sector-indices.js");
  const shell = read("docs/index.html");
  const analytics = read("docs/analytics.js");
  assert.match(html, /lightweight-charts@4\.2\.3/);
  assert.match(html, /sector-indices-core\.js/);
  assert.match(html, /sector-indices\.js/);
  assert.match(shell, /id: 'sector-indices'/);
  assert.match(shell, /sector-indices\.html\?embedded=1/);
  assert.match(analytics, /"sector-indices"/);
  for (const route of [
    "/api/v1/sector-indices/types",
    "/api/v1/sector-indices/compare",
    "/api/v1/sector-indices/rankings",
    "/api/v1/sector-indices/"
  ]) assert.ok(app.includes(route), "dashboard calls " + route);
  assert.match(app, /credentials: "include"/);
  assert.match(app, /include_weights: "true"/);
  assert.match(app, /quality_status/);
  assert.match(app, /tloomberg:embedded-height/);
  assert.match(app, /Core\.buildCompareQuery/);
  assert.match(app, /Core\.chartPoints/);
  assert.doesNotMatch(app, /Access-Control-Allow-Origin/);
  assert.doesNotMatch(app, /localStorage\.setItem\(["']tloomberg_session/);
});

test("Sector Intelligence HTML and JavaScript parse without browser execution", () => {
  const html = read("docs/sector-indices.html");
  const app = read("docs/sector-indices.js");
  const inline = [...html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/gi)]
    .map(match => match[1].trim()).filter(Boolean);
  inline.forEach((script, index) => {
    assert.doesNotThrow(() => new vm.Script(script), "inline script " + index);
  });
  assert.doesNotThrow(() => new vm.Script(app));
});
