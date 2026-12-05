(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root && root.document) {
    const client = api.createAnalyticsSdk({
      windowRef: root,
      documentRef: root.document,
      config: root.TLOOMBERG_ANALYTICS_CONFIG || {}
    });
    root.TloombergAnalytics = client;
    client.init();
  }
})(typeof window !== "undefined" ? window : globalThis, function () {
  "use strict";

  const EVENT_BATCH_SIZE = 50;
  const VALID_PAGES = new Set([
    "market", "stock", "shareholders", "portfolio", "investor-history",
    "screener", "watchlist", "account", "admin"
  ]);
  const PAGE_KEY_BY_ROUTE = Object.freeze({
    market: "market", stock: "stock_detail", shareholders: "shareholders",
    portfolio: "portfolio", "investor-history": "investor_history",
    screener: "shareholders", watchlist: "watchlist", account: "account", admin: "admin"
  });
  const PAGE_KEYS = new Set(Object.values(PAGE_KEY_BY_ROUTE));
  const TAB_KEYS = new Set(["overview", "holders", "events", "actions", "quality"]);
  const PANEL_KEYS = new Set(["stock_overview_panel","stock_holders_panel","stock_events_panel","stock_actions_panel","stock_quality_panel"]);
  const TARGET_IDS = new Set([
    "nav_market","nav_stock","nav_shareholders","nav_portfolio","nav_investor_history","nav_account","account_menu",
    "stock_tab_overview","stock_tab_holders","stock_tab_events","stock_tab_actions","stock_tab_quality",
    "market_filter_market","market_table_sort","market_search","market_page_previous","market_page_next",
    "market_empty_state","market_error","screener_apply","screener_export"
  ]);
  const SCROLL_CONTAINER_IDS = new Set(["page_main","stock_chart_container","stock_ownership_chart_container"]);
  const SEMANTIC_EVENTS = new Set([
    "tab_view","tab_change","panel_view","filter_apply","sort_change","search_submit",
    "export_start","export_complete","error_view","empty_state_view","loading_timeout","form_validation_error"
  ]);
  const SCROLL_STEPS = [25, 50, 75, 100];
  const SAFE_IDENTIFIER = /^[A-Za-z][A-Za-z0-9_-]{0,79}$/;
  const SAFE_SEMANTIC_ID = /^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$/;
  const FILTER_CODES = new Set(["market","advanced_screener"]);
  const SORT_CODES = new Set(["symbol","market_value","disclosed_shareholder_count","disclosed_ownership_percent_sum"]);
  const EXPORT_TYPES = new Set(["xlsx"]);
  const METADATA_KEYS_BY_EVENT = Object.freeze({
    click:["source"],
    tab_change:["source"],
    filter_apply:["filter_code","count","source"],
    sort_change:["sort_code","direction","source"],
    search_submit:["count","source"],
    export_start:["export_type","source"],
    export_complete:["result"],
    error_view:["reason_code","source"],
    empty_state_view:["reason_code","source"],
    loading_timeout:["reason_code","source"],
    form_validation_error:["reason_code","source"]
  });
  function safeIdentifier(value, fallback) {
    return typeof value === "string" && SAFE_IDENTIFIER.test(value) ? value : fallback;
  }
  function safeSemanticIdentifier(value) {
    return typeof value === "string" && value.length <= 80 && SAFE_SEMANTIC_ID.test(value);
  }
  function safeSemanticMetadata(metadata,eventName) {
    if (!metadata || typeof metadata !== "object" || Array.isArray(metadata)) return false;
    const entries=Object.entries(metadata);
    const eventAllowed=METADATA_KEYS_BY_EVENT[eventName]||[];
    if(entries.length>12||JSON.stringify(metadata).length>4096||entries.some(([key])=>!eventAllowed.includes(key))) return false;
    for(const [key,value] of entries){
      if(key==="source"&&!["user_action","system_action","sdk"].includes(value)) return false;
      if(key==="result"&&!["success","failure","cancelled"].includes(value)) return false;
      if(key==="direction"&&!["asc","desc"].includes(value)) return false;
      if(key==="reason_code"&&(typeof value!=="string"||!/^[a-z][a-z0-9_]{0,39}$/.test(value))) return false;
      if(key==="count"&&(!Number.isInteger(value)||value<0||value>1000000)) return false;
      if(key==="filter_code"&&!FILTER_CODES.has(value)) return false;
      if(key==="sort_code"&&!SORT_CODES.has(value)) return false;
      if(key==="export_type"&&!EXPORT_TYPES.has(value)) return false;
      if(!["source","result","direction","reason_code","count","filter_code","sort_code","export_type"].includes(key)) return false;
    }
    return true;
  }
  function pageKeyForRoute(route) {
    const page = route && typeof route.page === "string" ? route.page : "market";
    return PAGE_KEY_BY_ROUTE[page] || "market";
  }

  function routePath(route) {
    const source = route && typeof route === "object" ? route : {};
    const page = VALID_PAGES.has(source.page) ? source.page : "market";
    if (page === "stock") return "/stock";
    return "/" + page;
  }

  function makeUuid(win) {
    const crypto = win && win.crypto;
    if (crypto && typeof crypto.randomUUID === "function") return crypto.randomUUID();
    if (!crypto || typeof crypto.getRandomValues !== "function") return null;
    const bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
    return hex.slice(0, 8) + "-" + hex.slice(8, 12) + "-" +
      hex.slice(12, 16) + "-" + hex.slice(16, 20) + "-" + hex.slice(20);
  }

  function resolveApiBase(raw, origin) {
    if (typeof raw !== "string" || !raw.trim()) return "";
    const value = raw.trim().replace(/\/+$/, "");
    try {
      const parsed = new URL(value, origin || "https://pages.invalid");
      if (parsed.protocol !== "https:" && parsed.origin !== origin) return "";
      if (parsed.username || parsed.password || parsed.search || parsed.hash || value.startsWith("//")) return "";
      return value;
    } catch (_) {
      return "";
    }
  }

  function createAnalyticsSdk(options) {
    const opts = options || {};
    const win = opts.windowRef || (typeof window !== "undefined" ? window : {});
    const doc = opts.documentRef || win.document || null;
    const config = opts.config || win.TLOOMBERG_ANALYTICS_CONFIG || {};
    const fetchImpl = opts.fetchImpl || (typeof win.fetch === "function" ? win.fetch.bind(win) : null);
    const origin = win.location && win.location.origin ? win.location.origin : "";
    const apiBase = resolveApiBase(config.apiBase, origin);
    const flushIntervalMs = Number.isInteger(config.flushIntervalMs)
      ? Math.max(5000, Math.min(config.flushIntervalMs, 60000)) : 10000;
    const activeTickMs = Number.isInteger(config.activeTickMs)
      ? Math.max(5000, Math.min(config.activeTickMs, 60000)) : 15000;
    const maxQueueSize = Number.isInteger(config.maxQueueSize)
      ? Math.max(EVENT_BATCH_SIZE, Math.min(config.maxQueueSize, 1000)) : 200;

    const clientInstanceId = makeUuid(win);
    let clientSequence = 0;
    let enabled = false;
    let initialized = false;
    let inFlight = false;
    let consentState = "unknown";
    let initialPageTracked = false;
    let currentRoute = win.TLOOMBERG_ANALYTICS_INITIAL_ROUTE || { page: "market" };
    let currentPath = routePath(currentRoute);
    let navigationId = makeUuid(win);
    let queue = [];
    let timer = null;
    let lastActiveTick = 0;
    let retryAttempt = 0;
    let nextRetryAt = 0;
    let retryExhausted = false;
    let queueOverflowCount = 0;
    let scrollHandler = null;
    let clickHandler = null;
    let visibilityHandler = null;
    let pageHideHandler = null;
    let banner = null;
    let settingsButton = null;
    const scrollReported = new Set();
    const stateReported = new Set();
    const pendingScrollTargets = new Set();
    let scrollFrame = null;
    const dismissedKey = "tloomberg-analytics-dismissed-v1";

    function isDismissed() {
      try { return Boolean(win.sessionStorage && win.sessionStorage.getItem(dismissedKey) === "1"); }
      catch (_) { return false; }
    }
    function setDismissed(value) {
      try {
        if (!win.sessionStorage) return;
        if (value) win.sessionStorage.setItem(dismissedKey, "1");
        else win.sessionStorage.removeItem(dismissedKey);
      } catch (_) {}
    }

    async function request(path, method, body, keepalive) {
      if (!apiBase || !fetchImpl) throw new Error("analytics_api_not_configured");
      const response = await fetchImpl(apiBase + path, {
        method: method || "GET", credentials: "include",
        headers: body ? { "Content-Type": "application/json" } : {},
        body: body ? JSON.stringify(body) : undefined, keepalive: Boolean(keepalive)
      });
      if (!response.ok) {
        const error = new Error("analytics_http_" + response.status);
        error.status = response.status;
        throw error;
      }
      return response.status === 204 ? {} : response.json();
    }

    function enqueue(eventName, fields) {
      if (!enabled || !clientInstanceId || clientSequence >= Number.MAX_SAFE_INTEGER) return false;
      if (queue.length >= maxQueueSize) {
        queueOverflowCount += 1;
        return false;
      }
      const allowed = {
        client_event_id: makeUuid(win),
        event_schema_version: 1,
        client_instance_id: clientInstanceId,
        client_sequence: ++clientSequence,
        client_occurred_at: new Date().toISOString(),
        event_name: eventName,
        page_path: currentPath
      };
      if (!allowed.client_event_id) {
        clientSequence -= 1;
        return false;
      }
      const input = fields || {};
      if (input.component_id) allowed.component_id = safeIdentifier(input.component_id, "other");
      if (input.element_role) allowed.element_role = safeIdentifier(input.element_role, "other");
      for (const field of ["page_key","tab_key","panel_key","target_id","scroll_container_id"]) {
        if (input[field] !== undefined && input[field] !== null) {
          if (!safeSemanticIdentifier(input[field])) { clientSequence -= 1; return false; }
          allowed[field] = input[field];
        }
      }
      for (const field of ["navigation_id","interaction_id"]) {
        if (input[field] !== undefined && input[field] !== null) {
          if (typeof input[field] !== "string" || !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(input[field])) {
            clientSequence -= 1; return false;
          }
          allowed[field] = input[field];
        }
      }
      if (input.metadata !== undefined) {
        if (!safeSemanticMetadata(input.metadata,eventName)) { clientSequence -= 1; return false; }
        allowed.metadata={...input.metadata};
      }
      if (eventName === "scroll" && Number.isFinite(input.scroll_depth_pct)) {
        allowed.scroll_depth_pct = Math.max(0, Math.min(100, input.scroll_depth_pct));
      }
      if (eventName === "active_time" && Number.isInteger(input.active_duration_ms)) {
        allowed.active_duration_ms = Math.max(0, Math.min(180000, input.active_duration_ms));
      }
      if (eventName === "click" && Number.isFinite(input.x_pct) && Number.isFinite(input.y_pct)) {
        allowed.x_pct = Math.max(0, Math.min(100, input.x_pct));
        allowed.y_pct = Math.max(0, Math.min(100, input.y_pct));
      }
      queue.push(allowed);
      if (queue.length >= EVENT_BATCH_SIZE) void flush(false);
      return true;
    }

    async function flush(manual = true) {
      if (manual && retryExhausted) {
        retryAttempt = 0;
        retryExhausted = false;
        nextRetryAt = 0;
      }
      if (!enabled || !apiBase || !queue.length || inFlight || retryExhausted ||
          (!manual && Date.now() < nextRetryAt)) return false;
      if (manual) nextRetryAt = 0;
      inFlight = true;
      const batch = queue.slice(0, EVENT_BATCH_SIZE);
      try {
        const response = await request("/api/v1/analytics/events", "POST", { events: batch }, true);
        const batchIds = new Set(batch.map(item => item.client_event_id));
        if (Array.isArray(response.event_results)) {
          const terminal = new Set(["accepted", "duplicate", "conflict", "rejected"]);
          const acknowledged = new Set(response.event_results
            .filter(item => item && terminal.has(item.status) &&
              typeof item.client_event_id === "string" && batchIds.has(item.client_event_id))
            .map(item => item.client_event_id));
          queue = queue.filter(item => !acknowledged.has(item.client_event_id));
        }
        const allAcknowledged = batch.every(item =>
          !queue.some(queued => queued.client_event_id === item.client_event_id)
        );
        if (allAcknowledged) {
          retryAttempt = 0;
          retryExhausted = false;
          nextRetryAt = 0;
        } else {
          retryAttempt += 1;
          if (retryAttempt >= 8) {
            retryExhausted = true;
            nextRetryAt = 0;
          } else {
            nextRetryAt = Date.now() + Math.min(60000, 1000 * (2 ** retryAttempt));
          }
        }
        return allAcknowledged;
      } catch (error) {
        if (error && (error.status === 401 || error.status === 403)) {
          enabled = false;
          consentState = "login-required";
          queue = [];
          stopCollectors();
          showConsentBanner("login-required");
        } else {
          retryAttempt += 1;
          if (retryAttempt >= 8) {
            retryExhausted = true;
            nextRetryAt = 0;
          } else {
            nextRetryAt = Date.now() + Math.min(60000, 1000 * (2 ** retryAttempt));
          }
        }
        return false;
      } finally {
        inFlight = false;
      }
    }

    function trackPage(route, options) {
      const nextRoute = route && typeof route === "object" ? { ...route } : { page: "market" };
      const nextPath = routePath(nextRoute);
      const changed = nextPath !== currentPath || nextRoute.page !== currentRoute.page ||
        (nextRoute.page === "stock" && nextRoute.activeSymbol !== currentRoute.activeSymbol);
      currentRoute = nextRoute;
      currentPath = nextPath;
      if (changed) navigationId = makeUuid(win) || navigationId;
      scrollReported.clear(); stateReported.clear();
      if (!enabled) return false;
      const isInitial = Boolean(options && options.initial);
      if (isInitial && initialPageTracked) return false;
      if (!isInitial && !changed) return false;
      if (isInitial) initialPageTracked = true;
      const context = { page_key: pageKeyForRoute(currentRoute), navigation_id: navigationId };
      enqueue("navigation", { ...context, component_id: "route-change", element_role: "navigation" });
      enqueue("page_view", context);
      const pageName = VALID_PAGES.has(currentRoute.page) ? currentRoute.page : "market";
      enqueue("feature_view", { ...context, component_id: "feature-" + pageName, element_role: "feature" });
      return true;
    }
    function trackClick(componentId, elementRole, xPercent, yPercent) {
      const fields = {
        component_id: safeIdentifier(componentId, "other"),
        element_role: safeIdentifier(elementRole, "other")
      };
      if (Number.isFinite(xPercent) && Number.isFinite(yPercent)) {
        fields.x_pct = Math.max(0, Math.min(100, xPercent));
        fields.y_pct = Math.max(0, Math.min(100, yPercent));
      }
      return enqueue("click", fields);
    }
    function trackFeature(featureId) {
      const feature = safeIdentifier(featureId, "");
      return feature ? enqueue("feature_view", { component_id: feature, element_role: "feature" }) : false;
    }
    function resetScrollContainer(containerId) {
      if (!SCROLL_CONTAINER_IDS.has(containerId)) return false;
      for (const key of Array.from(scrollReported)) {
        if (key.startsWith(containerId + ":")) scrollReported.delete(key);
      }
      return true;
    }

    function trackScroll(depthPercent, containerId = "page_main") {
      if (!enabled || !Number.isFinite(depthPercent) || !SCROLL_CONTAINER_IDS.has(containerId)) return false;
      let queued=false;
      for (const threshold of SCROLL_STEPS) {
        const key=containerId+":"+threshold;
        if (depthPercent>=threshold&&!scrollReported.has(key)) {
          scrollReported.add(key);
          queued=enqueue("scroll",{page_key:pageKeyForRoute(currentRoute),scroll_container_id:containerId,scroll_depth_pct:threshold})||queued;
        }
      }
      return queued;
    }

    function trackSemanticEvent(eventName, fields = {}) {
      if (!enabled || (!SEMANTIC_EVENTS.has(eventName) && eventName !== "click")) return false;
      const pageKey=fields.page_key||pageKeyForRoute(currentRoute);
      if (!PAGE_KEYS.has(pageKey)) return false;
      const payload={...fields,page_key:pageKey};
      if (eventName==="tab_view"||eventName==="tab_change") {
        if (pageKey!=="stock_detail"||!TAB_KEYS.has(payload.tab_key)) return false;
      }
      if (eventName==="panel_view"&&(pageKey!=="stock_detail"||!PANEL_KEYS.has(payload.panel_key))) return false;
      if (["click","filter_apply","sort_change","search_submit","export_start","export_complete","error_view","empty_state_view","loading_timeout","form_validation_error"].includes(eventName)&&!TARGET_IDS.has(payload.target_id)) return false;
      if (eventName==="scroll"&&!SCROLL_CONTAINER_IDS.has(payload.scroll_container_id)) return false;
      if (["page_view","navigation"].includes(eventName)&&!payload.navigation_id) payload.navigation_id=navigationId;
      if (["tab_change","search_submit","export_start"].includes(eventName)&&!payload.interaction_id) payload.interaction_id=makeUuid(win);
      if (eventName==="tab_change") payload.metadata={...(payload.metadata||{}),source:"user_action"};
      const required={
        tab_view:["page_key","tab_key"],tab_change:["page_key","tab_key","target_id","interaction_id"],
        panel_view:["page_key","panel_key"],filter_apply:["page_key","target_id"],
        sort_change:["page_key","target_id"],search_submit:["page_key","target_id","interaction_id"],
        export_start:["page_key","target_id","interaction_id"],export_complete:["page_key","target_id","interaction_id"],
        error_view:["page_key","target_id"],empty_state_view:["page_key","target_id"],
        loading_timeout:["page_key","target_id"],form_validation_error:["page_key","target_id"],
        click:["page_key","target_id"]
      };
      if((required[eventName]||[]).some(field=>payload[field]===undefined||payload[field]===null)) return false;
      if(payload.metadata!==undefined&&!safeSemanticMetadata(payload.metadata,eventName)) return false;
      if(eventName==="export_complete"&&!["success","failure","cancelled"].includes(payload.metadata?.result)) return false;
      if(["tab_change","search_submit","export_start"].includes(eventName)) return enqueue(eventName,payload)?payload.interaction_id:false;
      return enqueue(eventName,payload);
    }
    function trackTabView(pageKey,tabKey,interactionId) {
      return trackSemanticEvent("tab_view",{page_key:pageKey,tab_key:tabKey,interaction_id:interactionId});
    }
    function trackTabChange(pageKey,tabKey,targetId) {
      return trackSemanticEvent("tab_change",{page_key:pageKey,tab_key:tabKey,target_id:targetId});
    }
    function trackPanelView(pageKey,panelKey,interactionId) {
      return trackSemanticEvent("panel_view",{page_key:pageKey,panel_key:panelKey,interaction_id:interactionId});
    }
    function trackFilterApply(pageKey,targetId,filterCode) {
      return trackSemanticEvent("filter_apply",{page_key:pageKey,target_id:targetId,metadata:filterCode?{filter_code:filterCode,source:"user_action"}:{source:"user_action"}});
    }
    function trackSortChange(pageKey,targetId,sortCode,direction) {
      return trackSemanticEvent("sort_change",{page_key:pageKey,target_id:targetId,metadata:{sort_code:sortCode,direction,source:"user_action"}});
    }
    function trackSearchSubmit(pageKey,targetId) {
      return trackSemanticEvent("search_submit",{page_key:pageKey,target_id:targetId,metadata:{source:"user_action"}});
    }
    function trackExportStart(pageKey,targetId,exportType) {
      return trackSemanticEvent("export_start",{page_key:pageKey,target_id:targetId,metadata:{export_type:exportType,source:"user_action"}});
    }
    function trackExportComplete(pageKey,targetId,interactionId,result) {
      return trackSemanticEvent("export_complete",{page_key:pageKey,target_id:targetId,interaction_id:interactionId,metadata:{result}});
    }
    function trackStateView(eventName,pageKey,targetId,reasonCode) {
      const key=[navigationId,eventName,targetId,reasonCode||""].join(":");
      if(stateReported.has(key)) return false;
      const accepted=trackSemanticEvent(eventName,{page_key:pageKey,target_id:targetId,metadata:reasonCode?{reason_code:reasonCode,source:"system_action"}:{source:"system_action"}});
      if(accepted) stateReported.add(key);
      return accepted;
    }
    function trackActiveTime(durationMs) {
      if (!Number.isInteger(durationMs) || durationMs < 0 || durationMs > 180000) return false;
      return enqueue("active_time", { active_duration_ms: durationMs });
    }

    function onClick(event) {
      if(!event || event.isTrusted !== true) return;
      const target=event&&event.target;
      if(!target||typeof target.closest!=="function") return;
      if(target.closest("#tloomberg-analytics-consent, #tloomberg-analytics-settings, [data-analytics-ignore='true']")) return;
      if(target.closest("input, textarea, select, option, [contenteditable='true']")) return;
      const element=target.closest("[data-analytics-target], [data-analytics-id], button, a, [role='button'], [role='tab']");
      if(!element) return;
      const semanticTarget=element.getAttribute&&element.getAttribute("data-analytics-target");
      if(semanticTarget){trackSemanticEvent("click",{page_key:pageKeyForRoute(currentRoute),target_id:semanticTarget,metadata:{source:"user_action"}});return;}
      const tag=(element.tagName||"").toLowerCase();
      const roleValue=element.getAttribute&&element.getAttribute("role");
      const role=safeIdentifier(roleValue,tag==="a"?"link":tag==="button"?"button":"other");
      const component=element.getAttribute?safeIdentifier(element.getAttribute("data-analytics-id"),""):"";
      const width=Number(win.innerWidth)||0,height=Number(win.innerHeight)||0;
      const xPct=width>0&&Number.isFinite(event.clientX)?event.clientX/width*100:undefined;
      const yPct=height>0&&Number.isFinite(event.clientY)?event.clientY/height*100:undefined;
      trackClick(component||(tag==="a"?"link":tag==="button"?"button":"control"),role,xPct,yPct);
    }
    function onScroll(event) {
      if(!doc||!doc.documentElement) return;
      pendingScrollTargets.add(event&&event.target?event.target:doc);
      if(scrollFrame!==null) return;
      const measure=()=>{
        scrollFrame=null;
        const targets=Array.from(pendingScrollTargets);
        pendingScrollTargets.clear();
        for(const target of targets){
          let containerId="page_main",top=Number(win.scrollY)||0;
          let scrollable=Math.max(doc.documentElement.scrollHeight||0,doc.body?doc.body.scrollHeight||0:0)-(win.innerHeight||0);
          if(target&&target!==doc&&target!==doc.documentElement&&target!==doc.body){
            const container=typeof target.closest==="function"?target.closest("[data-analytics-scroll-container]"):null;
            if(!container) continue;
            containerId=container.getAttribute("data-analytics-scroll-container");
            if(!SCROLL_CONTAINER_IDS.has(containerId)) continue;
            top=Number(container.scrollTop)||0;
            scrollable=(Number(container.scrollHeight)||0)-(Number(container.clientHeight)||0);
          }
          if(scrollable<=0) continue;
          trackScroll(top/scrollable*100,containerId);
        }
      };
      if(win&&typeof win.requestAnimationFrame==="function") scrollFrame=win.requestAnimationFrame(measure);
      else measure();
    }
    function isPageActive() {
      if (!doc || doc.visibilityState === "hidden") return false;
      return typeof doc.hasFocus !== "function" || doc.hasFocus();
    }
    function startCollectors() {
      if (timer !== null) return;
      if (doc && typeof doc.addEventListener === "function") {
        clickHandler = onClick;
        scrollHandler = onScroll;
        visibilityHandler = () => { if (doc.visibilityState === "hidden") void flush(false); };
        doc.addEventListener("click", clickHandler, true);
        doc.addEventListener("scroll", scrollHandler, { passive: true, capture: true });
        doc.addEventListener("visibilitychange", visibilityHandler);
      }
      pageHideHandler = () => { void flush(false); };
      if (win && typeof win.addEventListener === "function") win.addEventListener("pagehide", pageHideHandler);
      if (win && typeof win.setInterval === "function") {
        timer = win.setInterval(() => {
          if (enabled && isPageActive() && Date.now() - lastActiveTick >= activeTickMs) {
            lastActiveTick = Date.now();
            trackActiveTime(activeTickMs);
          }
          if (queue.length) void flush(false);
        }, flushIntervalMs);
      }
    }
    function stopCollectors() {
      if (timer !== null && win && typeof win.clearInterval === "function") win.clearInterval(timer);
      timer = null;
      if (doc && typeof doc.removeEventListener === "function") {
        if (clickHandler) doc.removeEventListener("click", clickHandler, true);
        if (scrollHandler) doc.removeEventListener("scroll", scrollHandler, true);
        if (visibilityHandler) doc.removeEventListener("visibilitychange", visibilityHandler);
      }
      if (win && pageHideHandler && typeof win.removeEventListener === "function") win.removeEventListener("pagehide", pageHideHandler);
      if (scrollFrame !== null && win && typeof win.cancelAnimationFrame === "function") win.cancelAnimationFrame(scrollFrame);
      scrollFrame = null;
      pendingScrollTargets.clear();
      scrollReported.clear();
      stateReported.clear();
      clickHandler = scrollHandler = visibilityHandler = pageHideHandler = null;
    }

    function removeBanner() {
      if (banner && banner.parentNode) banner.parentNode.removeChild(banner);
      banner = null;
    }
    function renderSettingsButton() {
      if (!doc || !doc.body || settingsButton) return;
      settingsButton = doc.createElement("button");
      settingsButton.id = "tloomberg-analytics-settings";
      settingsButton.type = "button";
      settingsButton.className = "tloomberg-analytics-settings";
      settingsButton.textContent = "حریم خصوصی";
      settingsButton.setAttribute("aria-label", "تنظیمات حریم خصوصی و تحلیل رفتار");
      settingsButton.addEventListener("click", () => showConsentBanner(consentState));
      doc.body.appendChild(settingsButton);
    }
    function showConsentBanner(state) {
      if (!doc || !doc.body) return;
      removeBanner();
      const panel = doc.createElement("section");
      panel.id = "tloomberg-analytics-consent";
      panel.className = "tloomberg-analytics-consent";
      panel.setAttribute("role", "dialog");
      panel.setAttribute("aria-modal", "false");
      panel.setAttribute("aria-labelledby", "tloomberg-analytics-title");
      panel.setAttribute("data-analytics-ignore", "true");
      const title = doc.createElement("h2");
      title.id = "tloomberg-analytics-title";
      title.textContent = "حریم خصوصی و بهبود تجربه تلومبرگ";
      const description = doc.createElement("p");
      description.textContent = "با اجازه شما، صفحات مشاهده‌شده، کلیک روی اجزای مشخص رابط، میزان اسکرول، مسیر پیمایش و مدت فعالیت ثبت می‌شود. متن کلیک‌ها، مقدار فرم‌ها، رمزها، اطلاعات بانکی، آدرس کامل و محتوای خصوصی جمع‌آوری نمی‌شود. رضایت شما در هر زمان قابل لغو است.";
      const status = doc.createElement("p");
      status.className = "tloomberg-analytics-status";
      if (!apiBase) status.textContent = "اتصال سرور تحلیل هنوز پیکربندی نشده است؛ در وضعیت فعلی هیچ فعالیتی ارسال نمی‌شود.";
      else if (state === "login-required") status.textContent = "ثبت فعالیت اختصاصی فقط برای حساب واردشده امکان‌پذیر است.";
      else if (state === "error") status.textContent = "ارتباط با سرویس تحلیل برقرار نشد. ثبت فعالیت غیرفعال است.";
      else if (state === "accepted") status.textContent = "رضایت تحلیل رفتار شما فعال است؛ برای توقف ثبت، «موافق نیستم» را انتخاب کنید.";
      else status.textContent = "هیچ فعالیتی پیش از موافقت صریح شما ثبت نمی‌شود.";
      const actions = doc.createElement("div");
      actions.className = "tloomberg-analytics-actions";
      const accept = doc.createElement("button");
      accept.type = "button";
      accept.className = "tloomberg-analytics-accept";
      accept.textContent = state === "accepted" ? "رضایت فعال بماند" : "موافقت می‌کنم";
      accept.disabled = !apiBase || !clientInstanceId;
      accept.addEventListener("click", async () => {
        accept.disabled = true;
        try {
          await setConsent(true);
          setDismissed(false);
          removeBanner();
          renderSettingsButton();
        } catch (error) {
          status.textContent = error && error.status === 401
            ? "برای ثبت رضایت باید ابتدا وارد حساب کاربری شوید."
            : "رضایت ثبت نشد؛ تا اتصال موفق به سرور، هیچ فعالیتی جمع‌آوری نمی‌شود.";
          accept.disabled = !apiBase || !clientInstanceId;
        }
      });
      const reject = doc.createElement("button");
      reject.type = "button";
      reject.className = "tloomberg-analytics-reject";
      reject.textContent = "موافق نیستم";
      reject.addEventListener("click", async () => {
        const result = await setConsent(false);
        if (apiBase && !result.stored) {
          status.textContent = "لغو رضایت به سرور نرسید. جمع‌آوری در این مرورگر متوقف شد؛ حذف داده‌های قبلی هنوز تأیید نشده است.";
          return;
        }
        setDismissed(true);
        removeBanner();
        renderSettingsButton();
      });
      const details = doc.createElement("button");
      details.type = "button";
      details.className = "tloomberg-analytics-details";
      details.textContent = "جزئیات";
      details.addEventListener("click", () => {
        status.textContent = "رویدادها فقط پس از رضایت فعال و نشست احراز هویت‌شده ارسال می‌شوند. داده‌های فردی فقط برای نقش دارای مجوز ویژه قابل مشاهده‌اند.";
      });
      actions.appendChild(accept);
      actions.appendChild(reject);
      actions.appendChild(details);
      panel.appendChild(title);
      panel.appendChild(description);
      panel.appendChild(status);
      panel.appendChild(actions);
      doc.body.appendChild(panel);
      banner = panel;
      renderSettingsButton();
    }

    async function setConsent(allow) {
      if (allow !== true && allow !== false) throw new TypeError("consent must be boolean");
      if (!allow) {
        enabled = false;
        consentState = "denied";
        queue = [];
        retryAttempt = 0;
        retryExhausted = false;
        nextRetryAt = 0;
        stopCollectors();
        if (!apiBase) return { stored: false, product_analytics: false };
        try {
          const result = await request("/api/v1/analytics/consent", "PUT", { product_analytics: false });
          return { stored: true, product_analytics: Boolean(result.consent && result.consent.product_analytics) };
        } catch (_) {
          return { stored: false, product_analytics: false };
        }
      }
      if (!apiBase || !clientInstanceId) {
        const error = new Error(!apiBase ? "analytics_api_not_configured" : "secure_random_unavailable");
        error.code = error.message;
        throw error;
      }
      const result = await request("/api/v1/analytics/consent", "PUT", { product_analytics: true });
      if (!result.consent || result.consent.product_analytics !== true) throw new Error("analytics_consent_not_confirmed");
      enabled = true;
      consentState = "accepted";
      startCollectors();
      if (currentRoute) trackPage(currentRoute, { initial: true });
      return result;
    }

    async function init() {
      if (initialized) return getState();
      initialized = true;
      if (!apiBase || !clientInstanceId) {
        consentState = "unconfigured";
        return getState();
      }
      renderSettingsButton();
      if (isDismissed()) {
        consentState = "dismissed";
        return getState();
      }
      try {
        const result = await request("/api/v1/analytics/consent", "GET");
        enabled = Boolean(result.consent && result.consent.product_analytics === true);
        consentState = enabled ? "accepted" : "consent-required";
        if (enabled) {
          startCollectors();
          trackPage(currentRoute, { initial: true });
        } else showConsentBanner(consentState);
      } catch (error) {
        consentState = error && error.status === 401 ? "login-required" : "error";
        showConsentBanner(consentState);
      }
      return getState();
    }
    function getState() {
      return {
        enabled, consentState, apiConfigured: Boolean(apiBase),
        queuedEvents: queue.length, currentPath, queueOverflowCount,
        retryExhausted, clientInstanceAvailable: Boolean(clientInstanceId)
      };
    }
    function destroy() {
      stopCollectors();
      queue = [];
      removeBanner();
      if (settingsButton && settingsButton.parentNode) settingsButton.parentNode.removeChild(settingsButton);
      settingsButton = null;
      enabled = false;
    }
    return {
      init, setConsent, trackPage, trackClick, trackFeature, trackScroll, trackActiveTime,
      trackSemanticEvent, trackTabView, trackTabChange, trackPanelView, trackFilterApply,
      trackSortChange, trackSearchSubmit, trackExportStart, trackExportComplete, trackStateView,
      resetScrollContainer, flush, getState, destroy
    };
  }
  return { createAnalyticsSdk, routePath, resolveApiBase, safeIdentifier, safeSemanticIdentifier, pageKeyForRoute };
});
