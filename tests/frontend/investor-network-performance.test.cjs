const test = require("node:test");
const assert = require("node:assert/strict");
const { performance } = require("node:perf_hooks");
const cytoscape = require("cytoscape");
const Core = require("../../docs/investor-network-core.js");

function makeGraph(nodeCount) {
  const nodes = Array.from({ length: nodeCount }, (_, index) => ({
    investor_key: "share_id:" + (index + 1),
    display_name: "Investor " + (index + 1),
    capital_tier_code: ["tier_1_large", "tier_2_medium", "tier_3_small"][index % 3],
    capital_reference_value_rial: (index + 1) * 100000,
    community_id: "component:" + Math.floor(index / 50),
    observed_company_count: 3 + (index % 12),
    observed_date_count: 2 + (index % 8),
    identity_confidence_mean: 0.9
  }));
  const edges = [];
  for (let index = 0; index < nodeCount; index += 1) {
    const next = (index + 1) % nodeCount;
    const skip = (index + 17) % nodeCount;
    edges.push({
      investor_a: nodes[index].investor_key,
      investor_b: nodes[next].investor_key,
      score: 35 + (index % 65),
      confidence: 0.8,
      evidence: []
    });
    if (skip !== index && skip !== next) {
      const pair = [nodes[index].investor_key, nodes[skip].investor_key].sort();
      edges.push({
        investor_a: pair[0], investor_b: pair[1],
        score: 25 + (index % 75), confidence: 0.85, evidence: []
      });
    }
  }
  return { nodes, edges };
}

async function runLayout(nodeCount) {
  const source = makeGraph(nodeCount);
  const filtered = Core.filterGraph(source, { minScore: 20 });
  const elements = Core.buildElements(filtered);
  const cy = cytoscape({
    headless: true,
    styleEnabled: true,
    style: [{ selector: "node", style: { width: 24, height: 24 } },
      { selector: "edge", style: { width: 2 } }],
    elements
  });
  const layout = cy.layout({
    ...Core.layoutForSize(filtered.nodes.length),
    // Headless Cytoscape has no DOM viewport; give force layouts a finite box.
    boundingBox: { x1: 0, y1: 0, w: 1600, h: 1000 }
  });
  const started = performance.now();
  await new Promise((resolve) => {
    layout.one("layoutstop", resolve);
    layout.run();
  });
  const elapsedMs = performance.now() - started;
  const visibleNodes = cy.nodes().filter((node) => !node.isParent());
  assert.equal(visibleNodes.length, nodeCount);
  assert.ok(visibleNodes.every((node) =>
    Number.isFinite(node.position("x")) && Number.isFinite(node.position("y"))));
  assert.equal(cy.edges().length, source.edges.length);
  cy.destroy();
  return elapsedMs;
}

test("Cytoscape force layout completes for a small 100-node graph", async () => {
  const elapsed = await runLayout(100);
  console.log("Investor Network Cytoscape benchmark: 100 nodes -> " + elapsed.toFixed(1) + " ms (cose)");
  assert.ok(elapsed < 15000, "100-node force layout exceeded 15 seconds");
});

test("Cytoscape fast layout completes for a 1,000-node graph", async () => {
  const elapsed = await runLayout(1000);
  console.log("Investor Network Cytoscape benchmark: 1,000 nodes -> " + elapsed.toFixed(1) + " ms (concentric)");
  assert.ok(elapsed < 15000, "1,000-node concentric layout exceeded 15 seconds");
});

test("Cytoscape fast layout completes for a 5,000-node graph", async () => {
  const elapsed = await runLayout(5000);
  console.log("Investor Network Cytoscape benchmark: 5,000 nodes -> " + elapsed.toFixed(1) + " ms (concentric)");
  assert.ok(elapsed < 20000, "5,000-node concentric layout exceeded 20 seconds");
});
