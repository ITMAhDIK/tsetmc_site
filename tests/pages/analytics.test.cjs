const test = require("node:test");
const assert = require("node:assert/strict");
const {
  createAnalyticsSdk,
  routePath,
  resolveApiBase,
  safeIdentifier,
} = require("../../docs/analytics.js");

function makeWindow() {
  let timerId = 0;
  const listeners = new Map();
  return {
    location: { origin: "https://pages.example.test" },
    crypto: {
      randomUUID: (() => {
        let n = 0;
        return () => "00000000-0000-4000-8000-" + String(++n).padStart(12, "0");
      })(),
    },
    setInterval: () => ++timerId,
    clearInterval: () => {},
    addEventListener(name, callback) { listeners.set(name, callback); },
    removeEventListener(name) { listeners.delete(name); },
    _listeners: listeners,
  };
}

function response(status, data) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => data,
  };
}

function makeFetch(initialConsent = false) {
  const calls = [];
  let consent = initialConsent;
  const fetchImpl = async (url, options = {}) => {
    calls.push({ url, options });
    if (url.endsWith("/analytics/consent") && options.method === "GET") {
      return response(200, { consent: { product_analytics: consent } });
    }
    if (url.endsWith("/analytics/consent") && options.method === "PUT") {
      const body = JSON.parse(options.body);
      consent = body.product_analytics;
      return response(200, { consent: { product_analytics: consent } });
    }
    if (url.endsWith("/analytics/events") && options.method === "POST") {
      const events = JSON.parse(options.body).events;
      return response(200, { event_results: events.map(event => ({ client_event_id: event.client_event_id, status: "accepted" })) });
    }
    return response(404, {});
  };
  return { calls, fetchImpl, getConsent: () => consent };
}

test("route path records stable page paths and never ticker or investor identifiers", () => {
  assert.equal(routePath({ page: "market" }), "/market");
  assert.equal(routePath({ page: "stock", activeSymbol: "فولاد" }), "/stock");
  assert.equal(
    routePath({ page: "portfolio", portfolioInvestor: "share_id:123456789" }),
    "/portfolio",
  );
  assert.equal(routePath({ page: "unknown-page" }), "/market");
});

test("API base rejects insecure external origins and accepts HTTPS or same-origin proxy", () => {
  assert.equal(resolveApiBase("http://api.example.test", "https://pages.example.test"), "");
  assert.equal(
    resolveApiBase("https://api.example.test/", "https://pages.example.test"),
    "https://api.example.test",
  );
  assert.equal(
    resolveApiBase("/saas-api", "https://pages.example.test"),
    "/saas-api",
  );
});

test("identifier allow-list never passes raw text or personal content", () => {
  assert.equal(safeIdentifier("nav-market", "other"), "nav-market");
  assert.equal(safeIdentifier("Buy ABC now", "other"), "other");
  assert.equal(safeIdentifier("09121234567", "other"), "other");
});

test("no API config means no network activity and no event collection", async () => {
  const win = makeWindow();
  const calls = [];
  const sdk = createAnalyticsSdk({
    windowRef: win,
    documentRef: null,
    config: { apiBase: "" },
    fetchImpl: async (...args) => { calls.push(args); return response(200, {}); },
  });

  const state = await sdk.init();
  assert.equal(state.enabled, false);
  assert.equal(state.apiConfigured, false);
  assert.equal(sdk.trackPage({ page: "market" }), false);
  assert.equal(sdk.trackClick("nav-market", "button"), false);
  await assert.rejects(() => sdk.setConsent(true), /analytics_api_not_configured/);
  assert.equal(calls.length, 0);
});

test("events are not sent before server consent and login", async () => {
  const win = makeWindow();
  const { calls, fetchImpl } = makeFetch(false);
  const sdk = createAnalyticsSdk({
    windowRef: win,
    documentRef: null,
    config: { apiBase: "https://api.example.test" },
    fetchImpl,
  });

  const state = await sdk.init();
  assert.equal(state.enabled, false);
  assert.equal(sdk.trackClick("nav-market", "button"), false);
  assert.equal(sdk.getState().queuedEvents, 0);
  assert.equal(calls.some(call => call.url.endsWith("/analytics/events")), false);
});

test("consent enables bounded events and sends only allow-listed fields", async () => {
  const win = makeWindow();
  const { calls, fetchImpl } = makeFetch(false);
  const sdk = createAnalyticsSdk({
    windowRef: win,
    documentRef: null,
    config: { apiBase: "https://api.example.test" },
    fetchImpl,
  });

  await sdk.init();
  sdk.trackPage({ page: "stock", activeSymbol: "فولاد" });
  await sdk.setConsent(true);
  sdk.trackClick("nav-stock", "button");
  sdk.trackScroll(25);
  sdk.trackActiveTime(15000);

  assert.equal(sdk.getState().enabled, true);
  assert.equal(sdk.getState().queuedEvents, 6); // navigation + page_view + feature view + 3 interactions
  await sdk.flush();

  const post = calls.find(call => call.url.endsWith("/analytics/events"));
  assert.ok(post);
  assert.equal(post.options.credentials, "include");
  const sent = JSON.parse(post.options.body).events;
  assert.equal(sent.length, 6);
  assert.deepEqual(
    sent.map(event => event.event_name),
    ["navigation", "page_view", "feature_view", "click", "scroll", "active_time"],
  );
  assert.ok(sent.every(event => event.page_path === "/stock"));
  assert.ok(sent.every(event => !("metadata" in event)));
  assert.ok(sent.every(event => !("user_id" in event) && !("session_id" in event)));
  assert.equal(sent.find(event => event.event_name === "click").component_id, "nav-stock");
  assert.equal(sent.find(event => event.event_name === "active_time").active_duration_ms, 15000);
  assert.equal(sdk.getState().queuedEvents, 0);
});

test("repeated scroll thresholds are recorded once per page", async () => {
  const win = makeWindow();
  const { fetchImpl } = makeFetch(false);
  const sdk = createAnalyticsSdk({
    windowRef: win,
    documentRef: null,
    config: { apiBase: "https://api.example.test" },
    fetchImpl,
  });

  await sdk.init();
  await sdk.setConsent(true);
  sdk.trackScroll(25);
  sdk.trackScroll(25);
  sdk.trackScroll(60);
  assert.equal(sdk.getState().queuedEvents, 5); // initial route events + 25% + 50%
});

test("revoking consent immediately stops collection and discards queued events", async () => {
  const win = makeWindow();
  const { calls, fetchImpl, getConsent } = makeFetch(false);
  const sdk = createAnalyticsSdk({
    windowRef: win,
    documentRef: null,
    config: { apiBase: "https://api.example.test" },
    fetchImpl,
  });

  await sdk.init();
  await sdk.setConsent(true);
  sdk.trackClick("nav-market", "button");
  await sdk.setConsent(false);

  assert.equal(sdk.getState().enabled, false);
  assert.equal(sdk.getState().queuedEvents, 0);
  assert.equal(getConsent(), false);
  assert.equal(calls.filter(call => call.url.endsWith("/analytics/consent") && call.options.method === "PUT").length, 2);
});

test("401 from consent endpoint leaves tracking disabled", async () => {
  const win = makeWindow();
  const sdk = createAnalyticsSdk({
    windowRef: win,
    documentRef: null,
    config: { apiBase: "https://api.example.test" },
    fetchImpl: async () => response(401, {}),
  });

  const state = await sdk.init();
  assert.equal(state.enabled, false);
  assert.equal(state.consentState, "login-required");
  assert.equal(sdk.trackPage({ page: "market" }), false);
  assert.equal(sdk.getState().queuedEvents, 0);
});


test("initial route is recorded only once when SDK and React initialize together", async () => {
  const win = makeWindow();
  const { fetchImpl } = makeFetch(true);
  const sdk = createAnalyticsSdk({
    windowRef: win,
    documentRef: null,
    config: { apiBase: "https://api.example.test" },
    fetchImpl,
  });

  await sdk.init();
  assert.equal(sdk.getState().queuedEvents, 3);
  assert.equal(
    sdk.trackPage({ page: "market" }, { initial: true }),
    false,
  );
  assert.equal(sdk.getState().queuedEvents, 3);
});


test("failed server-side consent withdrawal still stops local collection", async () => {
  const win = makeWindow();
  const calls = [];
  const sdk = createAnalyticsSdk({
    windowRef: win,
    documentRef: null,
    config: { apiBase: "https://saas.example.test" },
    fetchImpl: async (url, options = {}) => {
      calls.push({ url, options });
      if (url.endsWith("/analytics/consent") && options.method === "GET") {
        return response(200, { consent: { product_analytics: true } });
      }
      if (url.endsWith("/analytics/consent") && options.method === "PUT") {
        return response(503, {});
      }
      return response(200, {});
    },
  });
  await sdk.init();
  assert.equal(sdk.getState().enabled, true);
  const result = await sdk.setConsent(false);
  assert.equal(result.stored, false);
  assert.equal(sdk.getState().enabled, false);
  assert.equal(sdk.getState().queuedEvents, 0);
});


test("unchanged SPA route state does not generate duplicate page views", async () => {
  const win = makeWindow();
  const { fetchImpl } = makeFetch(false);
  const sdk = createAnalyticsSdk({
    windowRef: win,
    documentRef: null,
    config: { apiBase: "https://api.example.test" },
    fetchImpl,
  });
  await sdk.init();
  await sdk.setConsent(true);
  assert.equal(sdk.getState().queuedEvents, 3);
  assert.equal(sdk.trackPage({ page: "market", activeSymbol: "فولاد" }), false);
  assert.equal(sdk.getState().queuedEvents, 3);
  assert.equal(sdk.trackPage({ page: "stock", activeSymbol: "فولاد" }), true);
  assert.equal(sdk.getState().queuedEvents, 6);
});


test("click heatmap coordinates and feature views are bounded and privacy-minimized", async () => {
  const win = makeWindow();
  const { calls, fetchImpl } = makeFetch(false);
  const sdk = createAnalyticsSdk({
    windowRef: win,
    documentRef: null,
    config: { apiBase: "https://api.example.test" },
    fetchImpl,
  });

  await sdk.init();
  await sdk.setConsent(true);
  assert.equal(sdk.trackClick("nav-market", "button", 50.5, 25.25), true);
  assert.equal(sdk.trackFeature("ownership-graph"), true);
  assert.equal(sdk.trackFeature("private feature label"), false);
  await sdk.flush();

  const post = calls.find(call => call.url.endsWith("/analytics/events"));
  const events = JSON.parse(post.options.body).events;
  const click = events.find(event => event.event_name === "click");
  const feature = events.find(event => event.event_name === "feature_view" && event.component_id === "ownership-graph");
  assert.equal(click.x_pct, 50.5);
  assert.equal(click.y_pct, 25.25);
  assert.equal(feature.element_role, "feature");
  assert.ok(events.every(event => !("text" in event) && !("href" in event)));
});


test("public Analytics requests use the versioned same-origin API prefix", async () => {
  const win = makeWindow();
  const { calls, fetchImpl } = makeFetch(false);
  const sdk = createAnalyticsSdk({
    windowRef: win,
    documentRef: null,
    config: { apiBase: "https://saas.example.test" },
    fetchImpl,
  });
  await sdk.init();
  await sdk.setConsent(true);
  sdk.trackClick("nav-market", "button");
  await sdk.flush();
  assert.ok(calls.some(call => call.url === "https://saas.example.test/api/v1/analytics/consent"));
  assert.ok(calls.some(call => call.url === "https://saas.example.test/api/v1/analytics/events"));
});


test("semantic SDK events correlate tab selection and search without collecting query text",async()=>{
 const {calls,fetchImpl}=makeFetch(true);
 const sdk=createAnalyticsSdk({windowRef:makeWindow(),documentRef:null,config:{apiBase:"https://api.example.test"},fetchImpl});
 await sdk.init();
 const tabId=sdk.trackTabChange("stock_detail","holders","stock_tab_holders");
 assert.match(tabId,/^[0-9a-f-]{36}$/i);
 assert.equal(sdk.trackTabView("stock_detail","holders",tabId),true);
 assert.equal(sdk.trackPanelView("stock_detail","stock_holders_panel",tabId),true);
 const searchId=sdk.trackSearchSubmit("market","market_search");
 assert.match(searchId,/^[0-9a-f-]{36}$/i);
 assert.equal(sdk.trackSemanticEvent("search_submit",{page_key:"market",target_id:"market_search",metadata:{query:"private"}}),false);
 assert.equal(sdk.trackSemanticEvent("tab_change",{page_key:"stock_detail",tab_key:"holders",target_id:"stock_tab_holders",
   interaction_id:tabId,metadata:{source:"user_action",filter_code:"market"}}),false);
 assert.equal(sdk.trackSemanticEvent("sort_change",{page_key:"market",target_id:"market_table_sort",
   metadata:{sort_code:"disclosed_shareholder_count",direction:"desc",source:"user_action"}}),true);
 await sdk.flush();
 const post=calls.find(call=>call.url.endsWith("/analytics/events")&&call.options.method==="POST");
 const events=JSON.parse(post.options.body).events;
 assert.equal(events.find(e=>e.event_name==="tab_change").interaction_id,tabId);
 assert.equal(events.find(e=>e.event_name==="search_submit").interaction_id,searchId);
 assert.equal(events.some(e=>JSON.stringify(e).includes("private")),false);
});

test("semantic scroll milestones are attributed and deduplicated per registered container",async()=>{
 const {calls,fetchImpl}=makeFetch(true);
 const sdk=createAnalyticsSdk({windowRef:makeWindow(),documentRef:null,config:{apiBase:"https://api.example.test"},fetchImpl});
 await sdk.init();
 assert.equal(sdk.trackScroll(60,"page_main"),true);
 assert.equal(sdk.trackScroll(60,"page_main"),false);
 assert.equal(sdk.trackScroll(30,"stock_chart_container"),true);
 assert.equal(sdk.resetScrollContainer("stock_chart_container"),true);
 assert.equal(sdk.trackScroll(30,"stock_chart_container"),true);
 assert.equal(sdk.resetScrollContainer("unknown_panel"),false);
 assert.equal(sdk.trackScroll(30,"unknown_panel"),false);
 assert.equal(sdk.trackPage({page:"stock",activeSymbol:"نماد"}),true);
 assert.equal(sdk.trackScroll(30,"page_main"),true);
 await sdk.flush();
 const post=calls.find(call=>call.url.endsWith("/analytics/events")&&call.options.method==="POST");
 const events=JSON.parse(post.options.body).events.filter(e=>e.event_name==="scroll");
 assert.deepEqual(events.map(e=>[e.scroll_container_id,e.scroll_depth_pct]),[
  ["page_main",25],["page_main",50],["stock_chart_container",25],
  ["stock_chart_container",25],["page_main",25]
 ]);
});


test("semantic click producer ignores programmatic events and marks trusted user clicks", async () => {
  const win = makeWindow();
  const { calls, fetchImpl } = makeFetch(true);
  const listeners = new Map();
  const body = {
    appendChild(node) { node.parentNode = this; },
    removeChild(node) { node.parentNode = null; },
  };
  const doc = {
    visibilityState: "visible",
    documentElement: { scrollHeight: 100 },
    body,
    createElement() {
      return {
        setAttribute() {}, addEventListener() {},
        parentNode: null, textContent: "", className: "",
      };
    },
    hasFocus: () => true,
    addEventListener(name, callback) { listeners.set(name, callback); },
    removeEventListener(name) { listeners.delete(name); },
  };
  const sdk = createAnalyticsSdk({
    windowRef: win, documentRef: doc,
    config: { apiBase: "https://api.example.test" }, fetchImpl,
  });
  await sdk.init();
  const element = {
    tagName: "BUTTON",
    getAttribute(name) { return name === "data-analytics-target" ? "market_search" : null; },
  };
  const target = {
    closest(selector) {
      if (selector.includes("#tloomberg-analytics-consent")) return null;
      if (selector.includes("input, textarea")) return null;
      if (selector.includes("[data-analytics-target]")) return element;
      return null;
    },
  };
  const click = listeners.get("click");
  assert.equal(typeof click, "function");
  click({ isTrusted: false, target, clientX: 10, clientY: 10 });
  assert.equal(sdk.getState().queuedEvents, 3);
  click({ isTrusted: true, target, clientX: 10, clientY: 10 });
  assert.equal(sdk.getState().queuedEvents, 4);
  await sdk.flush();
  const post = calls.find(call => call.url.endsWith("/analytics/events") && call.options.method === "POST");
  const events = JSON.parse(post.options.body).events;
  const semanticClick = events.find(event => event.event_name === "click");
  assert.equal(semanticClick.target_id, "market_search");
  assert.deepEqual(semanticClick.metadata, { source: "user_action" });
  assert.equal("x_pct" in semanticClick, false);
  sdk.destroy();
});
