(() => {
  const h = React.createElement;
  const { useState, useEffect, useMemo, useRef } = React;

  const SELECTED_47 = ["شكبير3_56616241110392590.xlsx","شكبير_69243469815198168.xlsx","كاريز_51346017122365212.xlsx","زشك_4260037344198858.xlsx","زشك3_66836169334119813.xlsx","شگامرن_43203863097260295.xlsx","آواپارس_17403065366457237.xlsx","فنقره_35026822153186010.xlsx","فنقره3_42501837148726281.xlsx","سمهريز3_28719796761888933.xlsx","فكور3_21126629716718211.xlsx","تابان_30714151942396396.xlsx","فكور_40467386864240950.xlsx","لبن3_3818145688835398.xlsx","لبن_39485921411827022.xlsx","شكيميا_57848902730525508.xlsx","منجيل_19239905145688600.xlsx","سيمكات3_9751062304772298.xlsx","منجيل3_69120041702875189.xlsx","سيمكات_30199365830132996.xlsx","فاسمين_27181945356214752.xlsx","كروي_69562625496483761.xlsx","خگلپا_19492025284339283.xlsx","غزنجان_71907403347534074.xlsx","سمهريز_17038760170440118.xlsx","كيمازي3_54763603866008730.xlsx","خاور3_33400731879150699.xlsx","تاديكو3_6704292702813893.xlsx","ولاعتماد_27832551228672645.xlsx","كيمازي_66025809087145106.xlsx","بانيان3_14999231580756915.xlsx","قتربت_13140135188919199.xlsx","آكو3_1221747399179096.xlsx","آكو_60235881999727383.xlsx","وامين3_36908907821933098.xlsx","وسرمايه3_52652258924409753.xlsx","رانيز3_9014366971275154.xlsx","رانيز_13386281759834677.xlsx","وسرمايه_15770893497354321.xlsx","درپاد3_60578298916721922.xlsx","احيا3_61628842086443317.xlsx","اخشان3_27582294173719823.xlsx","ثپهران_4545713647225984.xlsx","ثپهران3_49111273992924798.xlsx","درپاد_9917562130961534.xlsx","زهلال_48636523343139021.xlsx","مهرگان3_28423782357613560.xlsx"];
  const NETWORK_CONFIG = window.TLOOMBERG_INVESTOR_NETWORK_CONFIG || {};
  const SECTOR_REGISTRY_URL = NETWORK_CONFIG.sectorRegistryUrl || "https://raw.githubusercontent.com/ITMAhDIK/tsetmc_site/main/data/instrument_sectors.json";
  const WORKBOOK_BASE_URL = String(NETWORK_CONFIG.workbookBaseUrl || "https://raw.githubusercontent.com/ITMAhDIK/tsetmc-affinity-test-data/main/").replace(/\/?$/, "/");
  async function resolveWorkbookNames() {
    if (NETWORK_CONFIG.manifestUrl) {
      const response = await fetch(NETWORK_CONFIG.manifestUrl, { cache: "no-store", credentials: NETWORK_CONFIG.credentials || "same-origin" });
      if (!response.ok) throw new Error("دریافت فهرست فایل‌های سرور ناموفق بود: " + response.status);
      const manifest = await response.json();
      const names = Array.isArray(manifest) ? manifest : manifest.workbooks;
      if (!Array.isArray(names) || !names.length || names.some(x => typeof x !== "string" || !x.trim())) {
        throw new Error("Manifest سرور باید آرایهٔ غیرخالی workbooks از نام فایل‌ها داشته باشد.");
      }
      return names.map(x => x.trim());
    }
    if (Array.isArray(NETWORK_CONFIG.workbooks) && NETWORK_CONFIG.workbooks.length) {
      if (NETWORK_CONFIG.workbooks.some(x => typeof x !== "string" || !x.trim())) throw new Error("فهرست workbooks در تنظیمات معتبر نیست.");
      return NETWORK_CONFIG.workbooks.map(x => x.trim());
    }
    return SELECTED_47;
  }
  const asNum = v => { if (v === null || v === undefined || v === "") return null; const n = Number(String(v).replace(/,/g,"").replace(/٪|%/g,"").trim()); return Number.isFinite(n) ? n : null; };
  const isoDate = v => {
    if (v instanceof Date && !isNaN(v.getTime())) return v.toISOString().slice(0,10);
    if (typeof v === "number" && window.XLSX) {
      const d = window.XLSX.SSF.parse_date_code(v);
      if (d) return String(d.y).padStart(4,"0")+"-"+String(d.m).padStart(2,"0")+"-"+String(d.d).padStart(2,"0");
    }
    const s = String(v || "").trim();
    const m = s.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})/);
    if (m && Number(m[1]) >= 1600) return m[1]+"-"+m[2].padStart(2,"0")+"-"+m[3].padStart(2,"0");
    const d = new Date(s);
    return !isNaN(d.getTime()) && d.getUTCFullYear() >= 1600 ? d.toISOString().slice(0,10) : "";
  };
  const loadScript = src => new Promise((resolve,reject) => {
    const found = Array.from(document.scripts).find(x => x.src === src);
    if (found && window.XLSX) return resolve();
    const s = document.createElement("script"); s.src = src; s.onload = resolve; s.onerror = () => reject(new Error("کتابخانهٔ خواندن Excel بارگذاری نشد.")); document.head.appendChild(s);
  });
  async function buildSelected47(onProgress) {
    const workbookNames = await resolveWorkbookNames();
    const usingDefaultSample = !NETWORK_CONFIG.manifestUrl && !(Array.isArray(NETWORK_CONFIG.workbooks) && NETWORK_CONFIG.workbooks.length);
    await loadScript("https://cdn.sheetjs.com/xlsx-0.20.3/package/dist/xlsx.full.min.js");
    const sectorRes = await fetch(SECTOR_REGISTRY_URL);
    if (!sectorRes.ok) throw new Error("فهرست رسمی گروه‌های بورسی دریافت نشد.");
    const registry = await sectorRes.json();
    const sectorsBySymbol = {};
    Object.values(registry.instruments || {}).forEach(x => { if (x.symbol) sectorsBySymbol[String(x.symbol).trim()] = { sector_code:String(x.cSecVal||""), sector:String(x.lSecVal||"نامشخص"), subsector_code:String(x.cSoSecVal||""), subsector:String(x.lSoSecVal||"") }; });
    const allRows = [];
    let completed = 0;
    let cursor = 0;
    const workers = Array.from({length:6}, async () => {
      while (true) {
        const index = cursor++;
        if (index >= workbookNames.length) return;
        const name = workbookNames[index];
        const url = WORKBOOK_BASE_URL + encodeURIComponent(name);
        const response = await fetch(url, { credentials: NETWORK_CONFIG.credentials || "same-origin" });
        if (!response.ok) throw new Error("دریافت فایل " + name + " ناموفق بود: " + response.status);
        const bytes = await response.arrayBuffer();
        const book = window.XLSX.read(bytes,{type:"array",cellDates:true});
        const sheet = book.Sheets["holdings_history"];
        if (sheet) {
          const rows = window.XLSX.utils.sheet_to_json(sheet,{defval:null,raw:true});
          for (const r of rows) {
            if (String(r.id_scheme||"").trim() !== "share_id") continue;
            const id = String(r.shareholder_id||"").trim();
            const symbol = String(r.symbol||"").trim();
            const day = isoDate(r.date_gregorian || r.date);
            const status = String(r.data_availability_status||"").trim().toLowerCase();
            if (!id || !symbol || !day || !["observed","not_disclosed_on_date"].includes(status)) continue;
            if (String(r.identity_status||"").trim().toLowerCase() === "ambiguous_not_linked") continue;
            allRows.push({
              investor_id:id,symbol,date:day,status,
              shares:asNum(r.shares),price:asNum(r.price),market_value:asNum(r.market_value),
              ownership_pct:asNum(r.ownership_percent_calculated ?? r.ownership_percent_reported),
              shares_change:asNum(r.shares_change),change_type:String(r.change_type||"").toLowerCase(),
              previous_date:isoDate(r.previous_observation_date)
            });
          }
        }
        completed++;
        onProgress("خواندن فایل‌های اکسل: " + fa(completed) + " از " + fa(workbookNames.length));
      }
    });
    await Promise.all(workers);
    const family = s => String(s).replace(/[0-9]+$/,"") || s;
    const meta = {};
    const symbols = [...new Set(allRows.map(r=>r.symbol))];
    symbols.forEach(symbol => {
      const sm = sectorsBySymbol[symbol] || {};
      meta[symbol] = {symbol,family:family(symbol),sector:sm.sector||"نامشخص",sector_code:sm.sector_code||"",subsector:sm.subsector||""};
    });
    const byPosition = new Map(), latestDates = {};
    allRows.forEach(r => {
      const k = r.investor_id + "|" + r.symbol;
      if (!byPosition.has(k)) byPosition.set(k,[]);
      byPosition.get(k).push(r);
      if (r.status === "observed" && (!latestDates[r.symbol] || r.date > latestDates[r.symbol])) latestDates[r.symbol] = r.date;
    });
    const investors = {}, sectorMembers = new Map(), sectorPositions = new Map();
    for (const [key, history] of byPosition.entries()) {
      history.sort((a,b)=>a.date.localeCompare(b.date));
      const [id,symbol] = key.split("|");
      const latest = history[history.length-1], m = meta[symbol];
      const isLatest = latest.status === "observed" && latest.date === latestDates[symbol];
      const open = isLatest && latest.shares > 0 && latest.ownership_pct !== null && latest.ownership_pct >= 1;
      let status = "uncertain";
      if (latest.status === "not_disclosed_on_date") status = "not_disclosed";
      else if (latest.date !== latestDates[symbol]) status = "stale_or_not_latest";
      else if (latest.shares !== null && latest.shares <= 0) status = "zero";
      else if (latest.ownership_pct !== null && latest.ownership_pct < 1) status = "below_threshold";
      else if (open) status = "open_over_1pct";
      const series = history.filter(r=>r.status==="observed").map(r=>({date:r.date,shares:r.shares,market_value:r.market_value,price:r.price,ownership_pct:r.ownership_pct,shares_change:r.shares_change,change_type:r.change_type,status:r.status}));
      const p = {symbol,family:m.family,sector:m.sector,sector_code:m.sector_code,subsector:m.subsector,latest_date:latest.date,latest_shares:latest.shares,latest_market_value:latest.market_value,latest_price:latest.price,latest_ownership_pct:latest.ownership_pct,status,series};
      if (!investors[id]) investors[id] = {id,positions:[],open_positions:[],previous_positions:[],uncertain_positions:[],sectors:{},leader_events:[],network:[]};
      investors[id].positions.push(p);
      if (open) {
        investors[id].open_positions.push(p);
        const sb = investors[id].sectors[m.sector] ||= {sector:m.sector,positions:0,market_value:0,observed_days:0};
        sb.positions++; sb.market_value += Number(latest.market_value||0); sb.observed_days += series.length;
        if (!sectorMembers.has(m.sector)) sectorMembers.set(m.sector,new Set());
        sectorMembers.get(m.sector).add(id);
        if (!sectorPositions.has(m.sector)) sectorPositions.set(m.sector,[]);
        sectorPositions.get(m.sector).push({investor_id:id,...p});
      } else if (["not_disclosed","stale_or_not_latest","uncertain"].includes(status)) investors[id].uncertain_positions.push(p);
      else investors[id].previous_positions.push(p);
    }
    Object.values(investors).forEach(inv => {
      inv.positions.sort((a,b)=>(a.status==="open_over_1pct"?-1:1)-(b.status==="open_over_1pct"?-1:1) || (b.latest_market_value||0)-(a.latest_market_value||0));
      inv.open_positions.sort((a,b)=>(b.latest_market_value||0)-(a.latest_market_value||0));
      inv.sectors=Object.values(inv.sectors).sort((a,b)=>b.market_value-a.market_value || b.positions-a.positions);
    });
    const byDay = new Map();
    allRows.filter(r=>r.status==="observed" && r.shares>0).forEach(r=>{
      const k=meta[r.symbol].family+"|"+r.date;
      if(!byDay.has(k)) byDay.set(k,new Set());
      byDay.get(k).add(r.investor_id);
    });
    const edgeMap = new Map();
    byDay.forEach((ids,k)=>{
      const [fam,day]=k.split("|"); const a=[...ids].sort();
      for(let i=0;i<a.length;i++) for(let j=i+1;j<a.length;j++){
        const key=a[i]+"|"+a[j];
        if(!edgeMap.has(key)) edgeMap.set(key,{from:a[i],to:a[j],type:"coholding",families:new Set(),dates:new Set()});
        edgeMap.get(key).families.add(fam); edgeMap.get(key).dates.add(day);
      }
    });
    const edges=[...edgeMap.values()].map(e=>({from:e.from,to:e.to,type:"coholding",shared_instruments:e.families.size,shared_dates:e.dates.size,instrument_examples:[...e.families].slice(0,10),first_date:[...e.dates].sort()[0],last_date:[...e.dates].sort().slice(-1)[0]}));
    const degree={}; edges.forEach(e=>{degree[e.from]=(degree[e.from]||0)+1;degree[e.to]=(degree[e.to]||0)+1;});
    const adj={}; edges.forEach(e=>{(adj[e.from] ||= []).push(e.to);(adj[e.to] ||= []).push(e.from);});
    Object.keys(investors).forEach(id=>investors[id].network=(adj[id]||[]).sort((a,b)=>{
      const ea=edges.find(e=>(e.from===id&&e.to===a)||(e.to===id&&e.from===a))||{};
      const eb=edges.find(e=>(e.from===id&&e.to===b)||(e.to===id&&e.from===b))||{};
      return (eb.shared_instruments||0)-(ea.shared_instruments||0) || (eb.shared_dates||0)-(ea.shared_dates||0) || a.localeCompare(b);
    }));
    const increases=new Map();
    allRows.filter(r=>r.status==="observed" && r.shares_change>0 && r.previous_date && r.previous_date<r.date).forEach(r=>{
      const fam=meta[r.symbol].family;
      if(!increases.has(fam)) increases.set(fam,[]);
      increases.get(fam).push(r);
    });
    const leader_relations=[], leaderFamilies={};
    increases.forEach((events,fam)=>{
      for(const a of events) for(const b of events) {
        if(a.investor_id===b.investor_id) continue;
        const gap=(Date.parse(b.previous_date)-Date.parse(a.date))/86400000;
        if(gap>=0 && gap<=30) {
          leader_relations.push({leader_id:a.investor_id,follower_id:b.investor_id,symbol:a.symbol,family:fam,leader_interval_end:a.date,follower_interval_start:b.previous_date,gap_days:gap,evidence:"non_overlapping_observed_increase_intervals"});
          (leaderFamilies[a.investor_id] ||= new Set()).add(fam);
        }
      }
    });
    Object.entries(leaderFamilies).forEach(([id,set])=>investors[id].leader_events=[...set]);
    const sectors=[...sectorMembers.entries()].map(([label,ids])=>({id:label,label,investor_ids:[...ids].sort(),investor_count:ids.size,open_position_count:(sectorPositions.get(label)||[]).length,positions:(sectorPositions.get(label)||[]).sort((a,b)=>(b.latest_market_value||0)-(a.latest_market_value||0))})).sort((a,b)=>a.label.localeCompare(b.label));
    const data={schema_version:1,source:NETWORK_CONFIG.sourceLabel || (usingDefaultSample ? "exact_selected_47_workbooks" : "configured_workbooks"),selected_workbooks:workbookNames,threshold_percent:1,leader_window_days:30,
      counts:{investors:Object.keys(investors).length,instruments:symbols.length,instrument_families:new Set(symbols.map(family)).size,observations:allRows.length,coholding_edges:edges.length,leader_relations:leader_relations.length,sectors:sectors.length,sector_classification_coverage:symbols.filter(s=>meta[s].sector!=="نامشخص").length},
      methodology:[
        "شبکهٔ هم‌سهام‌داری فقط از share_id ساخته شده؛ ondate_share_id و تطبیق اسمی حذف شده‌اند.",
        "یال هم‌سهام‌داری یعنی دو شناسه در یک نماد/خانواده نماد و یک تاریخ گزارش‌شده، مالکیت مثبت داشته‌اند؛ این به‌تنهایی خرید یا هماهنگی را ثابت نمی‌کند.",
        "موقعیت باز یعنی آخرین افشای موجود برای آن سرمایه‌گذار در آخرین تاریخ مشاهده‌شدهٔ نماد، مثبت و حداقل ۱٪ باشد.",
        "موقعیت‌های عدم افشا یا دادهٔ قدیمی از خروج قطعی جدا شده‌اند؛ عدم افشا به معنی فروش نیست.",
        "رهبر زمانی فقط وقتی ثبت می‌شود که بازهٔ افزایش مشاهده‌شدهٔ یک نفر پیش از شروع بازهٔ افزایش نفر بعدی تمام شده باشد و فاصله حداکثر ۳۰ روز باشد؛ این زمان دقیق معامله نیست.",
        "گروه‌های بورسی از رجیستری رسمی cSecVal تلومبرگ خوانده می‌شوند؛ نمادهای بدون تطبیق در گروه نامشخص باقی می‌مانند."
      ],investors,edges,leader_relations,sectors,symbols:meta};
    onProgress("پردازش شبکه و موقعیت‌ها کامل شد");
    return data;
  }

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
    const [loadingText, setLoadingText] = useState("آماده‌سازی تحلیل ۴۷ فایل اکسل…");
    const [query, setQuery] = useState("");
    const [selectedId, setSelectedId] = useState("");
    const [sector, setSector] = useState("");
    const [showAll, setShowAll] = useState(true);
    const [spacing, setSpacing] = useState(220);
    const [selectedPosition, setSelectedPosition] = useState(null);
    const [view, setView] = useState("market");
    const [searchResults, setSearchResults] = useState([]);
    const graphRef = useRef(null);
    const networkRef = useRef(null);

    useEffect(() => {
      let alive = true;
      buildSelected47(setLoadingText).then(d => { if (alive) setData(d); })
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
          const leaderPairs = data.leader_relations.filter(e => e.leader_id === selectedId || e.follower_id === selectedId);
          const linked = new Set([selectedId, ...(data.investors[selectedId].network || []), ...leaderPairs.map(e => e.leader_id), ...leaderPairs.map(e => e.follower_id)]);
          ids = Array.from(linked);
          edges = data.edges.filter(e => linked.has(e.from) && linked.has(e.to));
          const leaderEdges = leaderPairs.map(e => ({from:e.leader_id,to:e.follower_id,type:"leader",shared_instruments:0,shared_dates:0}));
          edges = edges.concat(leaderEdges);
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
          })).concat(data.sectors.map(s => ({
            id: "sector:" + s.id, label: s.label, title: "",
            value: 15 + Math.sqrt(s.investor_count) * 2,
            color: { background: "#274c77", border: "#7ca7d8" },
            font: { color: "#eaf2ff", size: 14 }
          })));
          const membership = [];
          data.sectors.forEach(s => s.investor_ids.forEach(id => membership.push({from:id,to:"sector:"+s.id,type:"membership",shared_instruments:0,shared_dates:0})));
          edges = data.edges.concat(membership);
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
          width: e.type === "membership" ? 1 : (selectedId ? 1 + Math.min(7, e.shared_instruments || 1) : 1),
          color: { color: e.type === "leader" ? "#e5aa42" : (e.type === "membership" ? "#40536d" : "#547da8"), opacity: e.type === "membership" ? 0.28 : 0.72 },
          dashes: e.type === "leader" || e.type === "membership",
          title: selectedId ? (e.type === "leader" ? "تقدم بازهٔ افزایش مشاهده‌شده" : (e.shared_instruments + " نماد مشترک · " + e.shared_dates + " تاریخ مشترک")) : ""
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
          if (!params.nodes.length) return;
          const id = String(params.nodes[0]);
          if (id.startsWith("sector:")) {
            setSector(id.slice(7)); setSelectedId(""); setView("sector"); setSelectedPosition(null);
          } else if (data.investors[id]) {
            setSelectedId(id); setQuery(id); setView("investor"); setSector(""); setSelectedPosition(null);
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
        h("p", null, loadError || loadingText))
    );

    const groupOpen = sectorData ? sectorData.positions.map(p => ({
      ...p, sector, status: "open_over_1pct"
    })) : [];
    const groupPrevious = sectorData ? sectorData.investor_ids.flatMap(id =>
      data.investors[id].previous_positions.map(p => ({ ...p, investor_id: id }))
    ) : [];
    const groupUncertain = sectorData ? sectorData.investor_ids.flatMap(id =>
      data.investors[id].uncertain_positions.map(p => ({ ...p, investor_id: id }))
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
            h("input", { value: query, onChange: e => { setQuery(e.target.value); setSelectedId(""); setSelectedPosition(null); setSector(""); setView("market"); }, onKeyDown: e => { if (e.key === "Enter" && searchResults.length) selectInvestor(searchResults[0]); }, placeholder: "شناسه را وارد کنید؛ مثلاً ۱۲۳۴۵۶" }),
            h("button", { className: "inw-primary", onClick: () => searchResults.length && selectInvestor(searchResults[0]) }, "جستجو")
          ),
          searchResults.length > 0 && !selectedId ? h("div", { className: "inw-search-results" }, searchResults.map(id => h("button", { key: id, onClick: () => selectInvestor(id) }, id))) : null
        ),
        h("div", { className: "inw-filter-row" },
          h("label", { className: "inw-check" }, h("input", { type: "checkbox", checked: showAll, onChange: e => { setShowAll(e.target.checked); if (!selectedId) setView("market"); } }), "نمایش همهٔ سهامداران و گروه‌ها"),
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
        h("section", { className: "inw-panel" },
          h("h2", null, "موقعیت‌های قبلی سرمایه‌گذاران گروه"),
          table(groupPrevious, true, true),
          groupUncertain.length ? h("details", { className: "inw-details" }, h("summary", null, "موقعیت‌های نامشخص / عدم افشا · " + fa(groupUncertain.length)), table(groupUncertain, true, true)) : null,
          selectedPosition ? h(MiniPositionChart, { position: selectedPosition }) : h("p", { className: "inw-empty" }, "برای نمودار تغییرات، روی نماد در یکی از جدول‌ها کلیک کنید.")
        )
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
  window.TloombergInvestorNetwork47Page = InvestorNetworkPage;
})();