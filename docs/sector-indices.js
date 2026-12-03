(() => {
  "use strict";
  const Core = window.TloombergSectorIndexCore;
  const $ = id => document.getElementById(id);
  const number = value => value === null || value === undefined || !Number.isFinite(Number(value))
    ? "—" : new Intl.NumberFormat("fa-IR", { maximumFractionDigits: 2 }).format(Number(value));
  const pct = (value, alreadyPercent) => {
    const result = Core.percentage(value, Boolean(alreadyPercent));
    return result === null ? "—" : new Intl.NumberFormat("fa-IR", {
      maximumFractionDigits: 2, signDisplay: "always"
    }).format(result) + "٪";
  };
  const API_CONFIGURED = document.querySelector('meta[name="tloomberg-api-base"]')?.content ||
    window.TLOOMBERG_API_BASE || "";
  const API_BASE = Core.resolveApiBase(API_CONFIGURED, location.hostname, location.origin);
  const state = {
    rows: [], total: 0, offset: 0, limit: 100, selected: null,
    selectedForCompare: new Map(), labels: new Map(), types: [],
    historyChart: null, historySeries: null, compareChart: null, compareSeries: []
  };
  const PALETTE = ["#4f8df7", "#20c997", "#d6a84f", "#e879a8", "#9b8afb",
    "#f08c46", "#5bc0be", "#a3a3a3", "#e56b6f", "#82aaff"];

  async function api(path) {
    if (!API_BASE) {
      const error = new Error("اتصال API برای این دامنه تنظیم نشده است. داشبورد را از دامنهٔ اصلی تلومبرگ باز کن.");
      error.status = 0;
      throw error;
    }
    const response = await fetch(API_BASE + path, {
      method: "GET", credentials: "include",
      headers: { Accept: "application/json" }, cache: "no-store"
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = body && body.error && body.error.message
        ? body.error.message : (body.detail || body.message || "خطای سرور " + response.status);
      const error = new Error(detail);
      error.status = response.status;
      error.code = body && body.error ? body.error.code : "";
      throw error;
    }
    return body;
  }

  function showError(message, status) {
    const box = $("error");
    box.replaceChildren();
    if (!message) { box.hidden = true; return; }
    const text = document.createElement("span");
    text.textContent = message;
    box.appendChild(text);
    if (status === 401) {
      const link = document.createElement("a");
      link.href = "./saas/";
      link.textContent = " ورود به حساب کاربری";
      link.className = "login-link";
      box.appendChild(link);
    }
    box.hidden = false;
  }

  function setStatus(label, kind) {
    $("api-status-label").textContent = label;
    $("api-status-dot").className = "dot" + (kind ? " " + kind : "");
  }

  function cell(row, value, className) {
    const td = document.createElement("td");
    td.textContent = value === null || value === undefined || value === "" ? "—" : String(value);
    if (className) td.className = className;
    row.appendChild(td);
    return td;
  }

  function labelFor(code) {
    return state.labels.get(String(code)) || ("گروه " + code);
  }

  function statusLabel(status) {
    const labels = {
      valid: "معتبر", invalid: "نامعتبر", stale: "قدیمی",
      not_calculated: "محاسبه نشده", missing: "مشاهده مفقود"
    };
    return labels[status] || status || "نامشخص";
  }

  function statusClass(status) {
    return status === "valid" ? "good" :
      (status === "invalid" || status === "stale" ? "bad" : "neutral");
  }

  async function loadGroupLabels() {
    try {
      const response = await fetch("./data/instrument_sectors.json", { headers: { Accept: "application/json" } });
      if (!response.ok) return;
      const data = await response.json();
      const instruments = data && data.instruments && typeof data.instruments === "object"
        ? Object.values(data.instruments) : [];
      instruments.forEach(item => {
        const code = String(item.cSecVal || "").trim();
        const label = String(item.lSecVal || "").trim();
        if (code && label && !state.labels.has(code)) state.labels.set(code, label);
      });
    } catch (_) {}
  }

  async function loadTypes() {
    const body = await api("/api/v1/sector-indices/types");
    state.types = Array.isArray(body.data) ? body.data : [];
    const select = $("index-type");
    select.replaceChildren();
    const all = document.createElement("option");
    all.value = "all";
    all.textContent = "همهٔ انواع شاخص";
    select.appendChild(all);
    state.types.forEach(item => {
      const option = document.createElement("option");
      option.value = item.identifier;
      option.textContent = Core.VARIANTS[item.identifier] || item.display_name || item.identifier;
      option.dataset.available = item.availability || (item.supported ? "available" : "not_calculated");
      select.appendChild(option);
    });
    if (state.types.some(item => item.identifier === "sector_cap_price")) select.value = "sector_cap_price";
    $("active-type").textContent = Core.VARIANTS[select.value] || "همهٔ انواع شاخص";
  }

  function listPath() {
    const query = Core.buildListQuery({
      indexType: $("index-type").value, returnType: $("return-type").value,
      status: $("status-filter").value, sortBy: $("sort-by").value,
      sortOrder: $("sort-order").value, limit: state.limit, offset: state.offset
    });
    return "/api/v1/sector-indices?" + query;
  }

  function renderList() {
    const body = $("indices-body");
    body.replaceChildren();
    const search = $("sector-search").value.trim().toLocaleLowerCase("fa");
    const visible = state.rows.filter(row =>
      !search || String(row.sector_code).toLocaleLowerCase("fa").includes(search) ||
      labelFor(row.sector_code).toLocaleLowerCase("fa").includes(search)
    );
    visible.forEach(row => {
      const tr = document.createElement("tr");
      tr.className = state.selected && state.selected.sector_code === row.sector_code ? "selected-row" : "";
      const pick = cell(tr, "");
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = state.selectedForCompare.has(row.sector_code);
      checkbox.setAttribute("aria-label", "انتخاب " + labelFor(row.sector_code) + " برای مقایسه");
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) state.selectedForCompare.set(row.sector_code, row);
        else state.selectedForCompare.delete(row.sector_code);
        renderCompareSelection();
      });
      pick.appendChild(checkbox);
      const sector = cell(tr, labelFor(row.sector_code));
      sector.className = "sector-cell";
      cell(tr, row.sector_code, "code");
      cell(tr, number(row.latest_value), "num");
      cell(tr, pct(row.daily_return, false), "num");
      cell(tr, pct(row.performance && row.performance.monthly, false), "num");
      cell(tr, number(row.constituent_count), "num");
      const st = cell(tr, statusLabel(row.validation_status));
      st.classList.add(statusClass(row.validation_status));
      tr.addEventListener("click", event => {
        if (event.target && event.target.tagName === "INPUT") return;
        selectSector(row);
      });
      body.appendChild(tr);
    });
    $("list-count").textContent = number(state.total) + " سری";
    $("page-label").textContent = number(Math.floor(state.offset / state.limit) + 1);
    $("previous-page").disabled = state.offset <= 0;
    $("next-page").disabled = state.offset + state.limit >= state.total;
    $("empty-list").hidden = visible.length > 0;
  }

  async function loadList() {
    $("indices-body").replaceChildren();
    $("list-loading").hidden = false;
    $("empty-list").hidden = true;
    try {
      const body = await api(listPath());
      state.rows = Array.isArray(body.data) ? body.data : (Array.isArray(body.indices) ? body.indices : []);
      state.total = Number(body.meta && body.meta.total || state.rows.length);
      state.rows.forEach(row => {
        if (state.selectedForCompare.has(row.sector_code)) state.selectedForCompare.set(row.sector_code, row);
      });
      renderList();
      $("list-error").hidden = true;
      $("data-status").textContent = state.rows.some(row => row.validation_status === "valid")
        ? "دارای داده معتبر" : "بدون سری معتبر در این صفحه";
      setStatus("اتصال برقرار است", "ok");
    } catch (error) {
      $("list-error").textContent = error.message;
      $("list-error").hidden = false;
      setStatus(error.status === 401 ? "ورود لازم است" : "خطا در دریافت داده", "bad");
      if (error.status === 401 || error.status === 403 || error.status === 503 || error.status === 0) {
        showError(error.message, error.status);
      }
    } finally {
      $("list-loading").hidden = true;
    }
  }

  function metric(label, value) {
    const box = document.createElement("div");
    box.className = "metric";
    const caption = document.createElement("span");
    caption.textContent = label;
    const strong = document.createElement("strong");
    strong.textContent = value;
    box.append(caption, strong);
    return box;
  }

  function destroyChart(name) {
    if (state[name]) { state[name].remove(); state[name] = null; }
  }

  function createChart(container, height) {
    if (!window.LightweightCharts || !container) return null;
    return window.LightweightCharts.createChart(container, {
      width: container.clientWidth || 700, height: height || 340,
      layout: { background: { color: "transparent" }, textColor: "#aab7ca", fontFamily: "Vazirmatn, Tahoma, sans-serif" },
      grid: { vertLines: { color: "rgba(120,140,170,.10)" }, horzLines: { color: "rgba(120,140,170,.10)" } },
      rightPriceScale: { borderColor: "rgba(120,140,170,.22)" },
      timeScale: { borderColor: "rgba(120,140,170,.22)", timeVisible: false },
      crosshair: { mode: 1 }, localization: { locale: "fa-IR" }
    });
  }

  function resizeCharts() {
    [["historyChart", "history-chart"], ["compareChart", "compare-chart"]].forEach(pair => {
      const chart = state[pair[0]], host = $(pair[1]);
      if (chart && host) chart.applyOptions({ width: host.clientWidth || 700 });
    });
    notifyHeight();
  }

  function renderHistory(rows) {
    const host = $("history-chart");
    destroyChart("historyChart");
    host.replaceChildren();
    if (!rows.length) { host.textContent = "برای این سری هنوز تاریخچه‌ای ذخیره نشده است."; return; }
    const chart = createChart(host, 330);
    if (!chart) { host.textContent = "کتابخانهٔ نمودار در دسترس نیست؛ داده‌ها در جدول زیر نمایش داده می‌شوند."; return; }
    state.historyChart = chart;
    const line = chart.addLineSeries({ color: "#4f8df7", lineWidth: 2, priceLineVisible: false, lastValueVisible: true });
    line.setData(Core.chartPoints(rows));
    chart.timeScale().fitContent();
    state.historySeries = line;
  }

  function renderHistoryTable(rows) {
    const body = $("history-body");
    body.replaceChildren();
    rows.slice(-12).reverse().forEach(row => {
      const tr = document.createElement("tr");
      cell(tr, row.date, "code");
      cell(tr, number(row.value), "num");
      cell(tr, pct(row.daily_return, false), "num");
      cell(tr, pct(row.cumulative_return, false), "num");
      cell(tr, number(row.constituent_count), "num");
      const status = cell(tr, statusLabel(row.quality_status));
      status.classList.add(statusClass(row.quality_status));
      body.appendChild(tr);
    });
  }

  async function loadHistory(row) {
    const query = new URLSearchParams({ index_type: row.index_type, limit: "5000" });
    if ($("history-start").value) query.set("start_date", $("history-start").value);
    if ($("history-end").value) query.set("end_date", $("history-end").value);
    $("history-loading").hidden = false;
    try {
      const body = await api("/api/v1/sector-indices/" + encodeURIComponent(row.sector_code) + "/history?" + query.toString());
      const rows = Array.isArray(body.data) ? body.data : (Array.isArray(body.history) ? body.history : []);
      renderHistory(rows);
      renderHistoryTable(rows);
      $("history-date-range").textContent = rows.length
        ? rows[0].date + " تا " + rows[rows.length - 1].date : "بدون مشاهده";
      $("history-error").hidden = true;
    } catch (error) {
      $("history-chart").textContent = error.message;
      $("history-body").replaceChildren();
      $("history-error").textContent = error.message;
      $("history-error").hidden = false;
    } finally {
      $("history-loading").hidden = true;
      notifyHeight();
    }
  }

  function renderDetail(data, row) {
    const indices = Array.isArray(data.indices) ? data.indices : [];
    const item = indices.find(x => x.index_type === row.index_type) || indices[0];
    $("detail-title").textContent = labelFor(row.sector_code) + " · " + row.sector_code;
    $("detail-type").textContent = Core.VARIANTS[row.index_type] || row.index_type;
    $("detail-metrics").replaceChildren();
    if (!item) {
      $("detail-metrics").appendChild(metric("وضعیت", "سری موجود نیست"));
      return;
    }
    const performance = item.performance || {};
    $("detail-metrics").append(
      metric("آخرین مقدار", number(item.latest_value)),
      metric("بازده روزانه", pct(item.daily_return, false)),
      metric("بازده ماهانه", pct(performance.monthly, false)),
      metric("بازده سالانه", pct(performance.yearly, false)),
      metric("تعداد ترکیب", number(item.constituent_count)),
      metric("پوشش داده", pct(item.data_completeness, false)),
      metric("تاریخ مبنا", item.base_date || "—"),
      metric("نسخه روش‌شناسی", item.methodology_version || "—")
    );
    $("detail-status").textContent = statusLabel(item.validation_status);
    $("detail-status").className = "pill " + statusClass(item.validation_status);
    $("detail-date").textContent = "آخرین روز معاملاتی: " + (item.trading_date || "—");
    $("history-start").value = "";
    $("history-end").value = "";
    loadHistory(row);
    loadConstituents(row, item.trading_date);
  }

  async function selectSector(row) {
    state.selected = row;
    renderList();
    $("detail-panel").hidden = false;
    $("detail-title").textContent = labelFor(row.sector_code) + " · " + row.sector_code;
    $("detail-metrics").replaceChildren();
    $("detail-loading").hidden = false;
    try {
      const body = await api("/api/v1/sector-indices/" + encodeURIComponent(row.sector_code));
      renderDetail(body.data || {}, row);
      $("detail-error").hidden = true;
    } catch (error) {
      $("detail-error").textContent = error.message;
      $("detail-error").hidden = false;
    } finally {
      $("detail-loading").hidden = true;
      notifyHeight();
    }
  }

  async function loadConstituents(row, tradingDate) {
    const query = new URLSearchParams({ index_type: row.index_type, include_weights: "true", limit: "200" });
    if (tradingDate) query.set("date", tradingDate);
    $("constituents-loading").hidden = false;
    try {
      const body = await api("/api/v1/sector-indices/" + encodeURIComponent(row.sector_code) +
        "/constituents?" + query.toString());
      const rows = Array.isArray(body.data) ? body.data : [];
      const table = $("constituents-body");
      table.replaceChildren();
      rows.forEach(item => {
        const tr = document.createElement("tr");
        cell(tr, item.ins_code, "code");
        cell(tr, item.symbol);
        cell(tr, item.instrument_name);
        cell(tr, item.membership_confidence);
        cell(tr, item.weight === null || item.weight === undefined ? "—" : pct(item.weight, false));
        cell(tr, item.valid_from, "code");
        const status = cell(tr, item.data_quality_status);
        status.classList.add(statusClass(item.data_quality_status));
        table.appendChild(tr);
      });
      $("constituents-empty").hidden = rows.length > 0;
      $("constituents-note").textContent = body.meta && body.meta.instrument_descriptive_fields === "not stored in Sector Index database"
        ? "اطلاعات توصیفی و قیمت بازار در دیتابیس مستقل شاخص ذخیره نشده‌اند؛ موارد موجود در API نمایش داده شده‌اند."
        : "";
    } catch (error) {
      $("constituents-error").textContent = error.message;
      $("constituents-error").hidden = false;
    } finally {
      $("constituents-loading").hidden = true;
      notifyHeight();
    }
  }

  function renderCompareSelection() {
    const host = $("compare-selection");
    host.replaceChildren();
    state.selectedForCompare.forEach((row, code) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "chip";
      chip.textContent = labelFor(code) + " ×";
      chip.title = "حذف از مقایسه";
      chip.addEventListener("click", () => {
        state.selectedForCompare.delete(code);
        renderCompareSelection();
        renderList();
      });
      host.appendChild(chip);
    });
    $("compare-count").textContent = number(state.selectedForCompare.size) + " گروه انتخاب‌شده";
  }

  function renderComparison(data, records) {
    const host = $("compare-chart");
    destroyChart("compareChart");
    host.replaceChildren();
    state.compareSeries = [];
    const chart = createChart(host, 360);
    if (!chart) { host.textContent = "کتابخانهٔ نمودار در دسترس نیست."; return; }
    state.compareChart = chart;
    const seriesMap = data.series || {};
    let count = 0;
    records.forEach((record, index) => {
      const item = seriesMap[record.index_id];
      if (!item || !Array.isArray(item.observations)) return;
      const line = chart.addLineSeries({
        color: PALETTE[index % PALETTE.length], lineWidth: 2,
        title: labelFor(record.sector_code), priceLineVisible: false
      });
      const points = item.observations.map(point => {
        if (point.value === null || point.value === undefined ||
            point.quality_status !== "valid" || !Number.isFinite(Number(point.value))) {
          return { time: point.date };
        }
        return { time: point.date, value: Number(point.value) };
      });
      line.setData(points);
      state.compareSeries.push(line);
      count += 1;
    });
    chart.timeScale().fitContent();
    $("compare-chart-note").textContent = count
      ? "مبنای محاسبه: اولین تاریخ معتبر مشترک. داده‌های مفقود به‌صورت گسست در نمودار باقی می‌مانند."
      : "برای گروه‌های انتخاب‌شده دادهٔ مشترک قابل نمایش وجود ندارد.";
  }

  async function runComparison() {
    const codes = [...state.selectedForCompare.keys()];
    if (codes.length < 2) { showError("برای مقایسه، حداقل دو گروه را از جدول انتخاب کن."); return; }
    const startDate = $("compare-start").value, endDate = $("compare-end").value;
    if (!startDate || !endDate) { showError("تاریخ شروع و پایان مقایسه را مشخص کن."); return; }
    if (startDate > endDate) { showError("تاریخ شروع نباید بعد از تاریخ پایان باشد."); return; }
    $("compare-loading").hidden = false;
    $("compare-error").hidden = true;
    try {
      const compareType = $("compare-type").value;
      const definitionsQuery = new URLSearchParams({ index_type: compareType, limit: "500", offset: "0" });
      const definitionsBody = await api("/api/v1/sector-indices?" + definitionsQuery.toString());
      const byCode = new Map((definitionsBody.data || []).map(row => [row.sector_code, row]));
      const records = codes.map(code => byCode.get(code)).filter(Boolean);
      if (records.length !== codes.length) {
        throw new Error("برای یک یا چند گروه، سری انتخاب‌شده از نوع شاخص مقایسه موجود نیست.");
      }
      const query = Core.buildCompareQuery(codes, {
        indexType: compareType, startDate, endDate,
        normalization: $("normalization").value, interval: $("compare-interval").value
      });
      const body = await api("/api/v1/sector-indices/compare?" + query);
      renderComparison(body.data || {}, records);
      showError("");
    } catch (error) {
      $("compare-error").textContent = error.message;
      $("compare-error").hidden = false;
    } finally {
      $("compare-loading").hidden = true;
      notifyHeight();
    }
  }

  async function loadRankings() {
    const query = new URLSearchParams({
      index_type: $("ranking-type").value, period: $("ranking-period").value,
      sort_order: $("ranking-order").value, limit: "100"
    });
    if ($("minimum-completeness").value !== "") query.set("minimum_completeness", $("minimum-completeness").value);
    $("ranking-loading").hidden = false;
    $("rankings-error").hidden = true;
    try {
      const body = await api("/api/v1/sector-indices/rankings?" + query.toString());
      const rows = Array.isArray(body.data) ? body.data : [];
      const table = $("rankings-body");
      table.replaceChildren();
      rows.forEach(row => {
        const tr = document.createElement("tr");
        cell(tr, row.rank, "num");
        cell(tr, labelFor(row.sector_code));
        cell(tr, row.sector_code, "code");
        cell(tr, pct(row.period_return, false), "num");
        cell(tr, number(row.constituent_count), "num");
        cell(tr, pct(row.data_completeness, false), "num");
        const status = cell(tr, statusLabel(row.validation_status));
        status.classList.add(statusClass(row.validation_status));
        tr.addEventListener("click", () => {
          const selected = state.rows.find(x => x.sector_code === row.sector_code);
          if (selected) selectSector(selected);
        });
        table.appendChild(tr);
      });
      $("rankings-empty").hidden = rows.length > 0;
    } catch (error) {
      $("rankings-error").textContent = error.message;
      $("rankings-error").hidden = false;
    } finally {
      $("ranking-loading").hidden = true;
      notifyHeight();
    }
  }

  function notifyHeight() {
    if (window.parent === window) return;
    try {
      window.parent.postMessage({
        type: "tloomberg:embedded-height",
        height: document.documentElement.scrollHeight
      }, location.origin);
    } catch (_) {}
  }

  async function refreshAll() {
    showError("");
    setStatus("در حال اتصال", "");
    try {
      await loadTypes();
      await Promise.all([loadList(), loadRankings()]);
      renderCompareSelection();
    } catch (error) {
      setStatus(error.status === 401 ? "ورود لازم است" : "اتصال ناموفق", "bad");
      showError(error.message, error.status);
    }
    notifyHeight();
  }

  $("apply-filters").addEventListener("click", () => {
    state.offset = 0;
    $("active-type").textContent = Core.VARIANTS[$("index-type").value] || "همهٔ انواع شاخص";
    loadList();
  });
  $("sector-search").addEventListener("input", renderList);
  $("previous-page").addEventListener("click", () => {
    state.offset = Math.max(0, state.offset - state.limit);
    loadList();
  });
  $("next-page").addEventListener("click", () => {
    if (state.offset + state.limit < state.total) { state.offset += state.limit; loadList(); }
  });
  $("refresh").addEventListener("click", refreshAll);
  $("run-compare").addEventListener("click", runComparison);
  $("load-history").addEventListener("click", () => state.selected && loadHistory(state.selected));
  $("ranking-refresh").addEventListener("click", loadRankings);
  $("ranking-type").addEventListener("change", loadRankings);
  $("ranking-period").addEventListener("change", loadRankings);
  $("ranking-order").addEventListener("change", loadRankings);
  $("minimum-completeness").addEventListener("change", loadRankings);
  window.addEventListener("resize", resizeCharts);
  if (window.ResizeObserver) {
    const observer = new ResizeObserver(resizeCharts);
    observer.observe($("history-chart"));
    observer.observe($("compare-chart"));
  }

  (async () => {
    await loadGroupLabels();
    if (!API_BASE) {
      setStatus("API تنظیم نشده", "bad");
      showError("این صفحه از GitHub Pages به‌صورت ایستا قابل مشاهده است؛ برای دریافت داده باید از دامنهٔ اصلی تلومبرگ و API هم‌مبدأ استفاده شود.");
      return;
    }
    const now = new Date();
    const end = now.toISOString().slice(0, 10);
    const startDate = new Date(now);
    startDate.setUTCFullYear(startDate.getUTCFullYear() - 3);
    $("compare-start").value = startDate.toISOString().slice(0, 10);
    $("compare-end").value = end;
    await refreshAll();
  })();
})();
