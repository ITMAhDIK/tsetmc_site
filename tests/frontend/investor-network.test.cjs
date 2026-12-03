const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Core = require("../../docs/investor-network-core.js");

const graph = {
  nodes: [
    { investor_key: "share_id:1", display_name: "Investor One", capital_tier_code: "tier_1_large", capital_reference_value_rial: 1000000, community_id: "component:a" },
    { investor_key: "share_id:2", display_name: "Investor Two", capital_tier_code: "tier_1_large", capital_reference_value_rial: 500000, community_id: "component:a" },
    { investor_key: "share_id:3", display_name: "Investor Three", capital_tier_code: "tier_2_medium", capital_reference_value_rial: 100000, community_id: "component:b" },
    { investor_key: "share_id:4", display_name: "Investor Four", capital_tier_code: "tier_1_large", capital_reference_value_rial: null, community_id: "component:a" }
  ],
  edges: [
    {
      investor_a: "share_id:1", investor_b: "share_id:2", score: 82,
      overlap_start_date: "2026-01-01", overlap_end_date: "2026-02-01",
      evidence: [{ company_key: "company:A", instrument_codes: ["A1"], sector_codes: ["S1"], shared_dates: ["2026-01-15"] }]
    },
    {
      investor_a: "share_id:1", investor_b: "share_id:3", score: 65,
      overlap_start_date: "2026-02-01", overlap_end_date: "2026-03-01",
      evidence: [{ company_key: "company:B", instrument_codes: ["B1"], sector_codes: ["S2"], shared_dates: ["2026-02-15"] }]
    },
    {
      investor_a: "share_id:2", investor_b: "share_id:4", score: 28,
      overlap_start_date: "2026-03-01", overlap_end_date: "2026-04-01",
      evidence: [{ company_key: "company:A", instrument_codes: ["A2"], sector_codes: ["S1"], shared_dates: ["2026-03-15"] }]
    }
  ]
};

test("capital tiers map to stable visual colors and labels", () => {
  assert.equal(Core.tierColor("tier_1_large"), "#20c997");
  assert.equal(Core.tierColor("tier_2_medium"), "#4f8df7");
  assert.equal(Core.tierColor("tier_3_small"), "#d6a84f");
  assert.equal(Core.tierColor("unknown"), "#7b8798");
  assert.equal(Core.tierLabel("tier_2_medium"), "طبقه ۲");
});

test("filter options always expose all three tiers and labeled TSETMC groups and symbols", () => {
  const options = Core.buildFilterOptions({
    "1001": { cSecVal: "27", lSecVal: "فلزات اساسی", symbol: "فولاد" },
    "1002": { cSecVal: "27", lSecVal: "فلزات اساسی", symbol: "فملی" },
    "1003": { cSecVal: "34", lSecVal: "خودرو و ساخت قطعات", symbol: "خودرو" }
  });
  assert.deepEqual(options.tiers.map(item => item.value), [
    "tier_1_large", "tier_2_medium", "tier_3_small"
  ]);
  assert.deepEqual(options.groups, [
    { value: "34", label: "خودرو و ساخت قطعات" },
    { value: "27", label: "فلزات اساسی" }
  ].sort((a, b) => a.label.localeCompare(b.label, "fa")));
  assert.ok(options.companies.some(item => item.value === "1001" && item.label === "فولاد"));
  assert.ok(options.groups.every(item => !item.label.includes(item.value)));
});

test("node size is monotonic in visible capital and safe for missing values", () => {
  const values = [100, 1000, 10000];
  assert.ok(Core.nodeSize(100, values) < Core.nodeSize(1000, values));
  assert.ok(Core.nodeSize(1000, values) < Core.nodeSize(10000, values));
  assert.equal(Core.nodeSize(null, values), 18);
  assert.equal(Core.nodeSize(500, [500, 500]), 27);
});

test("edge filtering respects minimum evidence score", () => {
  const result = Core.filterGraph(graph, { minScore: 60 });
  assert.equal(result.edges.length, 2);
  assert.equal(result.nodes.length, 3);
});

test("tier and large-investor filters never leak other-tier nodes", () => {
  const tier = Core.filterGraph(graph, { minScore: 0, tier: "tier_1_large" });
  assert.deepEqual(tier.edges.map((edge) => edge.score), [82, 28]);
  assert.ok(tier.nodes.every((node) => node.capital_tier_code === "tier_1_large"));

  const large = Core.filterGraph(graph, { minScore: 0, largeOnly: true });
  assert.equal(large.edges.length, 2);
  assert.ok(large.nodes.every((node) => node.capital_tier_code === "tier_1_large"));
});

test("sector and company filters use explicit edge evidence", () => {
  const sector = Core.filterGraph(graph, { minScore: 0, sector: "S2" });
  assert.deepEqual(sector.edges.map((edge) => edge.score), [65]);

  const company = Core.filterGraph(graph, { minScore: 0, company: "company:A" });
  assert.deepEqual(company.edges.map((edge) => edge.score), [82, 28]);

  const instrument = Core.filterGraph(graph, { minScore: 0, company: "B1" });
  assert.deepEqual(instrument.edges.map((edge) => edge.score), [65]);
});

test("date filters use shared observation dates and reject non-overlapping edges", () => {
  const result = Core.filterGraph(graph, { minScore: 0, fromDate: "2026-02-01", toDate: "2026-02-28" });
  assert.deepEqual(result.edges.map((edge) => edge.score), [65]);
  assert.equal(Core.dateMatches(graph.edges[0], "2026-01-16", "2026-01-31"), false);
});

test("selected investor remains available as a focus node", () => {
  const result = Core.filterGraph(graph, { minScore: 100, selectedInvestor: "share_id:3" });
  assert.equal(result.edges.length, 0);
  assert.deepEqual(result.nodes.map((node) => node.investor_key), ["share_id:3"]);
});

test("Cytoscape elements encode clusters, capital sizes and evidence widths", () => {
  const filtered = Core.filterGraph(graph, { minScore: 0 });
  const elements = Core.buildElements(filtered);
  const parent = elements.find((element) => element.data.id === "community:component:a");
  const node = elements.find((element) => element.data.id === "share_id:1");
  const edge = elements.find((element) => element.data.source === "share_id:1" && element.data.target === "share_id:2");
  assert.ok(parent);
  assert.equal(node.data.parent, "community:component:a");
  assert.equal(node.data.tier, "tier_1_large");
  assert.equal(edge.data.width, 1 + (82 / 100) * 6);
  assert.ok(!Number.isNaN(node.data.size));
});

test("large graphs select the faster concentric layout", () => {
  assert.equal(Core.layoutForSize(450).name, "cose");
  assert.equal(Core.layoutForSize(451).name, "concentric");
});


test("interactive page is wired to the independent Phase 6 API and controls", () => {
  const root = path.resolve(__dirname, "../..");
  const html = fs.readFileSync(path.join(root, "docs/investor-network.html"), "utf8");
  const app = fs.readFileSync(path.join(root, "docs/investor-network.js"), "utf8");
  const dashboard = fs.readFileSync(path.join(root, "docs/index.html"), "utf8");
  assert.match(html, /cytoscape@3\.30\.4/);
  assert.match(html, /investor-network-core\.js/);
  assert.match(html, /investor-network\.js/);
  assert.match(html, /tloomberg-network-api-base/);
  assert.match(html, /<label for="sector-filter">گروه<\/label>/);
  assert.match(html, /tloomberg:embedded-height/);
  assert.match(dashboard, /investor-relationships\.html\?embedded=1/);
  assert.match(dashboard, /investor-network\.html\?embedded=1/);
  assert.match(dashboard, /id: 'investor-relationships'/);
  assert.match(dashboard, /id: 'investor-network'/);
  assert.doesNotMatch(dashboard, /<a href="\.\/investor-(relationships|network)\.html"/);

  for (const control of ["graph-type", "tier-filter", "sector-filter", "company-filter",
    "from-date", "to-date", "min-score", "large-only", "show-communities"]) {
    assert.match(html, new RegExp('id="' + control + '"'));
  }
  assert.match(app, /\/api\/v1\/network\/graph/);
  assert.match(app, /\/api\/v1\/network\/investors\//);
  assert.match(app, /\/connections/);
  assert.match(app, /event_affinity/);
});
