(function attach(root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.TloombergInvestorNetwork = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function createInvestorNetworkCore() {
  "use strict";

  const CAPITAL_TIERS = [
    { value: "tier_1_large", label: "طبقه ۱ · بزرگ" },
    { value: "tier_2_medium", label: "طبقه ۲ · متوسط" },
    { value: "tier_3_small", label: "طبقه ۳ · کوچک" }
  ];

  function buildFilterOptions(instruments) {
    const groups = new Map();
    const companies = new Map();
    const entries = instruments && typeof instruments === "object" ? Object.entries(instruments) : [];
    for (const [instrumentCode, item] of entries) {
      if (!item || typeof item !== "object") continue;
      const groupCode = String(item.cSecVal || "").trim();
      const groupName = String(item.lSecVal || "").trim();
      const symbol = String(item.symbol || "").trim();
      if (groupCode && groupName) groups.set(groupCode, groupName);
      if (instrumentCode && symbol) companies.set(String(instrumentCode), symbol);
    }
    const byLabel = (a, b) => a.label.localeCompare(b.label, "fa");
    return {
      tiers: CAPITAL_TIERS.map(item => ({ ...item })),
      groups: [...groups.entries()].map(([value, label]) => ({ value, label })).sort(byLabel),
      companies: [...companies.entries()].map(([value, label]) => ({ value, label })).sort(byLabel)
    };
  }

  function tierColor(code) {
    const value = String(code || "").toLowerCase();
    if (value.startsWith("tier_1")) return "#20c997";
    if (value.startsWith("tier_2")) return "#4f8df7";
    if (value.startsWith("tier_3")) return "#d6a84f";
    return "#7b8798";
  }

  function tierLabel(code) {
    const value = String(code || "").toLowerCase();
    if (value.startsWith("tier_1")) return "طبقه ۱";
    if (value.startsWith("tier_2")) return "طبقه ۲";
    if (value.startsWith("tier_3")) return "طبقه ۳";
    return "نامشخص";
  }

  function nodeSize(value, values) {
    const valid = (Array.isArray(values) ? values : [])
      .map(Number).filter((item) => Number.isFinite(item) && item > 0);
    const current = Number(value);
    if (!Number.isFinite(current) || current <= 0 || !valid.length) return 18;
    const min = Math.log1p(Math.min(...valid));
    const max = Math.log1p(Math.max(...valid));
    if (max - min < 1e-9) return 27;
    const ratio = (Math.log1p(current) - min) / (max - min);
    return Math.round(18 + Math.max(0, Math.min(1, ratio)) * 30);
  }

  function evidenceOf(edge) {
    return Array.isArray(edge && edge.evidence) ? edge.evidence : [];
  }

  function evidenceDates(edge) {
    const dates = [];
    for (const item of evidenceOf(edge)) {
      if (Array.isArray(item.shared_dates)) dates.push(...item.shared_dates);
    }
    if (!dates.length) {
      if (edge && edge.overlap_start_date) dates.push(edge.overlap_start_date);
      if (edge && edge.overlap_end_date) dates.push(edge.overlap_end_date);
    }
    return dates.map(String).filter(Boolean);
  }

  function dateMatches(edge, fromDate, toDate) {
    if (!fromDate && !toDate) return true;
    const dates = evidenceDates(edge);
    if (dates.length) return dates.some((date) =>
      (!fromDate || date >= fromDate) && (!toDate || date <= toDate));
    const start = String(edge && edge.overlap_start_date || "");
    const end = String(edge && edge.overlap_end_date || start);
    if (!start && !end) return false;
    return (!toDate || start <= toDate) && (!fromDate || end >= fromDate);
  }

  function edgeMatches(edge, nodesById, filters) {
    const score = Number(edge && edge.score);
    if (!Number.isFinite(score) || score < Number(filters.minScore || 0)) return false;
    const left = nodesById.get(edge.investor_a);
    const right = nodesById.get(edge.investor_b);
    if (!left || !right) return false;

    const tier = filters.tier || "";
    if (tier && (left.capital_tier_code !== tier || right.capital_tier_code !== tier)) return false;
    if (filters.largeOnly) {
      const isLarge = (node) => String(node.capital_tier_code || "").startsWith("tier_1");
      if (!isLarge(left) || !isLarge(right)) return false;
    }

    if (filters.sector || filters.company) {
      const evidence = evidenceOf(edge);
      if (!evidence.length) return false;
      if (filters.sector && !evidence.some((item) =>
        Array.isArray(item.sector_codes) && item.sector_codes.map(String).includes(String(filters.sector)))) return false;
      if (filters.company && !evidence.some((item) => {
        if (String(item.company_key || "") === String(filters.company)) return true;
        return Array.isArray(item.instrument_codes) &&
          item.instrument_codes.map(String).includes(String(filters.company));
      })) return false;
    }
    return dateMatches(edge, filters.fromDate || "", filters.toDate || "");
  }

  function filterGraph(graph, filters) {
    const safeFilters = filters || {};
    const nodes = Array.isArray(graph && graph.nodes) ? graph.nodes : [];
    const edges = Array.isArray(graph && graph.edges) ? graph.edges : [];
    const nodesById = new Map(nodes.map((node) => [node.investor_key, node]));
    const matchingEdges = edges.filter((edge) => edgeMatches(edge, nodesById, safeFilters));
    const visibleIds = new Set();
    matchingEdges.forEach((edge) => {
      visibleIds.add(edge.investor_a);
      visibleIds.add(edge.investor_b);
    });
    if (safeFilters.selectedInvestor && nodesById.has(safeFilters.selectedInvestor)) {
      visibleIds.add(safeFilters.selectedInvestor);
    }
    const visibleNodes = nodes.filter((node) => visibleIds.has(node.investor_key));
    return { nodes: visibleNodes, edges: matchingEdges };
  }

  function buildElements(graph, options) {
    const settings = options || {};
    const nodes = Array.isArray(graph && graph.nodes) ? graph.nodes : [];
    const edges = Array.isArray(graph && graph.edges) ? graph.edges : [];
    const values = nodes.map((node) => node.capital_reference_value_rial);
    const elements = [];
    const communityMembers = new Map();

    if (settings.showCommunities !== false) {
      for (const node of nodes) {
        const community = String(node.community_id || "");
        if (!community) continue;
        if (!communityMembers.has(community)) communityMembers.set(community, []);
        communityMembers.get(community).push(node);
      }
    }

    const parentIds = new Set();
    for (const [community, members] of communityMembers) {
      if (members.length < 2) continue;
      const parentId = "community:" + community;
      parentIds.add(parentId);
      elements.push({ data: {
        id: parentId,
        label: "خوشه · " + members.length,
        communityId: community,
        memberCount: members.length
      }});
    }

    for (const node of nodes) {
      const community = String(node.community_id || "");
      const parentId = "community:" + community;
      const data = {
        id: node.investor_key,
        label: node.display_name || node.investor_key,
        tier: node.capital_tier_code || "unknown",
        tierLabel: tierLabel(node.capital_tier_code),
        color: tierColor(node.capital_tier_code),
        capitalValue: node.capital_reference_value_rial,
        size: nodeSize(node.capital_reference_value_rial, values),
        communityId: community,
        observedCompanies: Number(node.observed_company_count || 0),
        observedDates: Number(node.observed_date_count || 0),
        identityConfidence: Number(node.identity_confidence_mean || 0)
      };
      if (parentIds.has(parentId)) data.parent = parentId;
      elements.push({ data });
    }

    for (const edge of edges) {
      const score = Math.max(0, Math.min(100, Number(edge.score) || 0));
      elements.push({ data: {
        id: "edge:" + edge.investor_a + "|" + edge.investor_b,
        source: edge.investor_a,
        target: edge.investor_b,
        score,
        width: 1 + (score / 100) * 6,
        confidence: Number(edge.confidence || 0),
        evidenceCount: evidenceOf(edge).length
      }});
    }
    return elements;
  }

  function layoutForSize(nodeCount) {
    const count = Math.max(0, Number(nodeCount) || 0);
    if (count <= 450) {
      return {
        name: "cose", animate: false, fit: true, padding: 38,
        nodeRepulsion: 5200, idealEdgeLength: 95, edgeElasticity: 85,
        nestingFactor: 1.15, gravity: 0.22, numIter: 350, randomize: true
      };
    }
    return {
      name: "concentric", animate: false, fit: true, padding: 38,
      concentric: (node) => Number(node.degree(false)) || 0,
      levelWidth: () => 3,
      minNodeSpacing: 18
    };
  }

  return {
    CAPITAL_TIERS, buildFilterOptions, tierColor, tierLabel, nodeSize, evidenceDates, dateMatches,
    edgeMatches, filterGraph, buildElements, layoutForSize
  };
});
