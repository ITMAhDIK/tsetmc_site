    const { useState, useEffect, useMemo, useRef, useCallback, useContext } = React;
    const ChartAccessContext = React.createContext({ allowed: false, onUpgrade: () => {} });

    // --- 1. API Client ---
    const API_BASE_SETTING = (document.querySelector('meta[name="tloomberg-api-base"]')?.content || '').trim();
    const LOCAL_DEV_HOSTS = new Set(['localhost', '127.0.0.1', '::1']);
    const API_BASE = API_BASE_SETTING === 'same-origin'
      ? ''
      : API_BASE_SETTING
        ? API_BASE_SETTING.replace(/\/+$/, '')
        : (LOCAL_DEV_HOSTS.has(window.location.hostname)
          ? (window.location.port === '8000' ? '' : 'http://127.0.0.1:8000')
          : '');
    const AUTH_API_BASE_SETTING = (document.querySelector('meta[name="tloomberg-auth-api"]')?.content || '').trim();
    const AUTH_API_BASE = AUTH_API_BASE_SETTING === 'same-origin'
      ? (window.location.hostname.endsWith('.github.io') ? '' : window.location.origin)
      : AUTH_API_BASE_SETTING.replace(/\/+$/, '');

    async function apiFetch(path, options = {}) {
      const res = await fetch(`${API_BASE}${path}`, {
        credentials: 'include',
        headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
        ...options,
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `خطای سرور (${res.status})`);
      }
      return res.json();
    }

    function loadScriptOnce(src) {
      if (!window.__tloombergScriptLoads) window.__tloombergScriptLoads = new Map();
      const loads = window.__tloombergScriptLoads;
      const absolute = new URL(src, window.location.href).href;
      if (loads.has(absolute)) return loads.get(absolute);
      const promise = new Promise((resolve, reject) => {
        const script = document.createElement('script');
        script.src = absolute;
        script.async = true;
        script.onload = () => resolve();
        script.onerror = () => {
          script.remove();
          reject(new Error('بارگذاری یکی از فایل‌های موردنیاز انجام نشد.'));
        };
        document.head.appendChild(script);
      });
      loads.set(absolute, promise);
      return promise;
    }

    // --- 2. Persian Formatters ---
    const FA_DIGITS = ['۰','۱','۲','۳','۴','۵','۶','۷','۸','۹'];
    const toFa = (v) => (v === null || v === undefined ? 'نامشخص' : String(v).replace(/\d/g, d => FA_DIGITS[Number(d)]));
    const fmtNum = (n) => (n === null || n === undefined ? '—' : toFa(new Intl.NumberFormat('en-US').format(Math.round(n))));
    const fmtPct = (p, dec = 3) => (p === null || p === undefined ? '—' : `${toFa(Number(p).toFixed(dec))}٪`);
    // همت = هزار میلیارد تومان (1e12 Toman)؛ همر = هزار میلیارد ریال (1e12 Rial).
    const fmtMoney = (rial, unit = 'IRR') => {
      if (rial === null || rial === undefined) return '—';
      const val = unit === 'IRT' ? rial / 10 : rial;
      const suffix = unit === 'IRT' ? 'تومان' : 'ریال';
      if (Math.abs(val) >= 1e12) return `${toFa((val / 1e12).toFixed(2))} ${unit === 'IRT' ? 'همت' : 'همر'} (${suffix})`;
      if (Math.abs(val) >= 1e9) return `${toFa((val / 1e9).toFixed(2))} میلیارد ${suffix}`;
      return `${fmtNum(val)} ${suffix}`;
    };

    // --- 2b. Jalali <-> Gregorian (jalaali-js algorithm, 33-year cycle;
    // verified in the VM against 10 known pairs + a 7-year round-trip sweep).
    // div/mod truncate toward zero (NOT Math.floor) -- that matters for
    // negative intermediates like (gm-8)/6.
    const _div = (a, b) => ~~(a / b);
    const _mod = (a, b) => a - _div(a, b) * b;
    function _jalCal(jy) {
      const breaks = [-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210, 1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178];
      const bl = breaks.length;
      const gy = jy + 621;
      let leapJ = -14, jp = breaks[0], jump = 0;
      for (let i = 1; i < bl; i++) {
        const jm = breaks[i]; jump = jm - jp;
        if (jy < jm) break;
        leapJ += _div(jump, 33) * 8 + _div(_mod(jump, 33), 4);
        jp = jm;
      }
      let n = jy - jp;
      leapJ += _div(n, 33) * 8 + _div(_mod(n, 33) + 3, 4);
      if (_mod(jump, 33) === 4 && jump - n === 4) leapJ += 1;
      const leapG = _div(gy, 4) - _div((_div(gy, 100) + 1) * 3, 4) - 150;
      const march = 20 + leapJ - leapG;
      if (jump - n < 6) n = n - jump + _div(jump + 4, 33) * 33;
      let leap = _mod(_mod(n + 1, 33) - 1, 4);
      if (leap === -1) leap = 4;
      return { leap, gy, march };
    }
    function _gregorianToJdn(gy, gm, gd) {
      let d = _div((gy + _div(gm - 8, 6) + 100100) * 1461, 4)
        + _div(153 * _mod(gm + 9, 12) + 2, 5) + gd - 34840408;
      d = d - _div(_div(gy + 100100 + _div(gm - 8, 6), 100) * 3, 4) + 752;
      return d;
    }
    function _jdnToGregorian(jdn) {
      let j = 4 * jdn + 139361631;
      j = j + _div(_div(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908;
      const i = _div(_mod(j, 1461), 4) * 5 + 308;
      const gd = _div(_mod(i, 153), 5) + 1;
      const gm = _mod(_div(i, 153), 12) + 1;
      const gy = _div(j, 1461) - 100100 + _div(8 - gm, 6);
      return { gy, gm, gd };
    }
    function _jalaliToJdn(jy, jm, jd) {
      const r = _jalCal(jy);
      return _gregorianToJdn(r.gy, 3, r.march) + (jm - 1) * 31 - _div(jm - 1, 7) * (jm - 7) + jd - 1;
    }
    function _jdnToJalali(jdn) {
      const gy = _jdnToGregorian(jdn).gy;
      let jy = gy - 621;
      const r = _jalCal(jy);
      const jdn1f = _gregorianToJdn(gy, 3, r.march);
      let jd, jm, k = jdn - jdn1f;
      if (k >= 0) {
        if (k <= 185) { jm = 1 + _div(k, 31); jd = _mod(k, 31) + 1; return { jy, jm, jd }; }
        k -= 186;
      } else {
        jy -= 1; k += 179;
        if (r.leap === 1) k += 1;
      }
      jm = 7 + _div(k, 30); jd = _mod(k, 30) + 1;
      return { jy, jm, jd };
    }
    const _toJalaali = (gy, gm, gd) => _jdnToJalali(_gregorianToJdn(gy, gm, gd));
    const _toGregorian = (jy, jm, jd) => _jdnToGregorian(_jalaliToJdn(jy, jm, jd));
    const _pad2 = (n) => String(n).padStart(2, '0');

    // Global date mode ('jalali' | 'gregorian'), set by App. fmtDate reads
    // it at render time, so toggling re-renders every date in the UI.
    let DATE_MODE = 'jalali';
    const setDateModeGlobal = (m) => { DATE_MODE = m === 'gregorian' ? 'gregorian' : 'jalali'; };
    // Jalali input ('1405-08-23' or '1405/08/23') -> display per DATE_MODE.
    const fmtDate = (jalaliStr) => {
      if (jalaliStr === null || jalaliStr === undefined || jalaliStr === '') return '—';
      const s = String(jalaliStr).replace(/\//g, '-').slice(0, 10);
      const parts = s.split('-').map(Number);
      if (parts.length !== 3 || parts.some(isNaN)) return toFa(s);
      if (DATE_MODE === 'gregorian') {
        const g = _toGregorian(parts[0], parts[1], parts[2]);
        return toFa(`${g.gy}-${_pad2(g.gm)}-${_pad2(g.gd)}`);
      }
      return toFa(`${parts[0]}/${_pad2(parts[1])}/${_pad2(parts[2])}`);
    };
    // Gregorian input ('2024-01-10') -> display per DATE_MODE.
    const fmtGregorianDate = (gregStr) => {
      if (gregStr === null || gregStr === undefined || gregStr === '') return '—';
      const s = String(gregStr).replace(/\//g, '-').slice(0, 10);
      const parts = s.split('-').map(Number);
      if (parts.length !== 3 || parts.some(isNaN)) return toFa(s);
      if (DATE_MODE === 'gregorian') return toFa(s);
      const j = _toJalaali(parts[0], parts[1], parts[2]);
      return toFa(`${j.jy}/${_pad2(j.jm)}/${_pad2(j.jd)}`);
    };
    // UTC ISO timestamp -> Tehran wall time, 'در تاریخ {date} ساعت {HH:MM}'.
    const fmtDateTime = (iso) => {
      if (!iso) return '—';
      const d = new Date(iso);
      if (isNaN(d.getTime())) return '—';
      const tehran = new Date(d.getTime() + 3.5 * 3600 * 1000);
      const ds = `${tehran.getUTCFullYear()}-${_pad2(tehran.getUTCMonth() + 1)}-${_pad2(tehran.getUTCDate())}`;
      const ts = `${_pad2(tehran.getUTCHours())}:${_pad2(tehran.getUTCMinutes())}`;
      return `در تاریخ ${fmtGregorianDate(ds)} ساعت ${toFa(ts)}`;
    };

    // --- 2c. Resolved holders: the backend (stock_shareholders)
    // groups one date's rows into identity-resolved holders and
    // returns them as `groups` with a stable group_key. The frontend
    // NEVER merges by name: two rows with the same displayed name
    // (every masked person shows as 'شخص حقیقی') are separate holders
    // unless the backend resolved them to one group. Names are
    // display-only; identity comes from the backend's group_key.
    const BASIS_FA = {
      verified: 'تأییدشده (یک ردیف منبع)',
      inferred: 'استنتاج‌شده (تطابق دقیق)',
      majority_twin: 'دوقلوی اکثریت',
      over100_exact_pair: 'تطبیق دقیق برای رفع بیش‌شماری',
      single: 'تک‌رکورد',
    };
    // Map a backend group to the row shape the holders tables render.
    // The group's pct is the same-date computed one; change, price and
    // value come from the representative (best-tier) member row.
    const groupToRow = (g) => {
      const parts = String(g.group_key || '').split(':');
      return {
        ...g,
        id_scheme: parts[0], shareholder_id: parts.slice(1).join(':'),
        _merged: g.merged_count || 1,
        ownership_percent_calculated: g.ownership_percent,
      };
    };
    // Groups from the backend when present; otherwise each raw row is
    // its own group (no merging at all -- never name-based).
    const resolvedHolders = (res) => {
      if (res && Array.isArray(res.groups) && res.groups.length) {
        return res.groups.map(groupToRow);
      }
      return (res && res.rows ? res.rows : []).map(h => ({
        ...h, _merged: 1, group_key: `${h.id_scheme}:${h.shareholder_id}`,
        basis: 'single', unresolved: false, merged_count: 1,
        members: [{ id_scheme: h.id_scheme, shareholder_id: h.shareholder_id }],
      }));
    };
    // Holders mentioned on the date without any share count, from the
    // backend groups (or raw rows as a fallback). They are listed, not
    // counted as major holders, so the counts stay honest.
    const unquantifiedHolders = (res) => {
      if (res && Array.isArray(res.groups)) {
        return res.groups
          .filter(g => g.shares === null || g.shares === undefined)
          .map(g => g.shareholder_name || g.group_key);
      }
      const names = [];
      for (const h of (res && res.rows ? res.rows : [])) {
        if (h.shares === null || h.shares === undefined) {
          names.push(h.shareholder_name || `${h.id_scheme}:${h.shareholder_id}`);
        }
      }
      return names;
    };

    // --- 3. Reusable UI Components ---
    function PremiumChartGate({ onUpgrade }) {
      return (
        <section className="app-premium-chart-lock" aria-label="نمودار ویژهٔ کاربران دارای اشتراک">
          <div className="app-premium-chart-blur" aria-hidden="true">
            <div className="app-premium-chart-bars">
              <i style={{ height: '38%' }} /><i style={{ height: '61%' }} /><i style={{ height: '47%' }} />
              <i style={{ height: '78%' }} /><i style={{ height: '55%' }} /><i style={{ height: '88%' }} />
              <i style={{ height: '68%' }} /><i style={{ height: '94%' }} /><i style={{ height: '72%' }} />
            </div>
            <div className="app-premium-chart-lines"><i /><i /><i /><i /></div>
          </div>
          <div className="app-premium-chart-message">
            <span className="app-premium-lock-icon" aria-hidden="true">⌑</span>
            <strong>این نمودار مخصوص کاربران دارای اشتراک ویژه است</strong>
            <small>برای مشاهدهٔ نمودارها و ابزارهای تحلیلی، اشتراک ویژه را انتخاب کن.</small>
            <button type="button" onClick={onUpgrade}>مشاهدهٔ اشتراک‌ها</button>
          </div>
        </section>
      );
    }

    // Chart with: area/line/candlestick/bar types, event markers, Jalali
    // axis ticks (per DATE_MODE), right-edge anchoring (zooming out never
    // leaves empty space on the right), fullscreen, and simple drawing
    // tools (trend line / rectangle / horizontal line) as an SVG overlay.
    // Markers + ohlc are memoized by the parent (JSON key) so the chart
    // is not rebuilt on every render.
    function LWChart({ data, ohlc, type = 'area', height = 250, theme = 'dark', color = '#2962ff', unitLabel = '٪', markers = [], dateMode = 'jalali', enableDrawing = false, allowFullscreen = true, onHover = null }) {
      const chartAccess = useContext(ChartAccessContext);
      const ref = useRef(null);
      const wrapRef = useRef(null);
      const chartRef = useRef(null);
      const seriesRef = useRef(null);
      const onHoverRef = useRef(onHover);
      onHoverRef.current = onHover;
      const [full, setFull] = useState(false);
      const [chartLibraryReady, setChartLibraryReady] = useState(() => Boolean(window.LightweightCharts));
      const [chartLibraryError, setChartLibraryError] = useState('');
      const [tool, setTool] = useState(null);
      const [drawings, setDrawings] = useState([]);
      const [draft, setDraft] = useState(null);
      // Scale controls (TradingView-style, bottom-right): A = auto-scale,
      // L = logarithmic price scale.
      const [logScale, setLogScale] = useState(false);
      const [autoScale, setAutoScale] = useState(true);
      const [, setDrawVersion] = useState(0);
      const markersKey = JSON.stringify(markers || []);

      const cleanData = useMemo(() => {
        if (type === 'candlestick' || type === 'bar') {
          const rows = Array.isArray(ohlc) ? ohlc : (Array.isArray(data) ? data : []);
          const byTime = new Map();
          for (const item of rows) {
            if (!item || !item.time) continue;
            const o = Number(item.open), h = Number(item.high), l = Number(item.low), c = Number(item.close);
            if ([o, h, l, c].some(v => v === null || v === undefined || isNaN(v))) continue;
            byTime.set(String(item.time).slice(0, 10), { time: String(item.time).slice(0, 10), open: o, high: h, low: l, close: c });
          }
          return Array.from(byTime.values()).sort((a, b) => a.time.localeCompare(b.time));
        }
        if (!Array.isArray(data)) return [];
        const byTime = new Map();
        for (const item of data) {
          if (item && item.time && item.value !== null && item.value !== undefined && !isNaN(Number(item.value))) {
            byTime.set(String(item.time).slice(0, 10), { time: String(item.time).slice(0, 10), value: Number(item.value) });
          }
        }
        return Array.from(byTime.values()).sort((a, b) => a.time.localeCompare(b.time));
      }, [data, ohlc, type]);

      useEffect(() => {
        if (!chartAccess.allowed || cleanData.length === 0 || chartLibraryReady || chartLibraryError) return;
        let active = true;
        loadScriptOnce('./assets/vendor/lightweight-charts.standalone.production.js')
          .then(() => { if (active) setChartLibraryReady(true); })
          .catch(() => { if (active) setChartLibraryError('کتابخانهٔ نمودار بارگذاری نشد. اتصال مرورگر را بررسی کنید.'); });
        return () => { active = false; };
      }, [chartAccess.allowed, cleanData.length, chartLibraryReady, chartLibraryError]);

      useEffect(() => {
        if (!chartAccess.allowed || !ref.current || !chartLibraryReady || !window.LightweightCharts || cleanData.length === 0) return;
        const isLight = theme === 'light';
        const tickFmt = (time) => fmtGregorianDate(String(time).slice(0, 10));
        const chart = window.LightweightCharts.createChart(ref.current, {
          height,
          layout: {
            background: { type: 'solid', color: isLight ? '#ffffff' : '#131722' },
            textColor: isLight ? '#475569' : '#8b95a8',
            fontFamily: 'Vazirmatn, sans-serif',
          },
          grid: {
            vertLines: { color: isLight ? '#e2e8f0' : '#1e2536' },
            horzLines: { color: isLight ? '#e2e8f0' : '#1e2536' },
          },
          rightPriceScale: { borderColor: isLight ? '#cbd5e1' : '#242b3d', mode: logScale ? 1 : 0, autoScale },
          timeScale: { borderColor: isLight ? '#cbd5e1' : '#242b3d', timeVisible: false, tickMarkFormatter: tickFmt },
          localization: {
            priceFormatter: (p) => `${p.toFixed(2)} ${unitLabel}`,
            timeFormatter: (time) => fmtGregorianDate(String(time).slice(0, 10)),
          },
        });
        let series;
        if (type === 'candlestick') {
          series = chart.addCandlestickSeries({ upColor: '#00c853', downColor: '#ff3d00', wickUpColor: '#00c853', wickDownColor: '#ff3d00', borderVisible: false });
        } else if (type === 'bar') {
          series = chart.addBarSeries({ upColor: '#00c853', downColor: '#ff3d00' });
        } else if (type === 'line') {
          series = chart.addLineSeries({ color, lineWidth: 2 });
        } else {
          series = chart.addAreaSeries({ lineColor: color, topColor: `${color}55`, bottomColor: `${color}05`, lineWidth: 2 });
        }
        series.setData(cleanData);
        const parsedMarkers = JSON.parse(markersKey || '[]');
        if (parsedMarkers.length > 0) {
          try { series.setMarkers(parsedMarkers); } catch (e) { /* markers on missing times are ignored */ }
        }
        chart.timeScale().fitContent();
        // Right-edge anchor: zooming out must never leave empty space on
        // the right; clamp the visible range so the last bar stays at the
        // right edge (2 bars of breathing room).
        const lastIdx = cleanData.length - 1;
        const clampRight = (range) => {
          if (!range) return;
          if (range.to > lastIdx + 2) {
            const span = range.to - range.from;
            chart.timeScale().setVisibleLogicalRange({ from: lastIdx + 2 - span, to: lastIdx + 2 });
          }
        };
        chart.timeScale().subscribeVisibleLogicalRangeChange(clampRight);
        const bumpDraw = () => setDrawVersion(v => v + 1);
        chart.timeScale().subscribeVisibleTimeRangeChange(bumpDraw);
        chart.subscribeCrosshairMove(bumpDraw);
        if (onHoverRef.current) {
          chart.subscribeCrosshairMove((param) => {
            const cb = onHoverRef.current;
            if (!cb) return;
            if (!param || !param.time) { cb(null); return; }
            cb({
              time: String(param.time).slice(0, 10),
              x: param.point ? param.point.x : null,
              y: param.point ? param.point.y : null,
            });
          });
        }
        chartRef.current = chart;
        seriesRef.current = series;

        const ro = new ResizeObserver(() => {
          if (ref.current) chart.applyOptions({ width: ref.current.clientWidth });
        });
        ro.observe(ref.current);
        return () => { ro.disconnect(); chart.remove(); chartRef.current = null; seriesRef.current = null; };
      }, [cleanData, height, theme, color, unitLabel, type, markersKey, dateMode, logScale, autoScale, chartAccess.allowed, chartLibraryReady]);

      // --- drawing overlay ---
      const pointFromEvent = (e) => {
        const chart = chartRef.current, series = seriesRef.current, wrap = wrapRef.current;
        if (!chart || !series || !wrap) return null;
        const rect = wrap.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const y = e.clientY - rect.top;
        let time = null;
        try { time = chart.timeScale().coordinateToTime(x); } catch (err) { time = null; }
        let price = null;
        try { price = series.coordinateToPrice(y); } catch (err) { price = null; }
        if (time === null || time === undefined || price === null || price === undefined || isNaN(price)) return null;
        return { time: String(time).slice(0, 10), price };
      };
      const onOverlayDown = (e) => {
        if (!tool) return;
        const p = pointFromEvent(e);
        if (!p) return;
        if (tool === 'hline') {
          setDrawings(ds => [...ds, { id: Date.now() + Math.random(), kind: 'hline', price: p.price }]);
          setTool(null);
          return;
        }
        setDraft({ kind: tool, p1: p, p2: p });
      };
      const onOverlayMove = (e) => {
        if (!draft) return;
        const p = pointFromEvent(e);
        if (!p) return;
        setDraft(d => d ? { ...d, p2: p } : d);
      };
      const onOverlayUp = () => {
        if (!draft) return;
        setDrawings(ds => [...ds, { id: Date.now() + Math.random(), ...draft }]);
        setDraft(null);
      };
      const drawingXY = (d) => {
        const chart = chartRef.current, series = seriesRef.current;
        if (!chart || !series) return null;
        const toXY = (p) => {
          const x = chart.timeScale().timeToCoordinate(p.time);
          const y = series.priceToCoordinate(p.price);
          return (x === null || x === undefined || y === null || y === undefined) ? null : { x, y };
        };
        if (d.kind === 'hline') {
          const y = series.priceToCoordinate(d.price);
          return (y === null || y === undefined) ? null : { hlineY: y };
        }
        const a = toXY(d.p1), b = toXY(d.p2);
        return (a && b) ? { a, b } : null;
      };
      const renderDrawings = () => {
        const wrap = wrapRef.current;
        if (!wrap) return null;
        const W = wrap.clientWidth, H = wrap.clientHeight;
        const all = draft ? [...drawings, { ...draft, id: 'draft' }] : drawings;
        return (
          <svg className="absolute inset-0 pointer-events-none" width={W} height={H} style={{ zIndex: 5 }}>
            {all.map(d => {
              const xy = drawingXY(d);
              if (!xy) return null;
              if (d.kind === 'hline') {
                return (
                  <g key={d.id}>
                    <line x1={0} y1={xy.hlineY} x2={W} y2={xy.hlineY} stroke="#f59e0b" strokeWidth={1.5} strokeDasharray="6 3" />
                    <text x={W - 4} y={xy.hlineY - 4} fill="#f59e0b" fontSize={10} textAnchor="end">{toFa(Number(d.price).toFixed(2))}</text>
                  </g>
                );
              }
              if (d.kind === 'rect') {
                const x = Math.min(xy.a.x, xy.b.x), y = Math.min(xy.a.y, xy.b.y);
                return <rect key={d.id} x={x} y={y} width={Math.abs(xy.b.x - xy.a.x)} height={Math.abs(xy.b.y - xy.a.y)} fill="#2962ff22" stroke="#2962ff" strokeWidth={1.5} />;
              }
              return <line key={d.id} x1={xy.a.x} y1={xy.a.y} x2={xy.b.x} y2={xy.b.y} stroke="#00c853" strokeWidth={2} />;
            })}
          </svg>
        );
      };

      if (!chartAccess.allowed) return <PremiumChartGate onUpgrade={chartAccess.onUpgrade} />;
      if (chartLibraryError) return <div className="p-4 text-xs text-rose-400" role="status">{chartLibraryError}</div>;
      if (!chartLibraryReady || !window.LightweightCharts) return <div className="p-4 text-xs text-[var(--text-secondary)]" role="status">در حال آماده‌سازی نمودار…</div>;
      if (cleanData.length === 0) return <div className="p-6 text-center text-xs text-[var(--text-secondary)]">سری زمانی معتبری برای رسم نمودار در این بازه موجود نیست.</div>;
      return (
        <div ref={wrapRef} className={full ? 'fixed inset-0 z-[100] bg-[var(--bg-canvas)] p-4 flex flex-col' : 'relative w-full'}>
          {(enableDrawing || allowFullscreen) && (
            <div className="flex flex-wrap gap-1.5 items-center mb-1.5 text-[11px]">
              {allowFullscreen && (
                <button onClick={() => setFull(f => !f)} className="px-2 py-0.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-elevated)]">
                  {full ? '✕ خروج از تمام‌صفحه' : '⛶ تمام‌صفحه'}
                </button>
              )}
              {enableDrawing && (
                <>
                  <span className="text-[var(--text-secondary)]">ابزار ترسیم:</span>
                  <button onClick={() => setTool(t => t === 'line' ? null : 'line')} className={`px-2 py-0.5 rounded border border-[var(--border-subtle)] ${tool === 'line' ? 'bg-emerald-600 text-white' : 'bg-[var(--bg-elevated)]'}`}>╲ خط روند</button>
                  <button onClick={() => setTool(t => t === 'rect' ? null : 'rect')} className={`px-2 py-0.5 rounded border border-[var(--border-subtle)] ${tool === 'rect' ? 'bg-blue-600 text-white' : 'bg-[var(--bg-elevated)]'}`}>▭ مستطیل</button>
                  <button onClick={() => setTool(t => t === 'hline' ? null : 'hline')} className={`px-2 py-0.5 rounded border border-[var(--border-subtle)] ${tool === 'hline' ? 'bg-amber-600 text-white' : 'bg-[var(--bg-elevated)]'}`}>― خط افقی</button>
                  <button onClick={() => setDrawings(ds => ds.slice(0, -1))} disabled={drawings.length === 0} className="px-2 py-0.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-elevated)] disabled:opacity-40">↩ بازگشت</button>
                  <button onClick={() => setDrawings([])} disabled={drawings.length === 0} className="px-2 py-0.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-elevated)] disabled:opacity-40">✕ پاک کردن ترسیم‌ها</button>
                  {tool && <span className="text-amber-300">روی نمودار بکشید (ابزار فعال: {tool === 'line' ? 'خط روند' : tool === 'rect' ? 'مستطیل' : 'خط افقی'})</span>}
                </>
              )}
            </div>
          )}
          <div className="relative flex-1" style={full ? { minHeight: 0 } : undefined}>
            <div ref={ref} className="w-full" dir="ltr" />
            <div className="absolute bottom-1 right-1 z-10 flex gap-1" dir="ltr">
              <button title="مقیاس خودکار (Auto scale)" onClick={() => setAutoScale(a => !a)} className={`w-6 h-6 rounded border text-[11px] font-bold ${autoScale ? 'bg-blue-600 text-white border-blue-600' : 'bg-[var(--bg-elevated)] border-[var(--border-subtle)]'}`}>A</button>
              <button title="مقیاس لگاریتمی (Log scale)" onClick={() => setLogScale(l => !l)} className={`w-6 h-6 rounded border text-[11px] font-bold ${logScale ? 'bg-blue-600 text-white border-blue-600' : 'bg-[var(--bg-elevated)] border-[var(--border-subtle)]'}`}>L</button>
            </div>
            {enableDrawing && (
              <div
                className="absolute inset-0"
                style={{ zIndex: 4, pointerEvents: tool || draft ? 'auto' : 'none', cursor: tool ? 'crosshair' : 'default' }}
                onMouseDown={onOverlayDown}
                onMouseMove={onOverlayMove}
                onMouseUp={onOverlayUp}
                onMouseLeave={() => setDraft(null)}
              />
            )}
            {renderDrawings()}
          </div>
        </div>
      );
    }

    const IdentityBadge = ({ status }) => {
      const map = {
        verified_same_source_row: { text: 'تأییدشده (هم‌ردیف منبع)', cls: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30' },
        inferred_exact_match: { text: 'تطبیق دقیق استنتاجی', cls: 'bg-blue-500/15 text-blue-400 border-blue-500/30' },
        unlinked_record_id: { text: 'شناسه منفرد (تأییدنشده)', cls: 'bg-amber-500/15 text-amber-400 border-amber-500/30' },
        ambiguous_not_linked: { text: 'مبهم / پیوند نشده', cls: 'bg-orange-500/15 text-orange-400 border-orange-500/30' },
        source_id: { text: 'بدون اطلاعات پیوند (منبع)', cls: 'bg-slate-500/15 text-slate-400 border-slate-500/30' },
      };
      const item = map[status];
      if (!item) return <span className="px-1.5 py-0.5 text-[10px] rounded border bg-slate-500/15 text-slate-400 border-slate-500/30">{status || '—'}</span>;
      return <span className={`px-1.5 py-0.5 text-[10px] rounded border ${item.cls}`}>{item.text}</span>;
    };

    const ErrorBox = ({ error }) => error ? (
      <div role="alert" className="p-3 rounded border border-red-500/40 bg-red-500/10 text-red-300 text-xs">{error}</div>
    ) : null;

    // Shared UX primitives: sortable column header (shows the active sort
    // and is keyboard-reachable), skeleton rows for loading tables, and
    // consistent empty / loading states.
    const SortTh = ({ col, label, sortBy, sortDir, onSort, className = '' }) => {
      const active = sortBy === col;
      return (
        <th scope="col" aria-sort={active ? (sortDir === 'ASC' ? 'ascending' : 'descending') : 'none'} className={`p-2 ${className}`}>
          <button type="button" onClick={() => onSort(col)} className={`th-sort ${active ? 'is-active' : ''}`}>
            <span>{label}</span>
            <span className="th-sort-icon" aria-hidden="true">{active ? (sortDir === 'ASC' ? '▲' : '▼') : '⇅'}</span>
          </button>
        </th>
      );
    };
    const SkeletonRows = ({ cols, rows = 8 }) => (
      <>
        {Array.from({ length: rows }).map((_, r) => (
          <tr key={r} className="skeleton-row" aria-hidden="true">
            {Array.from({ length: cols }).map((__, c) => (
              <td key={c} className="p-2"><span className="skeleton" style={{ width: `${48 + ((r * 7 + c * 13) % 44)}%` }} /></td>
            ))}
          </tr>
        ))}
      </>
    );
    const EmptyState = ({ icon = '∅', title, hint, action }) => (
      <div className="empty-state">
        <span className="empty-state-icon" aria-hidden="true">{icon}</span>
        <strong>{title}</strong>
        {hint && <p>{hint}</p>}
        {action}
      </div>
    );
    const LoadingState = ({ label }) => (
      <div className="loading-state" role="status" aria-live="polite">
        <span className="loading-spinner" aria-hidden="true" />
        <span>{label}</span>
      </div>
    );
    // Row that is clickable by mouse and by keyboard (Enter / Space).
    const rowActivate = (fn) => ({
      tabIndex: 0,
      onClick: fn,
      onKeyDown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fn(e); } },
    });

    function handleSearchDropdownKeyDown(event, options, activeIndex, setActiveIndex, onSelect, onEscape, selectFirstOnEnter = true) {
      if (event.key === 'Escape') { if (onEscape) onEscape(); return; }
      if (!Array.isArray(options) || options.length === 0) return;
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        const next = event.key === 'ArrowDown'
          ? (activeIndex < 0 ? 0 : Math.min(options.length - 1, activeIndex + 1))
          : (activeIndex < 0 ? options.length - 1 : Math.max(0, activeIndex - 1));
        setActiveIndex(next);
        const listbox = event.currentTarget.parentElement?.querySelector('[role="listbox"]');
        listbox?.querySelectorAll('[role="option"]')?.[next]?.scrollIntoView?.({block:'nearest'});
        return;
      }
      if (event.key === 'Enter') {
        const next = activeIndex >= 0 ? activeIndex : (selectFirstOnEnter ? 0 : -1);
        if (next >= 0 && next < options.length) { event.preventDefault(); onSelect(options[next]); }
      }
    }

    // --- 4. Page 1: Multi-Stock Market Dashboard ---
    function MarketDashboardPage({ onOpenStock, onOpenInvestor, onOpenIndices, currency, dateMode }) {
      const savedMarketState = window.history.state?.marketDashboard || {};
      const [overview, setOverview] = useState(null);
      const [watch, setWatch] = useState({ total: 0, rows: [] });
      const [q, setQ] = useState(savedMarketState.q || '');
      const [market, setMarket] = useState(savedMarketState.market || 'ALL');
      const initialSortBy = savedMarketState.sortBy && savedMarketState.sortBy !== 'disclosed_pct' ? savedMarketState.sortBy : 'market_value';
      const [sortBy, setSortBy] = useState(initialSortBy);
      const [sortDir, setSortDir] = useState(savedMarketState.sortBy === 'disclosed_pct' ? 'DESC' : (savedMarketState.sortDir || 'DESC'));
      const [offset, setOffset] = useState(savedMarketState.offset || 0);
      const [loading, setLoading] = useState(true);
      const [error, setError] = useState('');
      const [sectorRegistry, setSectorRegistry] = useState(null);
      const [selectedSector, setSelectedSector] = useState(savedMarketState.selectedSector || '');
      const [sectorOpen, setSectorOpen] = useState(Boolean(savedMarketState.selectedSector));
      const [sectorSearch, setSectorSearch] = useState(savedMarketState.sectorSearch || '');
      const [sectorGroupQuery, setSectorGroupQuery] = useState('');
      const [activeSectorGroupIndex, setActiveSectorGroupIndex] = useState(-1);
      const limit = 50;

      useEffect(() => {
        fetch('./data/instrument_sectors.json', {cache:'no-store'})
          .then(res => { if (!res.ok) throw new Error('HTTP '+res.status); return res.json(); })
          .then(setSectorRegistry)
          .catch(() => setSectorRegistry(null));
      }, []);

      const sectorGroups = useMemo(() => {
        const groups = new Map();
        Object.values(sectorRegistry?.instruments || {}).forEach(item => {
          const code = String(item.cSecVal || '').trim();
          const label = String(item.lSecVal || '').trim();
          if (!code || !label) return;
          if (!groups.has(code)) groups.set(code, {code, label, instruments:[]});
          groups.get(code).instruments.push(item);
        });
        return [...groups.values()].map(group => ({
          ...group,
          instruments: group.instruments.sort((a,b)=>String(a.symbol||'').localeCompare(String(b.symbol||''),'fa'))
        })).sort((a,b)=>a.label.localeCompare(b.label,'fa'));
      }, [sectorRegistry]);

      const selectedSectorGroup = sectorGroups.find(group => group.code === selectedSector) || null;
      const matchingSectorGroups = sectorGroups.filter(group =>
        group.label.toLocaleLowerCase('fa').includes(sectorGroupQuery.trim().toLocaleLowerCase('fa'))
      ).slice(0, 12);
      const visibleSectorInstruments = (selectedSectorGroup?.instruments || []).filter(item => {
        const q = sectorSearch.trim().toLowerCase();
        return !q || String(item.symbol||'').toLowerCase().includes(q) ||
          String(item.lSoSecVal||'').toLowerCase().includes(q);
      });

      useEffect(() => {
        window.history.replaceState({...window.history.state,marketDashboard:{
          q,market,sortBy,sortDir,offset,selectedSector,sectorSearch,sectorGroupQuery
        }},'');
      }, [q,market,sortBy,sortDir,offset,selectedSector,sectorSearch,sectorGroupQuery]);

      useEffect(() => {
        apiFetch('/api/v1/market/overview').then(setOverview).catch(e => setError(e.message));
      }, []);

      useEffect(() => {
        const timer = setTimeout(() => {
          setLoading(true);
          const qs = new URLSearchParams({ q, market, sort_by: sortBy, sort_dir: sortDir, limit: String(limit), offset: String(offset) });
          if (selectedSector) qs.set('group_code', selectedSector);
          apiFetch(`/api/v1/market/watch?${qs.toString()}`)
            .then(res => { setWatch(res); setError(''); })
            .catch(e => setError(e.message))
            .finally(() => setLoading(false));
        }, 200);
        return () => clearTimeout(timer);
      }, [q, market, sortBy, sortDir, offset, selectedSector]);

      const toggleSort = (col) => {
        setOffset(0);
        if (sortBy === col) setSortDir(d => d === 'DESC' ? 'ASC' : 'DESC');
        else { setSortBy(col); setSortDir('DESC'); }
      };

      const sum = overview?.summary || {};

      return (
        <div className="space-y-3">
          <ErrorBox error={error} />

          <section className="stat-strip" aria-label="خلاصهٔ پایگاه داده">
            <div className="stat">
              <span className="stat-label">شرکت‌های واردشده</span>
              <strong className="stat-value num">{fmtNum(sum.total_companies ?? 0)} <small>نماد</small></strong>
              <span className="stat-sub">بورس <b className="num">{fmtNum(sum.tse_companies ?? 0)}</b> · فرابورس <b className="num">{fmtNum(sum.ifb_companies ?? 0)}</b> · نامشخص <b className="num">{fmtNum(sum.unknown_market_companies ?? 0)}</b></span>
            </div>
            <div className="stat">
              <span className="stat-label">پوشش زمانی داده</span>
              <strong className="stat-value stat-value--sm num">از {sum.earliest_date_jalali ? fmtDate(sum.earliest_date_jalali) : '—'} تا {sum.latest_date_jalali ? fmtDate(sum.latest_date_jalali) : '—'}</strong>
              <span className="stat-sub">رکوردهای سهام‌داری <b className="num">{fmtNum(sum.total_holdings_rows ?? 0)}</b></span>
            </div>
            <div className="stat">
              <span className="stat-label">آخرین به‌روزرسانی</span>
              <strong className="stat-value stat-value--sm num">{sum.last_updated_at ? fmtDateTime(sum.last_updated_at) : '—'}</strong>
              <span className="stat-sub stat-sub--ok">منبع: SQLite محلی</span>
            </div>
            <div className="stat stat--muted">
              <button type="button" className="market-index-shortcut" onClick={onOpenIndices}>شاخص‌ها</button>
              <span className="stat-sub">در دست تعمیر</span>
            </div>
          </section>

          

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-3">
            <div className="lg:col-span-8 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] overflow-hidden">
              <div className="p-2.5 border-b border-[var(--border-subtle)] flex flex-wrap justify-between items-center gap-2">
                <h2 className="text-xs font-bold">فهرست کل نمادهای واردشده ({fmtNum(watch.total)} نماد)</h2>
                <div className="market-watch-filters">
                  <input type="search" aria-label="جستجوی نماد یا شرکت در جدول" value={q} onChange={e => { setQ(e.target.value); setOffset(0); }} placeholder="جستجوی نماد یا شرکت..." className="px-2.5 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)] w-48" />
                  <select aria-label="فیلتر بازار" value={market} onChange={e => { setMarket(e.target.value); setOffset(0); }} className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)]">
                    <option value="ALL">همه بازارها</option>
                    <option value="TSE">بورس (TSE)</option>
                    <option value="IFB">فرابورس (IFB)</option>
                    <option value="UNKNOWN">تعیین‌نشده (UNKNOWN)</option>
                  </select>
                  <select aria-label="دسته‌بندی بر اساس گروه بورسی" value={selectedSector}
                    onChange={e=>{setSelectedSector(e.target.value);setOffset(0);}}
                    className="market-group-select px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)]">
                    <option value="">همهٔ گروه‌ها</option>
                    {sectorGroups.map(group=><option key={group.code} value={group.code}>{group.label}</option>)}
                  </select>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-xs text-right market-table">
                  <caption className="tloomberg-sr-only">فهرست نمادها؛ برای مرتب‌سازی روی عنوان ستون بزنید</caption>
                  <thead className="bg-[var(--bg-elevated)] text-[var(--text-secondary)] border-b border-[var(--border-subtle)]">
                    <tr>
                      <SortTh col="symbol" label="نماد" sortBy={sortBy} sortDir={sortDir} onSort={toggleSort} />
                      <th scope="col" className="p-2">نام شرکت</th>
                      <th scope="col" className="p-2 hidden sm:table-cell">بازار</th>
                      <SortTh col="total_shares" label="کل سهام" sortBy={sortBy} sortDir={sortDir} onSort={toggleSort} className="hidden lg:table-cell" />
                      <SortTh col="market_value" label="ارزش بازار" sortBy={sortBy} sortDir={sortDir} onSort={toggleSort} />
                      <SortTh col="disclosed_count" label="سهام‌دار عمده" sortBy={sortBy} sortDir={sortDir} onSort={toggleSort} className="hidden md:table-cell" />
                      <SortTh col="disclosed_pct" label="مالکیت عمده٪" sortBy={sortBy} sortDir={sortDir} onSort={toggleSort} />
                      <SortTh col="latest_date" label="آخرین تاریخ" sortBy={sortBy} sortDir={sortDir} onSort={toggleSort} className="hidden md:table-cell" />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-subtle)]">
                    {loading ? (
                      <SkeletonRows cols={8} rows={10} />
                    ) : watch.rows.length === 0 ? (
                      <tr><td colSpan="8"><EmptyState icon="⌕" title={q || market !== 'ALL' ? 'نمادی با این فیلتر پیدا نشد' : 'هنوز نمادی وارد نشده است'} hint={q || market !== 'ALL' ? 'عبارت جستجو را کوتاه‌تر کنید یا فیلتر بازار را بردارید.' : 'ابتدا پایپلاین ایمپورت را اجرا کنید.'} action={(q || market !== 'ALL') ? <button type="button" className="empty-state-action" onClick={() => { setQ(''); setMarket('ALL'); setOffset(0); }}>پاک‌کردن فیلترها</button> : null} /></td></tr>
                    ) : watch.rows.map(r => (
                      <tr key={r.symbol} {...rowActivate(() => onOpenStock(r.symbol))} className="hover:bg-[var(--bg-elevated)] cursor-pointer">
                        <td className="p-2 font-bold text-blue-400">{r.symbol}</td>
                        <td className="p-2 company-cell">{r.company_name || '—'}</td>
                        <td className="p-2 hidden sm:table-cell"><span className="px-1.5 py-0.5 rounded bg-[var(--bg-elevated)] border border-[var(--border-subtle)] text-[10px]">{r.market}</span></td>
                        <td className="p-2 num hidden lg:table-cell">{fmtNum(r.total_company_shares)}</td>
                        <td className="p-2 num" title={r.latest_price ? `آخرین قیمت: ${fmtNum(r.latest_price)} ریال (${fmtGregorianDate(r.latest_price_date)})` : 'قیمت موجود نیست'}>{r.market_value !== null && r.market_value !== undefined ? fmtMoney(r.market_value, currency) : '—'}</td>
                        <td className="p-2 num hidden md:table-cell" title={r.raw_ownership_percent_sum !== null && r.raw_ownership_percent_sum !== undefined && r.resolved_ownership_percent_sum !== null && Math.abs(r.raw_ownership_percent_sum - r.resolved_ownership_percent_sum) > 0.001 ? `تعداد خام پیش از یک‌تا‌سازی: ${toFa(r.disclosed_shareholder_count)}` : undefined}>{toFa(r.resolved_shareholder_count)}{r.resolved_status === 'review' ? <span className="text-amber-400" title={r.resolved_status_note || 'رکوردهای تکراری حل‌نشده دارد'}> ⚠</span> : ''}</td>
                        <td className="p-2 num font-semibold" title={r.raw_ownership_percent_sum !== null && r.raw_ownership_percent_sum !== undefined && r.resolved_ownership_percent_sum !== null && Math.abs(r.raw_ownership_percent_sum - r.resolved_ownership_percent_sum) > 0.001 ? `جمع خام پیش از یک‌تا‌سازی: ${fmtPct(r.raw_ownership_percent_sum)} (همان سهام‌دار با چند شناسه تکرار شده بود)` : (r.resolved_status === 'review' ? r.resolved_status_note : undefined)}>{fmtPct(r.resolved_ownership_percent_sum)}</td>
                        <td className="p-2 num text-[var(--text-secondary)] hidden md:table-cell">{fmtDate(r.latest_date_jalali)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="p-2 border-t border-[var(--border-subtle)] flex justify-between items-center text-xs">
                <span className="text-[var(--text-secondary)]">نمایش {fmtNum(watch.total === 0 ? 0 : offset + 1)} تا {fmtNum(Math.min(offset + limit, watch.total))} از {fmtNum(watch.total)}</span>
                <div className="flex gap-2">
                  <button disabled={offset === 0} onClick={() => setOffset(o => Math.max(0, o - limit))} className="px-2.5 py-1 rounded border border-[var(--border-subtle)] disabled:opacity-40">صفحه قبل</button>
                  <button disabled={offset + limit >= watch.total} onClick={() => setOffset(o => o + limit)} className="px-2.5 py-1 rounded border border-[var(--border-subtle)] disabled:opacity-40">صفحه بعد</button>
                </div>
              </div>
            </div>

            <div className="lg:col-span-4 space-y-2.5">
              <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)]">
                <h3 className="text-xs font-bold mb-2">بزرگ‌ترین تغییرات دیروز {overview?.top_changes_date_jalali ? fmtDate(overview.top_changes_date_jalali) : ''}</h3>
                <div className="space-y-1.5 text-xs">
                  {(overview?.top_ownership_changes || []).length === 0 ? (
                    <div className="text-[var(--text-secondary)]">تغییری ثبت نشده است.</div>
                  ) : overview.top_ownership_changes.map((m, i) => (
                    <div key={i} onClick={() => onOpenStock(m.symbol)} className="p-2 rounded bg-[var(--bg-elevated)] border border-[var(--border-subtle)] cursor-pointer hover:border-blue-500">
                      <div className="flex justify-between font-semibold">
                        <span className="text-blue-400">{m.symbol}</span>
                        <span className={`num ${m.shares_change > 0 ? 'text-[var(--up)]' : 'text-[var(--down)]'}`}>
                          {m.shares_change > 0 ? '+' : ''}{fmtNum(m.shares_change)}
                        </span>
                      </div>
                      <div className="text-[11px] text-[var(--text-secondary)] truncate">{m.shareholder_name}</div>
                      {m.value_rial !== null && m.value_rial !== undefined && (
                        <div className="text-[11px] num text-[var(--text-secondary)]">ارزش تغییر: {fmtMoney(m.value_rial, currency)}</div>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)]">
                <h3 className="text-xs font-bold mb-2">سهام‌داران عمده تازه‌مشاهده‌شده</h3>
                <div className="space-y-1.5 text-xs">
                  {(overview?.recently_observed_shareholders || []).map((n, i) => (
                    <div key={i} onClick={() => (n.id_scheme && n.shareholder_id && onOpenInvestor) ? onOpenInvestor(`${n.id_scheme}:${n.shareholder_id}`) : onOpenStock(n.symbol)} className="p-2 rounded bg-[var(--bg-elevated)] border border-[var(--border-subtle)] cursor-pointer" title="کلیک: پرتفوی این سهام‌دار">
                      <div className="flex justify-between">
                        <span className="font-bold text-blue-400" onClick={(e) => { e.stopPropagation(); onOpenStock(n.symbol); }}>{n.symbol}</span>
                        <span className="text-[10px] text-amber-400">اولین مشاهده در داده</span>
                      </div>
                      <div className="text-[11px] truncate">{n.shareholder_name} ({fmtPct(n.ownership_percent_calculated)})</div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      );
    }

    // --- 5. Page 2: Dynamic Stock Detail Page ---
function FollowInvestorStar({ holder, followed, busy, onToggle, compact = false }) {
      const ready = Boolean(holder?.id_scheme && holder?.shareholder_id !== null && holder?.shareholder_id !== undefined);
      return (
        <button
          type="button"
          disabled={!ready || busy}
          aria-label={followed ? 'حذف از پورتفوی من' : 'افزودن به پورتفوی من'}
          aria-pressed={Boolean(followed)}
          title={!ready ? 'شناسهٔ پایدار سرمایه‌گذار موجود نیست' : (followed ? 'در پورتفوی من؛ برای حذف کلیک کنید' : 'افزودن به پورتفوی من')}
          onClick={e => { e.stopPropagation(); onToggle(holder); }}
          className={`inline-flex items-center justify-center rounded border border-[var(--border-subtle)] ${compact ? 'w-7 h-7 text-sm' : 'w-8 h-8 text-base'} ${followed ? 'text-amber-400 border-amber-500/40 bg-amber-500/10' : 'text-[var(--text-secondary)] hover:text-amber-400'} disabled:opacity-30`}
        >
          {busy ? '…' : (followed ? '★' : '☆')}
        </button>
      );
    }

    function ProWorkspaceLocked({ onUpgrade, unavailable = false }) {
      return (
        <section className="p-6 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] text-center space-y-3 max-w-2xl mx-auto">
          <div className="text-3xl text-amber-400">◆</div>
          <h1 className="font-bold text-base">این بخش مخصوص کاربران Pro است</h1>
          <p className="text-sm text-[var(--text-secondary)]">
            {unavailable ? 'سرویس پورتفوی شخصی موقتاً در دسترس نیست؛ وضعیت اشتراک قابل تأیید نیست.' : 'برای ساخت واچ‌لیست شخصی، دنبال‌کردن شناسه‌های سرمایه‌گذاران و دریافت هشدار، اشتراک فعال تهیه کنید.'}
          </p>
          <button type="button" onClick={onUpgrade} className="px-4 py-2 rounded bg-blue-600 text-white">مشاهده طرح‌های اشتراک</button>
        </section>
      );
    }

    function ProWatchlistPage({ onOpenStock, currency }) {
      const [lists,setLists]=useState([]);
      const [activeId,setActiveId]=useState('');
      const [items,setItems]=useState([]);
      const [listName,setListName]=useState('');
      const [symbolQuery,setSymbolQuery]=useState('');
      const [suggestions,setSuggestions]=useState([]);
      const [error,setError]=useState('');
      const [notice,setNotice]=useState('');
      const [loading,setLoading]=useState(false);
      const loadLists=async()=>{
        const res=await apiFetch('/api/v1/workspace/watchlists');
        const next=res.watchlists||[]; setLists(next);
        if(!activeId && next.length) setActiveId(String(next[0].id));
        else if(activeId && !next.some(x=>String(x.id)===activeId)) setActiveId(next.length?String(next[0].id):'');
      };
      const loadItems=async(id)=>{
        if(!id){setItems([]);return;}
        const res=await apiFetch('/api/v1/workspace/watchlists/'+encodeURIComponent(id));
        setItems(res.items||[]);
      };
      useEffect(()=>{let live=true;setLoading(true);apiFetch('/api/v1/workspace/watchlists')
        .then(res=>{if(!live)return;const next=res.watchlists||[];setLists(next);if(next.length)setActiveId(String(next[0].id));})
        .catch(e=>{if(live)setError(e.message);}).finally(()=>{if(live)setLoading(false);});
        return ()=>{live=false;};
      },[]);
      useEffect(()=>{if(!activeId){setItems([]);return;}let live=true;apiFetch('/api/v1/workspace/watchlists/'+encodeURIComponent(activeId))
        .then(res=>{if(live)setItems(res.items||[]);}).catch(e=>{if(live)setError(e.message);});
        return ()=>{live=false;};
      },[activeId]);
      useEffect(()=>{
        if(!symbolQuery.trim()){setSuggestions([]);return;}
        const timer=setTimeout(()=>apiFetch('/api/v1/stocks/search?q='+encodeURIComponent(symbolQuery.trim())+'&limit=8')
          .then(res=>setSuggestions(res.results||[])).catch(()=>setSuggestions([])),200);
        return ()=>clearTimeout(timer);
      },[symbolQuery]);
      const createList=async()=>{
        if(!listName.trim())return;
        try{const res=await apiFetch('/api/v1/workspace/watchlists',{method:'POST',body:JSON.stringify({name:listName.trim()})});
          setListName('');await loadLists();setActiveId(String(res.watchlist.id));setNotice('واچ‌لیست ساخته شد.');setError('');
        }catch(e){setError(e.message);}
      };
      const addSymbol=async(sym)=>{
        if(!sym||!activeId)return;
        try{await apiFetch('/api/v1/workspace/watchlists/'+encodeURIComponent(activeId)+'/symbols',{method:'POST',body:JSON.stringify({instrument_key:sym,symbol:sym})});
          setSymbolQuery('');setSuggestions([]);setNotice('نماد به واچ‌لیست اضافه شد.');await loadItems(activeId);setError('');
        }catch(e){setError(e.message);}
      };
      const removeSymbol=async(sym)=>{
        try{await apiFetch('/api/v1/workspace/watchlists/'+encodeURIComponent(activeId)+'/symbols/'+encodeURIComponent(sym),{method:'DELETE'});
          await loadItems(activeId);
        }catch(e){setError(e.message);}
      };
      return (
        <section className="space-y-3 text-xs">
          <header className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] flex flex-wrap justify-between gap-3 items-center">
            <div><h1 className="text-base font-bold">واچ‌لیست من</h1><p className="text-[var(--text-secondary)]">چند فهرست خصوصی برای رصد نمادها، یادداشت و هشدارهای شخصی</p></div>
            <div className="flex gap-2">
              <input value={listName} onChange={e=>setListName(e.target.value)} maxLength={80} placeholder="نام فهرست جدید" className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)]"/>
              <button type="button" onClick={createList} className="px-3 py-1 rounded bg-blue-600 text-white">ساخت فهرست</button>
            </div>
          </header>
          {error&&<ErrorBox error={error}/>}
          {notice&&<p className="text-emerald-400" role="status">{notice}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <select value={activeId} onChange={e=>setActiveId(e.target.value)} className="px-3 py-2 rounded bg-[var(--bg-panel)] border border-[var(--border-subtle)]">
              <option value="">انتخاب واچ‌لیست</option>{lists.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}
            </select>
            <div className="relative flex gap-2">
              <input value={symbolQuery} onChange={e=>setSymbolQuery(e.target.value)} placeholder="جستجوی نماد..." className="px-2 py-1 rounded bg-[var(--bg-panel)] border border-[var(--border-subtle)]"/>
              <button type="button" disabled={!activeId||!symbolQuery.trim()} onClick={()=>addSymbol(symbolQuery.trim())} className="px-3 py-1 rounded bg-blue-600 text-white disabled:opacity-40">افزودن</button>
              {suggestions.length>0&&<div className="absolute z-30 top-9 right-0 w-64 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] shadow-xl">{suggestions.map(x=><button type="button" key={x.symbol} onClick={()=>addSymbol(x.symbol)} className="block w-full text-right p-2 hover:bg-[var(--bg-elevated)]"><strong className="text-blue-400">{x.symbol}</strong><span className="mr-2 text-[var(--text-secondary)]">{x.company_name||x.market}</span></button>)}</div>}
            </div>
          </div>
          <div className="rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] overflow-x-auto">
            <table className="w-full text-right">
              <thead><tr className="bg-[var(--bg-elevated)]"><th className="p-2">نماد</th><th className="p-2">شناسهٔ پایدار</th><th className="p-2">یادداشت</th><th className="p-2">عملیات</th></tr></thead>
              <tbody>{loading?<SkeletonRows cols={4} rows={4}/>:items.map(x=><tr key={x.id} className="border-t border-[var(--border-subtle)]"><td className="p-2 font-bold text-blue-400 cursor-pointer" onClick={()=>onOpenStock(x.symbol_snapshot)}>{x.symbol_snapshot}</td><td className="p-2 num text-[var(--text-secondary)]">{x.instrument_key}</td><td className="p-2">{x.note||'—'}</td><td className="p-2"><button type="button" onClick={()=>removeSymbol(x.instrument_key)} className="text-rose-400">حذف</button></td></tr>)}</tbody>
            </table>
          </div>
          {!items.length&&!loading&&<div className="p-5 text-center text-[var(--text-secondary)]">این فهرست خالی است؛ از جستجوی نماد، اولین مورد را اضافه کن.</div>}
          <p className="text-[10px] text-[var(--text-secondary)]">قیمت و ارزش لحظه‌ای از سرویس بازار خوانده می‌شود؛ این فهرست فقط تنظیمات و انتخاب‌های شخصی تو را نگه می‌دارد.</p>
        </section>
      );
    }

    function ProIdentityPortfolioPage({ currency, onOpenInvestor, onOpenStock }) {
      const [entities,setEntities]=useState([]);
      const [rules,setRules]=useState([]);
      const [events,setEvents]=useState([]);
      const [selected,setSelected]=useState('');
      const [error,setError]=useState('');
      const [loading,setLoading]=useState(false);
      const [alertType,setAlertType]=useState('position_change_pct');
      const [threshold,setThreshold]=useState('5');
      const [cooldown,setCooldown]=useState('3600');
      const [dossier,setDossier]=useState(null);
      const [dossierLoading,setDossierLoading]=useState(false);
      const [dossierError,setDossierError]=useState('');
      const loadDossier=async entity=>{
        if(!entity||entity.entity_type!=='investor')return;
        setDossierLoading(true);setDossier(null);setDossierError('');
        try{
          const result=await apiFetch('/api/v1/workspace/entities/'+encodeURIComponent(entity.id)+'/dossier');
          setDossier(result);
        }catch(error){
          setDossierError(error.message||'دریافت جزئیات سرمایه‌گذار انجام نشد.');
        }finally{
          setDossierLoading(false);
        }
      };
      const load=()=>{
        setLoading(true);
        Promise.all([apiFetch('/api/v1/workspace/entities'),apiFetch('/api/v1/workspace/alerts'),apiFetch('/api/v1/workspace/alert-events')])
          .then(([e,a,v])=>{setEntities(e.entities||[]);setRules(a.rules||[]);setEvents(v.events||[]);setError('');})
          .catch(e=>setError(e.message)).finally(()=>setLoading(false));
      };
      useEffect(()=>{load();},[]);
      const remove=async id=>{try{await apiFetch('/api/v1/workspace/entities/'+encodeURIComponent(id),{method:'DELETE'});load();}catch(e){setError(e.message);}};
      const createAlert=async()=>{
        const entity=entities.find(x=>String(x.id)===selected);
        try{await apiFetch('/api/v1/workspace/alerts',{method:'POST',body:JSON.stringify({
          scope:entity?'entity':'global',scope_id:entity?.id||null,event_type:alertType,
          threshold:{value:Number(threshold),unit:alertType.includes('pct')?'percent':'IRR'},
          cooldown_seconds:Number(cooldown),channels:['in_app'],is_enabled:true
        })});load();}catch(e){setError(e.message);}
      };
      const investors=entities.filter(x=>x.entity_type==='investor');
      const companies=entities.filter(x=>x.entity_type==='company');
      return (
        <section className="space-y-3 text-xs">
          <header className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)]">
            <h1 className="text-base font-bold">پورتفوی من</h1>
            <p className="text-[var(--text-secondary)]">ردیابی شناسه‌های سرمایه‌گذار و شرکت؛ مستقل از پرتفوی معاملاتی شخصی</p>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2 mt-3">
              <div className="p-3 rounded bg-[var(--bg-elevated)]"><small>سرمایه‌گذاران دنبال‌شده</small><div className="text-xl font-bold num">{fmtNum(investors.length)}</div></div>
              <div className="p-3 rounded bg-[var(--bg-elevated)]"><small>شرکت‌های دنبال‌شده</small><div className="text-xl font-bold num">{fmtNum(companies.length)}</div></div>
              <div className="p-3 rounded bg-[var(--bg-elevated)]"><small>قوانین هشدار</small><div className="text-xl font-bold num">{fmtNum(rules.length)}</div></div>
              <div className="p-3 rounded bg-[var(--bg-elevated)]"><small>هشدارهای ثبت‌شده</small><div className="text-xl font-bold num">{fmtNum(events.length)}</div></div>
            </div>
          </header>
          {error&&<ErrorBox error={error}/>}
          {loading&&<LoadingState label="در حال دریافت پورتفوی شخصی…"/>}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)]">
              <h2 className="font-bold mb-2">سرمایه‌گذاران دنبال‌شده</h2>
              {investors.map(x=><div key={x.id} className="flex justify-between items-center border-t border-[var(--border-subtle)] py-2 gap-2"><div className="min-w-0"><strong>{x.display_snapshot}</strong><small className="block text-[var(--text-secondary)] num">{x.id_scheme}:{x.shareholder_id}</small><p>{x.note||''}</p></div><div className="flex gap-1"><button type="button" onClick={()=>loadDossier(x)} className="px-2 py-1 border rounded border-[var(--border-subtle)]">جزئیات و ارزش</button><button type="button" onClick={()=>remove(x.id)} className="text-rose-400 px-2">حذف</button></div></div>)}
              {!investors.length&&<p className="text-[var(--text-secondary)]">هنوز سرمایه‌گذاری را دنبال نکرده‌ای. از ستاره کنار نام سهام‌دار اضافه کن.</p>}
            </div>
            <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)]">
              <h2 className="font-bold mb-2">شرکت‌های دنبال‌شده</h2>
              {companies.map(x=><div key={x.id} className="flex justify-between items-center border-t border-[var(--border-subtle)] py-2 gap-2"><div><strong>{x.display_snapshot}</strong><small className="block text-[var(--text-secondary)] num">{x.instrument_key}</small></div><button type="button" onClick={()=>onOpenStock(x.instrument_key)} className="px-2 py-1 border rounded border-[var(--border-subtle)]">صفحهٔ نماد</button><button type="button" onClick={()=>remove(x.id)} className="text-rose-400">حذف</button></div>)}
              {!companies.length&&<p className="text-[var(--text-secondary)]">از صفحهٔ نماد می‌توان شرکت را به فهرست اضافه کرد.</p>}
            </div>
          </div>
          <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-2">
            <h2 className="font-bold">ساخت آلارم</h2>
            <div className="flex flex-wrap gap-2">
              <select value={selected} onChange={e=>setSelected(e.target.value)} className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)]"><option value="">همهٔ شناسه‌ها</option>{entities.map(x=><option key={x.id} value={x.id}>{x.display_snapshot}</option>)}</select>
              <select value={alertType} onChange={e=>setAlertType(e.target.value)} className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)]"><option value="position_change_pct">تغییر درصد مالکیت</option><option value="portfolio_value_change_pct">تغییر ارزش پرتفوی</option><option value="new_position">ورود به ترکیب سهام‌داران</option></select>
              <input type="number" min="0" value={threshold} onChange={e=>setThreshold(e.target.value)} className="w-24 px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)]"/>
              <select value={cooldown} onChange={e=>setCooldown(e.target.value)} className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)]"><option value="3600">هر یک ساعت</option><option value="86400">روزانه</option><option value="604800">هفتگی</option></select>
              <button type="button" onClick={createAlert} className="px-3 py-1 rounded bg-blue-600 text-white">ثبت آلارم</button>
            </div>
            <p className="text-[10px] text-[var(--text-secondary)]">ثبت قانون فعال است؛ اجرای خودکار و ارسال اعلان پس از راه‌اندازی worker هشدار فعال می‌شود.</p>
            <div className="space-y-1">{rules.map(x=><div key={x.id} className="flex justify-between gap-2 border-t border-[var(--border-subtle)] py-2"><span>{x.event_type} · {JSON.stringify(x.threshold)}</span><span>{x.is_enabled?'فعال':'متوقف'}</span></div>)}</div>
          </div>
          <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)]">
            <h2 className="font-bold mb-2">رویدادهای آلارم</h2>
            {events.map(x=><div key={x.id} className="border-t border-[var(--border-subtle)] py-2">{x.payload?.title||x.source_event_ref||x.event_key} <small className="text-[var(--text-secondary)]">{fmtDate(x.observed_at)}</small></div>)}
            {!events.length&&<p className="text-[var(--text-secondary)]">هنوز رویدادی ثبت نشده است.</p>}
          </div>
          {dossierLoading&&<LoadingState label="در حال دریافت ارزش و ترکیب سرمایه‌گذاری…"/>}
          {dossierError&&<ErrorBox error={dossierError}/>}
          {dossier&&<div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-3">
            <div className="flex justify-between items-center gap-2"><div><h2 className="font-bold">{dossier.investor?.canonical_name||'سرمایه‌گذار'}</h2><small className="text-[var(--text-secondary)]">{dossier.investor?.id} · {dossier.investor?.verification_status||'وضعیت نامشخص'}</small></div><button type="button" onClick={()=>setDossier(null)} className="px-2 py-1 border rounded border-[var(--border-subtle)]">بستن</button></div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
              <div className="p-3 rounded bg-[var(--bg-elevated)]"><small>ارزش تأییدشده</small><div className="text-base font-bold num">{fmtMoney(dossier.summary.confirmed_combined_value_rial,currency)}</div></div>
              <div className="p-3 rounded bg-[var(--bg-elevated)]"><small>ارزش پیوند احتمالی</small><div className="text-base font-bold num">{fmtMoney(dossier.summary.probable_combined_value_rial,currency)}</div></div>
              <div className="p-3 rounded bg-[var(--bg-elevated)]"><small>موقعیت‌های تأییدشده</small><div className="text-base font-bold num">{fmtNum(dossier.summary.confirmed_companies_count)}</div></div>
              <div className="p-3 rounded bg-[var(--bg-elevated)]"><small>بدون قیمت</small><div className="text-base font-bold num">{fmtNum(dossier.summary.positions_missing_price_count)}</div></div>
            </div>
            <p className="text-[10px] text-[var(--text-secondary)]">ارزش بر پایه افشاهای سهام‌داری و قیمت معتبر است، نه NAV حساب معاملاتی. ارزش پیوندهای احتمالی جدا گزارش شده و تغییر افشا اثبات معامله نیست.</p>
            <div className="overflow-x-auto"><table className="w-full text-right"><thead><tr className="bg-[var(--bg-elevated)]"><th className="p-2">نماد</th><th className="p-2">سهام</th><th className="p-2">درصد</th><th className="p-2">قیمت / تاریخ</th><th className="p-2">ارزش (ریال)</th><th className="p-2">طبقه</th></tr></thead><tbody>
              {[...(dossier.confirmed_positions||[]).map(x=>({...x,_tier:'تأییدشده'})),...(dossier.probable_positions||[]).map(x=>({...x,_tier:'پیوند احتمالی'}))].map((x,i)=><tr key={x.symbol+':'+i} className="border-t border-[var(--border-subtle)]"><td className="p-2 font-semibold text-blue-400 cursor-pointer" onClick={()=>onOpenStock(x.symbol)}>{x.symbol}</td><td className="p-2 num">{fmtNum(x.shares)}</td><td className="p-2 num">{x.ownership_percent_calculated==null?'—':fmtPct(x.ownership_percent_calculated)}</td><td className="p-2 num">{x.price==null?'—':fmtNum(x.price)}<small className="block text-[var(--text-secondary)]">{x.price_date_jalali||'—'}</small></td><td className="p-2 num">{x.holding_value_rial==null?'—':fmtMoney(x.holding_value_rial,'IRR')}</td><td className="p-2">{x.valuation_status==='valued'?'قیمت‌گذاری شد':'بدون قیمت'} · {x._tier}</td></tr>)}
            </tbody></table></div>
          </div>}
          <div className="text-[10px] text-[var(--text-secondary)]">جمع ارزش چند سرمایه‌گذار دنبال‌شده ممکن است به‌دلیل سهام مشترک دوباره‌شماری شود؛ ارتباطات بین شناسه‌ها هنوز از API مالکیت متصل نشده است.</div>
        </section>
      );
    }

function StockDetailPage({ symbol, currency, theme, dateMode, onOpenInvestor }) {
      const [detail, setDetail] = useState(null);
      const [followedEntities, setFollowedEntities] = useState(new Set());
      const [followBusy, setFollowBusy] = useState({});
      const [followNotice, setFollowNotice] = useState('');
      useEffect(() => {
        let active = true;
        apiFetch('/api/v1/workspace/entities?entity_type=investor')
          .then(res => { if (active) setFollowedEntities(new Set((res.entities || []).map(e => e.stable_entity_key))); })
          .catch(() => { if (active) setFollowedEntities(new Set()); });
        return () => { active = false; };
      }, []);
      const toggleFollow = async (holder) => {
        if (!holder?.id_scheme || holder?.shareholder_id === null || holder?.shareholder_id === undefined) return;
        const key = `investor:${holder.id_scheme}:${holder.shareholder_id}`;
        if (followBusy[key]) return;
        const wasFollowed = followedEntities.has(key);
        setFollowBusy(prev => ({...prev,[key]:true}));
        setFollowNotice('');
        try {
          if (wasFollowed) {
            const res = await apiFetch('/api/v1/workspace/entities?entity_type=investor');
            const entity = (res.entities || []).find(e => e.stable_entity_key === key);
            if (entity) await apiFetch(`/api/v1/workspace/entities/${encodeURIComponent(entity.id)}`,{method:'DELETE'});
            setFollowedEntities(prev => { const next=new Set(prev); next.delete(key); return next; });
          } else {
            await apiFetch('/api/v1/workspace/entities',{method:'POST',body:JSON.stringify({
              entity_type:'investor',id_scheme:holder.id_scheme,shareholder_id:String(holder.shareholder_id),
              display_name:holder.shareholder_name || 'سهام‌دار بدون نام'
            })});
            setFollowedEntities(prev => new Set(prev).add(key));
          }
          setFollowNotice(wasFollowed ? 'شناسه از پورتفوی من حذف شد.' : 'شناسه به پورتفوی من اضافه شد.');
        } catch (error) {
          setFollowNotice(error.message || 'ذخیره انجام نشد.');
        } finally {
          setFollowBusy(prev => { const next={...prev}; delete next[key]; return next; });
        }
      };
      const [holdersRes, setHoldersRes] = useState({ total: 0, rows: [], date_jalali: null });
      const [selectedDate, setSelectedDate] = useState('');
      const [seriesRes, setSeriesRes] = useState({ company_series: [], company_shares_series: [], holder_series: [], events: [] });
      const [selectedHolder, setSelectedHolder] = useState('');
      const [actions, setActions] = useState([]);
      const [quality, setQuality] = useState(null);
      const [prices, setPrices] = useState([]);
      const [chartType, setChartType] = useState('candlestick');
      const [chartMetric, setChartMetric] = useState('pct');
      const [tab, setTab] = useState('overview');
      const [sortBy, setSortBy] = useState('shares');
      const [loading, setLoading] = useState(false);
      const [error, setError] = useState('');

      useEffect(() => {
        if (!symbol) return;
        setLoading(true);
        setSelectedDate('');
        setSelectedHolder('');
        Promise.all([
          apiFetch(`/api/v1/stocks/${encodeURIComponent(symbol)}`),
          apiFetch(`/api/v1/stocks/${encodeURIComponent(symbol)}/ownership-series`),
          apiFetch(`/api/v1/stocks/${encodeURIComponent(symbol)}/corporate-actions`),
          apiFetch(`/api/v1/stocks/${encodeURIComponent(symbol)}/data-quality`),
          apiFetch(`/api/v1/stocks/${encodeURIComponent(symbol)}/prices`).catch(() => ({ prices: [] })),
        ])
          .then(([d, ser, ca, dq, pr]) => {
            setDetail(d);
            setSeriesRes(ser);
            setActions(ca.corporate_actions || []);
            setQuality(dq);
            setPrices(pr.prices || []);
            setError('');
          })
          .catch(e => setError(e.message))
          .finally(() => setLoading(false));
      }, [symbol]);

      useEffect(() => {
        if (!symbol) return;
        const qs = new URLSearchParams({ sort_by: sortBy, sort_dir: 'DESC', limit: '100' });
        if (selectedDate) qs.set('date_jalali', selectedDate);
        apiFetch(`/api/v1/stocks/${encodeURIComponent(symbol)}/shareholders?${qs.toString()}`)
          .then(setHoldersRes)
          .catch(() => {});
      }, [symbol, selectedDate, sortBy]);

      useEffect(() => {
        if (!symbol) return;
        const qs = new URLSearchParams();
        if (selectedHolder) {
          const [scheme, shId] = selectedHolder.split('|');
          qs.set('id_scheme', scheme);
          qs.set('shareholder_id', shId);
        }
        apiFetch(`/api/v1/stocks/${encodeURIComponent(symbol)}/ownership-series?${qs.toString()}`)
          .then(setSeriesRes)
          .catch(() => {});
      }, [symbol, selectedHolder]);

      // One marker per DATE (not per event): hovering a marker opens a
      // small popup with every event of that day. Marker text is EMPTY:
      // texts on dense daily markers overlapped into an unreadable pile.
      // Only REAL share changes are events here (increase/decrease):
      // a first observation ('new') or an unchanged row is not a buy/sell.
      const eventsByDate = useMemo(() => {
        const byDate = new Map();
        for (const ev of (seriesRes.events || [])) {
          if (!ev.date_gregorian) continue;
          if (ev.change_type !== 'increase' && ev.change_type !== 'decrease') continue;
          const d = String(ev.date_gregorian).slice(0, 10);
          if (!byDate.has(d)) byDate.set(d, { events: [], capitalIncreases: [] });
          byDate.get(d).events.push(ev);
        }
        for (const ca of actions) {
          if (!ca.event_date_gregorian) continue;
          if (ca.action_type !== 'capital_increase') continue;
          const d = String(ca.event_date_gregorian).slice(0, 10);
          if (!byDate.has(d)) byDate.set(d, { events: [], capitalIncreases: [] });
          byDate.get(d).capitalIncreases.push(ca);
        }
        return byDate;
      }, [seriesRes.events, actions]);
      const [hoveredDay, setHoveredDay] = useState(null);
      const [hoveredPriceDay, setHoveredPriceDay] = useState(null);
      // Toggle to hide the event circles / capital-increase triangles.
      const [showMarkers, setShowMarkers] = useState(true);
      const eventMarkers = useMemo(() => {
        const out = [];
        for (const [d, day] of eventsByDate) {
          if (day.events.length === 0) continue;
          const net = day.events.reduce((s, ev) => s + (ev.shares_change || 0), 0);
          out.push({
            time: d,
            position: net >= 0 ? 'aboveBar' : 'belowBar',
            color: net >= 0 ? '#00c853' : '#ff3d00',
            shape: 'circle',
            text: '',
          });
        }
        for (const ca of actions) {
          if (!ca.event_date_gregorian) continue;
          if (ca.action_type !== 'capital_increase') continue;
          out.push({
            time: ca.event_date_gregorian,
            position: 'aboveBar',
            color: '#f59e0b',
            shape: 'arrowUp',
            text: '',
          });
        }
        return out.sort((a, b) => a.time.localeCompare(b.time));
      }, [eventsByDate, actions, currency]);
      const priceCapMarkers = useMemo(() => actions
        .filter(ca => ca.event_date_gregorian && ca.action_type === 'capital_increase')
        .map(ca => ({
          time: ca.event_date_gregorian,
          position: 'aboveBar',
          color: '#f59e0b',
          shape: 'arrowUp',
          text: '',
        })), [actions]);
      const priceCloseSeries = useMemo(() => prices.map(p => ({ time: p.time, value: p.close })), [prices]);
      // Holders, backend-resolved: the same holder under several id
      // schemes counts once (the backend's group_key decides); the
      // merged count and the resolution basis are shown per holder.
      const dedupedHolders = useMemo(() => resolvedHolders(holdersRes), [holdersRes]);
      const unquantifiedNames = useMemo(() => unquantifiedHolders(holdersRes), [holdersRes]);

      if (!symbol) return <EmptyState icon="⌕" title="هنوز نمادی انتخاب نشده است" hint="از نمای کلی بازار یا نوار جستجوی بالای صفحه یک نماد را انتخاب کنید." />;
      if (loading) return <LoadingState label={`در حال دریافت اطلاعات نماد ${symbol}…`} />;
      if (error) return <ErrorBox error={error} />;
      if (!detail) return null;

      const inst = detail.instrument;
      const snap = detail.latest_snapshot || {};
      // The "چارت": rises when the major holders buy, falls when they sell.
      // Percent by default; shares shows the deduped total share count.
      // A selected holder shows only that holder's percent series.
      const chartData = selectedHolder
        ? seriesRes.holder_series
        : (chartMetric === 'shares' ? seriesRes.company_shares_series : seriesRes.company_series);
      const chartUnit = selectedHolder || chartMetric === 'pct' ? '٪' : 'سهم';
      const CHANGE_TYPE_FA = {
        new: 'جدید',
        increase: 'افزایش',
        decrease: 'کاهش',
        unchanged: 'بدون تغییر',
        unknown: 'نامشخص',
      };
      const ACTION_TYPE_FA = {
        capital_increase: 'افزایش سرمایه',
        price_adjustment: 'تعدیل قیمت',
      };
      const COMPLETENESS_FA = {
        complete_by_reported_percent: 'کامل (بر اساس درصد گزارش‌شده)',
        partial_major_holders_only: 'فقط سهام‌داران عمده',
        inconsistent_sum_over_100_percent: 'جمع مالکیت بیش از ۱۰۰٪ (داده تکراری)',
        no_holder_observations: 'بدون مشاهده سهام‌دار',
        holders_only_total_shares_unavailable: 'بدون کل سهام شرکت',
      };
      const mergedHoldersCount = (holdersRes.total || holdersRes.rows.length) - dedupedHolders.length;

      return (
        <div className="space-y-3">
          <div className="stock-hero">
            <div className="stock-identity">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-base font-bold text-blue-400">{inst.symbol}</h1>
                <span className="text-sm font-bold">{inst.company_name || 'نام شرکت ثبت نشده'}</span>
                <span className="px-2 py-0.5 text-[10px] rounded bg-blue-500/15 text-blue-400">{inst.market}</span>
                {snap.data_completeness && <span className="px-2 py-0.5 text-[10px] rounded bg-amber-500/15 text-amber-300" title={snap.data_completeness}>{COMPLETENESS_FA[snap.data_completeness] || snap.data_completeness}</span>}
              </div>
              <div className="stock-meta text-[11px] text-[var(--text-secondary)] mt-1">
                ins_code: <span className="num">{inst.ins_code || '—'}</span> | ISIN: <span className="num">{inst.cisin || '—'}</span> | بازه داده: <span className="num">{fmtDate(inst.first_holding_date_jalali)} تا {fmtDate(inst.latest_holding_date_jalali)}</span>
              </div>
            </div>

            <div className="stock-kpis">
              <div className="stock-kpi stock-kpi--price" title={snap.latest_price_date ? `تاریخ آخرین قیمت: ${fmtGregorianDate(snap.latest_price_date)}` : undefined}>
                <div className="text-[var(--text-secondary)]">آخرین قیمت</div>
                <div className="font-bold num">{snap.latest_price !== null && snap.latest_price !== undefined ? fmtMoney(snap.latest_price, currency) : '—'}</div>
              </div>
              <div className="stock-kpi">
                <div className="text-[var(--text-secondary)]">کل سهام شرکت</div>
                <div className="font-bold num">{fmtNum(snap.total_company_shares ?? inst.current_issued_shares)}</div>
              </div>
              <div className="stock-kpi" title={snap.latest_price ? `آخرین قیمت: ${fmtNum(snap.latest_price)} ریال (${fmtGregorianDate(snap.latest_price_date)})` : 'قیمت موجود نیست'}>
                <div className="text-[var(--text-secondary)]">ارزش بازار</div>
                <div className="font-bold num">{snap.market_value !== null && snap.market_value !== undefined ? fmtMoney(snap.market_value, currency) : '—'}</div>
              </div>
              <div className="stock-kpi">
                <div className="text-[var(--text-secondary)]">سهام‌داران عمده افشاشده</div>
                <div className="font-bold num" title={snap.raw_disclosed_shareholder_count !== null && snap.raw_disclosed_shareholder_count !== undefined && snap.raw_disclosed_shareholder_count !== snap.disclosed_shareholder_count ? `تعداد خام پیش از یک‌تا‌سازی: ${toFa(snap.raw_disclosed_shareholder_count)}` : undefined}>{toFa(snap.disclosed_shareholder_count)}</div>
              </div>
              <div className="stock-kpi" title={snap.total_shareholder_count_note || undefined}>
                <div className="text-[var(--text-secondary)]">کل سهام‌داران شرکت</div>
                <div className="font-bold text-amber-400">{snap.total_shareholder_count !== null && snap.total_shareholder_count !== undefined ? (snap.total_shareholder_count_note ? `≥ ${fmtNum(snap.total_shareholder_count)}` : fmtNum(snap.total_shareholder_count)) : '—'}</div>
                {snap.total_shareholder_count_note && <div className="text-[10px] text-amber-300">حداقل (ثبت نشده)</div>}
              </div>
              <div className="stock-kpi" title={snap.raw_ownership_percent_sum !== null && snap.raw_ownership_percent_sum !== undefined && snap.disclosed_ownership_percent_sum !== null && Math.abs(snap.raw_ownership_percent_sum - snap.disclosed_ownership_percent_sum) > 0.001 ? `جمع خام پیش از یک‌تا‌سازی: ${fmtPct(snap.raw_ownership_percent_sum)} (همان سهام‌دار با چند شناسه تکرار شده بود)` : (snap.status === 'review' ? snap.status_note : undefined)}>
                <div className="text-[var(--text-secondary)]">جمع مالکیت عمده</div>
                <div className="font-bold num">{fmtPct(snap.disclosed_ownership_percent_sum)}{snap.status === 'review' ? <span className="text-amber-400 text-xs" title={snap.status_note || undefined}> ⚠</span> : ''}</div>
              </div>
              <div className="stock-kpi" title="۱۰۰ منهای جمع مالکیت عمدهٔ افشاشده — سهامی که در بازار آزاد دست مردم است و قابل معامله است">
                <div className="text-[var(--text-secondary)]">سهام شناور</div>
                <div className="font-bold num text-emerald-400">{snap.status === 'ok' && snap.disclosed_ownership_percent_sum !== null && snap.disclosed_ownership_percent_sum !== undefined && Number(snap.disclosed_ownership_percent_sum) >= 0 && Number(snap.disclosed_ownership_percent_sum) <= 100 ? fmtPct(100 - snap.disclosed_ownership_percent_sum) : '—'}</div>
              </div>
            </div>
          </div>

          <div role="tablist" aria-label="بخش‌های صفحهٔ نماد" className="tab-bar">
            {[
              ['overview', 'نمودار و تاریخچه شرکت'],
              ['holders', `سهام‌داران عمده (${toFa(dedupedHolders.length)})`],
              ['events', `رویدادهای ورود/خروج و تغییر (${toFa(seriesRes.events?.length || 0)})`],
              ['actions', `افزایش سرمایه (${toFa(actions.filter(a => a.action_type === 'capital_increase').length)})`],
              ['quality', 'کیفیت داده و مغایرت‌ها'],
            ].map(([id, label]) => (
              <button key={id} role="tab" aria-selected={tab === id} onClick={() => setTab(id)} className={`tab-item ${tab === id ? 'is-active' : ''}`}>
                {label}
              </button>
            ))}
          </div>

          {tab === 'overview' && (
            <div className="space-y-3">
              <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-2">
                <div className="flex flex-wrap justify-between items-center gap-2 text-xs">
                  <h2 className="font-bold">نمودار قیمت نماد</h2>
                  <div className="flex flex-wrap gap-1.5 items-center">
                    <span className="text-[var(--text-secondary)]">نوع نمودار:</span>
                    {[
                      ['candlestick', 'کندلی'],
                      ['area', 'ناحیه‌ای'],
                      ['line', 'خطی'],
                      ['bar', 'میله‌ای'],
                    ].map(([id, label]) => (
                      <button key={id} onClick={() => setChartType(id)} className={`px-2 py-0.5 rounded border border-[var(--border-subtle)] ${chartType === id ? 'bg-blue-600 text-white' : 'bg-[var(--bg-elevated)]'}`}>{label}</button>
                    ))}
                    <span className="text-[var(--text-secondary)]">({toFa(prices.length)} روز معاملاتی)</span>
                    <label className="flex items-center gap-1 cursor-pointer" title="نمایش/پنهان کردن دایره‌ها و مثلث‌های رویداد روی نمودار">
                      <input type="checkbox" checked={showMarkers} onChange={e => setShowMarkers(e.target.checked)} /> نمایش رویدادها
                    </label>
                  </div>
                </div>
                <div className="relative">
                  <LWChart data={priceCloseSeries} ohlc={prices} type={chartType} height={320} theme={theme} color="#2962ff" unitLabel="ریال" markers={showMarkers ? priceCapMarkers : []} dateMode={dateMode} enableDrawing={true} onHover={setHoveredPriceDay} />
                  {hoveredPriceDay && eventsByDate.get(hoveredPriceDay.time) && (
                    <div className="absolute top-2 right-2 z-10 w-80 max-w-[90%] max-h-64 overflow-y-auto p-2.5 rounded border border-amber-500/50 bg-[var(--bg-panel)] shadow-lg text-[11px] space-y-1.5">
                      <div className="flex justify-between items-center">
                        <span className="font-bold">رویدادهای {fmtGregorianDate(hoveredPriceDay.time)} ({toFa(eventsByDate.get(hoveredPriceDay.time).events.length)} رویداد)</span>
                        <button onClick={() => setHoveredPriceDay(null)} className="px-1.5 rounded border border-[var(--border-subtle)]">✕</button>
                      </div>
                      {eventsByDate.get(hoveredPriceDay.time).capitalIncreases.map((ca, i) => (
                        <div key={`ca-${i}`} className="text-amber-300">▲ افزایش سرمایه{ca.capital_increase_ratio ? ` ×${toFa(Number(ca.capital_increase_ratio).toFixed(2))}` : ''} — تعداد سهام زیاد می‌شود ولی درصد مالکیت ممکن است تغییر نکند (رقیق‌شدن)</div>
                      ))}
                      {eventsByDate.get(hoveredPriceDay.time).events.map((ev, i) => (
                        <div key={i} className="border-t border-[var(--border-subtle)] pt-1">
                          <div className="font-semibold">{ev.shareholder_name} {(ev.shares_change || 0) > 0 ? 'خرید' : 'فروش'}</div>
                          <div className="num">{fmtNum(Math.abs(ev.shares_change || 0))} سهم ({fmtPct(ev.ownership_percent_calculated)})</div>
                          <div className="num text-[var(--text-secondary)]">ارزش روز: {ev.value_rial !== null && ev.value_rial !== undefined ? fmtMoney(ev.value_rial, currency) : '—'}</div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
                <details className="help-details"><summary>راهنمای نمودار و ابزارهای ترسیم</summary><div className="text-[11px] text-[var(--text-secondary)]">▲ روی نمودار یعنی افزایش سرمایه — روی مثلث نگه دارید تا جزئیات آن روز را ببینید. با دکمه «تمام‌صفحه» نمودار بزرگ می‌شود و با ابزارهای ترسیم (خط روند، مستطیل، خط افقی) می‌توانید روی آن تحلیل کنید. دکمه‌های A (مقیاس خودکار) و L (لگاریتمی) پایین-راست نمودار هستند.</div></details>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-12 gap-3">
                <div className="lg:col-span-8 p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-2">
                  <div className="flex flex-wrap justify-between items-center gap-2 text-xs">
                    <h2 className="font-bold">چارت</h2>
                    <div className="flex flex-wrap gap-1.5 items-center">
                      <button onClick={() => setChartMetric('pct')} disabled={!!selectedHolder} className={`px-2 py-0.5 rounded border border-[var(--border-subtle)] ${chartMetric === 'pct' ? 'bg-blue-600 text-white' : 'bg-[var(--bg-elevated)]'} disabled:opacity-40`}>درصد مالکیت</button>
                      <button onClick={() => setChartMetric('shares')} disabled={!!selectedHolder} className={`px-2 py-0.5 rounded border border-[var(--border-subtle)] ${chartMetric === 'shares' ? 'bg-blue-600 text-white' : 'bg-[var(--bg-elevated)]'} disabled:opacity-40`}>تعداد سهام</button>
                      <label className="flex items-center gap-1 cursor-pointer" title="نمایش/پنهان کردن دایره‌ها و مثلث‌های رویداد روی نمودار">
                        <input type="checkbox" checked={showMarkers} onChange={e => setShowMarkers(e.target.checked)} /> نمایش رویدادها
                      </label>
                      <select value={selectedHolder} onChange={e => setSelectedHolder(e.target.value)} className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)] max-w-xs">
                        <option value="">جمع مالکیت عمده افشاشده شرکت</option>
                        {dedupedHolders.map(h => (
                          <option key={`${h.id_scheme}|${h.shareholder_id}`} value={`${h.id_scheme}|${h.shareholder_id}`}>
                            {h.shareholder_name} ({fmtPct(h.ownership_percent_calculated)})
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                  <div className="relative">
                    <LWChart data={chartData} height={270} theme={theme} color={selectedHolder ? '#00c853' : '#2962ff'} unitLabel={chartUnit} markers={showMarkers ? eventMarkers : []} dateMode={dateMode} onHover={setHoveredDay} />
                    {hoveredDay && eventsByDate.get(hoveredDay.time) && (
                      <div className="absolute top-2 right-2 z-10 w-80 max-w-[90%] max-h-64 overflow-y-auto p-2.5 rounded border border-blue-500/50 bg-[var(--bg-panel)] shadow-lg text-[11px] space-y-1.5">
                        <div className="flex justify-between items-center">
                          <span className="font-bold">رویدادهای {fmtGregorianDate(hoveredDay.time)} ({toFa(eventsByDate.get(hoveredDay.time).events.length)} رویداد)</span>
                          <button onClick={() => setHoveredDay(null)} className="px-1.5 rounded border border-[var(--border-subtle)]">✕</button>
                        </div>
                        {eventsByDate.get(hoveredDay.time).capitalIncreases.map((ca, i) => (
                          <div key={`ca-${i}`} className="text-amber-300">▲ افزایش سرمایه{ca.capital_increase_ratio ? ` ×${toFa(Number(ca.capital_increase_ratio).toFixed(2))}` : ''} — تعداد سهام زیاد می‌شود ولی درصد مالکیت ممکن است تغییر نکند (رقیق‌شدن)</div>
                        ))}
                        {eventsByDate.get(hoveredDay.time).events.map((ev, i) => (
                          <div key={i} className="border-t border-[var(--border-subtle)] pt-1">
                            <div className="font-semibold">{ev.shareholder_name} {(ev.shares_change || 0) > 0 ? 'خرید' : 'فروش'}</div>
                            <div className="num">{fmtNum(Math.abs(ev.shares_change || 0))} سهم ({fmtPct(ev.ownership_percent_calculated)})</div>
                            <div className="num text-[var(--text-secondary)]">ارزش روز: {ev.value_rial !== null && ev.value_rial !== undefined ? fmtMoney(ev.value_rial, currency) : '—'}</div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                  <details className="help-details">
                  <summary>راهنمای خواندن نمودار</summary>
                  <div className="text-[11px] text-[var(--text-secondary)]">
                    نمودار تغییرات سهام‌داران: وقتی سهام‌داران می‌خرند بالا می‌رود و وقتی می‌فروشند پایین می‌آید (محور افقی: زمان، محور عمودی: {chartMetric === 'shares' && !selectedHolder ? 'تعداد سهام' : 'درصد مالکیت'}).
                    {selectedHolder ? ' برای سهام‌دار انتخاب‌شده فقط درصد نمایش داده می‌شود.' : ''}
                    {' '}● سبز/قرمز روی نمودار فقط روزهای خرید/فروش واقعی را نشان می‌دهد (اولین مشاهده یا روز بدون تغییر، رویداد ندارد) — روی نقطه نگه دارید تا تعداد و جزئیات رویدادهای آن روز را در پنجرهٔ کوچک ببینید؛ ▲ یعنی افزایش سرمایه (فقط افزایش سرمایهٔ واقعی، نه تعدیل قیمت) — روی مثلث هم نگه دارید تا جزئیاتش را ببینید. دکمه‌های A (مقیاس خودکار) و L (لگاریتمی) پایین-راست نمودار هستند.
                  </div>
                  </details>
                </div>

                <div className="lg:col-span-4 p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-2 text-xs">
                  <h3 className="font-bold">تاریخچه سرمایه و تمرکز</h3>
                  <div className="max-h-60 overflow-y-auto">
                    <table className="w-full text-[11px]">
                      <thead className="bg-[var(--bg-elevated)] text-[var(--text-secondary)]">
                        <tr>
                          <th className="p-1.5 text-right">تاریخ</th>
                          <th className="p-1.5 text-right" title="تعداد سهام‌داران عمدهٔ افشاشده در آن روز، پس از یک‌تا‌سازی رکوردهای تکراری (همان سهام‌دار با چند شناسه یک بار شمرده شده است)">تعداد عمده ⓘ</th>
                          <th className="p-1.5 text-right" title="جمع درصد مالکیت همان سهام‌داران عمده در آن روز، پس از یک‌تا‌سازی؛ اگر همان سهام‌دار با چند شناسه تکرار شده باشد فقط یک بار شمرده می‌شود">درصد٪ ⓘ</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--border-subtle)]">
                        {detail.company_history.map(c => (
                          <tr key={c.date_jalali}>
                            <td className="p-1.5 num">{fmtDate(c.date_jalali)}</td>
                            <td className="p-1.5 num" title={c.raw_shareholder_count !== null && c.raw_shareholder_count !== undefined && c.raw_shareholder_count !== c.disclosed_shareholder_count ? `تعداد خام پیش از یک‌تا‌سازی: ${toFa(c.raw_shareholder_count)}` : 'تعداد سهام‌داران عمدهٔ یک‌تا‌شده'}>{toFa(c.disclosed_shareholder_count)}{c.raw_shareholder_count !== null && c.raw_shareholder_count !== undefined && c.raw_shareholder_count !== c.disclosed_shareholder_count ? <span className="text-[var(--text-secondary)]"> (خام: {toFa(c.raw_shareholder_count)})</span> : ''}</td>
                            <td className="p-1.5 num font-semibold" title={c.raw_ownership_percent_sum !== null && c.raw_ownership_percent_sum !== undefined && Math.abs(c.raw_ownership_percent_sum - c.disclosed_ownership_percent_sum) > 0.001 ? `جمع خام پیش از یک‌تا‌سازی: ${fmtPct(c.raw_ownership_percent_sum)}` : 'جمع درصد مالکیت سهام‌داران عمدهٔ یک‌تا‌شده'}>{fmtPct(c.disclosed_ownership_percent_sum)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div className="p-2 rounded bg-slate-800/50 border border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]">
                    «تعداد عمده» یعنی چند سهام‌دار عمده در آن روز افشا شده‌اند و «درصد» یعنی مجموع مالکیت همان‌ها؛ هر دو پس از یک‌تا‌سازی رکوردهای تکراری محاسبه می‌شوند. با نگه داشتن نشانگر روی ستون‌ها توضیح کامل را ببینید.
                  </div>
                </div>
              </div>

              <div className="rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] overflow-x-auto">
                <div className="p-2.5 border-b border-[var(--border-subtle)] flex flex-wrap justify-between items-center gap-2 text-xs">
                  <span className="font-bold">سهام‌داران عمده ({toFa(dedupedHolders.length)} سهام‌دار یک‌تا‌شده از {toFa(holdersRes.total || holdersRes.rows.length)} رکورد)</span>
                  <span className="text-[var(--text-secondary)]">به ترتیب درصد مالکیت — برای جدول کامل، تب «سهام‌داران عمده» را باز کنید</span>
                </div>
                <table className="w-full text-xs text-right">
                  <thead className="bg-[var(--bg-elevated)] text-[var(--text-secondary)]">
                    <tr>
                      
                    
                    <th className="p-2">★</th>
                    <th className="p-2">نام سهام‌دار</th>
                      <th className="p-2">نوع</th>
                      <th className="p-2">تعداد سهام</th>
                      <th className="p-2">درصد مالکیت</th>
                      <th className="p-2">تغییر سهام</th>
                      <th className="p-2">ارزش</th>
                      <th className="p-2">هویت</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-subtle)]">
                    {dedupedHolders.slice(0, 15).map(h => (
                      <tr key={`${h.id_scheme}-${h.shareholder_id}`} {...rowActivate(() => onOpenInvestor && onOpenInvestor(`${h.id_scheme}:${h.shareholder_id}`))} className="cursor-pointer hover:bg-[var(--bg-elevated)]" title="کلیک: پرتفوی این سهام‌دار">
                      <td className="p-2"><FollowInvestorStar holder={h} followed={followedEntities.has(`investor:${h.id_scheme}:${h.shareholder_id}`)} busy={Boolean(followBusy[`investor:${h.id_scheme}:${h.shareholder_id}`])} onToggle={toggleFollow} compact /></td>
                      <td className="p-2 font-semibold">{h.shareholder_name}{h._merged > 1 ? <span className="text-[10px] text-[var(--text-secondary)]"> ({toFa(h._merged)} رکورد یک‌تا شد — {BASIS_FA[h.basis] || h.basis})</span> : ''}{h.unresolved ? <span className="text-[10px] text-amber-400" title="رکورد دیگری با همین سهام و نام وجود دارد که هویتش حل نشده؛ جمع ممکن است مضاعف باشد"> ⚠ نیاز به بررسی</span> : ''}</td>
                        <td className="p-2">{h.shareholder_type === 'legal' ? 'حقوقی' : h.shareholder_type === 'individual' ? 'حقیقی' : '—'}</td>
                        <td className="p-2 num">{fmtNum(h.shares)}</td>
                        <td className="p-2 num">
                          <div>{fmtPct(h.ownership_percent_reported)}</div>
                          <div className="text-[var(--text-secondary)] text-[10px]">محاسبه: {fmtPct(h.ownership_percent_calculated)}</div>
                        </td>
                        <td className={`p-2 num ${h.shares_change > 0 ? 'text-[var(--up)]' : h.shares_change < 0 ? 'text-[var(--down)]' : ''}`}>
                          {h.shares_change === null ? (h.entry_status === 'first_observed_unconfirmed' ? 'اولین مشاهده' : '—') : `${h.shares_change > 0 ? '+' : ''}${fmtNum(h.shares_change)}`}
                        </td>
                        <td className="p-2 num">{h.market_value !== null ? fmtMoney(h.market_value, currency) : (h.price !== null && h.shares !== null ? fmtMoney(h.shares * h.price, currency) : '—')}</td>
                        <td className="p-2"><IdentityBadge status={h.identity_status} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === 'holders' && (
            <div className="rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] overflow-x-auto">
              <div className="p-2.5 border-b border-[var(--border-subtle)] flex flex-wrap justify-between items-center gap-2 text-xs">
                <div className="flex items-center gap-2">
                  <span className="font-bold">ترکیب سهام‌داران عمده در تاریخ:</span>
                  <select value={selectedDate || holdersRes.date_jalali || ''} onChange={e => setSelectedDate(e.target.value)} className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)] num">
                    {detail.available_dates.map(d => <option key={d} value={d}>{fmtDate(d)}</option>)}
                  </select>
                  {mergedHoldersCount > 0 && <span className="text-[var(--text-secondary)]">({toFa(dedupedHolders.length)} سهام‌دار یک‌تا‌شده از {toFa(holdersRes.total || holdersRes.rows.length)} رکورد — رکوردهای تکراری همان سهام‌دار با چند شناسه یکی شده‌اند)</span>}
                  {holdersRes.status === 'review' && <span className="text-amber-300" title={holdersRes.status_note || undefined}>⚠ {toFa(holdersRes.unresolved_count)} سهام‌دار حل‌نشده — جمع ممکن است مضاعف باشد</span>}
                  {holdersRes.status === 'unavailable' && <span className="text-amber-300">کل سهام شرکت برای این تاریخ ثبت نشده؛ درصد محاسبه نشد</span>}
                  {unquantifiedNames.length > 0 && <span className="text-amber-300">بدون دادهٔ تعداد سهم (در شمار سهام‌داران عمده نمی‌آیند): {unquantifiedNames.join('، ')}</span>}
                </div>
                <div className="flex gap-2">
                  <button onClick={() => setSortBy('shares')} className={`px-2 py-0.5 rounded border border-[var(--border-subtle)] ${sortBy === 'shares' ? 'bg-blue-600 text-white' : ''}`}>مرتب‌سازی: سهام</button>
                  <button onClick={() => setSortBy('change')} className={`px-2 py-0.5 rounded border border-[var(--border-subtle)] ${sortBy === 'change' ? 'bg-blue-600 text-white' : ''}`}>مرتب‌سازی: تغییر</button>
                </div>
              </div>
              <table className="w-full text-xs text-right">
                <thead className="bg-[var(--bg-elevated)] text-[var(--text-secondary)]">
                  <tr>
                    
                    <th className="p-2">★</th>
                    <th className="p-2">نام سهام‌دار</th>
                    <th className="p-2">نوع</th>
                    <th className="p-2">شناسه و اسکیما</th>
                    <th className="p-2">تعداد سهام</th>
                    <th className="p-2">درصد مالکیت</th>
                    <th className="p-2">تغییر سهام</th>
                    <th className="p-2">قیمت و ارزش مبنا</th>
                    <th className="p-2">وضعیت هویت و ورود</th>
                  </tr>
                
                  </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {dedupedHolders.map(h => (
                    <tr key={`${h.id_scheme}-${h.shareholder_id}`} {...rowActivate(() => onOpenInvestor && onOpenInvestor(`${h.id_scheme}:${h.shareholder_id}`))} className="cursor-pointer hover:bg-[var(--bg-elevated)]" title="کلیک: پرتفوی این سهام‌دار">
                      <td className="p-2"><FollowInvestorStar holder={h} followed={followedEntities.has(`investor:${h.id_scheme}:${h.shareholder_id}`)} busy={Boolean(followBusy[`investor:${h.id_scheme}:${h.shareholder_id}`])} onToggle={toggleFollow} compact /></td>
                      <td className="p-2 font-semibold">{h.shareholder_name}{h._merged > 1 ? <span className="text-[10px] text-[var(--text-secondary)]"> ({toFa(h._merged)} رکورد یک‌تا شد — {BASIS_FA[h.basis] || h.basis})</span> : ''}{h.unresolved ? <span className="text-[10px] text-amber-400" title="رکورد دیگری با همین سهام و نام وجود دارد که هویتش حل نشده؛ جمع ممکن است مضاعف باشد"> ⚠ نیاز به بررسی</span> : ''}</td>
                      <td className="p-2">{h.shareholder_type === 'legal' ? 'حقوقی' : h.shareholder_type === 'individual' ? 'حقیقی' : '—'}</td>
                      <td className="p-2 text-[10px] num text-[var(--text-secondary)]">{h.id_scheme}: {h.shareholder_id}</td>
                      <td className="p-2 num">{fmtNum(h.shares)}</td>
                      <td className="p-2 num">
                        <div title="درصد گزارش‌شده در منبع">{fmtPct(h.ownership_percent_reported)}</div>
                        <div className="text-[var(--text-secondary)] text-[10px]" title="درصد محاسبه‌شده از تعداد سهام تقسیم بر کل سهام شرکت">محاسبه: {fmtPct(h.ownership_percent_calculated)}</div>
                      </td>
                      <td className={`p-2 num ${h.shares_change > 0 ? 'text-[var(--up)]' : h.shares_change < 0 ? 'text-[var(--down)]' : ''}`}>
                        {h.shares_change === null ? (h.entry_status === 'first_observed_unconfirmed' ? 'اولین مشاهده' : '—') : `${h.shares_change > 0 ? '+' : ''}${fmtNum(h.shares_change)}`}
                      </td>
                      <td className="p-2 num">
                        {h.market_value !== null ? fmtMoney(h.market_value, currency) : (h.price !== null && h.shares !== null ? fmtMoney(h.shares * h.price, currency) : '—')}
                        {h.valuation_status === 'reference_price_no_trade_on_date' && <div className="text-[10px] text-amber-400">قیمت مرجع بدون معامله</div>}
                      </td>
                      <td className="p-2 space-y-1">
                        <div><IdentityBadge status={h.identity_status} /></div>
                        {h.entry_status === 'first_observed_unconfirmed' && <div className="text-[10px] text-amber-300">اولین مشاهده در داده</div>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {tab === 'events' && (
            <div className="rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] overflow-x-auto text-xs">
              <table className="w-full text-right">
                <thead className="bg-[var(--bg-elevated)] text-[var(--text-secondary)]">
                  <tr><th className="p-2">تاریخ</th><th className="p-2">نام سهام‌دار</th><th className="p-2">نوع رویداد</th><th className="p-2">تغییر سهام</th><th className="p-2">درصد مالکیت</th><th className="p-2">ارزش روز رویداد</th></tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {(seriesRes.events || []).map((ev, i) => (
                    <tr key={i}>
                      <td className="p-2 num">{fmtDate(ev.date_jalali)}</td>
                      <td className="p-2">{ev.shareholder_name}</td>
                      <td className="p-2 font-semibold">{CHANGE_TYPE_FA[ev.change_type] || ev.change_type}</td>
                      <td className={`p-2 num ${ev.shares_change > 0 ? 'text-[var(--up)]' : ev.shares_change < 0 ? 'text-[var(--down)]' : ''}`}>{fmtNum(ev.shares_change)}</td>
                      <td className="p-2 num">{fmtPct(ev.ownership_percent_calculated)}</td>
                      <td className="p-2 num">{ev.value_rial !== null && ev.value_rial !== undefined ? fmtMoney(ev.value_rial, currency) : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {tab === 'actions' && (
            <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] text-xs">
              <div className="mb-2 text-[var(--text-secondary)]">
                افزایش سرمایهٔ واقعی: <span className="font-bold text-[var(--text-primary)] num">{toFa(actions.filter(a => a.action_type === 'capital_increase').length)}</span>
                {' '}— تعدیل قیمت (تغییر قیمت مرجع، نه افزایش سرمایه): <span className="font-bold text-[var(--text-primary)] num">{toFa(actions.filter(a => a.action_type === 'price_adjustment').length)}</span>
              </div>
              {actions.length === 0 ? (
                <div className="p-4 text-center text-[var(--text-secondary)]">رویداد افزایش سرمایه‌ای در داده‌های این نماد ثبت نشده است.</div>
              ) : (
                <table className="w-full text-right">
                  <thead className="bg-[var(--bg-elevated)]"><tr><th className="p-2">تاریخ</th><th className="p-2">نوع</th><th className="p-2">سهام قدیم</th><th className="p-2">سهام جدید</th><th className="p-2">نسبت</th><th className="p-2">تأییدیه</th></tr></thead>
                  <tbody>
                    {actions.map((ca, i) => (
                      <tr key={i} className="border-t border-[var(--border-subtle)]">
                        <td className="p-2 num">{fmtDate(ca.event_date_jalali || ca.effective_date_jalali)}</td>
                        <td className="p-2">{ACTION_TYPE_FA[ca.action_type] || ca.action_type}</td>
                        <td className="p-2 num">{fmtNum(ca.old_total_shares)}</td>
                        <td className="p-2 num">{fmtNum(ca.new_total_shares)}</td>
                        <td className="p-2 num">{ca.capital_increase_ratio ?? ca.share_ratio_new_over_old ?? '—'}</td>
                        <td className="p-2">{ca.verification_status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {tab === 'quality' && quality && (
            <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-2.5 text-xs">
              {snap.total_shareholder_count_note && (
                <div className="p-2.5 rounded bg-amber-500/10 border border-amber-500/30 text-amber-300">
                  <strong>توضیح تعداد کل سهام‌داران:</strong> {snap.total_shareholder_count_note}
                </div>
              )}
              <div className="font-bold">شکاف‌های داده (`data_gaps`: {toFa(quality.data_gaps.length)})</div>
              {quality.data_gaps.map((g, i) => (
                <div key={i} className="p-2 rounded bg-[var(--bg-elevated)] border border-[var(--border-subtle)]">
                  <strong>{g.field}</strong> ({fmtDate(g.date_from)} تا {fmtDate(g.date_to)}): {g.reason}
                </div>
              ))}
              <div className="font-bold pt-2">گزارش‌های تطبیق (`reconciliation`: {toFa(quality.reconciliation.length)})</div>
              {quality.reconciliation.slice(0, 30).map((r, i) => (
                <div key={i} className="p-2 rounded bg-[var(--bg-elevated)] border border-[var(--border-subtle)] flex justify-between">
                  <span><strong>[{r.category}]</strong> {r.description}</span>
                  <span className="num text-[var(--text-secondary)]">{fmtDate(r.date_jalali)}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      );
    }

    // --- 6. Page 3: Cross-Company Shareholder Intelligence ---
    // --- 6. Page 3: Cross-Company Shareholder Intelligence ---
    // One row per PERSON (grouped by the pipeline's own identity links),
    // not per (holder, symbol). Clicking a holder shows their whole
    // portfolio: first the combined value chart (sum of all symbols),
    // then one chart per company; clicking a company swaps the main
    // chart to that company's series.
    function ShareholderIntelligencePage({ currency, theme, onOpenStock, onOpenInvestor, dateMode }) {
      const [q, setQ] = useState('');
      const [symbolFilter, setSymbolFilter] = useState('');
      const [typeFilter, setTypeFilter] = useState('ALL');
      const [minPct, setMinPct] = useState('');
      const [multiOnly, setMultiOnly] = useState(false);
      const [rows, setRows] = useState([]);
      const [selected, setSelected] = useState(null);
      const [portfolio, setPortfolio] = useState(null);
      const [histories, setHistories] = useState({});
      const [mainChart, setMainChart] = useState('combined');
      const [loading, setLoading] = useState(false);
      const [offset, setOffset] = useState(0);

      useEffect(() => {
        const timer = setTimeout(() => {
          setLoading(true);
          const qs = new URLSearchParams({
            q, symbol: symbolFilter, shareholder_type: typeFilter,
            multi_company_only: String(multiOnly), limit: '40', offset: String(offset),
          });
          if (minPct !== '') qs.set('min_ownership', minPct);
          apiFetch(`/api/v1/shareholders/search?${qs.toString()}`)
            .then(res => setRows(res.rows || []))
            .finally(() => setLoading(false));
        }, 250);
        return () => clearTimeout(timer);
      }, [q, symbolFilter, typeFilter, minPct, multiOnly, offset]);

      const loadGroup = (group) => {
        setSelected(group);
        setPortfolio(null);
        setHistories({});
        setMainChart('combined');
        apiFetch(`/api/v1/portfolios/${encodeURIComponent(group.group_id)}`)
          .then(res => setPortfolio(res))
          .catch(() => {});
        // One % history per company, using that symbol's own (scheme, id).
        (group.symbols || []).forEach(s => {
          const qs = new URLSearchParams({
            symbol: s.symbol, id_scheme: s.id_scheme,
            shareholder_id: String(s.shareholder_id),
          });
          apiFetch(`/api/v1/shareholders/observation-history?${qs.toString()}`)
            .then(res => setHistories(prev => ({ ...prev, [s.symbol]: res.history || [] })))
            .catch(() => {});
        });
      };

      const combinedSeries = useMemo(() => {
        // Values in همر (1e12 Rial) in IRR mode, همت (1e12 Toman = 1e13 Rial)
        // in IRT mode -- same divisor as the portfolio page.
        const divisor = currency === 'IRT' ? 1e13 : 1e12;
        return (portfolio?.history_series || []).map(p => ({
          time: p.time,
          value: (p.combined_value_rial || 0) / divisor,
        }));
      }, [portfolio, currency]);

      const valuedPositions = portfolio
        ? [...(portfolio.confirmed_positions || []), ...(portfolio.probable_positions || [])]
        : [];
      const totalValue = portfolio
        ? ((portfolio.summary?.confirmed_combined_value_rial || 0)
           + (portfolio.summary?.probable_combined_value_rial || 0))
        : null;
      const totalShares = valuedPositions.reduce((a, p) => a + (p.shares || 0), 0);

      return (
        <div className="space-y-3 text-xs">
          <div className="filter-panel">
            <div>
              <h1 className="text-sm font-bold">پایگاه جامع سهام‌داران در تمام شرکت‌های واردشده</h1>
              <p className="text-[11px] text-[var(--text-secondary)]">هر سطر یک سهام‌دار است — با همهٔ شرکت‌هایی که در آن‌ها سهام دارد. جستجو بر اساس نام، شناسه TSETMC، نماد، حداقل درصد مالکیت و حضور هم‌زمان در چند شرکت</p>
            </div>
            <div className="filter-bar">
              <input value={q} onChange={e => { setQ(e.target.value); setOffset(0); }} placeholder="نام سهام‌دار یا شناسه..." className="px-2.5 py-1.5 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)] w-52" />
              <input value={symbolFilter} onChange={e => { setSymbolFilter(e.target.value); setOffset(0); }} placeholder="نماد..." className="px-2.5 py-1.5 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)] w-24" />
              <input type="number" value={minPct} onChange={e => { setMinPct(e.target.value); setOffset(0); }} placeholder="حداقل ٪" className="px-2 py-1.5 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)] w-24 num" />
              <select value={typeFilter} onChange={e => { setTypeFilter(e.target.value); setOffset(0); }} className="px-2 py-1.5 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)]">
                <option value="ALL">همه</option>
                <option value="individual">حقیقی</option>
                <option value="legal">حقوقی</option>
              </select>
              <label className="flex items-center gap-1 cursor-pointer">
                <input type="checkbox" checked={multiOnly} onChange={e => { setMultiOnly(e.target.checked); setOffset(0); }} />
                <span>فقط سهام‌داران چندشرکتی</span>
              </label>
            </div>
          </div>

          <details className="panel-collapsible">
            <summary>
              <span className="panel-collapsible-title">
                <strong>فیلتر پیشرفتهٔ چندشرطی و خروجی اکسل</strong>
                <small>ترکیب شرط‌های مالکیت، تغییر سهام، نوع سهام‌دار و کیفیت داده</small>
              </span>
              <span className="panel-collapsible-chevron" aria-hidden="true">‹</span>
            </summary>
            <div className="panel-collapsible-body panel-collapsible-body--flush">
              <AdvancedScreenerPanel onOpenStock={onOpenStock} />
            </div>
          </details>
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-3">
            <div className="lg:col-span-7 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] overflow-x-auto">
              <table className="w-full text-right">
                <thead className="bg-[var(--bg-elevated)] text-[var(--text-secondary)]">
                  <tr><th className="p-2">نام سهام‌دار</th><th className="p-2">نمادها</th><th className="p-2">شناسه</th><th className="p-2">بیشترین مالکیت٪</th><th className="p-2">آخرین تغییر</th></tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {loading ? (
                    <SkeletonRows cols={5} rows={8} />
                  ) : rows.length === 0 ? (
                    <tr><td colSpan="5"><EmptyState icon="⌕" title="سهام‌داری با این فیلتر پیدا نشد" hint="نام یا شناسه را کوتاه‌تر کنید، یا فیلتر حداقل درصد و نوع سهام‌دار را بردارید." /></td></tr>
                  ) : rows.map((r, i) => (
                    <tr key={r.group_id} {...rowActivate(() => loadGroup(r))} className="cursor-pointer hover:bg-[var(--bg-elevated)]">
                      <td className="p-2 font-semibold">{r.shareholder_name}</td>
                      <td className="p-2">
                        <span className="font-bold text-blue-400">{toFa(r.n_companies)} شرکت</span>
                        <span className="text-[10px] text-[var(--text-secondary)] block">{(r.symbols || []).slice(0, 3).map(s => s.symbol).join('، ')}{(r.symbols || []).length > 3 ? '…' : ''}</span>
                      </td>
                      <td className="p-2 num text-[10px]">{r.shareholder_id}</td>
                      <td className="p-2 num font-semibold">{fmtPct(r.latest_ownership_pct)}</td>
                      <td className={`p-2 num ${r.latest_shares_change > 0 ? 'text-[var(--up)]' : r.latest_shares_change < 0 ? 'text-[var(--down)]' : ''}`}>{fmtNum(r.latest_shares_change)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="p-2 border-t border-[var(--border-subtle)] flex justify-between">
                <button disabled={offset === 0} onClick={() => setOffset(o => Math.max(0, o - 40))} className="px-2 py-1 rounded border border-[var(--border-subtle)] disabled:opacity-40">صفحه قبل</button>
                <button disabled={rows.length < 40} onClick={() => setOffset(o => o + 40)} className="px-2 py-1 rounded border border-[var(--border-subtle)] disabled:opacity-40">صفحه بعد</button>
              </div>
            </div>

            <div className="lg:col-span-5 p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-2.5 lg:sticky lg:top-24 self-start">
              {selected ? (
                <>
                  <div className="flex justify-between items-start gap-2">
                    <div>
                      <div className="font-bold text-sm">{selected.shareholder_name}</div>
                      <div className="text-[11px] text-[var(--text-secondary)]">
                        {selected.shareholder_type === 'legal' ? 'حقوقی' : selected.shareholder_type === 'individual' ? 'حقیقی' : ''} | بازه مشاهده: <span className="num">{fmtDate(selected.first_observed_date_jalali)} تا {fmtDate(selected.last_observed_date_jalali)}</span>
                      </div>
                      <div className="mt-1">
                        ارزش سرمایه‌گذاری: <span className="font-bold num">{totalValue !== null ? fmtMoney(totalValue, currency) : '…'}</span>
                        {' '} | تعداد سهام: <span className="font-bold num">{fmtNum(totalShares)}</span>
                        {' '} | شرکت‌ها: <span className="font-bold num">{toFa(selected.n_companies)}</span>
                      </div>
                    </div>
                    <button onClick={() => onOpenInvestor && onOpenInvestor(selected.group_id)} className="px-2 py-1 rounded border border-blue-500/40 text-blue-400 shrink-0">مشاهده پرتفوی کامل</button>
                  </div>
                  <div>
                    <div className="font-bold mb-1 flex justify-between items-center">
                      <span>{mainChart === 'combined' ? `مجموع ارزش همهٔ نمادها (${currency === 'IRT' ? 'همت' : 'همر'})` : `روند مالکیت — ${mainChart}`}</span>
                      {mainChart !== 'combined' && (
                        <button onClick={() => setMainChart('combined')} className="px-2 py-0.5 rounded border border-[var(--border-subtle)] text-[11px]">بازگشت به مجموع</button>
                      )}
                    </div>
                    <LWChart data={mainChart === 'combined' ? combinedSeries : (histories[mainChart] || [])} height={220} theme={theme} color="#00c853" unitLabel={mainChart === 'combined' ? (currency === 'IRT' ? 'همت' : 'همر') : '٪'} dateMode={dateMode} />
                  </div>
                  {(selected.symbols || []).length > 0 && (
                    <div className="space-y-2">
                      <div className="font-bold">چارت هر شرکت</div>
                      {selected.symbols.map(s => (
                        <div key={s.symbol} onClick={() => setMainChart(s.symbol)} className={`p-2 rounded border cursor-pointer ${mainChart === s.symbol ? 'border-blue-500/60 bg-blue-500/5' : 'border-[var(--border-subtle)]'}`}>
                          <div className="flex justify-between items-center mb-1">
                            <button onClick={(e) => { e.stopPropagation(); onOpenStock(s.symbol); }} className="font-bold text-blue-400 underline">{s.symbol}</button>
                            <span className="num text-[var(--text-secondary)]">{fmtPct(s.latest_ownership_pct)} | {fmtNum(s.shares)} سهم</span>
                          </div>
                          <LWChart data={histories[s.symbol] || []} height={120} theme={theme} color="#00c853" unitLabel="٪" dateMode={dateMode} />
                        </div>
                      ))}
                    </div>
                  )}
                </>
              ) : (
                <div className="p-8 text-center text-[var(--text-secondary)]">یک سطر را برای مشاهده پرتفوی کامل سهام‌دار انتخاب کنید.</div>
              )}
            </div>
          </div>
        </div>
      );
    }

    // --- 7. Page 4: Investor Portfolio Reconstruction ---
    function PortfolioReconstructionPage({ currency, theme, onOpenStock, dateMode, initialInvestor = '' }) {
      const [invQuery, setInvQuery] = useState('');
      const [invSort, setInvSort] = useState('linked');
      const [investors, setInvestors] = useState([]);
      const [selectedId, setSelectedId] = useState('');
      const [idInput, setIdInput] = useState('');
      const [asOfDate, setAsOfDate] = useState('');
      const [portfolio, setPortfolio] = useState(null);
      const [loading, setLoading] = useState(false);
      const [compQuery, setCompQuery] = useState('');
      const [compResults, setCompResults] = useState([]);
      const [compSymbol, setCompSymbol] = useState('');
      const [compHolders, setCompHolders] = useState([]);
      const [compLoading, setCompLoading] = useState(false);
      // Historical observations are fetched only for the selected security,
      // in bounded pages; the full investor ledger is never loaded at once.
      const [historyInsCode, setHistoryInsCode] = useState('');
      const [historyOffset, setHistoryOffset] = useState(0);
      const [historyData, setHistoryData] = useState(null);
      const [historyLoading, setHistoryLoading] = useState(false);
      const HISTORY_PAGE_SIZE = 100;

      // Open a specific investor (e.g. clicked on a holder on the
      // dashboard): the dashboard passes "scheme:id".
      useEffect(() => { if (initialInvestor) setSelectedId(initialInvestor); }, [initialInvestor]);

      // Direct ID entry: "share_id:123456" / "ondate_share_id:123456",
      // or a bare number (treated as share_id).
      const applyIdInput = () => {
        const v = idInput.trim();
        if (!v) return;
        setSelectedId(v.includes(':') ? v : `share_id:${v}`);
      };

      // Find an investor through a company: search the company, pick it,
      // and its shareholders appear below -- click one to load them.
      useEffect(() => {
        if (!compQuery.trim()) { setCompResults([]); return; }
        const timer = setTimeout(() => {
          apiFetch(`/api/v1/stocks/search?q=${encodeURIComponent(compQuery.trim())}&limit=8`)
            .then(res => setCompResults(res.results || []))
            .catch(() => {});
        }, 200);
        return () => clearTimeout(timer);
      }, [compQuery]);

      useEffect(() => {
        if (!compSymbol) { setCompHolders([]); return; }
        setCompLoading(true);
        apiFetch(`/api/v1/stocks/${encodeURIComponent(compSymbol)}/shareholders`)
          .then(res => setCompHolders(res.rows || []))
          .catch(() => setCompHolders([]))
          .finally(() => setCompLoading(false));
      }, [compSymbol]);

      useEffect(() => {
        const timer = setTimeout(() => {
          apiFetch(`/api/v1/portfolios/investors?q=${encodeURIComponent(invQuery)}&limit=30&sort_by=${invSort}`)
            .then(res => {
              const list = res.investors || [];
              setInvestors(list);
              if (!selectedId && list.length > 0) setSelectedId(list[0].id);
            });
        }, 200);
        return () => clearTimeout(timer);
      }, [invQuery, invSort]);

      useEffect(() => {
        if (!selectedId) return;
        setLoading(true);
        const qs = asOfDate ? `?as_of_date=${encodeURIComponent(asOfDate)}` : '';
        apiFetch(`/api/v1/portfolios/${encodeURIComponent(selectedId)}${qs}`)
          .then(setPortfolio)
          .finally(() => setLoading(false));
      }, [selectedId, asOfDate]);

      useEffect(() => {
        setHistoryInsCode('');
        setHistoryOffset(0);
        setHistoryData(null);
      }, [selectedId, asOfDate]);

      useEffect(() => {
        if (!selectedId || !historyInsCode) {
          setHistoryData(null);
          return;
        }
        let active = true;
        setHistoryLoading(true);
        const params = new URLSearchParams({
          ins_code: historyInsCode,
          limit: String(HISTORY_PAGE_SIZE),
          offset: String(historyOffset),
        });
        if (asOfDate) params.set('as_of_date', asOfDate);
        apiFetch(`/api/v1/portfolios/${encodeURIComponent(selectedId)}/history?${params.toString()}`)
          .then(result => { if (active) setHistoryData(result); })
          .catch(() => { if (active) setHistoryData({ rows: [], total: 0, error: true }); })
          .finally(() => { if (active) setHistoryLoading(false); });
        return () => { active = false; };
      }, [selectedId, historyInsCode, historyOffset, asOfDate]);

      const sum = portfolio?.summary || {};
      const chartSeries = useMemo(() => {
        // Values are plotted only for dates with at least one valid disclosed position.
        const divisor = currency === 'IRT' ? 1e13 : 1e12;
        return (portfolio?.history_series || [])
          .filter(p => p.combined_value_rial !== null && p.combined_value_rial !== undefined)
          .map(p => ({ time: p.time, value: p.combined_value_rial / divisor }));
      }, [portfolio, currency]);

      const historyChangeLabel = (row) => ({
        first_observation: 'اولین مشاهده؛ سابقهٔ قبلی موجود نیست',
        net_increase: 'افزایش خالص مشاهده‌شده',
        net_decrease: 'کاهش خالص مشاهده‌شده؛ فروش قطعی نیست',
        not_disclosed: 'در این تاریخ افشا نشده',
        change_after_gap: 'تغییر پس از فاصلهٔ مشاهدات',
        capital_action: 'رویداد سرمایه‌ای',
        identity_conflict: 'تعارض شناسه؛ مقدار نامعتبر',
        observation: 'مشاهدهٔ موجودی',
      })[row.change_classification] || row.change_type || 'نامشخص';

      const historyExitLabel = (item) => ({
        assumed_sold: 'فروش فرضی؛ خروج از فهرست افشا',
        currently_disclosed: 'در آخرین افشا مشاهده شده',
        unknown: 'وضعیت خروج نامشخص',
      })[item.exit_status] || 'وضعیت نامشخص';

      return (
        <div className="portfolio-page space-y-3 text-xs">
          <section className="portfolio-heading">
            <div className="portfolio-eyebrow">تحلیل مالکیت و سوابق سهام‌داری</div>
            <h1>بازسازی پرتفوی سرمایه‌گذاران</h1>
            <p>دارایی‌های مستقیم و پیوندهای هویتی محتمل را جداگانه ببینید، تغییرات هر نماد را در طول زمان بررسی کنید و تاریخ مبنای تحلیل را کنترل کنید.</p>
          </section>
          <section className="portfolio-control-panel">
            <div className="portfolio-panel-heading">
              <div><h2>انتخاب سرمایه‌گذار</h2><p>ابتدا نام یا شناسه را پیدا کنید؛ سپس پرتفوی و دفتر تاریخچه به‌صورت جداگانه نمایش داده می‌شود.</p></div>
              <span className="portfolio-live-tag">هویت‌محور · بدون ادغام نامی</span>
            </div>
            <div className="portfolio-controls-grid">
              <div className="portfolio-field">
                <label htmlFor="portfolio-investor-search">جستجوی سرمایه‌گذار</label>
                <input id="portfolio-investor-search" value={invQuery} onChange={e => setInvQuery(e.target.value)} placeholder="نام یا بخشی از شناسه..." />
              </div>
              <div className="portfolio-field">
                <label htmlFor="portfolio-investor-sort">ترتیب نمایش نتایج</label>
                <select id="portfolio-investor-sort" value={invSort} onChange={e => setInvSort(e.target.value)} title="مرتب‌سازی فهرست سرمایه‌گذاران">
                  <option value="linked">بیشترین رکورد</option><option value="inferred">بیشترین لینک استنتاجی</option>
                </select>
              </div>
              <div className="portfolio-field">
                <label htmlFor="portfolio-investor-select">سرمایه‌گذار انتخاب‌شده</label>
                <select id="portfolio-investor-select" value={selectedId} onChange={e => setSelectedId(e.target.value)}>
                  {investors.map(inv => (
                    <option key={inv.id} value={inv.id}>
                      {inv.canonical_name} ({toFa(inv.verified_links_count)} تأیید / {toFa(inv.inferred_links_count || 0)} استنتاجی / {toFa(inv.linked_records_count)} کل)
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <div className="portfolio-controls-secondary">
              <div className="portfolio-field">
                <label htmlFor="portfolio-direct-id">ورود مستقیم شناسهٔ منبع</label>
                <input id="portfolio-direct-id" value={idInput} onChange={e => setIdInput(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') applyIdInput(); }} placeholder="مثلاً share_id:123456" className="num" title="شناسهٔ سرمایه‌گذار به شکل scheme:id — عدد خالی یعنی share_id" />
              </div>
              <button onClick={applyIdInput} className="portfolio-apply-button">اعمال شناسه</button>
              <div className="portfolio-field">
                <label htmlFor="portfolio-as-of-date">تاریخ مبنای تحلیل (اختیاری)</label>
                <input id="portfolio-as-of-date" type="date" value={asOfDate} onChange={e => setAsOfDate(e.target.value)} className="num" title="تاریخ میلادی مبنا" />
              </div>
              {asOfDate && <span className="text-[11px] text-[var(--text-secondary)] num" aria-live="polite">{fmtGregorianDate(asOfDate)}</span>}
            </div>
            <p className="portfolio-control-help">توجه: شناسه‌های «تأییدشده» و «استنتاجی» در سامانه یک سطح اطمینان ندارند؛ مقادیر آن‌ها در خلاصهٔ پرتفوی تفکیک شده‌اند.</p>
          </section>

          <section className="portfolio-lookup-panel p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-2">
            <div className="font-bold">شروع از روی یک شرکت</div>
            <p className="text-[11px] text-[var(--text-secondary)]">نماد را انتخاب کنید تا فهرست سهام‌داران عمدهٔ آن شرکت نمایش داده شود؛ با انتخاب هر فرد، پرتفوی او باز می‌شود.</p>
            <div className="flex flex-wrap gap-2">
              <input value={compQuery} onChange={e => { setCompQuery(e.target.value); setCompSymbol(''); }} placeholder="نام یا نماد شرکت را جستجو کنید..." className="portfolio-company-search-input px-2.5 py-1.5 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)] w-64" aria-label="جستجوی شرکت برای یافتن سهام‌داران" />
              {compResults.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {compResults.map(r => (
                    <button key={r.symbol} onClick={() => { setCompSymbol(r.symbol); setCompQuery(r.symbol); setCompResults([]); }} className={`px-2.5 py-1.5 rounded border border-[var(--border-subtle)] ${compSymbol === r.symbol ? 'bg-blue-600 text-white' : 'bg-[var(--bg-elevated)]'}`}>{r.symbol} — {r.company_name}</button>
                  ))}
                </div>
              )}
            </div>
            {compSymbol && (
              <div className="space-y-1">
                <div className="text-[var(--text-secondary)]">سهام‌داران عمدهٔ {compSymbol} — روی یک سهام‌دار کلیک کنید تا پرتفوی او باز شود:</div>
                {compLoading ? (
                  <div className="text-[var(--text-secondary)]">در حال واکشی سهام‌داران...</div>
                ) : compHolders.length === 0 ? (
                  <div className="text-[var(--text-secondary)]">سهام‌داری برای این نماد ثبت نشده است.</div>
                ) : (
                  <div className="max-h-56 overflow-y-auto divide-y divide-[var(--border-subtle)]">
                    {compHolders.map(h => (
                      <div key={`${h.id_scheme}:${h.shareholder_id}`} role="button" tabIndex={0} onClick={() => setSelectedId(`${h.id_scheme}:${h.shareholder_id}`)} onKeyDown={e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelectedId(`${h.id_scheme}:${h.shareholder_id}`); } }} className="py-1.5 flex justify-between gap-2 cursor-pointer hover:text-blue-400">
                        <span className="font-semibold">{h.shareholder_name} <span className="text-[10px] text-[var(--text-secondary)] num">{h.id_scheme}:{h.shareholder_id}</span></span>
                        <span className="num">{fmtNum(h.shares)} سهم ({fmtPct(h.ownership_percent_calculated)})</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>

          {loading ? (
            <div className="p-8 text-center text-[var(--text-secondary)]">در حال بازسازی پرتفوی...</div>
          ) : portfolio && (
            <>
              <div className="portfolio-kpis grid grid-cols-1 md:grid-cols-4 gap-2.5">
                <div className="portfolio-kpi portfolio-kpi--primary p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)]">
                  <div className="text-[var(--text-secondary)]">ارزش کل تأییدشده (ترکیبی)</div>
                  <div className="text-base font-bold num text-emerald-400 mt-1">{fmtMoney(sum.confirmed_combined_value_rial, currency)}</div>
                  <div className="text-[10px] text-[var(--text-secondary)] mt-0.5">فاقد قیمت معتبر: {toFa(sum.positions_missing_price_count)} پوزیشن</div>
                </div>
                <div className="portfolio-kpi portfolio-kpi--probable p-3 rounded border border-blue-500/30 bg-blue-500/5">
                  <div className="text-blue-300">ارزش محتمل (تطبیق دقیق استنتاجی)</div>
                  <div className="text-base font-bold num text-blue-400 mt-1">{fmtMoney(sum.probable_combined_value_rial, currency)}</div>
                  <div className="text-[10px] text-[var(--text-secondary)] mt-0.5">شرکت‌های محتمل: {toFa(sum.probable_companies_count)}</div>
                </div>
                <div className="portfolio-kpi portfolio-kpi--uncertain p-3 rounded border border-amber-500/30 bg-amber-500/5">
                  <div className="text-amber-300">کاندیداهای غیرقطعی (مستثنی)</div>
                  <div className="text-base font-bold num mt-1">{toFa(sum.uncertain_candidates_count)}</div>
                </div>
                <div className="portfolio-kpi p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)]">
                  <div className="text-[var(--text-secondary)]">وضعیت سرمایه‌گذار</div>
                  <div className="mt-1"><IdentityBadge status={portfolio.investor.verification_status} /></div>
                </div>
              </div>

              {portfolio.identity_evidence && (
                <section className="portfolio-identity-panel p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-1.5">
                  <div className="font-bold">شواهد و سطح اطمینان هویت</div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-x-4 gap-y-1">
                    <div>وضعیت در رجیستری هویت: <IdentityBadge status={portfolio.identity_evidence.registry_identity_status} /></div>
                    <div>نوع سهام‌دار: {portfolio.identity_evidence.shareholder_type === 'legal' ? 'حقوقی' : portfolio.identity_evidence.shareholder_type === 'individual' ? 'حقیقی' : '—'}</div>
                    <div>اولین مشاهده: <span className="num">{fmtDate(portfolio.identity_evidence.first_seen_date_jalali)}</span> — آخرین مشاهده: <span className="num">{fmtDate(portfolio.identity_evidence.last_seen_date_jalali)}</span></div>
                    <div>رکوردهای پیوندخورده: <span className="num">{toFa(portfolio.identity_evidence.linked_records_count)}</span> (تأییدشده: <span className="num">{toFa(portfolio.identity_evidence.verified_links_count)}</span>، استنتاجی: <span className="num">{toFa(portfolio.identity_evidence.inferred_links_count)}</span>)</div>
                    <div>پوزیشن‌ها بر اساس سطح اطمینان — تأییدشده: <span className="num">{toFa(portfolio.identity_evidence.positions_by_tier?.confirmed || 0)}</span>، محتمل: <span className="num">{toFa(portfolio.identity_evidence.positions_by_tier?.probable || 0)}</span>، غیرقطعی: <span className="num">{toFa(portfolio.identity_evidence.positions_by_tier?.uncertain || 0)}</span></div>
                  </div>
                  <div className="text-[11px] text-[var(--text-secondary)]">
                    «تأییدشده» یعنی پوزیشن رکورد مستقیم همین شناسه است (یا منبع خودش هر دو شناسه را در یک ردیف گذاشته است). «محتمل» یعنی پوزیشن زیر یک شناسهٔ دوقلوی استنتاجی است: در همهٔ تاریخ‌ها تاریخ + تعداد سهام + نام دقیقاً یکسان بوده، فقط یک کاندید وجود داشته، هیچ تناقضی در هیچ تاریخی نبوده، و برای اشخاص حقیقیِ بدون نام (شخص حقیقی) حداقل دو تاریخ مستقل هم‌خوانی داشته‌اند؛ نام فقط برای بررسی سازگاری استفاده شده، نه به‌تنهایی. بقیهٔ رکوردها «غیرقطعی» هستند و در هیچ جمعی نمی‌آیند.
                  </div>
                </section>
              )}

              {portfolio.sector_affinity && (
                <section className="portfolio-sector-affinity rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] overflow-hidden">
                  <div className="p-3 border-b border-[var(--border-subtle)]">
                    <h3 className="font-bold text-sm">گرایش و چرخش سرمایه در گروه‌های بورسی</h3>
                    <p className="mt-1 text-[11px] text-[var(--text-secondary)]">تخصیص فعلی، گرایش تاریخی و تغییر خالص اخیر جداگانه محاسبه می‌شوند؛ این خروجی اثبات معامله نیست.</p>
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-2 mt-3">
                      <div className="rounded bg-[var(--bg-elevated)] p-2"><div className="text-[10px] text-[var(--text-secondary)]">ارزش مشاهده‌شده</div><div className="font-bold num mt-1">{fmtMoney(portfolio.sector_affinity.current_portfolio_value_rial, currency)}</div></div>
                      <div className="rounded bg-[var(--bg-elevated)] p-2"><div className="text-[10px] text-[var(--text-secondary)]">اطمینان داده</div><div className="font-bold num mt-1">{fmtNum(portfolio.sector_affinity.data_quality?.confidence_score)} از ۱۰۰</div></div>
                      <div className="rounded bg-[var(--bg-elevated)] p-2"><div className="text-[10px] text-[var(--text-secondary)]">پوشش ارزش‌گذاری</div><div className="font-bold num mt-1">{fmtPct(portfolio.sector_affinity.data_quality?.valuation_coverage_pct, 1)}</div></div>
                      <div className="rounded bg-[var(--bg-elevated)] p-2"><div className="text-[10px] text-[var(--text-secondary)]">پوشش گروه رسمی</div><div className="font-bold num mt-1">{fmtPct(portfolio.sector_affinity.data_quality?.sector_classification_coverage_pct, 1)}</div></div>
                    </div>
                  </div>
                  <div className="p-3 border-b border-[var(--border-subtle)]">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <h4 className="font-bold text-sm">نقشهٔ حرارتی علاقه‌مندی سرمایه‌گذار</h4>
                        <p className="mt-1 text-[11px] text-[var(--text-secondary)]">هر خانه یک گروه رسمی بورسی است. زرد پررنگ‌تر یعنی امتیاز علاقه بالاتر؛ خانهٔ بی‌رنگ یعنی امتیاز پایین‌تر یا نبود داده.</p>
                      </div>
                      <div className="text-[10px] text-[var(--text-secondary)]">امتیاز از ۰ تا ۱۰۰</div>
                    </div>
                    <div className="mt-3 flex items-center gap-2 text-[10px] text-[var(--text-secondary)]">
                      <span>کم</span>
                      <div className="h-2 flex-1 rounded-full border border-[var(--border-subtle)]" style={{background: 'linear-gradient(to left, rgba(255,193,7,0.02), rgba(255,193,7,0.72))'}}></div>
                      <span>زیاد</span>
                    </div>
                    <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-2 mt-3">
                      {(
                        (portfolio.sector_affinity.dashboard_categories || []).length
                          ? portfolio.sector_affinity.dashboard_categories
                          : (portfolio.sector_affinity.official_groups || [])
                      ).map(group => {
                        const score = Math.max(0, Math.min(100, Number(group.interest_score) || 0));
                        const alpha = 0.025 + (score / 100) * 0.68;
                        return (
                          <div
                            key={group.code}
                            title={`${group.label} | امتیاز علاقه: ${score.toFixed(1)} | تخصیص فعلی: ${group.current_weight_pct}% | گرایش تاریخی: ${group.historical_affinity_pct}% | چرخش ۹۰روزه: ${group.rotation_direction}`}
                            className="rounded-lg border p-3 min-h-[104px] flex flex-col justify-between"
                            style={{
                              backgroundColor: `rgba(255, 193, 7, ${alpha.toFixed(3)})`,
                              borderColor: `rgba(234, 179, 8, ${Math.min(0.85, alpha + 0.12).toFixed(3)})`
                            }}
                          >
                            <div className="min-w-0">
                              <div className="font-semibold text-xs leading-5">{group.label}</div>
                            </div>
                            <div className="flex items-end justify-between gap-2 mt-3">
                              <div className="text-[10px] text-[var(--text-secondary)]">امتیاز علاقه</div>
                              <div className="font-bold text-base num">{toFa(score.toFixed(1))}</div>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                    {!(portfolio.sector_affinity.dashboard_categories || []).length && !(portfolio.sector_affinity.official_groups || []).length && (
                      <div className="text-center text-[11px] text-[var(--text-secondary)] p-4">برای این سرمایه‌گذار هنوز گروه بورسی قابل‌محاسبه‌ای ثبت نشده است.</div>
                    )}
                  </div>
                  {portfolio.sector_affinity.status === 'registry_missing' ? (
                    <div className="p-3 text-amber-300 text-[11px]">
                      مرجع گروه‌های رسمی هنوز ساخته نشده است. ابزار tools/sync_instrument_sectors.py را مطابق docs/sector-affinity.md اجرا کنید. تا آن زمان سیستم گروهی را حدس نمی‌زند.
                    </div>
                  ) : portfolio.sector_affinity.status === 'no_valued_history' ? (
                    <div className="p-3 text-[var(--text-secondary)]">در تاریخچه، ترکیب تعداد سهام و قیمت مرجع معتبر پیدا نشد.</div>
                  ) : (
                    <>
                      <div className="p-3 border-b border-[var(--border-subtle)]">
                        <div className="font-bold mb-2">گروه رسمی TSETMC</div>
                        <div className="overflow-x-auto">
                          <table className="w-full text-right">
                            <thead className="bg-[var(--bg-elevated)] text-[var(--text-secondary)]">
                              <tr><th className="p-2">گروه بورسی</th><th className="p-2">تخصیص فعلی</th><th className="p-2">گرایش تاریخی</th><th className="p-2">چرخش خالص ۹۰ روز</th><th className="p-2">امتیاز علاقه</th></tr>
                            </thead>
                            <tbody className="divide-y divide-[var(--border-subtle)]">
                              {(portfolio.sector_affinity.official_groups || []).length === 0 ? (
                                <tr><td colSpan="4" className="p-3 text-center text-[var(--text-secondary)]">گروه رسمی قابل‌محاسبه‌ای وجود ندارد.</td></tr>
                              ) : portfolio.sector_affinity.official_groups.map(group => (
                                <tr key={group.code}>
                                  <td className="p-2"><div className="font-semibold">{group.label || 'گروه نامشخص'}</div></td>
                                  <td className="p-2 num">{fmtPct(group.current_weight_pct, 2)}</td>
                                  <td className="p-2 num">{fmtPct(group.historical_affinity_pct, 2)}</td>
                                  <td className="p-2"><div className={group.rotation_direction === 'increasing' ? 'text-emerald-400' : group.rotation_direction === 'decreasing' ? 'text-rose-400' : 'text-[var(--text-secondary)]'}>{group.rotation_direction === 'increasing' ? 'افزایش خالص' : group.rotation_direction === 'decreasing' ? 'کاهش خالص' : 'خنثی'}</div><div className="num text-[10px]">{fmtMoney(group.recent_net_change_value_rial, currency)}</div></td>
                                  <td className="p-2 num font-bold">{fmtNum(group.interest_score)}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                      <div className="p-3 border-b border-[var(--border-subtle)]">
                        <div className="font-bold mb-2">دسته‌بندی تجمیعی داشبورد</div>
                        {(portfolio.sector_affinity.dashboard_categories || []).length === 0 ? (
                          <p className="text-[11px] text-[var(--text-secondary)]">هنوز نگاشت صریحی بین گروه‌های رسمی و دسته‌های داشبورد تعریف نشده است. فایل dashboard_sector_categories.json را پس از بازبینی گروه‌ها تکمیل کنید.</p>
                        ) : (
                          <div className="flex flex-wrap gap-2">
                            {portfolio.sector_affinity.dashboard_categories.map(category => (
                              <div key={category.code} className="rounded bg-[var(--bg-elevated)] p-2 min-w-36">
                                <div className="font-semibold">{category.label}</div>
                                <div className="num mt-1">{fmtPct(category.current_weight_pct, 2)}</div>
                                <div className="text-[10px] text-[var(--text-secondary)]">گرایش تاریخی: {fmtPct(category.historical_affinity_pct, 2)}</div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                      <div className="p-3 text-[10px] text-[var(--text-secondary)] space-y-1">
                        <div>تعداد موقعیت ارزش‌گذاری‌شده: {fmtNum(portfolio.sector_affinity.data_quality?.valued_positions)}؛ تعارض هویت: {fmtNum(portfolio.sector_affinity.data_quality?.identity_conflicts)}؛ تعارض CISIN: {fmtNum(portfolio.sector_affinity.data_quality?.cisin_alias_conflicts)}؛ تغییرات قابل‌استفاده برای چرخش: {fmtNum(portfolio.sector_affinity.data_quality?.rotation_eligible)}.</div>
                        <div>وزن امتیاز: ۵۰٪ تخصیص فعلی، ۳۰٪ گرایش تاریخی با نیمه‌عمر شش‌ماهه و ۲۰٪ چرخش خالص ۹۰ روز اخیر. تغییر خالص تعداد سهام × قیمت مرجع است، نه قیمت اجرای معامله.</div>
                        {(portfolio.sector_affinity.warnings || []).map(warning => <div key={warning} className="text-amber-300">{warning}</div>)}
                      </div>
                    </>
                  )}
                </section>
              )}

              {portfolio.historical_summary && (
                <section className="portfolio-history-panel rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] overflow-hidden">
                  <div className="p-3 border-b border-[var(--border-subtle)]">
                    <h3 className="font-bold text-sm">تاریخچهٔ تمام نمادهای مشاهده‌شده</h3>
                    <p className="mt-1 text-[11px] text-[var(--text-secondary)]">
                      این فهرست شامل نمادهایی است که در گذشته برای این هویت ثبت شده‌اند، حتی اگر در آخرین فهرست سهام‌داران دیده نشوند.
                    </p>
                    <p className="portfolio-exit-note mt-2 text-[11px] text-amber-300">
                      راهنمای خروج: اگر پس از آخرین مشاهدهٔ سهام‌دار، snapshot جدیدی از شرکت وجود داشته باشد ولی نام او در فهرست افشاشده نباشد، وضعیت «فروش فرضی» نمایش داده می‌شود. این فرض ممکن است اشتباه باشد؛ سهام‌دار شاید فقط به زیر آستانهٔ افشا رسیده باشد. داده‌های TSETMC به‌تنهایی معاملهٔ فروش را اثبات نمی‌کنند.
                    </p>
                  </div>
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-2 p-3">
                    <div className="rounded bg-[var(--bg-elevated)] p-2"><div className="text-[10px] text-[var(--text-secondary)]">نمادهای تاریخی</div><div className="font-bold text-base num">{toFa(portfolio.historical_summary.symbols_count)}</div></div>
                    <div className="rounded bg-[var(--bg-elevated)] p-2"><div className="text-[10px] text-[var(--text-secondary)]">کل مشاهدات</div><div className="font-bold text-base num">{toFa(portfolio.historical_summary.observations_count)}</div></div>
                    <div className="rounded bg-[var(--bg-elevated)] p-2"><div className="text-[10px] text-[var(--text-secondary)]">افزایش/کاهش خالص</div><div className="font-bold text-base num">{toFa(portfolio.historical_summary.change_events_count)}</div></div>
                    <div className="rounded bg-[var(--bg-elevated)] p-2"><div className="text-[10px] text-[var(--text-secondary)]">تعارض هویت</div><div className="font-bold text-base num">{toFa(portfolio.historical_summary.identity_conflicts_count)}</div></div>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-right">
                      <thead className="bg-[var(--bg-elevated)] text-[var(--text-secondary)]">
                        <tr><th className="p-2">نماد</th><th className="p-2">اولین مشاهده</th><th className="p-2">آخرین مشاهده</th><th className="p-2">آخرین تعداد</th><th className="p-2">وضعیت خروج</th><th className="p-2">تعداد رکورد</th></tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--border-subtle)]">
                        {(portfolio.historical_symbols || []).length === 0 ? (
                          <tr><td colSpan="6" className="p-4 text-center text-[var(--text-secondary)]">تاریخچه‌ای برای شناسه‌های معتبر این سرمایه‌گذار پیدا نشد.</td></tr>
                        ) : portfolio.historical_symbols.map(item => (
                          <tr key={item.ins_code} className={historyInsCode === item.ins_code ? 'bg-blue-500/10' : 'hover:bg-[var(--bg-elevated)]'}>
                            <td className="p-2 whitespace-nowrap">
                              <button className="font-bold text-blue-400" onClick={() => { setHistoryInsCode(item.ins_code); setHistoryOffset(0); }}>{item.symbol}</button>
                              <button className="mr-2 text-[10px] text-[var(--text-secondary)] underline" onClick={() => onOpenStock(item.symbol)}>جزئیات نماد</button>
                            </td>
                            <td className="p-2 num whitespace-nowrap">{fmtDate(item.first_observation_date_jalali)}</td>
                            <td className="p-2 num whitespace-nowrap">{fmtDate(item.last_observation_date_jalali)}</td>
                            <td className="p-2 num">{item.last_observation_shares === null ? 'افشا نشده' : fmtNum(item.last_observation_shares)}</td>
                            <td className="p-2 whitespace-nowrap">{historyExitLabel(item)}</td>
                            <td className="p-2 num">{toFa(item.observations_count)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {historyInsCode && (
                    <div className="border-t border-[var(--border-subtle)]">
                      <div className="p-3 flex flex-wrap justify-between items-center gap-2">
                        <div>
                          <h4 className="font-bold">دفتر تغییرات {portfolio.historical_symbols.find(x => x.ins_code === historyInsCode)?.symbol || ''}</h4>
                          <p className="text-[10px] text-[var(--text-secondary)]">قیمت مرجع است و قیمت اجرای معامله محسوب نمی‌شود.</p>
                        </div>
                        <button className="px-2 py-1 rounded border border-[var(--border-subtle)]" onClick={() => { setHistoryInsCode(''); setHistoryData(null); }}>بستن دفتر</button>
                      </div>
                      {historyLoading ? (
                        <div className="p-5 text-center text-[var(--text-secondary)]">در حال دریافت مشاهدات...</div>
                      ) : historyData?.error ? (
                        <div className="p-5 text-center text-rose-400">دریافت تاریخچه ممکن نشد. بازسازی Sidecar نسخهٔ ۱۰ پس از استقرار کد لازم است.</div>
                      ) : (
                        <>
                          <div className="px-3 pb-2 text-[10px] text-[var(--text-secondary)]">{toFa(historyData?.total || 0)} مشاهده؛ نمایش {toFa(Math.min(historyOffset + 1, historyData?.total || 0))} تا {toFa(Math.min(historyOffset + HISTORY_PAGE_SIZE, historyData?.total || 0))}</div>
                          <div className="overflow-x-auto">
                            <table className="w-full text-right">
                              <thead className="bg-[var(--bg-elevated)] text-[var(--text-secondary)]">
                                <tr><th className="p-2">تاریخ</th><th className="p-2">وضعیت</th><th className="p-2">تعداد قبلی</th><th className="p-2">تعداد مشاهده‌شده</th><th className="p-2">تغییر خالص</th><th className="p-2">قیمت مرجع</th><th className="p-2">ارزش تخمینی</th><th className="p-2">رویداد سرمایه‌ای</th></tr>
                              </thead>
                              <tbody className="divide-y divide-[var(--border-subtle)]">
                                {(historyData?.rows || []).length === 0 ? (
                                  <tr><td colSpan="8" className="p-4 text-center text-[var(--text-secondary)]">رکوردی پیدا نشد.</td></tr>
                                ) : historyData.rows.map((row,index) => (
                                  <tr key={`${row.date}-${index}`} className={row.identity_conflict ? 'bg-amber-500/10' : ''}>
                                    <td className="p-2 num whitespace-nowrap">{fmtDate(row.date_jalali)}</td>
                                    <td className="p-2 whitespace-nowrap">{historyChangeLabel(row)}</td>
                                    <td className="p-2 num">{row.previous_shares === null ? '—' : fmtNum(row.previous_shares)}</td>
                                    <td className="p-2 num">{row.shares === null ? 'افشا نشده/نامعتبر' : fmtNum(row.shares)}</td>
                                    <td className="p-2 num">{row.shares_change === null ? '—' : fmtNum(row.shares_change)}</td>
                                    <td className="p-2 num">{row.reference_price === null ? '—' : fmtNum(currency === 'IRT' ? row.reference_price / 10 : row.reference_price)}</td>
                                    <td className="p-2 num">{row.estimated_holding_value_rial === null ? 'بدون قیمت معتبر' : fmtMoney(row.estimated_holding_value_rial,currency)}</td>
                                    <td className="p-2">{row.corporate_action ? `${row.corporate_action}${row.corporate_action_ratio ? ' (' + row.corporate_action_ratio + ')' : ''}` : '—'}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                          <div className="p-3 border-t border-[var(--border-subtle)] flex items-center justify-between gap-2">
                            <button className="px-3 py-1.5 rounded border border-[var(--border-subtle)] disabled:opacity-40" disabled={historyOffset <= 0 || historyLoading} onClick={() => setHistoryOffset(Math.max(0, historyOffset - HISTORY_PAGE_SIZE))}>صفحهٔ قبل</button>
                            <span className="text-[10px] text-[var(--text-secondary)]">صفحهٔ {toFa(Math.floor(historyOffset / HISTORY_PAGE_SIZE) + 1)}</span>
                            <button className="px-3 py-1.5 rounded border border-[var(--border-subtle)] disabled:opacity-40" disabled={historyOffset + HISTORY_PAGE_SIZE >= (historyData?.total || 0) || historyLoading} onClick={() => setHistoryOffset(historyOffset + HISTORY_PAGE_SIZE)}>صفحهٔ بعد</button>
                          </div>
                        </>
                      )}
                    </div>
                  )}
                </section>
              )}

              <div className="portfolio-chart-panel p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)]">
                <h3 className="font-bold mb-1">ارزش موقعیت‌های افشاشده در تاریخ‌های موجود ({currency === 'IRT' ? 'همت' : 'همر'})</h3>
                <p className="text-[10px] text-[var(--text-secondary)] mb-2">این نمودار فقط تعداد و قیمت معتبر همان تاریخ را جمع می‌کند؛ موجودی روزهای بدون افشا به صفر تبدیل نمی‌شود و از روزهای قبل هم به جلو منتقل نمی‌شود.</p>
                <LWChart data={chartSeries} height={220} theme={theme} color="#2962ff" unitLabel={currency === 'IRT' ? 'همت' : 'همر'} dateMode={dateMode} />
              </div>

              <div className="portfolio-table-panel rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] overflow-x-auto">
                <div className="portfolio-table-title p-2.5 border-b border-[var(--border-subtle)] font-bold">پوزیشن‌های مستقیم (رکورد همین شناسه)</div>
                <table className="w-full text-right">
                  <thead className="bg-[var(--bg-elevated)] text-[var(--text-secondary)]">
                    <tr><th className="p-2">نماد</th><th className="p-2">تاریخ مشاهده</th><th className="p-2">تعداد سهام</th><th className="p-2">درصد مالکیت</th><th className="p-2">قیمت</th><th className="p-2">ارزش</th></tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-subtle)]">
                    {portfolio.confirmed_positions.length === 0 ? (
                      <tr><td colSpan="6" className="p-4 text-center text-[var(--text-secondary)]">هیچ پوزیشن مستقیمی برای این شناسه ثبت نشده است.</td></tr>
                    ) : portfolio.confirmed_positions.map(p => (
                      <tr key={`${p.symbol}-${p.id_scheme}-${p.shareholder_id}`}>
                        <td className="p-2 font-bold text-blue-400 cursor-pointer" onClick={() => onOpenStock(p.symbol)}>{p.symbol}</td>
                        <td className="p-2 num">{fmtDate(p.observation_date_jalali)}</td>
                        <td className="p-2 num">{fmtNum(p.shares)}</td>
                        <td className="p-2 num">{fmtPct(p.ownership_percent_calculated)}</td>
                        <td className="p-2 num">{p.price ? fmtNum(currency === 'IRT' ? p.price / 10 : p.price) : '—'}</td>
                        <td className="p-2 num font-semibold">{p.holding_value_rial !== null ? fmtMoney(p.holding_value_rial, currency) : 'بدون قیمت معتبر'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="portfolio-table-panel rounded border border-blue-500/30 bg-blue-500/5 overflow-x-auto">
                <div className="portfolio-table-title p-2.5 border-b border-blue-500/30 font-bold text-blue-300">پوزیشن‌های محتمل (تطبیق دقیق استنتاجی — در جمع ارزش لحاظ شده‌اند)</div>
                <table className="w-full text-right">
                  <thead className="bg-[var(--bg-elevated)] text-[var(--text-secondary)]">
                    <tr><th className="p-2">نماد</th><th className="p-2">تاریخ مشاهده</th><th className="p-2">تعداد سهام</th><th className="p-2">درصد مالکیت</th><th className="p-2">قیمت</th><th className="p-2">ارزش</th><th className="p-2">هویت</th></tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-subtle)]">
                    {(portfolio.probable_positions || []).length === 0 ? (
                      <tr><td colSpan="7" className="p-4 text-center text-[var(--text-secondary)]">پوزیشن «محتمل»ی برای این سرمایه‌گذار ثبت نشده است.</td></tr>
                    ) : portfolio.probable_positions.map(p => (
                      <tr key={`${p.symbol}-${p.id_scheme}-${p.shareholder_id}`}>
                        <td className="p-2 font-bold text-blue-400 cursor-pointer" onClick={() => onOpenStock(p.symbol)}>{p.symbol}</td>
                        <td className="p-2 num">{fmtDate(p.observation_date_jalali)}</td>
                        <td className="p-2 num">{fmtNum(p.shares)}</td>
                        <td className="p-2 num">{fmtPct(p.ownership_percent_calculated)}</td>
                        <td className="p-2 num">{p.price ? fmtNum(currency === 'IRT' ? p.price / 10 : p.price) : '—'}</td>
                        <td className="p-2 num font-semibold">{p.holding_value_rial !== null ? fmtMoney(p.holding_value_rial, currency) : 'بدون قیمت معتبر'}</td>
                        <td className="p-2"><IdentityBadge status={p.identity_status} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {portfolio.uncertain_candidates.length > 0 && (
                <div className="portfolio-uncertain-panel rounded border border-amber-500/40 bg-amber-500/5 p-3 space-y-1.5">
                  <div className="font-bold text-amber-300">رکوردهای سهام‌داری غیرقطعی (محاسبه‌نشده در جمع کل)</div>
                  {portfolio.uncertain_candidates.map((u, i) => (
                    <div key={i} className="p-2 rounded bg-[var(--bg-panel)] border border-[var(--border-subtle)] flex justify-between">
                      <span>نماد: <strong className="text-blue-400 cursor-pointer" onClick={() => onOpenStock(u.symbol)}>{u.symbol}</strong> ({u.id_scheme}: {u.shareholder_id})</span>
                      <span className="num">سهام: {fmtNum(u.shares)}</span>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      );
    }

    // --- 8. Page 5: Multi-Stock Screener (All Supported Columns) ---
    // Enum fields get a SELECT (op fixed to '='); dates get a date input;
    // numbers get a number input. The real vocabularies come from the
    // pipeline (identity_status, data_completeness, entry_status).
    const SCREENER_ENUMS = {
      shareholder_type: [['legal', 'حقوقی'], ['individual', 'حقیقی']],
      market: [['TSE', 'بورس (TSE)'], ['IFB', 'فرابورس (IFB)'], ['UNKNOWN', 'تعیین‌نشده']],
      change_type: [['new', 'جدید'], ['increase', 'افزایش'], ['decrease', 'کاهش'], ['unchanged', 'بدون تغییر'], ['unknown', 'نامشخص']],
      entry_status: [['first_observed_unconfirmed', 'اولین مشاهده (تأییدنشده)'], ['reappeared_after_not_disclosed', 'بازگشت پس از عدم افشا']],
      identity_status: [
        ['verified_same_source_row', 'تأییدشده (هم‌ردیف منبع)'],
        ['inferred_exact_match', 'تطبیق دقیق استنتاجی'],
        ['unlinked_record_id', 'شناسه منفرد (تأییدنشده)'],
        ['ambiguous_not_linked', 'مبهم / پیوند نشده'],
        ['source_id', 'بدون اطلاعات پیوند (منبع)'],
      ],
      data_completeness: [
        ['complete_by_reported_percent', 'کامل (بر اساس درصد گزارش‌شده)'],
        ['partial_major_holders_only', 'فقط سهام‌داران عمده'],
        ['inconsistent_sum_over_100_percent', 'جمع مالکیت بیش از ۱۰۰٪'],
        ['no_holder_observations', 'بدون مشاهده سهام‌دار'],
        ['holders_only_total_shares_unavailable', 'بدون کل سهام شرکت'],
      ],
    };
    const SCREENER_FIELDS = [
      ['ownership_percent_calculated', 'درصد مالکیت', 'number'],
      ['disclosed_shareholder_count', 'تعداد سهام‌دار عمده', 'number'],
      ['disclosed_ownership_percent_sum', 'تمرکز مالکیت عمده٪', 'number'],
      ['shares_change', 'تغییر سهام', 'number'],
      ['change_type', 'نوع تغییر', 'enum'],
      ['entry_status', 'وضعیت ورود', 'enum'],
      ['shareholder_type', 'نوع سهام‌دار', 'enum'],
      ['identity_status', 'وضعیت احراز هویت', 'enum'],
      ['data_completeness', 'تکمیل بودن داده', 'enum'],
      ['market', 'بازار', 'enum'],
      ['has_corporate_action', 'تعداد افزایش سرمایه', 'number'],
      ['date_gregorian', 'تاریخ میلادی (YYYY-MM-DD)', 'date'],
    ];
    function AdvancedScreenerPanel({ onOpenStock }) {
      const [logic, setLogic] = useState('AND');
      const [conds, setConds] = useState([
        { field: 'ownership_percent_calculated', op: '>=', value: 5 },
      ]);
      const [sortBy, setSortBy] = useState('ownership_percent_calculated');
      const [results, setResults] = useState([]);
      const [loading, setLoading] = useState(false);
      const [exporting, setExporting] = useState(false);
      const [exportError, setExportError] = useState('');
      const [queryError, setQueryError] = useState('');

      const runQuery = useCallback(() => {
        setLoading(true);
        setQueryError('');
        apiFetch('/api/v1/screener/query', {
          method: 'POST',
          body: JSON.stringify({ logic, conditions: conds, sort_by: sortBy, sort_dir: 'DESC', limit: 100 }),
        })
          .then(res => setResults(res.rows || []))
          .catch(e => { setResults([]); setQueryError(e.message || 'اجرای فیلتر ناموفق بود.'); })
          .finally(() => setLoading(false));
      }, [logic, conds, sortBy]);

      useEffect(() => { runQuery(); }, []);



      const exportXlsx = async () => {
        setExporting(true);
        setExportError('');
        try {
          const response = await fetch(`${API_BASE}/api/v1/screener/export`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ logic, conditions: conds, sort_by: sortBy, sort_dir: 'DESC' }),
          });
          if (!response.ok) {
            const body = await response.json().catch(() => ({}));
            throw new Error(body.detail || 'ساخت فایل اکسل ناموفق بود.');
          }
          const blob = await response.blob();
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url; a.download = 'tloomberg_shareholder_screener.xlsx';
          document.body.appendChild(a); a.click(); a.remove();
          window.setTimeout(() => URL.revokeObjectURL(url), 1500);
        } catch (error) {
          setExportError(error.message || 'خطا در دریافت فایل اکسل');
        } finally {
          setExporting(false);
        }
      };

      return (
        <div className="space-y-3 text-xs">
          <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-2.5">
            <div className="flex flex-wrap justify-between items-center gap-2">
              <div><h2 className="text-sm font-bold">فیلتر پیشرفتهٔ بازار</h2><p className="text-[11px] text-[var(--text-secondary)] mt-1">شرط‌های مالکیت، تغییر سهام، نوع سهام‌دار، وضعیت هویت و کیفیت داده را همین‌جا ترکیب کن؛ نتایج فیلتر به صفحهٔ نماد متصل هستند.</p></div>
              <div className="flex flex-wrap gap-2">
                <select value={logic} onChange={e => setLogic(e.target.value)} className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)] font-bold">
                  <option value="AND">AND (همه شرط‌ها)</option>
                  <option value="OR">OR (حداقل یک شرط)</option>
                </select>
                <button onClick={() => setConds(p => [...p, { field: 'shareholder_type', op: '=', value: 'legal' }])} className="px-2.5 py-1 rounded bg-[var(--bg-elevated)] border border-[var(--border-subtle)]">+ شرط</button>
                <button onClick={runQuery} className="px-3 py-1 rounded bg-blue-600 text-white font-semibold">اجرای فیلتر</button>
                <button onClick={exportXlsx} disabled={exporting || loading} className="px-3 py-1 rounded border border-emerald-500/40 bg-emerald-600/10 text-emerald-400 font-semibold disabled:opacity-50">
                  {exporting ? 'در حال ساخت فایل...' : 'دانلود فایل اکسل'}
                </button>
              </div>
            </div>

            {conds.map((c, idx) => {
              const fieldMeta = SCREENER_FIELDS.find(f => f[0] === c.field) || SCREENER_FIELDS[0];
              const kind = fieldMeta[2];
              const enumOptions = SCREENER_ENUMS[c.field];
              const setCond = (patch) => setConds(p => p.map((x, i) => i === idx ? { ...x, ...patch } : x));
              return (
              <div key={idx} className="flex flex-wrap gap-2 items-center p-2 rounded bg-[var(--bg-elevated)]">
                <select value={c.field} onChange={e => {
                  const nf = e.target.value;
                  const nk = (SCREENER_FIELDS.find(f => f[0] === nf) || [])[2];
                  if (nk === 'enum') setCond({ field: nf, op: '=', value: (SCREENER_ENUMS[nf] || [['', '']])[0][0] });
                  else setCond({ field: nf, op: '>=', value: '' });
                }} className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)]">
                  {SCREENER_FIELDS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
                </select>
                {kind === 'enum' ? (
                  <span className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)] text-[var(--text-secondary)]">=</span>
                ) : (
                  <select value={c.op} onChange={e => setCond({ op: e.target.value })} className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)]">
                    <option value=">=">&gt;=</option>
                    <option value="<=">&lt;=</option>
                    <option value="=">=</option>
                    <option value=">">&gt;</option>
                    <option value="<">&lt;</option>
                  </select>
                )}
                {kind === 'enum' ? (
                  <select value={c.value} onChange={e => setCond({ value: e.target.value })} className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)] w-64">
                    {(enumOptions || []).map(([v, label]) => <option key={v} value={v}>{label}</option>)}
                  </select>
                ) : kind === 'date' ? (
                  <input type="date" value={c.value || ''} onChange={e => setCond({ value: e.target.value })} className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)] w-40 num" />
                ) : (
                  <input type="number" value={c.value} onChange={e => {
                    const v = e.target.value;
                    setCond({ value: v === '' ? '' : Number(v) });
                  }} className="px-2 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)] w-40 num" placeholder="عدد..." />
                )}
                <button type="button" onClick={() => setConds(p => p.filter((_, i) => i !== idx))} className="cond-remove" aria-label="حذف این شرط">حذف</button>
              </div>
              );
            })}

            <div className="pt-2 border-t border-[var(--border-subtle)] text-[11px] text-[var(--text-secondary)]">
              فیلترها فقط برای همین اجرا استفاده می‌شوند و در دیتابیس ذخیره نمی‌شوند. فایل اکسل بر اساس همین شرط‌ها و با ستون‌های مجازِ نتایج ساخته می‌شود (حداکثر ۵٬۰۰۰ ردیف).
            </div>
          </div>

          {(exportError || queryError) && <div role="alert" className="p-2 rounded border border-red-500/30 bg-red-500/10 text-red-400">{exportError || queryError}</div>}
          <div className="rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] overflow-x-auto">
            <table className="w-full text-right">
              <thead className="bg-[var(--bg-elevated)] text-[var(--text-secondary)]">
                <tr><th className="p-2">نماد</th><th className="p-2">بازار</th><th className="p-2">سهام‌دار</th><th className="p-2">درصد مالکیت</th><th className="p-2">تغییر سهام</th><th className="p-2">تمرکز شرکت٪</th></tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]">
                {loading ? <SkeletonRows cols={6} rows={6} /> : results.length === 0 ? (
                  <tr><td colSpan="6"><EmptyState icon="⌕" title="نتیجه‌ای با این شرط‌ها پیدا نشد" hint="شرط‌ها را ساده‌تر کنید یا مقدار و عملگر را تغییر دهید و دوباره اجرا کنید." /></td></tr>
                ) : results.map((r, i) => (
                  <tr key={i} {...rowActivate(() => onOpenStock(r.symbol))} className="hover:bg-[var(--bg-elevated)] cursor-pointer">
                    <td className="p-2 font-bold text-blue-400">{r.symbol}</td>
                    <td className="p-2">{r.market}</td>
                    <td className="p-2">{r.shareholder_name}</td>
                    <td className="p-2 num font-semibold">{fmtPct(r.ownership_percent_calculated)}</td>
                    <td className="p-2 num">{fmtNum(r.shares_change)}</td>
                    <td className="p-2 num">{fmtPct(r.disclosed_ownership_percent_sum)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      );
    }

    // --- 9. Page 6: Persistent Watchlist with Autocomplete & Sorting ---
    function WatchlistPage({ onOpenStock, currency }) {
      const [items, setItems] = useState([]);
      const [symInput, setSymInput] = useState('');
      const [suggestions, setSuggestions] = useState([]);
      const [activeSuggestionIndex, setActiveSuggestionIndex] = useState(-1);
      const [sortCol, setSortCol] = useState('disclosed_ownership_percent_sum');
      const [sortAsc, setSortAsc] = useState(false);
      const [err, setErr] = useState('');
      const [msg, setMsg] = useState('');

      const load = () => apiFetch('/api/v1/watchlists/default').then(res => setItems(res.items || []));
      useEffect(() => { load(); }, []);

      useEffect(() => {
        if (!symInput.trim()) { setSuggestions([]); return; }
        const t = setTimeout(() => {
          apiFetch(`/api/v1/stocks/search?q=${encodeURIComponent(symInput.trim())}&limit=8`)
            .then(r => { setSuggestions(r.results || []); setActiveSuggestionIndex(-1); })
            .catch(() => { setSuggestions([]); setActiveSuggestionIndex(-1); });
        }, 200);
        return () => clearTimeout(t);
      }, [symInput]);

      const addSym = (targetSym) => {
        const sym = (targetSym || symInput).trim();
        if (!sym) { setErr('نمادی وارد نشده است.'); setMsg(''); return; }
        apiFetch('/api/v1/watchlists/default/symbols', { method: 'POST', body: JSON.stringify({ symbol: sym }) })
          .then(() => { setSymInput(''); setSuggestions([]); setActiveSuggestionIndex(-1); setErr(''); setMsg(`نماد ${sym} به دیده‌بان اضافه شد.`); load(); })
          .catch(e => { setErr(e.message); setMsg(''); });
      };

      const removeSym = (sym) => {
        apiFetch(`/api/v1/watchlists/default/symbols/${encodeURIComponent(sym)}`, { method: 'DELETE' }).then(load);
      };

      const sortedItems = useMemo(() => {
        return [...items].sort((a, b) => {
          const va = a[sortCol] ?? 0, vb = b[sortCol] ?? 0;
          if (typeof va === 'string') return sortAsc ? va.localeCompare(vb, 'fa') : vb.localeCompare(va, 'fa');
          return sortAsc ? va - vb : vb - va;
        });
      }, [items, sortCol, sortAsc]);

      const toggleSort = (col) => {
        if (sortCol === col) setSortAsc(!sortAsc);
        else { setSortCol(col); setSortAsc(false); }
      };

      return (
        <div className="space-y-3 text-xs">
          <ErrorBox error={err} />
          {msg && <div className="p-2.5 rounded border border-emerald-500/40 bg-emerald-500/10 text-emerald-300 text-xs">{msg}</div>}
          <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] flex flex-wrap justify-between items-center gap-2">
            <h1 className="text-sm font-bold">دیده‌بان شخصی (ذخیره‌شده در SQLite)</h1>
            <div className="flex gap-2 relative">
              <input value={symInput} onChange={e => { setSymInput(e.target.value); setMsg(''); setActiveSuggestionIndex(-1); }}
                onKeyDown={e => {
                  handleSearchDropdownKeyDown(e,suggestions,activeSuggestionIndex,setActiveSuggestionIndex,
                    item=>addSym(item.symbol),()=>setSuggestions([]),false);
                  if(e.key==='Enter' && activeSuggestionIndex<0) addSym();
                  if(e.key==='Escape') {setSymInput('');setSuggestions([]);setActiveSuggestionIndex(-1);}
                }}
                aria-expanded={suggestions.length>0}
                aria-activedescendant={activeSuggestionIndex>=0 ? 'watchlist-suggestion-'+suggestions[activeSuggestionIndex]?.symbol : undefined}
                placeholder="جستجو و افزودن نماد... (Enter)" className="px-2.5 py-1 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)] w-56" />
              <button onClick={() => addSym()} className="px-3 py-1 rounded bg-blue-600 text-white">+ افزودن</button>
              {suggestions.length > 0 && (
                <div className="absolute right-0 top-9 w-64 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] shadow-xl z-40" role="listbox" aria-label="نمادهای پیشنهادی">
                  {suggestions.map((s,index) => (
                    <button id={'watchlist-suggestion-'+s.symbol} role="option" aria-selected={activeSuggestionIndex===index}
                      key={s.symbol} onMouseEnter={()=>setActiveSuggestionIndex(index)} onClick={() => addSym(s.symbol)} className="w-full text-right p-2 hover:bg-[var(--bg-elevated)] flex justify-between">
                      <span className="font-bold text-blue-400">{s.symbol}</span>
                      <span className="text-[var(--text-secondary)] truncate">{s.company_name || s.market}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
          <div className="rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] overflow-x-auto">
            <table className="w-full text-right">
              <thead className="bg-[var(--bg-elevated)] text-[var(--text-secondary)]">
                <tr>
                  <th className="p-2 cursor-pointer" onClick={() => toggleSort('symbol')}>نماد ⇅</th>
                  <th className="p-2">نام شرکت</th>
                  <th className="p-2">بازار</th>
                  <th className="p-2 cursor-pointer" onClick={() => toggleSort('disclosed_shareholder_count')}>تعداد عمده ⇅</th>
                  <th className="p-2 cursor-pointer" onClick={() => toggleSort('disclosed_ownership_percent_sum')}>مالکیت عمده٪ ⇅</th>
                  <th className="p-2 cursor-pointer" onClick={() => toggleSort('market_value')}>ارزش بازار ⇅</th>
                  <th className="p-2">حذف</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]">
                {sortedItems.map(s => (
                  <tr key={s.symbol}>
                    <td className="p-2 font-bold text-blue-400 cursor-pointer" onClick={() => onOpenStock(s.symbol)}>{s.symbol}</td>
                    <td className="p-2">{s.company_name || '—'}</td>
                    <td className="p-2">{s.market}</td>
                    <td className="p-2 num">{toFa(s.resolved_shareholder_count)}{s.resolved_status === 'review' ? <span className="text-amber-400" title={s.resolved_status_note || 'رکوردهای تکراری حل‌نشده دارد'}> ⚠</span> : ''}</td>
                    <td className="p-2 num" title={s.resolved_status === 'review' ? s.resolved_status_note : undefined}>{fmtPct(s.resolved_ownership_percent_sum)}</td>
                    <td className="p-2 num">{s.market_value !== null && s.market_value !== undefined ? fmtMoney(s.market_value, currency) : '—'}</td>
                    <td className="p-2"><button onClick={() => removeSym(s.symbol)} className="text-red-400">حذف</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      );
    }

    // --- Market indices workspace ---
    function IndicesPage() {
      return (
        <section className="app-indices-page" aria-labelledby="indices-title">
          <header className="app-indices-heading">
            <span>نمای مستقل عملکرد گروه‌های بورسی</span>
            <h1 id="indices-title">شاخص‌ها</h1>
            <p>شاخص‌های اختصاصی گروه‌های صنعتی و مقایسهٔ عملکرد آن‌ها در این بخش قرار می‌گیرند.</p>
          </header>
          <div className="app-indices-maintenance">
            <span aria-hidden="true">↗</span>
            <strong>در دست تعمیر</strong>
            <p>زیرساخت محاسبه و اعتبارسنجی شاخص‌ها در حال آماده‌سازی است. پس از تکمیل کنترل‌های صحت داده، نمودارها و جدول شاخص‌ها در این تب نمایش داده می‌شوند.</p>
          </div>
        </section>
      );
    }

    // --- 10. Page 7: Account & Plans (Local Placeholder) ---
    function AccountAndPlansPage({ authUser }) {
      const [selectedPlan, setSelectedPlan] = useState('premium_monthly');
      const [paymentMethod, setPaymentMethod] = useState('snappay');
      const verifiedPhone = String(authUser?.user?.phone_e164 || '');
      const phoneVerified = Boolean(authUser?.user?.phone_verified_at);
      const displayPhone = verifiedPhone.startsWith('+98') ? '0' + verifiedPhone.slice(3) : verifiedPhone;
      const [purchasePhone, setPurchasePhone] = useState(displayPhone);
      const [phoneNotice, setPhoneNotice] = useState('');
      const [phoneAccepted, setPhoneAccepted] = useState(false);
      useEffect(() => {
        if (!purchasePhone && displayPhone) setPurchasePhone(displayPhone);
      }, [displayPhone, purchasePhone]);

      const normalizeIranianPhone = value => {
        let phone = String(value || '').replace(/[۰-۹]/g, d => String('۰۱۲۳۴۵۶۷۸۹'.indexOf(d)))
          .replace(/[٠-٩]/g, d => String('٠١٢٣٤٥٦٧٨٩'.indexOf(d))).replace(/[\s().-]/g, '');
        if (/^09\d{9}$/.test(phone)) return '+98' + phone.slice(1);
        if (/^9\d{9}$/.test(phone)) return '+98' + phone;
        if (/^989\d{9}$/.test(phone)) return '+' + phone;
        if (/^\+989\d{9}$/.test(phone)) return phone;
        return '';
      };
      const normalizedPurchasePhone = normalizeIranianPhone(purchasePhone);
      const phoneMatchesAccount = Boolean(phoneVerified && verifiedPhone && normalizedPurchasePhone === verifiedPhone);
      const planOptions = [
        { code: 'premium_monthly', title: 'اشتراک ویژه یک‌ماهه', duration: '۳۰ روز', price: '۸۹۹٬۰۰۰', note: 'برای شروع و استفادهٔ ماهانه' },
        { code: 'premium_quarterly', title: 'اشتراک ویژه سه‌ماهه', duration: '۹۰ روز', price: '۲٬۴۹۹٬۰۰۰', note: 'برای استفادهٔ پیوسته در یک دورهٔ سه‌ماهه' },
      ];
      const selected = planOptions.find(item => item.code === selectedPlan) || planOptions[0];

      const continueWithPhone = () => {
        if (!normalizedPurchasePhone) {
          setPhoneAccepted(false);
          setPhoneNotice('شمارهٔ موبایل معتبر وارد کن؛ مانند ۰۹۳۰۶۳۱۱۴۶۱ یا ۹۳۰۶۳۱۱۴۶۱.');
          return;
        }
        if (!authUser || !phoneVerified) {
          setPhoneAccepted(false);
          setPhoneNotice('برای ادامهٔ خرید، ابتدا با همین شماره وارد حساب شو و کد پیامکی را تأیید کن.');
          const query = new URLSearchParams({
            phone: purchasePhone,
            intent: 'login',
            return_to: '../?purchase=1',
          });
          window.location.assign('./saas/?' + query.toString());
          return;
        }
        if (!phoneMatchesAccount) {
          setPhoneAccepted(false);
          setPhoneNotice('شماره باید با شمارهٔ تأییدشدهٔ همین حساب مطابقت داشته باشد.');
          return;
        }
        setPhoneAccepted(true);
        setPhoneNotice('شمارهٔ تأییدشدهٔ حساب با خریدار مطابقت دارد.');
      };

      return (
        <div className="app-plans-page">
          <header className="app-plans-heading">
            <span>عضویت تلومبرگ</span>
            <h1>خرید اشتراک</h1>
            <p>با اشتراک ویژه به نمودارها، تحلیل‌های عمیق سهام‌داران، پرتفوی و ابزارهای تحلیلی دسترسی پیدا می‌کنی.</p>
          </header>
          <div className="app-plan-grid">
            {planOptions.map(item => (
              <button key={item.code} type="button" className={'app-plan-card ' + (selectedPlan === item.code ? 'is-selected' : '')}
                onClick={() => { setSelectedPlan(item.code); setPhoneAccepted(false); }} aria-pressed={selectedPlan === item.code}>
                <span className="app-plan-card-top"><strong>{item.title}</strong><small>{item.duration}</small></span>
                <span className="app-plan-price"><b>{item.price}</b><small>تومان</small></span>
                <span className="app-plan-note">{item.note}</span>
                <span className="app-plan-select">{selectedPlan === item.code ? 'انتخاب شده' : 'انتخاب این طرح'}</span>
              </button>
            ))}
          </div>
          <section className="app-plan-benefits">
            <strong>دسترسی اشتراک ویژه</strong>
            <p>هر دو طرح، تمام امکانات ویژهٔ کاربران را فعال می‌کنند. مدیریت داده‌های بازار یک مجوز مدیریتی مستقل است و با خرید اشتراک فعال نمی‌شود.</p>
          </section>
          <section className="app-payment-panel">
            <div className="app-payment-panel-heading">
              <div><h2>۱. ثبت شمارهٔ خریدار</h2><p>برای خرید اشتراک، واردکردن شماره و تأیید آن با حساب کاربری الزامی است.</p></div>
              <span>الزامی</span>
            </div>
            <label className="app-payment-label" htmlFor="subscription-phone">شماره موبایل خریدار</label>
            <input id="subscription-phone" className="app-payment-phone" type="tel" inputMode="tel" autoComplete="tel" required
              value={purchasePhone} onChange={event => { setPurchasePhone(event.target.value); setPhoneAccepted(false); setPhoneNotice(''); }}
              placeholder="۰۹۳۰۶۳۱۱۴۶۱ یا ۹۳۰۶۳۱۱۴۶۱" aria-invalid={Boolean(phoneNotice && !phoneAccepted)} />
            <small className="app-payment-help">شماره با صفر ابتدایی یا بدون آن پذیرفته می‌شود؛ نیازی به واردکردن +۹۸ نیست.</small>
            <button type="button" className="app-payment-phone-continue" onClick={continueWithPhone}>
              {phoneMatchesAccount && phoneAccepted ? 'شماره تأیید شده است' : 'تأیید شماره و ادامه'}
            </button>
            {phoneNotice && <p className={'app-payment-phone-notice ' + (phoneAccepted ? 'is-success' : '')} role="status">{phoneNotice}</p>}
            {phoneVerified && verifiedPhone && !phoneMatchesAccount && <small className="app-payment-help">شمارهٔ تأییدشدهٔ حساب: {displayPhone}</small>}

            <div className="app-payment-panel-heading app-payment-stage-two">
              <div><h2>۲. روش پرداخت</h2><p>پس از تأیید شماره، پرداخت از طریق درگاه انتخابی انجام می‌شود.</p></div>
              <span>درگاه‌ها</span>
            </div>
            <div className="app-payment-methods">
              <button type="button" className={'app-payment-method ' + (paymentMethod === 'snappay' ? 'is-selected' : '')}
                onClick={() => setPaymentMethod('snappay')} aria-pressed={paymentMethod === 'snappay'}>
                <strong>اسنپ‌پی</strong><small>پرداخت با اعتبار اسنپ‌پی</small>
              </button>
              <button type="button" className={'app-payment-method ' + (paymentMethod === 'digipay' ? 'is-selected' : '')}
                onClick={() => setPaymentMethod('digipay')} aria-pressed={paymentMethod === 'digipay'}>
                <strong>دیجی‌پی</strong><small>پرداخت با اعتبار دیجی‌پی</small>
              </button>
            </div>
            <div className="app-payment-summary"><span>{selected.title}</span><strong>{selected.price} تومان</strong></div>
            <button type="button" className="app-payment-submit" disabled aria-disabled="true">
              ادامه و پرداخت با {paymentMethod === 'snappay' ? 'اسنپ‌پی' : 'دیجی‌پی'}
            </button>
            <p className="app-payment-disabled-note">
              {phoneAccepted
                ? 'شماره با حساب تأییدشده مطابقت دارد؛ درگاه پرداخت تا زمان تکمیل اتصال و آزمون پذیرندگی فعال نمی‌شود.'
                : 'ابتدا شمارهٔ موبایل را وارد و با حساب تأییدشده مطابقت بده. تا زمان اتصال درگاه پرداخت، این دکمه غیرفعال است.'}
            </p>
          </section>
        </div>
      );
    }

    // --- 11. Page 8: Real Ingestion Administration Panel ---
    function AdminDashboardPage() {
      const [overview, setOverview] = useState(null);
      const [manifests, setManifests] = useState([]);
      const [errors, setErrors] = useState([]);
      const [queue, setQueue] = useState([]);
      const [statusFilter, setStatusFilter] = useState('ALL');
      const [manifestQ, setManifestQ] = useState('');
      const [msg, setMsg] = useState('');

      const refreshAll = useCallback(() => {
        apiFetch('/api/v1/admin/overview').then(setOverview);
        apiFetch(`/api/v1/admin/manifests?status=${statusFilter}&q=${encodeURIComponent(manifestQ)}&limit=50`).then(r => setManifests(r.rows || []));
        apiFetch('/api/v1/admin/errors?limit=30').then(r => setErrors(r.errors || []));
        apiFetch('/api/v1/admin/identity/queue?limit=30').then(r => setQueue(r.queue || []));
      }, [statusFilter, manifestQ]);

      useEffect(() => { refreshAll(); }, [refreshAll]);

      const trigger = (retryFailed) => {
        apiFetch(`/api/v1/admin/ingestion/trigger?retry_failed=${retryFailed}`, { method: 'POST' })
          .then(res => { setMsg(`پایپلاین ایمپورت با PID ${res.pid} شروع شد.`); refreshAll(); })
          .catch(e => setMsg(e.message));
      };

      const resolveLink = (linkId, decision) => {
        apiFetch('/api/v1/admin/identity/resolve', {
          method: 'POST',
          body: JSON.stringify({ link_id: linkId, decision, reason: 'Manual review from Admin panel' }),
        }).then(() => refreshAll());
      };

      const mBySt = overview?.manifests_by_status || {};
      const tot = overview?.totals || {};
      const duck = overview?.sqlite_health || {};
      const run = overview?.latest_run;
      const doneInRun = run ? (run.processed_files + run.failed_files) : 0;
      const pctRun = run && run.total_files > 0 ? Math.min(100, Math.round((doneInRun / run.total_files) * 100)) : 0;

      return (
        <div className="space-y-3 text-xs">
          {msg && <div className="p-2 rounded bg-blue-500/15 text-blue-300">{msg}</div>}

          <div className="grid grid-cols-2 md:grid-cols-6 gap-2">
            {[
              ['فایل‌های کشف‌شده', fmtNum(tot.total_discovered_files ?? 0)],
              ['تکمیل‌شده (Completed)', fmtNum(mBySt.completed ?? 0)],
              ['ناموفق (Failed)', fmtNum(mBySt.failed ?? 0)],
              ['نمادهای یکتا (SQLite)', fmtNum(duck.unique_symbols ?? 0)],
              ['رکوردهای مالکیت', fmtNum(duck.holdings_records ?? 0)],
              ['وضعیت SQLite', duck.healthy ? 'آنلاین' : 'خطا'],
            ].map(([k, v]) => (
              <div key={k} className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)]">
                <div className="text-[var(--text-secondary)]">{k}</div>
                <div className="font-bold mt-1 num">{v}</div>
              </div>
            ))}
          </div>

          <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-2">
            <div className="flex flex-wrap justify-between items-center gap-2">
              <div>
                آخرین ایمپورت موفق: <span className="num">{tot.last_successful_ingestion || '—'}</span> | وضعیت اجرا: <strong>{overview?.ingestion_subprocess_running ? 'در حال پردازش...' : 'آماده'}</strong>
              </div>
              <div className="flex gap-2">
                <button onClick={refreshAll} className="px-2.5 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-elevated)]">به‌روزرسانی</button>
                <button onClick={() => trigger(false)} className="px-3 py-1 rounded bg-blue-600 text-white">شروع / ادامه ایمپورت</button>
                <button onClick={() => trigger(true)} className="px-3 py-1 rounded bg-amber-600 text-white">پردازش مجدد خطاها</button>
              </div>
            </div>
            {run && (
              <div className="space-y-1">
                <div className="flex justify-between text-[11px] text-[var(--text-secondary)]">
                  <span>پیشرفت آخرین اجرا ({run.status}): <span className="num">{fmtNum(doneInRun)} / {fmtNum(run.total_files)}</span> (رد شده بدون تغییر: <span className="num">{fmtNum(run.skipped_files)}</span>)</span>
                  <span className="num font-bold">{toFa(pctRun)}٪</span>
                </div>
                <div className="w-full h-2 rounded bg-[var(--bg-canvas)] overflow-hidden">
                  <div style={{ width: `${pctRun}%` }} className="h-full bg-blue-500 transition-all" />
                </div>
              </div>
            )}
          </div>

          <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-2">
            <div className="flex flex-wrap justify-between items-center gap-2">
              <h2 className="font-bold">مانیفست فایل‌ها (`ingestion_manifests`)</h2>
              <div className="flex flex-wrap gap-1.5">
                <input value={manifestQ} onChange={e => setManifestQ(e.target.value)} placeholder="جستجوی فایل یا نماد..." className="px-2 py-0.5 rounded bg-[var(--bg-canvas)] border border-[var(--border-subtle)]" />
                {['ALL', 'completed', 'pending', 'processing', 'failed'].map(st => (
                  <button key={st} onClick={() => setStatusFilter(st)} className={`px-2 py-0.5 rounded border border-[var(--border-subtle)] ${statusFilter === st ? 'bg-blue-600 text-white' : ''}`}>{st}</button>
                ))}
              </div>
            </div>
            <div className="overflow-x-auto max-h-60 overflow-y-auto">
              <table className="w-full text-right">
                <thead className="bg-[var(--bg-elevated)]"><tr><th className="p-2">فایل</th><th className="p-2">نماد</th><th className="p-2">رکوردهای مالکیت</th><th className="p-2">مرحله</th><th className="p-2">وضعیت</th><th className="p-2">خطا</th></tr></thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {manifests.map(m => (
                    <tr key={m.file_path}><td className="p-2 num">{m.file_name}</td><td className="p-2 font-bold">{m.symbol || '—'}</td><td className="p-2 num">{fmtNum(m.holdings_rows)}</td><td className="p-2">{m.last_stage}</td><td className="p-2">{m.status}</td><td className="p-2 text-red-400">{m.last_error || '—'}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-2">
              <h2 className="font-bold">صف تأیید هویت سهام‌داران ({toFa(queue.length)})</h2>
              <div className="max-h-60 overflow-y-auto space-y-1.5">
                {queue.map(qItem => (
                  <div key={qItem.id} className="p-2 rounded bg-[var(--bg-elevated)] flex justify-between items-center gap-2">
                    <div>
                      <div className="font-semibold">{qItem.observed_name}</div>
                      <div className="text-[10px] text-[var(--text-secondary)] num">{qItem.symbol} | {qItem.id_scheme}:{qItem.raw_source_id} ({qItem.link_status})</div>
                    </div>
                    <div className="flex gap-1">
                      <button onClick={() => resolveLink(qItem.id, 'verified')} className="px-2 py-0.5 rounded bg-emerald-600 text-white">تأیید</button>
                      <button onClick={() => resolveLink(qItem.id, 'conflicting')} className="px-2 py-0.5 rounded bg-red-600 text-white">تعارض</button>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="p-3 rounded border border-[var(--border-subtle)] bg-[var(--bg-panel)] space-y-2">
              <h2 className="font-bold">لاگ خطاهای ایمپورت ({toFa(errors.length)})</h2>
              <div className="max-h-60 overflow-y-auto space-y-1.5">
                {errors.map(er => (
                  <div key={er.id} className="p-2 rounded bg-[var(--bg-elevated)] border border-red-500/20">
                    <div className="font-semibold text-red-400">{er.file_name} {er.sheet_name ? `(${er.sheet_name})` : ''} {er.row_number ? `سطر ${toFa(er.row_number)}` : ''}</div>
                    <div className="text-[11px]">{er.error_message}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      );
    }

    // --- Investor history tab -------------------------------------------------
    // A first-class dashboard view (not an iframe). Data remains intentionally
    // empty until the local server endpoints are ready.
    function InvestorHistoryPage() {
      const metrics = [
        { label: 'ارزش فعلی پرتفوی', note: 'بر اساس آخرین قیمت معتبر', value: '—' },
        { label: 'شرکت‌های مشاهده‌شده', note: 'شناسه‌های دارای سابقه', value: '—' },
        { label: 'آخرین تاریخ مشاهده', note: 'آخرین snapshot موجود', value: '—' },
        { label: 'گروه‌های دارای گرایش', note: 'بر اساس تاریخچهٔ مالکیت', value: '—' },
      ];
      return (
        <div className="investor-history-page">
          <section className="investor-history-hero">
            <div className="investor-history-eyebrow">TLOOMBERG / INVESTOR INTELLIGENCE</div>
            <div className="investor-history-hero-row">
              <div>
                <h1>تاریخچه و گرایش سرمایه‌گذار</h1>
                <p>مسیر سرمایه، تغییر ترکیب پرتفوی و تمرکز سرمایه‌گذار در گروه‌های بورسی</p>
              </div>
              <span className="investor-history-status"><i aria-hidden="true" /> آمادهٔ اتصال به سرور</span>
            </div>
          </section>

          <section className="investor-history-metrics" aria-label="خلاصهٔ اطلاعات سرمایه‌گذار">
            {metrics.map(item => (
              <article className="investor-history-metric" key={item.label}>
                <span>{item.label}</span>
                <strong>{item.value}</strong>
                <small>{item.note}</small>
              </article>
            ))}
          </section>

          <div className="investor-history-layout">
            <aside className="investor-history-panel investor-history-search">
              <div className="investor-history-panel-heading">
                <div><h2>جستجوی سرمایه‌گذار</h2><p>انتخاب شناسه برای مشاهدهٔ تاریخچه</p></div>
                <span className="investor-history-tag">در انتظار داده</span>
              </div>
              <div className="investor-history-search-placeholder">
                <span aria-hidden="true">⌕</span>
                <span>جستجوی نام یا شناسهٔ سرمایه‌گذار</span>
              </div>
              <div className="investor-history-empty-message">
                فهرست سرمایه‌گذاران پس از آماده‌شدن سرویس سمت سرور در این قسمت قرار می‌گیرد.
              </div>
              <div className="investor-history-source">
                <span>منبع اطلاعات</span><strong>سرور محلی تلومبرگ</strong>
              </div>
              <div className="investor-history-source">
                <span>وضعیت اتصال</span><strong>هنوز متصل نشده</strong>
              </div>
            </aside>

            <div className="investor-history-content">
              <section className="investor-history-panel">
                <div className="investor-history-panel-heading">
                  <div><h2>روند ارزش پرتفوی</h2><p>تغییر ارزش مجموع سرمایه‌گذاری‌ها در طول زمان</p></div>
                  <span className="investor-history-tag">نمودار تاریخی</span>
                </div>
                <div className="investor-history-chart-placeholder">
                  <div className="investor-history-chart-grid" aria-hidden="true" />
                  <div className="investor-history-chart-empty">
                    <span aria-hidden="true">⌁</span>
                    <strong>نمودار پس از اتصال داده‌ها نمایش داده می‌شود</strong>
                    <small>در این مرحله هیچ داده یا مقدار نمونه‌ای ساخته نشده است.</small>
                  </div>
                </div>
              </section>

              <div className="investor-history-secondary-grid">
                <section className="investor-history-panel investor-history-mini-panel">
                  <div className="investor-history-panel-heading">
                    <div><h2>ترکیب سرمایه‌گذاری</h2><p>ورود، خروج و تغییر وزن شرکت‌ها</p></div>
                  </div>
                  <div className="investor-history-mini-empty"><span aria-hidden="true">◫</span>پس از آماده‌شدن داده‌ها</div>
                </section>
                <section className="investor-history-panel investor-history-mini-panel">
                  <div className="investor-history-panel-heading">
                    <div><h2>گرایش به گروه‌های بورسی</h2><p>تمرکز تاریخی و چرخش سرمایه</p></div>
                  </div>
                  <div className="investor-history-mini-empty"><span aria-hidden="true">◎</span>پس از آماده‌شدن داده‌ها</div>
                </section>
              </div>
            </div>
          </div>

          <p className="investor-history-footnote">
            این بخش فعلاً فقط رابط کاربری است؛ هیچ درخواست API ارسال نمی‌شود و هیچ دادهٔ ساختگی نمایش داده نمی‌شود.
            ساخت و اتصال داده‌ها در مرحلهٔ بعد از طریق سرور انجام خواهد شد.
          </p>
        </div>
      );
    }


    // Investor Network: built from the live read-only SQLite Sidecar API.
    function InvestorNetworkPage({ currency, onOpenInvestor }) {
      const [data,setData] = useState(null);
      const [loading,setLoading] = useState(true);
      const [error,setError] = useState('');
      const [days,setDays] = useState('180');
      const [limit,setLimit] = useState('350');
      const [query,setQuery] = useState('');
      const [selectedId,setSelectedId] = useState('');
      const [sector,setSector] = useState('');
      const [reload,setReload] = useState(0);
      const [networkLibraryReady,setNetworkLibraryReady] = useState(() => Boolean(window.vis && window.vis.Network && window.vis.DataSet));
      const graphRef = useRef(null);
      const networkRef = useRef(null);

      useEffect(() => {
        const controller = new AbortController();
        setLoading(true);
        setError('');
        setData(null);
        setSelectedId('');
        const url = '/api/v1/investor-network?days=' + encodeURIComponent(days) +
          '&limit=' + encodeURIComponent(limit);
        apiFetch(url,{signal:controller.signal})
          .then(result => {
            if (result.source !== 'sqlite_sidecar' || !Array.isArray(result.nodes) || !Array.isArray(result.edges)) {
              throw new Error('ساختار پاسخ شبکه معتبر نیست یا منبع دادهٔ عملیاتی تأیید نشد.');
            }
            setData(result);
          })
          .catch(err => { if (err.name !== 'AbortError') setError(err.message || 'دریافت شبکه از دیتابیس ناموفق بود.'); })
          .finally(() => { if (!controller.signal.aborted) setLoading(false); });
        return () => controller.abort();
      },[days,limit,reload]);

      const searchResults = useMemo(() => {
        if (!data || !query.trim() || selectedId) return [];
        const q = query.trim().toLocaleLowerCase('fa');
        return data.nodes.filter(node =>
          String(node.name || '').toLocaleLowerCase('fa').includes(q) ||
          String(node.id || '').toLocaleLowerCase('fa').includes(q)
        ).slice(0,10);
      },[data,query,selectedId]);

      const visibleNodes = useMemo(() => {
        if (!data) return [];
        let nodes = sector
          ? data.nodes.filter(node => (node.sector_labels || []).includes(sector))
          : data.nodes;
        if (selectedId) {
          const linked = new Set([selectedId]);
          data.edges.forEach(edge => {
            if (edge.from === selectedId) linked.add(edge.to);
            if (edge.to === selectedId) linked.add(edge.from);
          });
          nodes = nodes.filter(node => linked.has(node.id));
        }
        return nodes;
      },[data,sector,selectedId]);

      const visibleEdges = useMemo(() => {
        if (!data) return [];
        const ids = new Set(visibleNodes.map(node => node.id));
        return data.edges.filter(edge => ids.has(edge.from) && ids.has(edge.to) &&
          (!selectedId || edge.from === selectedId || edge.to === selectedId));
      },[data,visibleNodes,selectedId]);

      useEffect(() => {
        if (!data || networkLibraryReady) return;
        let active = true;
        loadScriptOnce('./assets/vendor/vis-network.min.js')
          .then(() => { if (active) setNetworkLibraryReady(true); })
          .catch(() => { if (active) setError('کتابخانهٔ نمایش شبکه بارگذاری نشد.'); });
        return () => { active = false; };
      }, [data, networkLibraryReady]);

      useEffect(() => {
        if (!data || !graphRef.current || !networkLibraryReady || !window.vis || !window.vis.Network || !window.vis.DataSet) return;
        const selected = new Set(selectedId ? [selectedId] : []);
        const nodes = visibleNodes.map(node => ({
          id: node.id,
          label: selectedId ? String(node.name || node.id).slice(0,20) : '',
          title: [
            node.name || 'نامشخص',
            node.id,
            'ارتباط مستقیم: ' + (node.degree || 0),
            'تغییرات افشاشده: ' + (node.event_count || 0),
            'نمادها: ' + (node.instrument_count || 0)
          ].join('\\n'),
          value: 7 + Math.sqrt(Number(node.degree || 0)) * 5,
          color: selected.has(node.id)
            ? {background:'#dcae55',border:'#ffe0a0'}
            : {background:'#3978bb',border:'#8bbcff'},
          font:{color:'#f4f7ff',size:12,face:'Vazirmatn'},
          borderWidth:selected.has(node.id)?3:1.5
        }));
        const edges = visibleEdges.map((edge,index) => ({
          id:'edge-'+index,
          from:edge.from,
          to:edge.to,
          width:1 + Math.min(5,Number(edge.score || 0)/22),
          color:{color:'#6384a6',opacity:0.62},
          title:[
            'امتیاز ارتباط: '+toFa(edge.score),
            'نمادهای مشترک: '+toFa(edge.shared_instruments),
            'شواهد تغییر هم‌جهت: '+toFa(edge.evidence_count),
            'افزایش‌ها: '+toFa(edge.increase_matches),
            'کاهش‌ها: '+toFa(edge.decrease_matches),
            'میانگین فاصلهٔ بازه‌ها: '+toFa(edge.avg_gap_days)+' روز',
            'نمونه نمادها: '+(edge.instrument_examples||[]).join('، ')
          ].join('\\n')
        }));
        if (networkRef.current) {
          networkRef.current.destroy();
          networkRef.current = null;
        }
        networkRef.current = new window.vis.Network(
          graphRef.current,
          {nodes:new window.vis.DataSet(nodes),edges:new window.vis.DataSet(edges)},
          {
            autoResize:true,
            interaction:{hover:true,tooltipDelay:150,navigationButtons:true,keyboard:{enabled:true},hideEdgesOnDrag:true},
            nodes:{shape:'dot',borderWidth:1.5,scaling:{min:7,max:34},font:{strokeWidth:0}},
            edges:{smooth:{type:'continuous'},selectionWidth:2},
            physics:{
              enabled:true,
              solver:'forceAtlas2Based',
              forceAtlas2Based:{gravitationalConstant:-65,springLength:selectedId?145:105,springConstant:0.055,avoidOverlap:0.8},
              stabilization:{iterations:180,fit:true},
              minVelocity:0.8
            }
          }
        );
        networkRef.current.on('click',params => {
          if (params.nodes && params.nodes.length) {
            const id=String(params.nodes[0]);
            const node=data.nodes.find(item=>item.id===id);
            setSelectedId(id);
            setQuery(node?.name || id);
          } else {
            setSelectedId('');
          }
        });
        return () => {
          if (networkRef.current) {
            networkRef.current.destroy();
            networkRef.current = null;
          }
        };
      },[data,visibleNodes,visibleEdges,selectedId,networkLibraryReady]);

      const nodeMap = useMemo(() => new Map((data?.nodes || []).map(node=>[node.id,node])),[data]);
      const selectedNode = selectedId ? nodeMap.get(selectedId) : null;
      const connections = useMemo(() => {
        if (!data || !selectedId) return [];
        return data.edges.filter(edge=>edge.from===selectedId || edge.to===selectedId)
          .sort((a,b)=>Number(b.score||0)-Number(a.score||0))
          .map(edge=>({edge,other:nodeMap.get(edge.from===selectedId?edge.to:edge.from)}))
          .filter(item=>item.other);
      },[data,selectedId,nodeMap]);

      const chooseInvestor = node => {
        if (!node) return;
        setSelectedId(node.id);
        setSector('');
        setQuery(node.name || node.id);
      };
      const resetGraph = () => { setSelectedId('');setQuery('');setSector(''); };

      return <div className="investor-network-page">
        <header className="inw-live-header">
          <div>
            <span className="inw-live-eyebrow">TLOOMBERG / INVESTOR NETWORK</span>
            <h1>شبکه تعاملی سرمایه‌گذاران</h1>
            <p>ارتباط سرمایه‌گذاران بر پایهٔ هم‌زمانی تغییرات افشاشدهٔ مالکیت در داده‌های عملیاتی بازار</p>
          </div>
          <div className="inw-live-source"><i/> اتصال خواندنی به دیتابیس</div>
        </header>

        {error && <div className="investor-network-error" role="alert">{error}</div>}

        <section className="inw-live-toolbar">
          <div className="inw-live-search-wrap">
            <label htmlFor="inw-live-search">جستجوی سرمایه‌گذار</label>
            <input id="inw-live-search" value={query}
              onChange={event=>{setQuery(event.target.value);setSelectedId('');}}
              onKeyDown={event=>{if(event.key==='Enter'&&searchResults.length)chooseInvestor(searchResults[0]);}}
              placeholder="نام یا شناسهٔ سرمایه‌گذار"/>
            {searchResults.length>0&&<div className="inw-live-search-results">
              {searchResults.map(node=><button type="button" key={node.id} onClick={()=>chooseInvestor(node)}>
                <strong>{node.name}</strong><small>{node.id}</small>
              </button>)}
            </div>}
          </div>
          <label className="inw-live-field">بازهٔ تحلیل
            <select value={days} onChange={event=>setDays(event.target.value)}>
              <option value="90">۹۰ روز</option><option value="180">۱۸۰ روز</option>
              <option value="365">یک سال</option><option value="730">دو سال</option>
            </select>
          </label>
          <label className="inw-live-field">تعداد گره‌ها
            <select value={limit} onChange={event=>setLimit(event.target.value)}>
              <option value="150">۱۵۰</option><option value="350">۳۵۰</option>
              <option value="600">۶۰۰</option><option value="1000">۱۰۰۰</option>
            </select>
          </label>
          <label className="inw-live-field">گروه بورسی
            <select value={sector} onChange={event=>{setSector(event.target.value);setSelectedId('');}}>
              <option value="">همهٔ گروه‌ها</option>
              {(data?.groups||[]).map(group=><option key={group.label} value={group.label}>{group.label}</option>)}
            </select>
          </label>
          <button type="button" className="inw-live-action" onClick={()=>setReload(value=>value+1)} disabled={loading}>↻ به‌روزرسانی</button>
          <button type="button" className="inw-live-reset" onClick={resetGraph}>نمای کلی</button>
        </section>

        <section className="inw-live-metrics">
          <article><small>سرمایه‌گذاران در گراف</small><strong>{toFa(data?.counts?.investors||0)}</strong></article>
          <article><small>ارتباطات شناسایی‌شده</small><strong>{toFa(data?.counts?.edges||0)}</strong></article>
          <article><small>تغییرات افشاشده</small><strong>{toFa(data?.counts?.events||0)}</strong></article>
          <article><small>افق داده</small><strong>{toFa(data?.window_days||Number(days))} روز</strong></article>
        </section>

        <div className="inw-live-layout">
          <section className="inw-live-graph-panel">
            <div className="inw-live-panel-head">
              <div><h2>{selectedNode ? 'ارتباطات مستقیم '+selectedNode.name : 'نقشهٔ ارتباط سرمایه‌گذاران'}</h2>
                <p>{loading?'در حال خواندن اطلاعات دیتابیس…':(selectedNode?'گره انتخاب‌شده و ارتباطات مستقیم آن':'برای مشاهدهٔ ارتباطات یک سرمایه‌گذار روی گره او کلیک کن.')}</p>
              </div>
              <span>{data?.source==='sqlite_sidecar'?'SQLite · Read-only':'در انتظار داده'}</span>
            </div>
            {loading&&!data&&<div className="inw-live-placeholder">در حال خواندن Sidecar عملیاتی…</div>}
            {!loading&&data&&!visibleNodes.length&&<div className="inw-live-placeholder">برای این فیلتر دادهٔ تغییر مالکیت قابل‌مقایسه‌ای پیدا نشد.</div>}
            <div ref={graphRef} className="inw-live-graph" aria-label="گراف تعاملی ارتباط سرمایه‌گذاران"/>
            <div className="inw-live-legend">
              <span><i className="inw-dot-investor"/> سرمایه‌گذار</span>
              <span><i className="inw-dot-selected"/> انتخاب‌شده</span>
              <span>ضخامت یال = امتیاز ارتباط</span>
            </div>
            {data?.truncated&&<p className="inw-live-warning">برای کنترل زمان پاسخ، بخشی از رویدادهای کاندید محدود شده است؛ بازه یا تعداد گره‌ها را کاهش بده.</p>}
          </section>

          <aside className="inw-live-detail">
            {selectedNode ? <>
              <div className="inw-live-detail-head"><small>سرمایه‌گذار انتخاب‌شده</small><h2>{selectedNode.name}</h2><code>{selectedNode.id}</code></div>
              <div className="inw-live-detail-stats">
                <div><small>ارتباط مستقیم</small><strong>{toFa(connections.length)}</strong></div>
                <div><small>افزایش‌های افشاشده</small><strong>{toFa(selectedNode.increase_events)}</strong></div>
                <div><small>کاهش‌های افشاشده</small><strong>{toFa(selectedNode.decrease_events)}</strong></div>
                <div><small>نمادهای دارای سابقه</small><strong>{toFa(selectedNode.instrument_count)}</strong></div>
              </div>
              <button type="button" className="inw-live-portfolio" onClick={()=>onOpenInvestor(selectedNode.id)}>مشاهدهٔ پرتفوی سرمایه‌گذار ↗</button>
              <h3>ارتباط‌های نزدیک‌تر</h3>
              <div className="inw-live-connections">
                {connections.length===0&&<p>برای این سرمایه‌گذار ارتباط قابل‌نمایشی در این بازه پیدا نشد.</p>}
                {connections.slice(0,30).map(({edge,other})=><button type="button" key={other.id} onClick={()=>chooseInvestor(other)}>
                  <span><strong>{other.name}</strong><small>{other.id}</small></span>
                  <b>{toFa(edge.score)}</b>
                  <small className="inw-live-connection-meta">{toFa(edge.shared_instruments)} نماد · {toFa(edge.evidence_count)} شاهد</small>
                </button>)}
              </div>
            </> : <>
              <div className="inw-live-detail-head"><small>نمای کلی شبکه</small><h2>انتخاب یک گره</h2></div>
              <p>با انتخاب هر گره، ارتباطات مستقیم، جهت تغییرات مالکیت و نمادهای مشترک نمایش داده می‌شود.</p>
              <div className="inw-live-scope">
                <strong>دامنهٔ داده</strong>
                <span>تا {toFa(data?.candidate_investors_scanned||0)} شناسهٔ کاندید از جدول سرمایه‌گذاران بررسی شده است.</span>
                <span>تعداد گره‌ها با سقف انتخابی محدود می‌شود تا گراف خوانا و پاسخ‌گو بماند.</span>
              </div>
            </>}
          </aside>
        </div>

        <footer className="inw-live-method">
          <strong>روش‌شناسی و محدودیت داده</strong>
          <p>منبع، تاریخچهٔ مالکیت عملیاتی در SQLite Sidecar است. ارتباط زمانی یعنی دو شناسه در یک ابزار بورسی، در بازه‌های افشای متوالی و با جهت تغییر یکسان، حداکثر ۳۰ روز فاصله داشته‌اند. این داده دفتر معاملات لحظه‌ای نیست؛ بنابراین افزایش سهام اثبات خرید و کاهش سهام اثبات فروش نیست و ارتباط شبکه نیز به‌معنای هماهنگی یا رابطهٔ علّی نیست.</p>
          <small>آخرین تاریخ مبنا: {data?.cutoff_date||'—'} · {data?.sector_registry?.available?'رجیستری گروه‌های رسمی در دسترس است':'رجیستری گروه‌ها در این محیط در دسترس نیست'}</small>
        </footer>
      </div>;
    }

    // --- Account menu drawer -------------------------------------------------
    // UI preview only: identity, balances, roles and transactions are server-owned.
    function AccountMenuDrawer({ open, page, onClose, demoMenuRole, authUser, dateMode, setDateMode, currency, setCurrency, theme, setTheme, onNavigate, onLogout }) {
      const [view, setView] = useState('home');
      const [supportExpanded, setSupportExpanded] = useState(true);
      const [referralData, setReferralData] = useState(null);
      const [referralLoading, setReferralLoading] = useState(false);
      const [referralError, setReferralError] = useState('');
      const demo = Boolean(demoMenuRole);
      const user = authUser?.user || (authUser?.public_id ? authUser : null);
      const authenticated = Boolean(authUser && !authUser.demo && user);
      const signedIn = demo || authenticated;
      const superadminPreview = demoMenuRole === 'superadmin' || authUser?.role === 'superadmin';

      const [rendered, setRendered] = useState(open);
      const [closing, setClosing] = useState(false);
      useEffect(() => {
        if (open) {
          setRendered(true); setClosing(false); setView('home');
          return;
        }
        if (!rendered) return;
        setClosing(true);
        const timer = window.setTimeout(() => { setRendered(false); setClosing(false); }, 260);
        return () => window.clearTimeout(timer);
      }, [open]);
      useEffect(() => {
        if (!open || view !== 'profile' || !signedIn) {
          setReferralLoading(false);
          return;
        }
        if (!AUTH_API_BASE) {
          setReferralData(null);
          setReferralError('برای بارگذاری کد دعوت و ذخیرهٔ اطلاعات حساب، اتصال API احراز هویت و Commerce روی دامنهٔ اصلی لازم است.');
          return;
        }
        let active = true;
        setReferralLoading(true);
        setReferralError('');
        fetch(`${AUTH_API_BASE}/api/v1/wallet/referrals`, {
          credentials: 'include',
          headers: { Accept: 'application/json' },
        })
          .then(async response => {
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(payload.detail || 'دریافت کد دعوت ناموفق بود.');
            return payload;
          })
          .then(payload => { if (active) setReferralData(payload); })
          .catch(error => { if (active) setReferralError(error.message); })
          .finally(() => { if (active) setReferralLoading(false); });
        return () => { active = false; };
      }, [open, view, signedIn]);

      useEffect(() => {
        if (!rendered) return;
        const previousOverflow = document.body.style.overflow;
        document.body.style.overflow = 'hidden';
        return () => { document.body.style.overflow = previousOverflow; };
      }, [rendered]);
      if (!rendered) return null;
      const SettingChoice = ({ label, aLabel, aValue, bLabel, bValue, value, onChange }) => (
        <div className="app-drawer-setting-row">
          <span>{label}</span>
          <div className="app-drawer-segment" role="group" aria-label={label}>
            <button type="button" className={value === aValue ? 'is-active' : ''} onClick={() => onChange(aValue)}>{aLabel}</button>
            <button type="button" className={value === bValue ? 'is-active' : ''} onClick={() => onChange(bValue)}>{bLabel}</button>
          </div>
        </div>
      );

      return (
        <>
          <button type="button" className={'app-drawer-backdrop' + (closing ? ' is-closing' : '')} onClick={onClose} aria-label="بستن منو با کلیک بیرون پنل" />
          <aside className={'app-drawer-panel' + (closing ? ' is-closing' : '')} role="dialog" aria-modal="true" aria-label="منوی حساب کاربری" dir="rtl">
            <header className="app-drawer-header"><div className="app-drawer-brand"><span><small>فضای کاربری</small><strong>تلومبرگ</strong></span></div>
              <div className="app-drawer-header-actions">
                {view !== 'home' && <button type="button" className="app-drawer-view-back" onClick={() => setView('home')} aria-label="بازگشت به منو" title="بازگشت به منو">→</button>}
                <button type="button" className="app-drawer-close" onClick={onClose} aria-label="بستن منو" title="بستن منو">×</button>
              </div></header>
            <div className="app-drawer-scroll">
              {view === 'home' && (
                <>

                  <section className="app-drawer-user-card">
                    <div className="app-drawer-user-avatar">{superadminPreview ? 'مد' : demo ? 'ک' : 'م'}</div>
                    <div className="app-drawer-user-copy">
                      <strong>{superadminPreview ? 'مدیر کل' : (user?.display_name || user?.full_name || user?.username || (signedIn ? 'کاربر تلومبرگ' : 'مهمان تلومبرگ'))}</strong>
                      <small>{demo ? 'حالت آزمایشی · هویت از سرور تأیید نشده' : authenticated ? `شناسهٔ کاربر: ${user?.public_id || user?.username || 'در انتظار تخصیص'}` : 'برای دسترسی به پروفایل وارد حساب شو'}</small>
                    </div>
                    <span className="app-drawer-status-dot" />
                  </section>
                  {!signedIn && (
                    <a className="app-drawer-login" href="./saas/">
                      <span><strong>ورود یا ساخت حساب</strong><small>با شماره تماس یا حساب گوگل</small></span><b>←</b>
                    </a>
                  )}
                  <div className="app-drawer-group-label">حساب و اشتراک</div>
                  <button type="button" className="app-drawer-nav-item" onClick={() => setView('profile')}>
                    <span className="app-drawer-nav-icon">♙</span>
                    <span><strong>پروفایل</strong><small>اطلاعات حساب، نوع عضویت، کیف پول و دعوت دوستان</small></span><b>‹</b>
                  </button>
                  <button type="button" className="app-drawer-nav-item app-drawer-nav-primary" onClick={() => { onNavigate('account'); onClose(); }}>
                    <span className="app-drawer-nav-icon">✦</span>
                    <span><strong>خرید اشتراک ویژه</strong><small>یک‌ماهه ۸۹۹٬۰۰۰ · سه‌ماهه ۲٬۴۹۹٬۰۰۰ تومان</small></span><b>‹</b>
                  </button>
                  <div className="app-drawer-group-label app-drawer-group-button">
                    <span>پشتیبانی</span><button type="button" onClick={() => setSupportExpanded(value => !value)} aria-expanded={supportExpanded}>{supportExpanded ? '−' : '+'}</button>
                  </div>
                  {supportExpanded && (
                    <div className="app-drawer-support-links">
                      <button type="button" onClick={() => setView('faq')}><span>؟</span>سوالات متداول <b>‹</b></button>
                      <button type="button" onClick={() => setView('ticket-new')}><span>＋</span>تیکت جدید <b>‹</b></button>
                      <button type="button" onClick={() => setView('ticket-history')}><span>▤</span>تاریخچهٔ تیکت‌ها <b>‹</b></button>
                    </div>
                  )}
                  <div className="app-drawer-group-label">تنظیمات نمایش</div>
                  <section className="app-drawer-settings-card">
                    <SettingChoice label="تقویم" aLabel="شمسی" aValue="jalali" bLabel="میلادی" bValue="gregorian" value={dateMode} onChange={setDateMode} />
                    <SettingChoice label="واحد پول" aLabel="ریال" aValue="IRR" bLabel="تومان" bValue="IRT" value={currency} onChange={setCurrency} />
                    <SettingChoice label="پوسته" aLabel="روشن" aValue="light" bLabel="تیره" bValue="dark" value={theme} onChange={setTheme} />
                    <button type="button" className="app-drawer-more-settings" onClick={() => setView('settings')}>تنظیمات کامل و حریم خصوصی <b>‹</b></button>
                  </section>
                  {superadminPreview && (
                    <>
                      <div className="app-drawer-group-label">مدیریت · پیش‌نمایش سوپرادمین</div>
                      <button type="button" className="app-drawer-nav-item" onClick={() => setView('admin')}>
                        <span className="app-drawer-nav-icon">⚙</span>
                        <span><strong>مدیریت سامانه</strong><small>کاربران، نقش‌ها، پشتیبانی و تحلیل رفتار</small></span><b>‹</b>
                      </button>
                    </>
                  )}
                </>
              )}

              {view === 'profile' && (
                <section className="app-drawer-view">
                  <div className="app-drawer-view-heading"><small>حساب کاربری</small><h2>پروفایل من</h2></div>
                  <div className="app-drawer-detail-card">
                    <div className="app-drawer-card-title">اطلاعات حساب</div>
                    <div className="app-drawer-detail-row"><span>شناسهٔ کاربر</span><strong>{user?.public_id || 'پس از اتصال حساب'}</strong></div>
                    <div className="app-drawer-detail-row"><span>نام کاربری</span><strong>{user?.username || 'ثبت نشده'}</strong></div>
                    <div className="app-drawer-detail-row"><span>شماره تماس</span><strong>{user?.phone_e164 || 'ثبت نشده'}</strong></div>
                    <div className="app-drawer-detail-row"><span>ایمیل</span><strong>{user?.email || 'ثبت نشده'}</strong></div>
                    <div className="app-drawer-detail-row"><span>نوع حساب</span><strong>{superadminPreview ? 'سوپرادمین' : authenticated ? (authUser?.role || 'کاربر') : demo ? 'عادی · نمایشی' : 'مهمان'}</strong></div>
                    <div className="app-drawer-detail-row"><span>وضعیت اشتراک</span><strong>از سرور استعلام می‌شود</strong></div>
                  </div>
                  <div className="app-drawer-detail-card">
                    <div className="app-drawer-card-title">کیف پول</div>
                    <div className="app-drawer-wallet-total"><small>موجودی کل</small><strong>— <small>تومان</small></strong></div>
                    <div className="app-drawer-wallet-grid">
                      <div><small>موجودی نقدی</small><strong>—</strong></div><div><small>قابل برداشت</small><strong>—</strong></div><div><small>هدیه و دعوت</small><strong>—</strong></div>
                    </div>
                    <p className="app-drawer-note">هدیهٔ دعوت قابل برداشت نیست. برداشت فقط از موجودی نقدیِ حاصل از واریزهای خود کاربر، پس از کسر برداشت‌های رزروشده و خریدهای انجام‌شده مجاز است.</p>
                    <div className="app-drawer-disabled-actions"><button type="button" disabled>شارژ کیف پول</button><button type="button" disabled>درخواست برداشت</button></div>
                    <button type="button" className="app-drawer-text-link" onClick={() => setView('wallet-history')}>مشاهدهٔ تاریخچهٔ واریز، برداشت و هدیه <b>‹</b></button>
                  </div>
                  <div className="app-drawer-detail-card">
                    <div className="app-drawer-card-title">دعوت از دوستان</div>
                    <div className="app-drawer-invite-code">{referralLoading ? 'در حال دریافت کد دعوت…' : referralData?.code || (AUTH_API_BASE ? 'کد دعوت هنوز ایجاد نشده است' : 'کد دعوت پس از اتصال سرویس حساب نمایش داده می‌شود')}</div>
                    {referralError && <p className="app-drawer-note" role="status">{referralError}</p>}
                    {referralData?.summary && <p className="app-drawer-note">دعوت‌ها: {fmtNum(referralData.summary.total || 0)} · در انتظار: {fmtNum(referralData.summary.pending || 0)} · پاداش‌گرفته: {fmtNum(referralData.summary.rewarded || 0)}</p>}
                    <p className="app-drawer-note">با تکمیل شرایط دعوت، ۱۰۰٬۰۰۰ تومان اعتبار هدیه به کیف پول شما اضافه می‌شود. این اعتبار در بخش هدیه ثبت می‌شود و قابل برداشت نقدی نیست.</p>
                    {!signedIn && <p className="app-drawer-note">برای دریافت کد اختصاصی خود، ابتدا وارد حساب کاربری شو.</p>}
                  </div>
                  <div className="app-drawer-detail-card">
                    <div className="app-drawer-card-title">تاریخچهٔ کیف پول</div>
                    <div className="app-drawer-empty">پس از اتصال دیتابیس حساب، واریز، برداشت، خرید اشتراک و هدیهٔ دعوت با تاریخ، مبلغ و وضعیت نمایش داده می‌شوند.</div>
                  </div>
                </section>
              )}

              {view === 'wallet-history' && (
                <section className="app-drawer-view">
                  <div className="app-drawer-view-heading"><small>کیف پول</small><h2>تاریخچهٔ تراکنش‌ها</h2></div>
                  <div className="app-drawer-detail-card"><div className="app-drawer-empty">تراکنش‌های واقعی کیف پول هنوز به این صفحه متصل نیستند. در نسخهٔ نهایی هر واریز، برداشت، خرید، برگشت وجه و هدیهٔ دعوت جداگانه ثبت می‌شود.</div></div>
                </section>
              )}

              {view === 'settings' && (
                <section className="app-drawer-view">
                  <div className="app-drawer-view-heading"><small>شخصی‌سازی</small><h2>تنظیمات</h2></div>
                  <div className="app-drawer-settings-card">
                    <SettingChoice label="تقویم" aLabel="شمسی" aValue="jalali" bLabel="میلادی" bValue="gregorian" value={dateMode} onChange={setDateMode} />
                    <SettingChoice label="واحد پول" aLabel="ریال" aValue="IRR" bLabel="تومان" bValue="IRT" value={currency} onChange={setCurrency} />
                  </div>
                  <div className="app-drawer-detail-card">
                    <div className="app-drawer-card-title">حریم خصوصی و تحلیل تجربهٔ کاربری</div>
                    <p className="app-drawer-note">تحلیل کلیک‌ها، عمق اسکرول و مدت مکث فقط پس از رضایت روشن کاربر فعال می‌شود. رمز، کد یک‌بارمصرف، شماره تماس، ایمیل، اطلاعات پرداخت و متن خصوصی تیکت ثبت نمی‌شوند.</p>
                    <span className="app-drawer-pending-tag">پنل رضایت و اتصال ثبت رویدادها در انتظار API است</span>
                  </div>
                </section>
              )}

              {view === 'faq' && (
                <section className="app-drawer-view">
                  <div className="app-drawer-view-heading"><small>مرکز راهنما</small><h2>سوالات متداول</h2></div>
                  {[
                    ['چطور اشتراک بخرم؟','طرح یک‌ماهه یا سه‌ماهه را انتخاب می‌کنی، شمارهٔ تماس را تأیید می‌کنی و سپس از طریق اسنپ‌پی یا دیجی‌پی پرداخت می‌کنی. اتصال واقعی درگاه هنوز فعال نشده است.'],
                    ['هدیهٔ دعوت قابل برداشت است؟','خیر. هدیه در موجودی کل دیده می‌شود اما قابل برداشت نیست؛ فقط ماندهٔ نقدی حاصل از واریزهای کاربر قابل برداشت است.'],
                    ['چطور با پشتیبانی ارتباط بگیرم؟','از قسمت تیکت جدید درخواستت را ثبت می‌کنی و وضعیت و پاسخ را در تاریخچهٔ تیکت می‌بینی. سرویس تیکت هنوز به API وصل نیست.'],
                    ['اطلاعات حساب به دیتابیس بورس وصل است؟','خیر. دیتابیس حساب، پرداخت و رفتار کاربران از دیتابیس اطلاعات بازار و سهام جداست.'],
                  ].map(([question, answer]) => (
                    <details key={question} className="app-drawer-faq-item"><summary>{question}</summary><p>{answer}</p></details>
                  ))}
                </section>
              )}

              {view === 'ticket-new' && (
                <section className="app-drawer-view">
                  <div className="app-drawer-view-heading"><small>پشتیبانی</small><h2>تیکت جدید</h2></div>
                  <div className="app-drawer-detail-card">
                    <span className="app-drawer-pending-tag">ارسال تیکت پس از اتصال API فعال می‌شود</span>
                    <label className="app-drawer-field-label">موضوع</label><input disabled placeholder="موضوع تیکت" />
                    <label className="app-drawer-field-label">دسته‌بندی</label><select disabled><option>انتخاب دسته‌بندی</option><option>حساب کاربری</option><option>پرداخت و کیف پول</option><option>مشکل فنی</option></select>
                    <label className="app-drawer-field-label">متن پیام</label><textarea disabled rows="5" placeholder="متن درخواست شما..." />
                    <button type="button" disabled className="app-drawer-disabled-button">ارسال تیکت</button>
                  </div>
                </section>
              )}

              {view === 'ticket-history' && (
                <section className="app-drawer-view">
                  <div className="app-drawer-view-heading"><small>پشتیبانی</small><h2>تاریخچهٔ تیکت‌ها</h2></div>
                  <div className="app-drawer-detail-card">
                    <div className="app-drawer-empty">با اتصال سامانهٔ تیکت، شماره، موضوع، وضعیت، کارشناس پاسخ‌گو و پیام‌های هر تیکت نمایش داده می‌شود.</div>
                    <button type="button" className="app-drawer-secondary-action" onClick={() => setView('ticket-new')}>ایجاد تیکت جدید</button>
                  </div>
                </section>
              )}

              {view === 'admin' && superadminPreview && (
                <section className="app-drawer-view">
                  <div className="app-drawer-view-heading"><small>پنل مدیر کل</small><h2>مدیریت سامانه</h2></div>
                  <span className="app-drawer-pending-tag">پیش‌نمایش؛ نقش واقعی فقط از سرور خوانده می‌شود</span>
                  <div className="app-drawer-detail-card">
                    <button type="button" className="app-drawer-admin-action" disabled><strong>افزودن ادمین</strong><small>اختصاص نقش admin با ثبت مدیر اعطاکننده</small></button>
                    <button type="button" className="app-drawer-admin-action" disabled><strong>افزودن ادمین پشتیبانی</strong><small>نقش support با دسترسی فقط به تیکت‌ها</small></button>
                    <button type="button" className="app-drawer-admin-action" disabled><strong>مدیریت کاربران و دسترسی‌ها</strong><small>نقش‌ها بر اساس مجوزهای RBAC</small></button>
                    <button type="button" className="app-drawer-admin-action" disabled><strong>گزارش رفتار کاربران</strong><small>کلیک‌ها، اسکرول، زمان مکث و مسیرهای پرتردد</small></button>
                    <button type="button" className="app-drawer-admin-action" disabled><strong>مدیریت داده‌های بازار</strong><small>مجوز مستقل، خارج از اشتراک مشتریان</small></button>
                  </div>
                </section>
              )}

              {view === 'home' && (
                <div className="app-drawer-menu-end">
                  {signedIn ? <button type="button" className="app-drawer-logout" onClick={onLogout}>{demo ? 'خروج از حساب آزمایشی' : 'خروج از حساب'} <span>↪</span></button>
                    : <a href="./saas/" className="app-drawer-footer-login">ورود به حساب کاربری</a>}
                  <small>اطلاعات مالی و دسترسی‌ها فقط پس از اتصال سرویس حساب نمایش داده می‌شوند.</small>
                </div>
              )}
            </div>

          </aside>
        </>
      );
    }

    // --- 12. Root Shell ---
    const NAV_PAGES = [
      { id: 'indices', label: 'شاخص‌ها' },
      { id: 'market', label: 'نمای کلی بازار' },
      { id: 'stock', label: 'صفحهٔ نماد' },
      { id: 'shareholders', label: 'تحلیل سهام‌داران' },
      { id: 'portfolio', label: 'پرتفوی سرمایه‌گذاران' },
      { id: 'investor-history', label: 'تاریخچه و گرایش سرمایه‌گذار' },
      { id: 'investor-network', label: 'شبکه سرمایه‌گذاران' },
      { id: 'my-portfolio', label: 'پورتفوی من' },
      { id: 'watchlist-pro', label: 'واچ‌لیست' },
      { id: 'account', label: 'خرید اشتراک' },
    ];

    function getInitialTheme() {
      try {
        const saved = window.localStorage.getItem('tloomberg-theme');
        if (saved === 'light' || saved === 'dark') return saved;
      } catch (_) {}
      return 'dark';
    }
    function getInitialPreference(key, allowed, fallback) {
      try {
        const saved = window.localStorage.getItem(key);
        if (allowed.includes(saved)) return saved;
      } catch (_) {}
      return fallback;
    }

    function App() {
      const [page, setPage] = useState('market');
      const [activeSymbol, setActiveSymbol] = useState('');
      const [theme, setTheme] = useState(getInitialTheme);
      const [currency, setCurrency] = useState(() => getInitialPreference('tloomberg-currency', ['IRR','IRT'], 'IRR'));
      const [dateMode, setDateMode] = useState(() => getInitialPreference('tloomberg-calendar', ['jalali','gregorian'], 'jalali'));
      // Bump after the global flips so every fmtDate/fmtGregorianDate call
      // re-renders with the new mode (the module-level DATE_MODE alone
      // does not trigger a render, which left tab-4 text dates stale).
      const [, setDateModeTick] = useState(0);
      const [portfolioInvestor, setPortfolioInvestor] = useState('');
      const [authUser, setAuthUser] = useState(null);
      const [proEntitled, setProEntitled] = useState(false);
      const [workspaceUnavailable, setWorkspaceUnavailable] = useState(false);
      useEffect(() => {
        let active = true;
        fetch(`${API_BASE}/api/v1/workspace/summary`,{credentials:'include',headers:{Accept:'application/json'}})
          .then(response => {
            if (response.status === 403) { if(active){setProEntitled(false);setWorkspaceUnavailable(false);} return null; }
            if (!response.ok) throw new Error('Workspace unavailable');
            if(active){setProEntitled(true);setWorkspaceUnavailable(false);}
            return response.json();
          })
          .catch(() => { if(active){setProEntitled(false);setWorkspaceUnavailable(true);} });
        return () => { active = false; };
      }, []);
      const routeSnapshot = () => ({page, activeSymbol, portfolioInvestor, scrollY:window.scrollY});
      const restoreAppScroll = (targetY, attempt = 0) => {
        requestAnimationFrame(() => {
          const maxY = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
          if (maxY >= targetY || attempt >= 12) window.scrollTo(0, Math.min(targetY,maxY));
          else setTimeout(() => restoreAppScroll(targetY,attempt+1),100);
        });
      };
      const navigateTo = (nextPage, updates = {}) => {
        const previous = routeSnapshot();
        window.history.replaceState({...window.history.state, appRoute:previous}, '');
        const next = {...previous, ...updates, page:nextPage, scrollY:0};
        window.history.pushState({appRoute:next}, '');
        if (Object.prototype.hasOwnProperty.call(updates,'activeSymbol')) setActiveSymbol(updates.activeSymbol);
        if (Object.prototype.hasOwnProperty.call(updates,'portfolioInvestor')) setPortfolioInvestor(updates.portfolioInvestor);
        setPage(nextPage);
        requestAnimationFrame(()=>window.scrollTo(0,0));
      };
      useEffect(() => {
        if ('scrollRestoration' in window.history) window.history.scrollRestoration = 'manual';
        if (!window.history.state?.appRoute) window.history.replaceState({appRoute:{page,activeSymbol,portfolioInvestor,scrollY:window.scrollY}}, '');
        const onPopState = event => {
          const route = event.state?.appRoute;
          if (!route) { setPage('market'); setActiveSymbol(''); setPortfolioInvestor(''); window.scrollTo(0,0); return; }
          setPage(route.page || 'market');
          setActiveSymbol(route.activeSymbol || '');
          setPortfolioInvestor(route.portfolioInvestor || '');
          restoreAppScroll(Number(route.scrollY)||0);
        };
        window.addEventListener('popstate',onPopState);
        return ()=>window.removeEventListener('popstate',onPopState);
      }, []);
      const openInvestor = (id) => navigateTo('portfolio',{portfolioInvestor:id});
      const [quickSearch, setQuickSearch] = useState('');
      const [searchResults, setSearchResults] = useState([]);
      const [activeQuickSearchIndex, setActiveQuickSearchIndex] = useState(-1);
      const [menuOpen, setMenuOpen] = useState(false);
      useEffect(() => { if (!menuOpen) return; const handler = e => { if (e.key === 'Escape') setMenuOpen(false); }; window.addEventListener('keydown',handler); return () => window.removeEventListener('keydown',handler); }, [menuOpen]);
      // Administrative roles must come from the authenticated server session,
      // never from a browser-controlled cookie or local preview marker.
      const [demoMenuRole, setDemoMenuRole] = useState('');
      const hasAccountSession = Boolean(demoMenuRole || (authUser && !authUser.demo && (authUser.user || authUser.public_id)));
      const logoutDemoMenu = async () => {
        if (AUTH_API_BASE && authUser && !authUser.demo) {
          try {
            await fetch(`${AUTH_API_BASE}/api/v1/auth/logout`, {
              method: 'POST',
              credentials: 'include',
              headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
              body: '{}',
            });
          } catch (_) {}
        }
        document.cookie = 'tloomberg_demo_menu=; Path=/; Max-Age=0; SameSite=Lax; Secure';
        setDemoMenuRole('');
        setAuthUser(null);
        setMenuOpen(false);
      };

      useEffect(() => {
        if (!AUTH_API_BASE) return;
        let cancelled = false;
        fetch(`${AUTH_API_BASE}/api/v1/auth/me`, {
          credentials: 'include',
          headers: { Accept: 'application/json' },
        })
          .then(response => {
            if (!response.ok) throw new Error('No active account session');
            return response.json();
          })
          .then(data => { if (!cancelled) setAuthUser(data); })
          .catch(() => { if (!cancelled) setAuthUser(null); });
        return () => { cancelled = true; };
      }, []);

      useEffect(() => { setDateModeGlobal(dateMode); setDateModeTick(t => t + 1); }, [dateMode]);

      useEffect(() => {
        try {
          window.localStorage.setItem('tloomberg-theme', theme);
          window.localStorage.setItem('tloomberg-currency', currency);
          window.localStorage.setItem('tloomberg-calendar', dateMode);
        } catch (_) {}
        document.documentElement.dataset.theme = theme;
        document.documentElement.classList.toggle('theme-light', theme === 'light');
        document.documentElement.style.colorScheme = theme;
        const themeColor = document.querySelector('meta[name="theme-color"]');
        if (themeColor) themeColor.setAttribute('content', theme === 'light' ? '#edf3fa' : '#0a1220');
      }, [theme, currency, dateMode]);
      const toggleDateMode = () => setDateMode(m => {
        const next = m === 'jalali' ? 'gregorian' : 'jalali';
        setDateModeGlobal(next);
        return next;
      });

      // Auto-select first imported stock so Tab 2 works even if شكبير3 was not in a pilot batch
      useEffect(() => {
        apiFetch('/api/v1/market/watch?limit=1')
          .then(res => {
            if (res.rows && res.rows.length > 0) {
              setActiveSymbol(prev => prev || res.rows[0].symbol);
            }
          })
          .catch(() => {});
      }, []);

      useEffect(() => {
        if (!quickSearch.trim()) { setSearchResults([]); return; }
        const t = setTimeout(() => {
          apiFetch(`/api/v1/stocks/search?q=${encodeURIComponent(quickSearch.trim())}`)
            .then(res => { setSearchResults(res.results || []); setActiveQuickSearchIndex(-1); })
            .catch(() => { setSearchResults([]); setActiveQuickSearchIndex(-1); });
        }, 200);
        return () => clearTimeout(t);
      }, [quickSearch]);

      const openStock = (sym) => {
        navigateTo('stock',{activeSymbol:sym});
        setQuickSearch('');
        setSearchResults([]);
        setActiveQuickSearchIndex(-1);
      };

      // Mobile: the logo/search row slides away when scrolling down and comes
      // back on scroll-up, so the sticky header no longer eats ~20% of the screen.
      useEffect(() => {
        const root = document.documentElement;
        const bar = document.querySelector('.app-topbar-inner');
        const header = document.querySelector('.app-header');
        const measure = () => { if (bar) root.style.setProperty('--topbar-h', `${bar.offsetHeight}px`); };
        measure();
        let ro = null;
        if (bar && window.ResizeObserver) { ro = new ResizeObserver(measure); ro.observe(bar); }
        let last = window.scrollY, ticking = false;
        const onScroll = () => {
          if (ticking) return;
          ticking = true;
          requestAnimationFrame(() => {
            const y = window.scrollY;
            const busy = header && header.contains(document.activeElement);
            if (busy || y <= 140 || y < last - 4) root.classList.remove('topbar-hidden');
            else if (y > last + 4) root.classList.add('topbar-hidden');
            last = y; ticking = false;
          });
        };
        window.addEventListener('scroll', onScroll, { passive: true });
        return () => { window.removeEventListener('scroll', onScroll); if (ro) ro.disconnect(); root.classList.remove('topbar-hidden'); };
      }, []);

      // Keep the active section visible in the horizontally scrollable nav
      // (mobile) and give each section its own browser-tab / history title.
      useEffect(() => {
        const label = (NAV_PAGES.find(n => n.id === page) || {}).label;
        const base = 'تلومبرگ';
        document.title = page === 'stock' && activeSymbol
          ? `${activeSymbol} | ${base}`
          : (label ? `${label} | ${base}` : `${base} | تحلیل بازار و مالکیت سهام`);
        const active = document.querySelector('.app-nav-item.is-active');
        if (active && active.scrollIntoView) active.scrollIntoView({ inline: 'center', block: 'nearest' });
      }, [page, activeSymbol]);

      return (
        <div className={`app-shell min-h-screen flex flex-col text-[var(--text-primary)] ${theme === 'light' ? 'theme-light' : ''}`}>
          <a href="#main-content" className="app-skip-link">پرش به محتوای اصلی</a>
          <header className="app-header">
            <div className="app-topbar-inner">
              <button onClick={() => navigateTo('market')} className="app-brand" aria-label="بازگشت به نمای کلی بازار">
                <img className="app-brand-mark" src="./assets/tloomberg-logo.png" alt="" aria-hidden="true" />
                <span className="app-brand-copy"><strong>تلومبرگ</strong><small>TLOOMBERG · تحلیل بازار و مالکیت سهام</small></span>
              </button>
              <div className="app-search" role="search">
                <span className="app-search-glyph" aria-hidden="true">⌕</span>
                <input value={quickSearch}
                  onChange={e=>{setQuickSearch(e.target.value);setActiveQuickSearchIndex(-1);}}
                  onKeyDown={e=>handleSearchDropdownKeyDown(
                    e,searchResults,activeQuickSearchIndex,setActiveQuickSearchIndex,
                    item=>openStock(item.symbol),
                    ()=>{setQuickSearch('');setSearchResults([]);setActiveQuickSearchIndex(-1);}
                  )}
                  placeholder="جستجوی نماد یا نام شرکت..."
                  aria-label="جستجوی نماد یا نام شرکت"
                  aria-expanded={searchResults.length > 0}
                  aria-activedescendant={activeQuickSearchIndex>=0 ? 'quick-search-option-'+searchResults[activeQuickSearchIndex]?.symbol : undefined}
                  className="app-search-input" />
                {searchResults.length > 0 && (
                  <div className="app-search-results text-xs" role="listbox" aria-label="نتایج جستجو">
                    {searchResults.map((m,index) => (
                      <button id={'quick-search-option-'+m.symbol} role="option" aria-selected={activeQuickSearchIndex===index}
                        key={m.symbol} type="button" onMouseEnter={()=>setActiveQuickSearchIndex(index)} onClick={() => openStock(m.symbol)} className="w-full text-right flex justify-between items-center gap-3">
                        <span>{m.symbol}</span>
                        <span className="text-[var(--text-secondary)] truncate">{m.company_name || m.market}</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <div className="app-header-actions">
                <button type="button" className="app-theme-toggle" onClick={() => setTheme(t => t === 'dark' ? 'light' : 'dark')} aria-label={theme === 'dark' ? 'تغییر به پوستهٔ روشن' : 'تغییر به پوستهٔ تیره'} title={theme === 'dark' ? 'پوستهٔ روشن' : 'پوستهٔ تیره'} aria-pressed={theme === 'light'}>
                  <span aria-hidden="true">{theme === 'dark' ? '☀' : '☾'}</span><small>{theme === 'dark' ? 'روشن' : 'تیره'}</small>
                </button>
                <div className="app-user-menu"><button type="button" className="app-menu-trigger" onClick={() => { if (hasAccountSession) setMenuOpen(true); else window.location.assign('./saas/'); }} aria-expanded={hasAccountSession ? menuOpen : false} aria-haspopup={hasAccountSession ? 'dialog' : undefined} aria-label={hasAccountSession ? 'باز کردن منوی حساب کاربری' : 'ورود یا ثبت‌نام'}>
                  <span className="app-menu-trigger-icon" aria-hidden="true">☰</span><strong>{hasAccountSession ? 'منو' : 'ورود یا ثبت‌نام'}</strong>
                </button></div>
              </div>
            </div>
            <div className="app-nav-wrap">
              <nav className="app-nav" aria-label="بخش‌های سامانه">
                {NAV_PAGES.map(n => (
                  <button key={n.id} onClick={() => navigateTo(n.id)} aria-current={page === n.id ? 'page' : undefined} className={`app-nav-item ${page === n.id ? 'is-active' : ''}`}>
                    {n.label}
                  </button>
                ))}
              </nav>
            </div>
          </header>
          <ChartAccessContext.Provider value={{ allowed: window.location.port === "8000" || window.TLOOMBERG_BOOTSTRAP?.entitlements?.includes("shareholders.graphs") === true, onUpgrade: () => navigateTo("account") }}>
          <main id="main-content" tabIndex={-1} className="app-main flex-1">
            {page === 'market' && <MarketDashboardPage onOpenStock={openStock} onOpenInvestor={openInvestor} onOpenIndices={() => navigateTo('indices')} currency={currency} dateMode={dateMode} />}
            {page === 'indices' && <IndicesPage />}
            {page === 'stock' && <StockDetailPage symbol={activeSymbol} currency={currency} theme={theme} dateMode={dateMode} onOpenInvestor={openInvestor} />}
            {page === 'shareholders' && <ShareholderIntelligencePage currency={currency} theme={theme} onOpenStock={openStock} onOpenInvestor={openInvestor} dateMode={dateMode} />}
            {page === 'portfolio' && <PortfolioReconstructionPage currency={currency} theme={theme} onOpenStock={openStock} dateMode={dateMode} initialInvestor={portfolioInvestor} />}
            {page === 'my-portfolio' && (proEntitled ? <ProIdentityPortfolioPage currency={currency} onOpenInvestor={openInvestor} onOpenStock={openStock} /> : <ProWorkspaceLocked onUpgrade={() => navigateTo('account')} unavailable={workspaceUnavailable} />)}
            {page === 'watchlist-pro' && (proEntitled ? <ProWatchlistPage onOpenStock={openStock} currency={currency} /> : <ProWorkspaceLocked onUpgrade={() => navigateTo('account')} unavailable={workspaceUnavailable} />)}
                  {page === 'investor-history' && <InvestorHistoryPage />}
            {page === 'investor-network' && <InvestorNetworkPage currency={currency} onOpenInvestor={openInvestor} />}
            {page === 'watchlist' && <WatchlistPage onOpenStock={openStock} currency={currency} />}
            {page === 'account' && <AccountAndPlansPage authUser={authUser} />}
            {page === 'admin' && <AdminDashboardPage />}
          </main>
          </ChartAccessContext.Provider>
          <AccountMenuDrawer
            open={menuOpen}
            page={page}
            onClose={() => setMenuOpen(false)}
            demoMenuRole={demoMenuRole}
            authUser={authUser}
            dateMode={dateMode}
            setDateMode={setDateMode}
            currency={currency}
            setCurrency={setCurrency}
            theme={theme}
            setTheme={setTheme}
            onNavigate={nextPage => { navigateTo(nextPage); setMenuOpen(false); }}
            onLogout={logoutDemoMenu}
          />
        </div>
      );
    }

    ReactDOM.createRoot(document.getElementById('root')).render(<App />);
