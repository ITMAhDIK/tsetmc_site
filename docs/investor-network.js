(() => {
  "use strict";
  const Core = window.TloombergInvestorNetwork;
  const $ = (id) => document.getElementById(id);
  const number = (value) => new Intl.NumberFormat("fa-IR").format(Number(value || 0));
  const money = (value) => value === null || value === undefined || !Number.isFinite(Number(value))
    ? "نامشخص" : new Intl.NumberFormat("fa-IR", { maximumFractionDigits: 0 }).format(Number(value)) + " ریال";
  const escText = (value) => String(value ?? "");
  const configured = (document.querySelector('meta[name="tloomberg-network-api-base"]')?.content ||
    document.querySelector('meta[name="tloomberg-api-base"]')?.content ||
    window.TLOOMBERG_NETWORK_API_BASE || window.TLOOMBERG_API_BASE || "").trim().replace(/\/+$/, "");
  const localFallback = ["localhost", "127.0.0.1"].includes(location.hostname) ? "http://127.0.0.1:8000" : "";
  const configuredUrl = configured ? new URL(configured, location.origin) : null;
  const configuredIsLocal = configuredUrl && ["localhost", "127.0.0.1"].includes(configuredUrl.hostname);
  const configuredIsSafe = !configuredUrl || configuredUrl.origin === location.origin ||
    configuredUrl.protocol === "https:" || configuredIsLocal;
  const API_BASE = configuredIsSafe ? (configured || localFallback) : "";
  const state = { graph: null, cy: null, visible: null, selected: null, loadMs: 0, searchTimer: null, filterTimer: null, instrumentRegistry: null };

  async function api(path) {
    if (!API_BASE) {
      throw new Error("آدرس API سرویس Investor Network برای این دامنه تنظیم نشده است؛ صفحهٔ گراف منتشر شده اما برای دریافت داده به آدرس HTTPS سرویس نیاز دارد.");
    }
    const response = await fetch(API_BASE + path, { headers: { Accept: "application/json" } });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || ("خطای سرور " + response.status));
    return body;
  }

  function showError(message) {
    $("error").textContent = message || "";
    $("error").hidden = !message;
  }

  function setStatus(label, kind) {
    const host = $("api-status");
    host.querySelector("span").textContent = label;
    host.querySelector(".dot").className = "dot" + (kind ? " " + kind : "");
  }

  async function loadInstrumentRegistry() {
    if (state.instrumentRegistry) return state.instrumentRegistry;
    const response = await fetch("./data/instrument_sectors.json", { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error("فهرست نمادها و گروه‌ها بارگذاری نشد (" + response.status + ")");
    const payload = await response.json();
    if (!payload || !payload.instruments || typeof payload.instruments !== "object") {
      throw new Error("ساختار فهرست نمادها و گروه‌ها معتبر نیست.");
    }
    state.instrumentRegistry = payload.instruments;
    return state.instrumentRegistry;
  }

  function populateFilters(graph) {
    const options = Core.buildFilterOptions(state.instrumentRegistry || {});
    const fill = (id, entries, firstLabel) => {
      const select = $(id);
      const previous = select.value;
      select.replaceChildren();
      const first = document.createElement("option");
      first.value = ""; first.textContent = firstLabel; select.appendChild(first);
      entries.forEach((entry) => {
        const option = document.createElement("option");
        option.value = entry.value;
        option.textContent = entry.label;
        select.appendChild(option);
      });
      if ([...select.options].some(option => option.value === previous)) select.value = previous;
    };
    fill("tier-filter", options.tiers, "همه طبقات");
    fill("sector-filter", options.groups, "همه گروه‌ها");
    fill("company-filter", options.companies, "همه شرکت‌ها / نمادها");
    const unavailable = graph.graph_type === "event_affinity";
    $("sector-filter").disabled = unavailable;
    $("company-filter").disabled = unavailable;
    // Capital tier is a node attribute and remains available for both graph types.
    $("tier-filter").disabled = false;
    $("large-only").disabled = false;
    if (unavailable) {
      $("sector-filter").value = "";
      $("company-filter").value = "";
    }
  }

  function currentFilters(selectedInvestor) {
    return {
      minScore: Number($("min-score").value),
      tier: $("tier-filter").value,
      sector: $("sector-filter").value,
      company: $("company-filter").value,
      fromDate: $("from-date").value,
      toDate: $("to-date").value,
      largeOnly: $("large-only").checked,
      selectedInvestor: selectedInvestor || ""
    };
  }

  function initCy() {
    $("graph").replaceChildren();
    if (typeof window.cytoscape !== "function") {
      $("graph").innerHTML = '<div class="empty">کتابخانه Cytoscape.js بارگذاری نشد. اتصال CDN را بررسی کن.</div>';
      showError("Cytoscape.js is unavailable");
      setStatus("کتابخانه گراف در دسترس نیست", "bad");
      return;
    }
    const hover = document.createElement("div");
    hover.className = "hover-card";
    hover.style.cssText = "position:absolute;display:none;z-index:5;pointer-events:none;max-width:260px;padding:8px 10px;border:1px solid #405675;border-radius:8px;background:#101b2c;color:#edf4ff;font:11px Vazirmatn,Tahoma,sans-serif;box-shadow:0 8px 24px #0008";
    $("graph").style.position = "relative";
    $("graph").appendChild(hover);
    state.cy = window.cytoscape({
      container: $("graph"),
      elements: [],
      minZoom: 0.08,
      maxZoom: 3.2,
      wheelSensitivity: 0.18,
      pixelRatio: "auto",
      style: [
        { selector: "node", style: {
          "background-color": "data(color)", "width": "data(size)", "height": "data(size)",
          "label": "data(label)", "color": "#eaf0fa", "font-family": "Vazirmatn, Tahoma, sans-serif",
          "font-size": 9, "text-wrap": "wrap", "text-max-width": 100,
          "text-valign": "bottom", "text-margin-y": 5, "text-outline-color": "#0b1422",
          "text-outline-width": 2, "border-width": 1, "border-color": "#b7c8e3",
          "overlay-opacity": 0
        }},
        { selector: "node:parent", style: {
          "background-color": "#5a7aa8", "background-opacity": 0.08,
          "border-color": "#526b8c", "border-width": 1, "border-style": "dashed",
          "shape": "round-rectangle", "padding": "20px", "label": "data(label)",
          "font-size": 10, "color": "#9eb2d0", "text-valign": "top",
          "text-halign": "center", "text-wrap": "none"
        }},
        { selector: "edge", style: {
          "width": "data(width)", "line-color": "mapData(score, 0, 100, #45556f, #20c997)",
          "line-opacity": 0.62, "curve-style": "bezier", "target-arrow-shape": "none",
          "overlay-opacity": 0
        }},
        { selector: "node:selected", style: {
          "border-color": "#ffffff", "border-width": 3, "overlay-opacity": 0.08,
          "overlay-color": "#6095ff"
        }},
        { selector: "edge:selected", style: { "line-color": "#ffffff", "line-opacity": 1 } }
      ],
      layout: { name: "grid", animate: false, fit: true, padding: 25 }
    });
    state.cy.on("tap", "node", (event) => {
      const node = event.target;
      if (node.isParent()) return;
      selectInvestor(node.id());
    });
    state.cy.on("mouseover", "node", (event) => {
      const node = event.target;
      if (node.isParent()) return;
      const pos = event.renderedPosition || node.renderedPosition();
      const data = node.data();
      hover.textContent = (data.label || data.id) + " · " + data.tierLabel + " · " + money(data.capitalValue);
      hover.style.display = "block";
      hover.style.left = Math.min(Math.max(8, pos.x + 14), $("graph").clientWidth - 275) + "px";
      hover.style.top = Math.min(Math.max(8, pos.y + 14), $("graph").clientHeight - 55) + "px";
    });
    state.cy.on("mouseout", "node", () => { hover.style.display = "none"; });
    state.cy.on("tap", (event) => {
      if (event.target === state.cy) { state.cy.elements().unselect(); hover.style.display = "none"; }
    });
  }

  function renderGraph(selectedInvestor) {
    if (!state.graph || !state.cy) return;
    const filters = currentFilters(selectedInvestor || state.selected);
    const filtered = Core.filterGraph(state.graph, filters);
    state.visible = filtered;
    const elements = Core.buildElements(filtered, { showCommunities: $("show-communities").checked });
    state.cy.elements().remove();
    if (elements.length) state.cy.add(elements);
    const layout = Core.layoutForSize(filtered.nodes.length);
    $("layout-meta").textContent = filtered.nodes.length > 450 ? "Cytoscape · چیدمان سریع" : "Cytoscape · چیدمان نیرو-محور";
    if (filtered.nodes.length) {
      state.cy.layout(layout).run();
      if (selectedInvestor) {
        const selected = state.cy.getElementById(selectedInvestor);
        if (selected.length) {
          selected.select();
          state.cy.animate({ center: { eles: selected }, zoom: Math.max(state.cy.zoom(), 1.1) }, { duration: 250 });
        }
      }
    } else {
      $("graph-meta").textContent = "با فیلترهای فعلی گره یا ارتباطی پیدا نشد.";
    }
    const communities = new Set(filtered.nodes.map((node) => node.community_id).filter(Boolean));
    $("stat-nodes").textContent = number(filtered.nodes.length);
    $("stat-edges").textContent = number(filtered.edges.length);
    $("stat-communities").textContent = number(communities.size);
    $("graph-meta").textContent = number(filtered.nodes.length) + " گره · " + number(filtered.edges.length) + " یال · حداقل امتیاز " + number(filters.minScore);
    $("min-score-value").textContent = number(filters.minScore);
  }

  function createMetric(label, value) {
    const box = document.createElement("div"); box.className = "metric";
    const caption = document.createElement("span"); caption.textContent = label;
    const strong = document.createElement("strong"); strong.textContent = value;
    box.append(caption, strong); return box;
  }

  async function loadInvestor(key) {
    const match = String(key || "").trim().match(/^(share_id|holder_id):(\d+)$/);
    if (!match) { showError("شناسه باید از نوع پایدار share_id یا holder_id باشد."); return; }
    showError("");
    $("profile").innerHTML = '<div class="empty">در حال دریافت اطلاعات سرمایه‌گذار…</div>';
    $("connections").replaceChildren();
    const graphType = $("graph-type").value;
    const base = "/api/v1/network/investors/" + encodeURIComponent(match[1] + ":" + match[2]);
    try {
      const [profile, neighbors] = await Promise.all([
        api(base + "?graph_type=" + encodeURIComponent(graphType)),
        api(base + "/connections?graph_type=" + encodeURIComponent(graphType) +
          "&min_score=" + encodeURIComponent($("min-score").value) + "&limit=30")
      ]);
      state.selected = profile.investor.investor_key;
      renderGraph(state.selected);
      const investor = profile.investor;
      const panel = document.createElement("div");
      const name = document.createElement("div"); name.className = "profile-name";
      name.textContent = investor.display_name || "سرمایه‌گذار بدون نام";
      const id = document.createElement("div"); id.className = "profile-id"; id.textContent = investor.investor_key;
      const grid = document.createElement("div"); grid.className = "profile-grid";
      grid.append(
        createMetric("طبقه سرمایه", investor.capital_tier_label_fa || investor.capital_tier_code || "نامشخص"),
        createMetric("ارزش مرجع قابل مشاهده", money(investor.capital_reference_value_rial)),
        createMetric("شرکت‌های مشاهده‌شده", number(investor.observed_company_count)),
        createMetric("روزهای مشاهده", number(investor.observed_date_count)),
        createMetric("اطمینان میانگین هویت", number((Number(investor.identity_confidence_mean || 0) * 100).toFixed(1)) + "٪"),
        createMetric("شناسه خوشه", investor.community_id || "بدون خوشه")
      );
      panel.append(name, id, grid);
      $("profile").replaceChildren(panel);

      const host = $("connections");
      const heading = document.createElement("div"); heading.className = "panel-hint";
      heading.textContent = "همسایه‌ها · " + number(neighbors.connections.length) + " ارتباط برتر";
      host.appendChild(heading);
      if (!neighbors.connections.length) {
        const empty = document.createElement("div"); empty.className = "empty";
        empty.textContent = "برای این سرمایه‌گذار ارتباطی با حداقل قدرت انتخاب‌شده وجود ندارد.";
        host.appendChild(empty);
      }
      neighbors.connections.forEach((item) => {
        const article = document.createElement("article"); article.className = "connection";
        const head = document.createElement("div"); head.className = "connection-head";
        const button = document.createElement("button"); button.type = "button";
        button.textContent = item.investor.display_name || item.investor.investor_key;
        button.addEventListener("click", () => selectInvestor(item.investor.investor_key));
        const score = document.createElement("span"); score.className = "score";
        score.textContent = Number(item.connection.score).toFixed(1);
        head.append(button, score);
        const idText = document.createElement("div"); idText.className = "profile-id";
        idText.textContent = item.investor.investor_key;
        const meter = document.createElement("div"); meter.className = "meter";
        const fill = document.createElement("i"); fill.style.width = Math.max(0, Math.min(100, Number(item.connection.score))) + "%";
        meter.appendChild(fill);
        const evidence = document.createElement("div"); evidence.className = "panel-hint";
        evidence.textContent = number(item.connection.common_company_count) + " شرکت مشترک · " +
          number(item.connection.shared_observation_dates) + " تاریخ مشترک · " +
          number((item.connection.evidence || []).length) + " سند شواهد";
        article.append(head, idText, meter, evidence); host.appendChild(article);
      });
      const query = new URL(location.href); query.searchParams.set("investor", investor.investor_key);
      history.replaceState(null, "", query);
    } catch (error) {
      $("profile").innerHTML = '<div class="empty">اطلاعات سرمایه‌گذار در گراف انتخاب‌شده پیدا نشد.</div>';
      showError(error.message);
    }
  }

  function selectInvestor(key) {
    state.selected = key;
    loadInvestor(key);
  }

  function searchInvestors() {
    const query = $("investor-search").value.trim().toLocaleLowerCase();
    const host = $("suggestions");
    host.replaceChildren();
    if (!query || !state.graph) { host.hidden = true; return; }
    const matches = state.graph.nodes.filter((node) =>
      String(node.investor_key).toLocaleLowerCase().includes(query) ||
      String(node.display_name || "").toLocaleLowerCase().includes(query)).slice(0, 12);
    if (!matches.length) {
      const exactId = query.match(/^(share_id|holder_id):(\d+)$/);
      if (exactId) { host.hidden = true; loadInvestor(query); return; }
      host.hidden = true; return;
    }
    matches.forEach((node) => {
      const button = document.createElement("button"); button.type = "button"; button.className = "suggestion";
      button.textContent = (node.display_name || "بدون نام") + " · " + node.investor_key;
      button.addEventListener("click", () => {
        $("investor-search").value = node.investor_key;
        host.hidden = true; selectInvestor(node.investor_key);
      });
      host.appendChild(button);
    });
    host.hidden = false;
  }

  function applyFilters() {
    const from = $("from-date").value, to = $("to-date").value;
    if (from && to && from > to) { showError("تاریخ شروع نباید بعد از تاریخ پایان باشد."); return; }
    showError("");
    renderGraph(state.selected);
  }

  async function loadGraph() {
    const started = performance.now();
    showError("");
    setStatus("در حال اتصال به API", "");
    $("graph-meta").textContent = "در حال دریافت نسخه فعال گراف…";
    try {
      await loadInstrumentRegistry();
      populateFilters({ graph_type: $("graph-type").value });
    } catch (registryError) {
      console.warn("Investor Network instrument registry unavailable:", registryError);
    }
    try {
      const ready = await api("/readyz");
      const graphType = $("graph-type").value;
      const limit = $("edge-limit").value;
      const graph = await api("/api/v1/network/graph?graph_type=" + encodeURIComponent(graphType) +
        "&min_score=0&limit=" + encodeURIComponent(limit));
      state.graph = graph;
      state.selected = null;
      state.loadMs = Math.round(performance.now() - started);
      $("stat-load").textContent = number(state.loadMs) + " ms";
      populateFilters(graph);
      const qualityWarnings = Array.isArray(graph.metadata?.data_quality_warnings)
        ? graph.metadata.data_quality_warnings.filter(Boolean) : [];
      if (graph.truncated) {
        qualityWarnings.unshift("تعداد یال‌ها به سقف " + number(limit) +
          " رسید؛ برای مشاهده بخش بیشتری از شبکه، سقف یال‌ها را افزایش بده یا حداقل قدرت شواهد را بالاتر ببر.");
      }
      $("data-warning").textContent = qualityWarnings.join(" · ");
      $("data-warning").hidden = qualityWarnings.length === 0;
      setStatus("سرویس آماده · " + (ready.service_version || "Investor Network"), "ok");
      renderGraph();
      const initial = new URLSearchParams(location.search).get("investor");
      if (initial) {
        $("investor-search").value = initial;
        await loadInvestor(initial);
      } else {
        $("profile").innerHTML = '<div class="empty">روی هر گره کلیک کن تا مشخصات و همسایه‌های آن نمایش داده شوند.</div>';
        $("connections").replaceChildren();
      }
    } catch (error) {
      setStatus("اتصال ناموفق", "bad");
      $("graph").innerHTML = '<div class="empty">گراف در دسترس نیست.</div>';
      const hint = API_BASE ? "" : " اگر صفحه روی GitHub Pages باز شده، مقدار meta با نام tloomberg-network-api-base را به آدرس HTTPS سرویس تنظیم کن.";
      showError(error.message + hint);
    }
  }

  function resetFilters() {
    $("tier-filter").value = "";
    $("sector-filter").value = "";
    $("company-filter").value = "";
    $("from-date").value = "";
    $("to-date").value = "";
    $("min-score").value = "20";
    $("large-only").checked = false;
    $("show-communities").checked = true;
    applyFilters();
  }

  function init() {
    if (!Core) { showError("هسته گراف بارگذاری نشد."); return; }
    initCy();
    if (!state.cy) return;
    $("apply-filters").addEventListener("click", applyFilters);
    $("reset-filters").addEventListener("click", resetFilters);
    $("reload-graph").addEventListener("click", loadGraph);
    $("graph-type").addEventListener("change", loadGraph);
    $("edge-limit").addEventListener("change", loadGraph);
    $("min-score").addEventListener("input", () => {
      $("min-score-value").textContent = number($("min-score").value);
      clearTimeout(state.filterTimer);
      state.filterTimer = setTimeout(applyFilters, 90);
    });
    ["tier-filter", "sector-filter", "company-filter", "from-date", "to-date", "large-only", "show-communities"]
      .forEach((id) => $(id).addEventListener("change", applyFilters));
    $("search-investor").addEventListener("click", searchInvestors);
    $("investor-search").addEventListener("input", () => {
      clearTimeout(state.searchTimer);
      state.searchTimer = setTimeout(searchInvestors, 160);
    });
    $("investor-search").addEventListener("keydown", (event) => {
      if (event.key === "Enter") searchInvestors();
      if (event.key === "Escape") $("suggestions").hidden = true;
    });
    loadGraph();
  }

  init();
})();
