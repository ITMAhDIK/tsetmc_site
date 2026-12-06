(() => {
  const h = React.createElement;
  const { useState, useEffect, useMemo, useRef } = React;
  const DATA_URL = "https://raw.githubusercontent.com/ITMAhDIK/tsetmc-affinity-test-data/analysis/investor-network-47-workbooks/output/investor_network_47_data.json";
  const fa = (v) => new Intl.NumberFormat("fa-IR", { maximumFractionDigits: 2 }).format(Number(v || 0));
  const pct = (v) => v == null ? "—" : fa(v) + "٪";
  const money = (v) => v == null ? "—" : (Math.abs(v) >= 1e12 ? fa(v / 1e12) + " همت" : Math.abs(v) >= 1e9 ? fa(v / 1e9) + " میلیارد ریال" : fa(v) + " ریال");
  const labelStatus = (s) => ({
    open_over_1pct: "موقعیت باز · بالای ۱٪",
    below_threshold: "زیر آستانه ۱٪",
    zero: "آخرین مشاهده با مقدار صفر",
    not_disclosed: "در تاریخ آخر افشا نشده",
    stale_or_not_latest: "آخرین مشاهده قدیمی‌تر از آخرین تاریخ نماد",
    uncertain: "وضعیت نامشخص"
  }[s] || s);
  const positionValue = (p) => p.latest_market_value || (p.latest_shares && p.latest_price ? p.latest_shares * p.latest_price : 0);

  function MiniPositionChart({ position }) {
    const [metric, setMetric] = useState("market_value");
    const rows = (position?.series || []).filter(x => x[metric] != null && Number.isFinite(Number(x[metric])));
    if (!rows.length) return h("div", { className: "inw-empty" }, "برای این موقعیت دادهٔ ارزش/تعداد معتبر ثبت نشده است.");
    const vals = rows.map(x => Number(x[metric]));
    const min = Math.min(...vals), max = Math.max(...vals), span = max - min || 1;
    const points = vals.map((v, i) => {
      const x = rows.length < 2 ? 50 : 8 + i * 84 / (rows.length - 1);
      const y = 88 - ((v - min) / span) * 76;
      return x.toFixed(2) + "," + y.toFixed(2);
    }).join(" ");
    return h("section", { className: "inw-chart-card" },
      h("div", { className: "inw-row inw-between" },
        h("strong", null, "روند تاریخی " + position.symbol),
        h("div", { className: "inw-toggle" },
          h("button", { className: metric === "market_value" ? "active" : "", onClick: () => setMetric("market_value") }, "ارزش"),
          h("button", { className: metric === "shares" ? "active" : "", onClick: () => setMetric("shares") }, "تعداد سهام")
        )
      ),
      h("svg", { viewBox: "0 0 100 100", preserveAspectRatio: "none", className: "inw-line-chart", role: "img", "aria-label": "نمودار تغییرات موقعیت در طول زمان" },
        h("line", { x1: 8, y1: 88, x2: 92, y2: 88, className: "inw-chart-axis" }),
        h("polyline", { points, className: "inw-chart-line", fill: "none" })
      ),
      h("div", { className: "inw-row inw-between inw-muted" },
        h("span", null, rows[0].date),
        h("span", null, rows[rows.length - 1].date)
      ),
      h("div", { className: "inw-chart-summary" },
        h("span", null, "آخرین مقدار: " + fa(vals[vals.length - 1])),
        h("span", null, "کمینه: " + fa(min)),
        h("span", null, "بیشینه: " + fa(max))
      )
    );
  }

  function InvestorNetworkPage() {
    const [data, setData] = useState(null);
    const [loadError, setLoadError] = useState("");
    const [query, setQuery] = useState("");
    const [selectedId, setSelectedId] = useState("");
    const [sector, setSector] = useState("");
    const [showAll, setShowAll] = useState(false);
    const [spacing, setSpacing] = useState(220);
    const [selectedPosition, setSelectedPosition] = useState(null);
    const [view, setView] = useState("market");
    const [searchResults, setSearchResults] = useState([]);
    const graphRef = useRef(null);
    const networkRef = useRef(null);

    useEffect(() => {
      let alive = true;
      fetch(DATA_URL + "?v=1").then(r => {
        if (!r.ok) throw new Error("فایل دادهٔ ۴۷ نماد در دسترس نیست (" + r.status + ")");
        return r.json();
      }).then(d => { if (alive) setData(d); })
        .catch(e => { if (alive) setLoadError(e.message); });
      return () => { alive = false; };
    }, []);

    useEffect(() => {
      if (!data || !query.trim()) { setSearchResults([]); return; }
      const q = query.trim().replace(/^share_id:/i, "");
      setSearchResults(Object.keys(data.investors).filter(id => id.includes(q)).slice(0, 12));
    }, [query, data]);

    useEffect(() => {
      if (!data || !graphRef.current) return;
      let active = true;
      const draw = () => {
        if (!active || !window.vis || !window.vis.Network) return;
        const allIds = Object.keys(data.investors);
        let ids = allIds;
        let edges = data.edges;
        let nodes = [];
        if (selectedId && data.investors[selectedId]) {
          const linked = new Set([selectedId, ...(data.investors[selectedId].network || [])]);
          ids = Array.from(linked);
          edges = data.edges.filter(e => linked.has(e.from) && linked.has(e.to));
          nodes = ids.map(id => ({
            id, label: id, title: "شناسه سهام‌دار: " + id,
            value: 8 + (data.investors[id].network || []).length,
            color: id === selectedId ? { background: "#f5b942", border: "#ffe0a0" } : { background: "#3776c7", border: "#8bbcff" },
            font: { color: "#f4f7ff", size: 15 }
          }));
        } else if (view === "sector" && sector) {
          const group = data.sectors.find(s => s.id === sector);
          ids = group ? group.investor_ids : [];
          const allowed = new Set(ids);
          edges = data.edges.filter(e => allowed.has(e.from) && allowed.has(e.to));
          nodes = ids.map(id => ({
            id, label: id, title: "شناسه سهام‌دار: " + id,
            value: 8 + (data.investors[id].network || []).length,
            color: { background: "#3776c7", border: "#8bbcff" },
            font: { color: "#f4f7ff", size: 13 }
          }));
        } else if (showAll) {
          nodes = allIds.map(id => ({
            id, label: "", title: "",
            value: 6 + (data.investors[id].network || []).length,
            color: { background: "#3978bb", border: "#6d9fd4" },
            font: { color: "rgba(0,0,0,0)", size: 1 }
          }));
        } else {
          const groups = data.sectors;
          nodes = groups.map((s, i) => ({
            id: "sector:" + s.id, label: s.label, title: "",
            value: 15 + Math.sqrt(s.investor_count) * 2,
            color: { background: "#274c77", border: "#7ca7d8" },
            font: { color: "#eaf2ff", size: 15 }
          }));
          const seen = new Set();
          const groupEdges = [];
          data.edges.forEach(e => {
            const a = data.investors[e.from]?.sectors?.[0]?.sector;
            const b = data.investors[e.to]?.sectors?.[0]?.sector;
            if (!a || !b || a === b) return;
            const key = [a,b].sort().join("|");
            if (seen.has(key)) return;
            seen.add(key);
            groupEdges.push({ from: "sector:" + a, to: "sector:" + b, value: 1 + e.shared_instruments, title: "" });
          });
          edges = groupEdges;
          ids = [];
        }
        const graphEdges = edges.map((e, i) => ({
          id: "e" + i, from: e.from, to: e.to,
          width: selectedId ? 1 + Math.min(7, e.shared_instruments || 1) : 1,
          color: { color: e.type === "leader" ? "#e5aa42" : "#547da8", opacity: 0.72 },
          dashes: e.type === "leader",
          title: selectedId ? (e.shared_instruments + " نماد مشترک · " + e.shared_dates + " تاریخ مشترک") : ""
        }));
        if (networkRef.current) networkRef.current.destroy();
        networkRef.current = new window.vis.Network(graphRef.current, {
          nodes: new window.vis.DataSet(nodes),
          edges: new window.vis.DataSet(graphEdges)
        }, {
          autoResize: true,
          interaction: { hover: false, tooltipDelay: 0, hideEdgesOnDrag: true },
          nodes: { shape: "dot", borderWidth: 1.5, scaling: { min: 7, max: 30 } },
          edges: { smooth: { type: "continuous" } },
          physics: {
            enabled: true,
            solver: "forceAtlas2Based",
            forceAtlas2Based: { gravitationalConstant: -Math.max(35, spacing / 3), springLength: spacing, springConstant: 0.035, avoidOverlap: 1.1 },
            stabilization: { iterations: 220, fit: true },
            minVelocity: 0.75
          }
        });
        networkRef.current.on("click", params => {
          if (selectedId || view === "sector") {
            if (params.nodes.length) {
              const id = String(params.nodes[0]);
              if (data.investors[id]) { setSelectedId(id); setQuery(id); setView("investor"); }
            }
          } else if (showAll && params.nodes.length) {
            const id = String(params.nodes[0]);
            if (data.investors[id]) { setSelectedId(id); setQuery(id); setView("investor"); }
          } else if (params.nodes.length && String(params.nodes[0]).startsWith("sector:")) {
            setSector(String(params.nodes[0]).slice(7));
            setView("sector");
          }
        });
        networkRef.current.on("doubleClick", params => {
          if (params.nodes.length) {
            const id = String(params.nodes[0]);
            if (data.investors[id]) { setSelectedId(id); setQuery(id); setView("investor"); }
          }
        });
      };
      if (window.vis && window.vis.Network) draw();
      else {
        const existing = document.querySelector('script[data-inw-vis="1"]');
        if (existing) existing.addEventListener("load", draw, { once: true });
        else {
          const s = document.createElement("script");
          s.src = "https://unpkg.com/vis-network/standalone/umd/vis-network.min.js";
          s.dataset.inwVis = "1";
          s.onload = draw;
          s.onerror = () => setLoadError("کتابخانهٔ گراف بارگذاری نشد؛ اتصال CDN را بررسی کنید.");
          document.head.appendChild(s);
        }
      }
      return () => { active = false; if (networkRef.current) { networkRef.current.destroy(); networkRef.current = null; } };
    }, [data, selectedId, view, sector, showAll, spacing]);

    const selectInvestor = (id) => {
      if (!id || !data?.investors[id]) return;
      setSelectedId(id); setQuery(id); setView("investor"); setSector(""); setSelectedPosition(null);
    };
    const resetOverview = () => { setSelectedId(""); setSector(""); setQuery(""); setView("market"); setSelectedPosition(null); };
    const investor = selectedId && data?.investors[selectedId];
    const sectorData = data?.sectors?.find(s => s.id === sector);
    const leaders = investor ? data.leader_relations.filter(x => x.leader_id === selectedId || x.follower_id === selectedId) : [];
    const leaderRole = investor && (investor.leader_events || []).length >= 2;

    const table = (rows, previous = false, groupMode = false) => h("div", { className: "inw-table-wrap" },
      h("table", { className: "inw-table" },
        h("thead", null, h("tr", null,
          groupMode ? h("th", null, "شناسه سرمایه‌گذار") : null,
          h("th", null, "نماد"), h("th", null, "گروه بورسی"), h("th", null, "تعداد سهام"),
          h("th", null, "درصد مالکیت"), h("th", null, "ارزش آخرین افشا"), h("th", null, "آخرین تاریخ"), h("th", null, "وضعیت")
        )),
        h("tbody", null, rows.map((p, i) => h("tr", { key: (p.investor_id || selectedId) + p.symbol + i },
          groupMode ? h("td", null, h("button", { className: "inw-link", onClick: () => selectInvestor(p.investor_id) }, p.investor_id)) : null,
          h("td", null, h("button", { className: "inw-link", onClick: () => setSelectedPosition(p) }, p.symbol)),
          h("td", null, p.sector || "نامشخص"),
          h("td", { className: "num" }, p.latest_shares == null ? "—" : fa(p.latest_shares)),
          h("td", { className: "num" }, pct(p.latest_ownership_pct)),
          h("td", { className: "num" }, money(p.latest_market_value)),
          h("td", { className: "num" }, p.latest_date || "—"),
          h("td", null, labelStatus(p.status || (previous ? "below_threshold" : "open_over_1pct")))
        )))
      )
    );

    if (!data) return h("section", { className: "investor-network-page" },
      h("div", { className: "inw-panel" }, h("h1", null, "شبکه سرمایه‌گذاران"),
        h("p", null, loadError || "در حال دریافت داده‌های آزمایش ۴۷ فایل اکسل…"))
    );

    const groupOpen = sectorData ? sectorData.positions.map(p => ({
      ...p, sector, status: "open_over_1pct"
    })) : [];
    const groupPrevious = sectorData ? sectorData.investor_ids.flatMap(id =>
      data.investors[id].previous_positions.map(p => ({ ...p, investor_id: id }))
    ) : [];
    const allOpen = data.sectors.flatMap(s => s.positions.map(p => ({ ...p, sector: s.id, status: "open_over_1pct" })));
    const allPrevious = Object.values(data.investors).flatMap(inv => inv.previous_positions.map(p => ({ ...p, investor_id: inv.id })));

    return h("main", { className: "investor-network-page" },
      h("section", { className: "inw-hero" },
        h("div", null, h("span", { className: "inw-kicker" }, "TLOOMBERG · INVESTOR INTELLIGENCE"),
          h("h1", null, "شبکه سرمایه‌گذاران"),
          h("p", null, "نمای بازار، ارتباط سرمایه‌گذاران، گرایش گروهی و تاریخچهٔ موقعیت‌های بالای یک درصد؛ بر پایهٔ ۴۷ فایل منتخب.")
        ),
        h("div", { className: "inw-metrics" },
          [["سرمایه‌گذار", data.counts.investors], ["ارتباط هم‌سهام‌داری", data.counts.coholding_edges], ["گروه بورسی", data.counts.sectors], ["موقعیت‌های باز", allOpen.length]].map(x => h("div", { className: "inw-metric", key: x[0] }, h("small", null, x[0]), h("strong", null, fa(x[1]))))
        )
      ),
      h("section", { className: "inw-controls inw-panel" },
        h("div", { className: "inw-search" },
          h("label", null, "جستجوی شناسهٔ سهام‌دار"),
          h("div", { className: "inw-search-row" },
            h("input", { value: query, onChange: e => setQuery(e.target.value), onKeyDown: e => { if (e.key === "Enter" && searchResults.length) selectInvestor(searchResults[0]); }, placeholder: "شناسه را وارد کنید؛ مثلاً ۱۲۳۴۵۶" }),
            h("button", { className: "inw-primary", onClick: () => searchResults.length && selectInvestor(searchResults[0]) }, "جستجو")
          ),
          searchResults.length > 0 && !selectedId ? h("div", { className: "inw-search-results" }, searchResults.map(id => h("button", { key: id, onClick: () => selectInvestor(id) }, id))) : null
        ),
        h("div", { className: "inw-filter-row" },
          h("label", { className: "inw-check" }, h("input", { type: "checkbox", checked: showAll, onChange: e => { setShowAll(e.target.checked); if (!selectedId) setView("market"); } }), "نمایش تمام سهامداران به‌صورت گره‌های جداگانه"),
          h("label", null, "نمایش بر اساس گروه بورسی"),
          h("select", { value: sector, onChange: e => { setSector(e.target.value); setSelectedId(""); setView(e.target.value ? "sector" : "market"); setSelectedPosition(null); } },
            h("option", { value: "" }, "همهٔ گروه‌ها"),
            data.sectors.map(s => h("option", { key: s.id, value: s.id }, s.label + " · " + fa(s.investor_count) + " سرمایه‌گذار"))
          ),
          h("label", { className: "inw-spacing" }, "فاصلهٔ گراف‌ها", h("input", { type: "range", min: 120, max: 520, step: 20, value: spacing, onChange: e => setSpacing(Number(e.target.value)) }), h("b", null, fa(spacing)))
        ),
        h("div", { className: "inw-view-actions" },
          h("button", { className: view === "market" && !selectedId ? "active" : "", onClick: resetOverview }, "نمای کلی بازار"),
          h("button", { className: view === "sector" ? "active" : "", onClick: () => { setSelectedId(""); setView("sector"); if (!sector && data.sectors[0]) setSector(data.sectors[0].id); } }, "گروه‌های بورسی"),
          selectedId ? h("button", { className: "inw-reset", onClick: resetOverview }, "بازگشت به نمای کلی") : null
        )
      ),
      h("section", { className: "inw-panel" },
        h("div", { className: "inw-row inw-between" },
          h("div", null, h("h2", null, investor ? "شبکهٔ ارتباطی سرمایه‌گذار " + selectedId : sectorData ? "شبکهٔ گروه " + sectorData.label : "نقشهٔ ارتباط سرمایه‌گذاران"),
            h("p", { className: "inw-muted" }, investor ? "فقط فرد انتخاب‌شده و ارتباطات مستقیم او نمایش داده می‌شود." : sectorData ? "اعضای این گروه و ارتباطات قابل مشاهده در نمونهٔ ۴۷ نمادی." : showAll ? "شناسه‌ها تا زمان جست‌وجو یا انتخاب گره پنهان می‌مانند." : "نمای گروهی برای کاهش شلوغی؛ برای گسترش به گره‌های فردی، گزینهٔ بالای صفحه را فعال کنید.")
          ),
          h("span", { className: "inw-chip" }, investor ? "نمای متمرکز" : sectorData ? "فیلتر گروه" : "نمای کلی")
        ),
        h("div", { ref: graphRef, className: "inw-graph", role: "img", "aria-label": "گراف شبکه سرمایه‌گذاران" }),
        h("div", { className: "inw-legend" },
          h("span", null, h("i", { className: "inw-dot blue" }), "سرمایه‌گذار"),
          h("span", null, h("i", { className: "inw-dot gold" }), "سرمایه‌گذار انتخاب‌شده"),
          h("span", null, h("i", { className: "inw-dot dashed" }), "تقدم افزایش مشاهده‌شده؛ نه زمان قطعی معامله")
        )
      ),
      investor ? h(React.Fragment, null,
        h("section", { className: "inw-profile-grid" },
          h("article", { className: "inw-panel" },
            h("div", { className: "inw-row inw-between" }, h("h2", null, "پروفایل سرمایه‌گذار"), leaderRole ? h("span", { className: "inw-leader" }, "سرمایه‌گذار رهبر") : null),
            h("div", { className: "inw-id" }, selectedId),
            h("div", { className: "inw-stat-row" }, h("span", null, "ارتباط مستقیم"), h("b", null, fa(investor.network.length))),
            h("div", { className: "inw-stat-row" }, h("span", null, "موقعیت‌های باز بالای ۱٪"), h("b", null, fa(investor.open_positions.length))),
            h("div", { className: "inw-stat-row" }, h("span", null, "موقعیت‌های قبلی"), h("b", null, fa(investor.previous_positions.length))),
            h("div", { className: "inw-sector-list" }, h("h3", null, "گروه‌های مورد علاقه"),
              investor.sectors.slice(0, 8).map(s => h("div", { className: "inw-stat-row", key: s.sector }, h("span", null, s.sector), h("b", null, fa(s.positions) + " نماد")))
            )
          ),
          h("article", { className: "inw-panel" },
            h("h2", null, "قدرت و نزدیکی ارتباطات"),
            investor.network.map(id => {
              const e = data.edges.find(x => (x.from === id && x.to === selectedId) || (x.to === id && x.from === selectedId));
              return h("button", { className: "inw-connection", key: id, onClick: () => selectInvestor(id) },
                h("b", null, id), h("span", null, fa(e?.shared_instruments || 0) + " نماد مشترک · " + fa(e?.shared_dates || 0) + " تاریخ")
              );
            }),
            !investor.network.length ? h("p", { className: "inw-empty" }, "در این نمونه ارتباط هم‌سهام‌داری دیگری برای این شناسه پیدا نشد.") : null
          )
        ),
        h("section", { className: "inw-panel" },
          h("h2", null, "تقدم زمانی افزایش مالکیت"),
          h("p", { className: "inw-muted" }, "فقط بازه‌هایی مقایسه شده‌اند که پایان افزایش مشاهده‌شدهٔ یک نفر، پیش از شروع بازهٔ افزایش نفر بعدی باشد. افزایش تعداد سهام لزوماً به معنی خرید در همان روز نیست."),
          leaders.length ? h("div", { className: "inw-leader-list" }, leaders.slice(0, 30).map((x, i) => h("div", { className: "inw-leader-row", key: i },
            h("b", null, x.leader_id === selectedId ? "رهبر: " + x.leader_id : "دنبال‌کننده: " + x.follower_id),
            h("span", null, x.symbol + " · فاصلهٔ بازه‌ها: " + fa(x.gap_days) + " روز"),
            h("button", { onClick: () => selectInvestor(x.leader_id === selectedId ? x.follower_id : x.leader_id) }, "مشاهدهٔ ارتباط")
          ))) : h("div", { className: "inw-empty" }, "برای این شناسه تقدم زمانیِ قابل‌تفکیک در بازهٔ ۳۰ روزه پیدا نشد؛ این به معنی نبود خرید نیست.")
        ),
        h("section", { className: "inw-panel" },
          h("div", { className: "inw-row inw-between" }, h("h2", null, "تمام موقعیت‌های باز"), h("span", { className: "inw-chip" }, "آستانه مالکیت ≥ ۱٪")),
          table(investor.open_positions)
        ),
        h("section", { className: "inw-panel" },
          h("h2", null, "موقعیت‌های قبلی و تغییرات"),
          h("p", { className: "inw-muted" }, "موقعیت‌هایی که در آخرین مشاهده دیگر بالای ۱٪ نیستند یا مقدارشان صفر ثبت شده است. وضعیت عدم افشا یا کهنگی داده جداگانه نمایش داده می‌شود."),
          table(investor.previous_positions, true),
          investor.uncertain_positions.length ? h("details", { className: "inw-details" }, h("summary", null, "موقعیت‌های با وضعیت نامشخص / عدم افشا · " + fa(investor.uncertain_positions.length)), table(investor.uncertain_positions, true)) : null,
          selectedPosition ? h(MiniPositionChart, { position: selectedPosition }) : h("p", { className: "inw-empty" }, "برای مشاهدهٔ نمودار تعداد سهام و ارزش در طول زمان، روی نماد در جدول کلیک کنید.")
        )
      ) : sectorData ? h(React.Fragment, null,
        h("section", { className: "inw-panel" },
          h("h2", null, "سرمایه‌گذاران گروه " + sectorData.label),
          h("p", { className: "inw-muted" }, fa(sectorData.investor_count) + " شناسهٔ سرمایه‌گذار با حداقل یک موقعیت بالای ۱٪ در این گروه"),
          h("div", { className: "inw-investor-pills" }, sectorData.investor_ids.map(id => h("button", { key: id, onClick: () => selectInvestor(id) }, id)))
        ),
        h("section", { className: "inw-panel" }, h("h2", null, "موقعیت‌های باز تمام سرمایه‌گذاران گروه · بالای ۱٪"), table(groupOpen, false, true)),
        h("section", { className: "inw-panel" }, h("h2", null, "موقعیت‌های قبلی سرمایه‌گذاران گروه"), table(groupPrevious, true, true))
      ) : h(React.Fragment, null,
        h("section", { className: "inw-panel" },
          h("h2", null, "موقعیت‌های باز در گروه‌های منتخب"),
          h("p", { className: "inw-muted" }, "در نمای کلی، شناسه‌ها پنهان هستند. برای دیدن پوزیشن‌های یک گروه، گروه را از فهرست بالا انتخاب کنید."),
          h("div", { className: "inw-sector-cards" }, data.sectors.map(s => h("button", { key: s.id, onClick: () => { setSector(s.id); setView("sector"); setSelectedId(""); } },
            h("strong", null, s.label), h("span", null, fa(s.investor_count) + " سرمایه‌گذار"), h("small", null, fa(s.open_position_count) + " موقعیت باز")
          )))
        )
      ),
      h("section", { className: "inw-panel inw-method" },
        h("h3", null, "روش‌شناسی و کیفیت داده"),
        h("ul", null, data.methodology.map((m, i) => h("li", { key: i }, m))),
        h("p", { className: "inw-muted" }, "نمونه: " + fa(data.counts.investors) + " سرمایه‌گذار · " + fa(data.counts.observations) + " مشاهدهٔ معتبر · " + fa(data.counts.sector_classification_coverage) + " نماد دارای طبقه‌بندی گروه بورسی.")
      )
    );
  }
  window.TloombergInvestorNetworkPage = InvestorNetworkPage;
})();