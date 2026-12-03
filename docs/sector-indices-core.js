(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) root.TloombergSectorIndexCore = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const VARIANTS = Object.freeze({
    sector_cap_price: "شاخص قیمت با وزن‌دهی ارزش بازار",
    sector_equal_price: "شاخص قیمت هم‌وزن",
    sector_cap_total_return: "شاخص بازده کل با وزن‌دهی ارزش بازار",
    sector_equal_total_return: "شاخص بازده کل هم‌وزن"
  });

  function resolveApiBase(configured, hostname, origin) {
    const raw = typeof configured === "string" ? configured.trim().replace(/\/+$/, "") : "";
    if (!raw) {
      return hostname && hostname.endsWith(".github.io") ? "" : (origin || "");
    }
    try {
      const parsed = new URL(raw, origin || "https://pages.invalid");
      const local = ["localhost", "127.0.0.1"].includes(parsed.hostname);
      if (parsed.username || parsed.password || parsed.search || parsed.hash) return "";
      if (parsed.origin !== origin && parsed.protocol !== "https:" && !local) return "";
      if (raw.startsWith("//")) return "";
      return raw;
    } catch (_) {
      return "";
    }
  }

  function buildListQuery(filters) {
    const input = filters || {};
    const query = new URLSearchParams();
    if (input.indexType && input.indexType !== "all") query.set("index_type", input.indexType);
    if (input.returnType) query.set("return_type", input.returnType);
    if (input.status) query.set("status", input.status);
    if (input.sortBy) query.set("sort_by", input.sortBy);
    if (input.sortOrder) query.set("sort_order", input.sortOrder);
    query.set("limit", String(Math.max(1, Math.min(500, Number(input.limit) || 100))));
    query.set("offset", String(Math.max(0, Number(input.offset) || 0)));
    return query.toString();
  }

  function buildCompareQuery(codes, options) {
    const unique = [...new Set((codes || []).map(x => String(x).trim()).filter(Boolean))];
    if (unique.length < 2 || unique.length > 20) {
      throw new RangeError("comparison requires between 2 and 20 unique sector codes");
    }
    const input = options || {};
    const query = new URLSearchParams();
    unique.forEach(code => query.append("sector_codes", code));
    query.set("index_type", input.indexType || "sector_cap_price");
    query.set("start_date", input.startDate || "");
    query.set("end_date", input.endDate || "");
    query.set("normalization", input.normalization || "base_100");
    query.set("interval", input.interval || "daily");
    return query.toString();
  }

  function chartPoints(rows) {
    return (rows || []).map(row => {
      const point = { time: row.date };
      if (row.quality_status === "valid" && row.value !== null &&
          row.value !== undefined && Number.isFinite(Number(row.value))) {
        point.value = Number(row.value);
      }
      return point;
    }).filter(point => typeof point.time === "string" && /^\d{4}-\d{2}-\d{2}$/.test(point.time));
  }

  function percentage(value, alreadyPercent) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return null;
    return Number(value) * (alreadyPercent ? 1 : 100);
  }

  return Object.freeze({ VARIANTS, resolveApiBase, buildListQuery, buildCompareQuery, chartPoints, percentage });
});
