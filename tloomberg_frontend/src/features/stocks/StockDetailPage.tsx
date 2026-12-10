import { useCallback, useEffect, useMemo, useState } from 'react';
import { Bookmark, ExternalLink, Search } from 'lucide-react';
import { useNavigate, useParams } from 'react-router-dom';
import { type ChartMarkerInput, MarketChart } from '../../components/charts/MarketChart';
import { FollowInvestorStar } from '../../components/ui/FollowInvestorStar';
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
  SectionHeader,
  Surface,
} from '../../components/ui/Primitives';
import { ApiRequestError } from '../../services/api/client';
import { marketApi, workspaceApi } from '../../services/api/endpoints';
import { useApp } from '../../store/AppContext';
import type {
  CorporateActionItem,
  DataQualityResponse,
  ShareholderGroup,
  StockDetailResponse,
  StockOwnershipSeriesResponse,
  StockPricePoint,
  StockShareholdersResponse,
  WorkspaceEntity,
} from '../../types/api';
import {
  fmtDate,
  fmtGregorianDate,
  fmtMoney,
  fmtNum,
  fmtPct,
  toFa,
} from '../../utils/formatters';
import {
  ACTION_TYPE_FA,
  BASIS_FA,
  CHANGE_TYPE_FA,
  COMPLETENESS_FA,
  resolvedHolders,
  unquantifiedHolders,
} from '../../utils/ownership';

export function StockDetailPage() {
  const { symbol: routeSymbol } = useParams<{ symbol?: string }>();
  const navigate = useNavigate();
  const { currency, dateMode, proEntitled, previewMode } = useApp();

  const [symbol, setSymbol] = useState<string>(routeSymbol ? decodeURIComponent(routeSymbol) : '');
  const [symbolSearch, setSymbolSearch] = useState('');
  const [detail, setDetail] = useState<StockDetailResponse | null>(null);
  const [prices, setPrices] = useState<StockPricePoint[]>([]);
  const [holdersRes, setHoldersRes] = useState<StockShareholdersResponse | null>(null);
  const [seriesRes, setSeriesRes] = useState<StockOwnershipSeriesResponse>({
    company_series: [],
    company_shares_series: [],
    holder_series: [],
    events: [],
  });
  const [actions, setActions] = useState<CorporateActionItem[]>([]);
  const [quality, setQuality] = useState<DataQualityResponse>({ data_gaps: [], reconciliation: [] });

  const [selectedDate, setSelectedDate] = useState('');
  const [holderSortBy, setHolderSortBy] = useState('shares');
  const [holderSearch, setHolderSearch] = useState('');
  const [selectedHolderKey, setSelectedHolderKey] = useState('');

  const [activeChartTab, setActiveChartTab] = useState<'price' | 'ownership'>('price');
  const [priceChartType, setPriceChartType] = useState<'candlestick' | 'area'>('candlestick');
  const [ownershipMetric, setOwnershipMetric] = useState<'pct' | 'shares'>('pct');
  const [showMarkers, setShowMarkers] = useState(true);
  const [hoveredTime, setHoveredTime] = useState<string | null>(null);

  const [followedEntities, setFollowedEntities] = useState<WorkspaceEntity[]>([]);
  const [followBusyKey, setFollowBusyKey] = useState('');
  const [followNotice, setFollowNotice] = useState('');

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isBackendMissing: boolean } | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  // Sync route param
  useEffect(() => {
    if (routeSymbol) {
      setSymbol(decodeURIComponent(routeSymbol));
      setSelectedDate('');
      setSelectedHolderKey('');
    }
  }, [routeSymbol]);

  // If navigated directly to /stocks without a symbol, pick first from market/watch
  useEffect(() => {
    if (symbol) return;
    const controller = new AbortController();
    marketApi
      .watch({ limit: 1 }, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted && res.rows.length > 0) {
          setSymbol(res.rows[0].symbol);
        }
      })
      .catch(() => {});
    return () => controller.abort();
  }, [symbol, previewMode]);

  // Load followed entities when Pro workspace is active
  const loadFollowed = useCallback(async (signal?: AbortSignal) => {
    if (!proEntitled) {
      setFollowedEntities([]);
      return;
    }
    try {
      const res = await workspaceApi.entities(undefined, signal);
      setFollowedEntities(res.entities || []);
    } catch {
      // ignore if workspace unavailable
    }
  }, [proEntitled]);

  useEffect(() => {
    const controller = new AbortController();
    void loadFollowed(controller.signal);
    return () => controller.abort();
  }, [loadFollowed]);

  // Load stock overview, prices, corporate actions, data quality
  useEffect(() => {
    if (!symbol) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError(null);

    Promise.all([
      marketApi.stockDetail(symbol, controller.signal),
      marketApi.stockCorporateActions(symbol, controller.signal),
      marketApi.stockDataQuality(symbol, controller.signal),
      marketApi.stockPrices(symbol, controller.signal).catch(() => ({ prices: [] })),
    ])
      .then(([det, actRes, qualRes, priceRes]) => {
        if (controller.signal.aborted) return;
        setDetail(det);
        setActions(actRes.corporate_actions || []);
        setQuality(qualRes);
        setPrices(priceRes.prices || []);
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        const missing = err instanceof ApiRequestError ? err.isBackendMissing : false;
        setError({
          message: err instanceof Error ? err.message : 'دریافت اطلاعات نماد ناموفق بود.',
          isBackendMissing: missing,
        });
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [symbol, previewMode, reloadNonce]);

  // Load shareholders snapshot for selectedDate / sort
  useEffect(() => {
    if (!symbol) return;
    const controller = new AbortController();
    marketApi
      .stockShareholders(
        symbol,
        {
          date_jalali: selectedDate || undefined,
          sort_by: holderSortBy,
          sort_dir: 'DESC',
          limit: 100,
        },
        controller.signal,
      )
      .then((res) => {
        if (!controller.signal.aborted) setHoldersRes(res);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [symbol, selectedDate, holderSortBy, previewMode, reloadNonce]);

  // Load ownership series (company or specific holder)
  useEffect(() => {
    if (!symbol) return;
    const controller = new AbortController();
    let params: { id_scheme?: string; shareholder_id?: string } | undefined;
    if (selectedHolderKey) {
      const [scheme, ...rest] = selectedHolderKey.split(':');
      params = { id_scheme: scheme, shareholder_id: rest.join(':') };
    }
    marketApi
      .stockOwnershipSeries(symbol, params, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setSeriesRes(res);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [symbol, selectedHolderKey, previewMode, reloadNonce]);

  const dedupedHolders = useMemo(() => resolvedHolders(holdersRes), [holdersRes]);
  const filteredHolders = useMemo(() => {
    const q = holderSearch.trim();
    if (!q) return dedupedHolders;
    return dedupedHolders.filter(
      (h) =>
        (h.shareholder_name || '').includes(q) ||
        String(h.group_key || '').includes(q),
    );
  }, [dedupedHolders, holderSearch]);

  const unquantifiedNames = useMemo(() => unquantifiedHolders(holdersRes), [holdersRes]);

  const eventsByDate = useMemo(() => {
    const map = new Map<
      string,
      {
        events: StockOwnershipSeriesResponse['events'];
        capitalIncreases: CorporateActionItem[];
      }
    >();
    for (const ev of seriesRes.events || []) {
      if (!ev.date_gregorian) continue;
      if (ev.change_type !== 'increase' && ev.change_type !== 'decrease') continue;
      const d = String(ev.date_gregorian).slice(0, 10);
      if (!map.has(d)) map.set(d, { events: [], capitalIncreases: [] });
      map.get(d)!.events.push(ev);
    }
    for (const ca of actions) {
      if (!ca.event_date_gregorian || ca.action_type !== 'capital_increase') continue;
      const d = String(ca.event_date_gregorian).slice(0, 10);
      if (!map.has(d)) map.set(d, { events: [], capitalIncreases: [] });
      map.get(d)!.capitalIncreases.push(ca);
    }
    return map;
  }, [seriesRes.events, actions]);

  const ownershipMarkers: ChartMarkerInput[] = useMemo(() => {
    if (!showMarkers) return [];
    const out: ChartMarkerInput[] = [];
    for (const [d, day] of eventsByDate) {
      if (day.events.length === 0) continue;
      const net = day.events.reduce((s, ev) => s + (ev.shares_change || 0), 0);
      out.push({
        time: d,
        position: net >= 0 ? 'aboveBar' : 'belowBar',
        color: net >= 0 ? '#10b981' : '#ef4444',
        shape: 'circle',
      });
    }
    for (const ca of actions) {
      if (!ca.event_date_gregorian || ca.action_type !== 'capital_increase') continue;
      out.push({
        time: ca.event_date_gregorian,
        position: 'aboveBar',
        color: '#f59e0b',
        shape: 'arrowUp',
      });
    }
    return out.sort((a, b) => a.time.localeCompare(b.time));
  }, [eventsByDate, actions, showMarkers]);

  const priceCapMarkers: ChartMarkerInput[] = useMemo(() => {
    if (!showMarkers) return [];
    return actions
      .filter((ca) => ca.event_date_gregorian && ca.action_type === 'capital_increase')
      .map((ca) => ({
        time: ca.event_date_gregorian!,
        position: 'aboveBar' as const,
        color: '#f59e0b',
        shape: 'arrowUp' as const,
      }));
  }, [actions, showMarkers]);

  const followedMap = useMemo(() => {
    const m = new Map<string, WorkspaceEntity>();
    for (const ent of followedEntities) {
      m.set(ent.stable_entity_key, ent);
    }
    return m;
  }, [followedEntities]);

  const toggleFollowInvestor = async (holder: ShareholderGroup) => {
    if (!proEntitled) {
      navigate('/account');
      return;
    }
    if (!holder.id_scheme || holder.shareholder_id === undefined) return;
    const stableKey = `investor:${holder.id_scheme}:${holder.shareholder_id}`;
    setFollowBusyKey(stableKey);
    setFollowNotice('');
    try {
      const existing = followedMap.get(stableKey);
      if (existing) {
        await workspaceApi.unfollowEntity(existing.id);
        setFollowNotice(`سهام‌دار «${holder.shareholder_name}» از پورتفوی من حذف شد.`);
      } else {
        await workspaceApi.followEntity({
          entity_type: 'investor',
          display_name: holder.shareholder_name || stableKey,
          id_scheme: holder.id_scheme,
          shareholder_id: String(holder.shareholder_id),
        });
        setFollowNotice(`سهام‌دار «${holder.shareholder_name}» به پورتفوی من اضافه شد.`);
      }
      await loadFollowed();
    } catch (err) {
      setFollowNotice(err instanceof Error ? err.message : 'به‌روزرسانی وضعیت دنبال‌کردن انجام نشد.');
    } finally {
      setFollowBusyKey('');
    }
  };

  const toggleFollowCompany = async () => {
    if (!detail) return;
    if (!proEntitled) {
      navigate('/account');
      return;
    }
    const stableKey = `company:${detail.instrument.symbol}`;
    setFollowBusyKey(stableKey);
    try {
      const existing = followedMap.get(stableKey);
      if (existing) {
        await workspaceApi.unfollowEntity(existing.id);
      } else {
        await workspaceApi.followEntity({
          entity_type: 'company',
          display_name: `${detail.instrument.company_name || detail.instrument.symbol} (${detail.instrument.symbol})`,
          instrument_key: detail.instrument.symbol,
        });
      }
      await loadFollowed();
    } catch (err) {
      setFollowNotice(err instanceof Error ? err.message : 'خطا در دنبال‌کردن شرکت');
    } finally {
      setFollowBusyKey('');
    }
  };

  if (!symbol && !loading) {
    return (
      <Surface>
        <EmptyState
          title="نمادی انتخاب نشده است"
          hint="از نمای کلی بازار یا جستجوی سریع یک نماد را انتخاب کنید."
          action={
            <button
              type="button"
              onClick={() => navigate('/')}
              className="px-4 py-2 text-xs font-bold rounded-md bg-[var(--accent)] text-white"
            >
              بازگشت به نمای کلی بازار
            </button>
          }
        />
      </Surface>
    );
  }

  if (loading && !detail) {
    return <LoadingState label={`در حال دریافت پروندهٔ نماد ${symbol}…`} />;
  }

  const inst = detail?.instrument;
  const snap = detail?.latest_snapshot;
  const companyFollowed = inst ? followedMap.has(`company:${inst.symbol}`) : false;
  const hoveredDayEvents = hoveredTime ? eventsByDate.get(hoveredTime) : null;

  const ownershipChartData = selectedHolderKey
    ? seriesRes.holder_series
    : ownershipMetric === 'shares'
      ? seriesRes.company_shares_series
      : seriesRes.company_series;

  const ownershipUnit = selectedHolderKey || ownershipMetric === 'pct' ? '٪' : 'سهم';

  return (
    <div className="space-y-5">
      <ErrorBanner
        error={error?.message}
        isBackendMissing={error?.isBackendMissing}
        onRetry={() => setReloadNonce((n) => n + 1)}
      />

      {inst && snap && (
        <>
          {/* Instrument Header + KPI Ribbon */}
          <Surface className="overflow-hidden">
            <div className="p-4 flex flex-wrap items-start justify-between gap-4 border-b border-[var(--border-hairline)]">
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2.5">
                  <h2 className="text-xl font-bold text-[var(--accent)]">{inst.symbol}</h2>
                  <span className="text-base font-bold text-[var(--text-primary)]">
                    {inst.company_name || 'نام شرکت ثبت نشده'}
                  </span>
                  <span className="text-xs text-[var(--text-secondary)]">· {inst.market}</span>
                </div>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[var(--text-secondary)]">
                  <span>
                    کد تابلو (ins_code): <span className="num">{inst.ins_code || '—'}</span>
                  </span>
                  <span>
                    ISIN: <span className="num">{inst.cisin || '—'}</span>
                  </span>
                  <span>
                    بازه داده:{' '}
                    <span className="num">
                      {fmtDate(inst.first_holding_date_jalali, dateMode)} تا{' '}
                      {fmtDate(inst.latest_holding_date_jalali, dateMode)}
                    </span>
                  </span>
                  {snap.data_completeness && (
                    <span className="text-[var(--warn)]">
                      وضعیت داده: {COMPLETENESS_FA[snap.data_completeness] || snap.data_completeness}
                    </span>
                  )}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (symbolSearch.trim()) {
                      navigate(`/stocks/${encodeURIComponent(symbolSearch.trim())}`);
                      setSymbolSearch('');
                    }
                  }}
                  className="flex items-center gap-1.5"
                >
                  <input
                    value={symbolSearch}
                    onChange={(e) => setSymbolSearch(e.target.value)}
                    placeholder="پرش به نماد…"
                    aria-label="پرش به نماد دیگر"
                    className="w-32 px-2.5 py-1.5 text-xs rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] focus:outline-none focus:border-[var(--accent)]"
                  />
                  <button
                    type="submit"
                    className="px-2.5 py-1.5 text-xs rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)]"
                  >
                    برو
                  </button>
                </form>

                <button
                  type="button"
                  disabled={followBusyKey === `company:${inst.symbol}`}
                  onClick={() => void toggleFollowCompany()}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border transition-colors whitespace-nowrap ${
                    companyFollowed
                      ? 'border-[var(--warn)]/60 bg-[var(--warn-soft)] text-[var(--warn)]'
                      : 'border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-primary)] hover:bg-[var(--bg-hover)]'
                  }`}
                >
                  <Bookmark className="w-3.5 h-3.5" aria-hidden="true" />
                  <span>{companyFollowed ? 'شرکت دنبال‌شده' : 'افزودن به پورتفوی من'}</span>
                </button>
              </div>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 divide-y sm:divide-y-0 sm:divide-x sm:divide-x-reverse divide-[var(--border-hairline)]">
              <div className="p-4 space-y-1">
                <div className="text-xs text-[var(--text-secondary)]">آخرین قیمت پایانی</div>
                <div className="text-base font-bold text-[var(--text-primary)]">
                  {snap.latest_price !== null && snap.latest_price !== undefined
                    ? fmtMoney(snap.latest_price, currency, false)
                    : '—'}
                </div>
                <div className="text-[11px] text-[var(--text-muted)]">
                  <span className="num">{fmtGregorianDate(snap.latest_price_date, dateMode)}</span>
                </div>
              </div>
              <div className="p-4 space-y-1">
                <div className="text-xs text-[var(--text-secondary)]">ارزش بازار</div>
                <div className="text-base font-bold text-[var(--text-primary)]">
                  {fmtMoney(snap.market_value, currency)}
                </div>
              </div>
              <div className="p-4 space-y-1">
                <div className="text-xs text-[var(--text-secondary)]">کل سهام شرکت</div>
                <div className="text-base font-bold text-[var(--text-primary)]">
                  <span className="num">
                    {fmtNum(snap.total_company_shares ?? inst.current_issued_shares)}
                  </span>
                </div>
              </div>
              <div className="p-4 space-y-1">
                <div className="text-xs text-[var(--text-secondary)]">سهام‌داران عمده (یکتا)</div>
                <div className="text-base font-bold text-[var(--text-primary)]">
                  <span className="num">{toFa(snap.disclosed_shareholder_count)}</span> نفر/نهاد
                </div>
                {snap.raw_disclosed_shareholder_count !== snap.disclosed_shareholder_count && (
                  <div className="text-[11px] text-[var(--text-muted)]">
                    خام پیش از یکتاسازی:{' '}
                    <span className="num">{toFa(snap.raw_disclosed_shareholder_count)}</span>
                  </div>
                )}
              </div>
              <div className="p-4 space-y-1">
                <div className="text-xs text-[var(--text-secondary)]">جمع مالکیت عمده</div>
                <div className="text-base font-bold text-[var(--text-primary)]">
                  <span className="num">{fmtPct(snap.disclosed_ownership_percent_sum)}</span>
                </div>
                {snap.status === 'review' && snap.status_note && (
                  <div className="text-[11px] text-[var(--warn)]">{snap.status_note}</div>
                )}
              </div>
            </div>
          </Surface>

          {/* Charting Workspace */}
          <Surface className="overflow-hidden">
            <div className="px-4 py-3 border-b border-[var(--border-hairline)] flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-1 p-1 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]">
                <button
                  type="button"
                  onClick={() => setActiveChartTab('price')}
                  className={`px-3 py-1.5 text-xs font-medium rounded transition-colors ${
                    activeChartTab === 'price'
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] font-bold shadow-xs'
                      : 'text-[var(--text-secondary)]'
                  }`}
                >
                  نمودار قیمت و حجم (OHLCV)
                </button>
                <button
                  type="button"
                  onClick={() => setActiveChartTab('ownership')}
                  className={`px-3 py-1.5 text-xs font-medium rounded transition-colors ${
                    activeChartTab === 'ownership'
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] font-bold shadow-xs'
                      : 'text-[var(--text-secondary)]'
                  }`}
                >
                  {selectedHolderKey
                    ? 'روند مالکیت سهام‌دار منتخب'
                    : 'روند تاریخی مالکیت عمده'}
                </button>
              </div>

              <div className="flex flex-wrap items-center gap-2 text-xs">
                {activeChartTab === 'price' ? (
                  <div className="flex items-center gap-1 p-1 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]">
                    <button
                      type="button"
                      onClick={() => setPriceChartType('candlestick')}
                      className={`px-2.5 py-1 rounded ${
                        priceChartType === 'candlestick'
                          ? 'bg-[var(--bg-surface)] font-bold'
                          : 'text-[var(--text-secondary)]'
                      }`}
                    >
                      شمعی
                    </button>
                    <button
                      type="button"
                      onClick={() => setPriceChartType('area')}
                      className={`px-2.5 py-1 rounded ${
                        priceChartType === 'area'
                          ? 'bg-[var(--bg-surface)] font-bold'
                          : 'text-[var(--text-secondary)]'
                      }`}
                    >
                      خطی / سطحی
                    </button>
                  </div>
                ) : (
                  <>
                    {!selectedHolderKey ? (
                      <div className="flex items-center gap-1 p-1 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]">
                        <button
                          type="button"
                          onClick={() => setOwnershipMetric('pct')}
                          className={`px-2.5 py-1 rounded ${
                            ownershipMetric === 'pct'
                              ? 'bg-[var(--bg-surface)] font-bold'
                              : 'text-[var(--text-secondary)]'
                          }`}
                        >
                          درصد مالکیت٪
                        </button>
                        <button
                          type="button"
                          onClick={() => setOwnershipMetric('shares')}
                          className={`px-2.5 py-1 rounded ${
                            ownershipMetric === 'shares'
                              ? 'bg-[var(--bg-surface)] font-bold'
                              : 'text-[var(--text-secondary)]'
                          }`}
                        >
                          تعداد سهام
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setSelectedHolderKey('')}
                        className="px-2.5 py-1 rounded border border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--accent)]"
                      >
                        بازگشت به کل سهام‌داران عمده
                      </button>
                    )}
                  </>
                )}

                <label className="inline-flex items-center gap-1.5 cursor-pointer text-[var(--text-secondary)] px-2">
                  <input
                    type="checkbox"
                    checked={showMarkers}
                    onChange={(e) => setShowMarkers(e.target.checked)}
                    className="accent-[var(--accent)]"
                  />
                  <span>نشانگر رویدادها</span>
                </label>
              </div>
            </div>

            <div className="p-4 space-y-3">
              {activeChartTab === 'price' ? (
                <MarketChart
                  type={priceChartType}
                  ohlc={prices}
                  data={prices.map((p) => ({ time: p.time, value: p.close }))}
                  height={320}
                  unitLabel="ریال"
                  markers={priceCapMarkers}
                  onHoverTime={setHoveredTime}
                />
              ) : (
                <MarketChart
                  type="area"
                  data={ownershipChartData}
                  height={320}
                  color="#10b981"
                  unitLabel={ownershipUnit}
                  markers={ownershipMarkers}
                  onHoverTime={setHoveredTime}
                />
              )}

              {hoveredDayEvents && (
                <div className="p-3 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] text-xs space-y-1.5">
                  <div className="font-bold text-[var(--text-primary)]">
                    رویدادهای ثبت‌شده در تاریخ{' '}
                    <span className="num">{fmtGregorianDate(hoveredTime, dateMode)}</span>
                  </div>
                  {hoveredDayEvents.events.map((ev, idx) => (
                    <div key={idx} className="flex flex-wrap items-center justify-between gap-2">
                      <span>{ev.shareholder_name}</span>
                      <span
                        className={`num font-semibold ${
                          (ev.shares_change || 0) >= 0 ? 'text-[var(--up)]' : 'text-[var(--down)]'
                        }`}
                      >
                        {CHANGE_TYPE_FA[ev.change_type] || ev.change_type}:{' '}
                        {(ev.shares_change || 0) > 0 ? '+' : ''}
                        {fmtNum(ev.shares_change)} سهم
                      </span>
                    </div>
                  ))}
                  {hoveredDayEvents.capitalIncreases.map((ca, idx) => (
                    <div key={idx} className="text-[var(--warn)]">
                      افزایش سرمایه (نسبت {fmtNum(ca.share_ratio_new_over_old, 2)})
                    </div>
                  ))}
                </div>
              )}
            </div>
          </Surface>

          {/* Identity-Resolved Major Shareholders Table */}
          <Surface className="overflow-hidden">
            <div className="px-4 py-3 border-b border-[var(--border-hairline)] flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-[var(--text-primary)]">
                  ترکیب سهام‌داران عمده (یکتاسازی هویت توسط بک‌اند)
                </h3>
                <p className="text-xs text-[var(--text-secondary)] mt-0.5">
                  سهام‌داران با نام مشابه (از جمله «شخص حقیقی») بدون تطبیق شناسه ادغام نمی‌شوند. کلیک روی هر ردیف نمودار مالکیت را فیلتر می‌کند.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <div className="relative">
                  <Search
                    className="w-3.5 h-3.5 text-[var(--text-muted)] absolute right-2.5 top-1/2 -translate-y-1/2"
                    aria-hidden="true"
                  />
                  <input
                    value={holderSearch}
                    onChange={(e) => setHolderSearch(e.target.value)}
                    placeholder="فیلتر سهام‌دار…"
                    aria-label="جستجو در جدول سهام‌داران نماد"
                    className="w-44 pr-8 pl-2.5 py-1.5 text-xs rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
                  />
                </div>

                {detail.available_dates.length > 0 && (
                  <select
                    value={selectedDate}
                    onChange={(e) => setSelectedDate(e.target.value)}
                    aria-label="انتخاب تاریخ ترکیب سهام‌داران"
                    className="px-2.5 py-1.5 text-xs rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] num"
                  >
                    <option value="">آخرین تاریخ ({fmtDate(inst.latest_holding_date_jalali, dateMode)})</option>
                    {detail.available_dates.slice(0, 60).map((d) => (
                      <option key={d} value={d}>
                        {fmtDate(d, dateMode)}
                      </option>
                    ))}
                  </select>
                )}

                <select
                  value={holderSortBy}
                  onChange={(e) => setHolderSortBy(e.target.value)}
                  aria-label="مرتب‌سازی سهام‌داران"
                  className="px-2.5 py-1.5 text-xs rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
                >
                  <option value="shares">مرتب‌سازی: تعداد سهام</option>
                  <option value="ownership_percent">مرتب‌سازی: درصد مالکیت</option>
                  <option value="shares_change">مرتب‌سازی: تغییر سهام</option>
                </select>
              </div>
            </div>

            {followNotice && (
              <div className="px-4 py-2 bg-[var(--accent-soft)] text-xs text-[var(--text-primary)] border-b border-[var(--border-hairline)]">
                {followNotice}
              </div>
            )}

            <div className="overflow-x-auto">
              <table className="w-full text-right text-xs">
                <thead className="bg-[var(--bg-elevated)] border-b border-[var(--border-hairline)] text-[var(--text-secondary)]">
                  <tr>
                    <th scope="col" className="px-3 py-2.5 font-semibold">سهام‌دار</th>
                    <th scope="col" className="px-3 py-2.5 font-semibold">شناسه پایدار</th>
                    <th scope="col" className="px-3 py-2.5 font-semibold">مبنای تطبیق</th>
                    <th scope="col" className="px-3 py-2.5 font-semibold">تعداد سهام</th>
                    <th scope="col" className="px-3 py-2.5 font-semibold">درصد مالکیت</th>
                    <th scope="col" className="px-3 py-2.5 font-semibold">تغییر روز</th>
                    <th scope="col" className="px-3 py-2.5 font-semibold">اقدامات</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-hairline)]">
                  {filteredHolders.length === 0 ? (
                    <tr>
                      <td colSpan={7}>
                        <EmptyState title="سهام‌داری در این تاریخ یافت نشد" />
                      </td>
                    </tr>
                  ) : (
                    filteredHolders.map((h) => {
                      const investorId =
                        h.id_scheme && h.shareholder_id !== undefined
                          ? `${h.id_scheme}:${h.shareholder_id}`
                          : h.group_key;
                      const isChartSelected = selectedHolderKey === investorId;
                      const isFollowed = followedMap.has(`investor:${investorId}`);
                      return (
                        <tr
                          key={h.group_key}
                          onClick={() => {
                            setSelectedHolderKey((prev) => (prev === investorId ? '' : investorId));
                            setActiveChartTab('ownership');
                          }}
                          className={`cursor-pointer transition-colors ${
                            isChartSelected ? 'bg-[var(--accent-soft)]' : 'hover:bg-[var(--bg-hover)]'
                          }`}
                        >
                          <td className="px-3 py-2.5 font-semibold text-[var(--text-primary)]">
                            <div>{h.shareholder_name || 'نامشخص'}</div>
                            {(h._merged || 1) > 1 && (
                              <div className="text-[11px] text-[var(--text-muted)]">
                                {toFa(h._merged)} شناسه منبع تجمیع‌شده
                              </div>
                            )}
                          </td>
                          <td className="px-3 py-2.5 num text-[var(--text-secondary)]">
                            {investorId}
                          </td>
                          <td className="px-3 py-2.5 text-[var(--text-secondary)]">
                            {BASIS_FA[h.basis] || h.basis}
                          </td>
                          <td className="px-3 py-2.5 num font-medium">{fmtNum(h.shares)}</td>
                          <td className="px-3 py-2.5 num font-bold">
                            {fmtPct(h.ownership_percent_calculated)}
                          </td>
                          <td
                            className={`px-3 py-2.5 num font-medium ${
                              (h.shares_change || 0) > 0
                                ? 'text-[var(--up)]'
                                : (h.shares_change || 0) < 0
                                  ? 'text-[var(--down)]'
                                  : 'text-[var(--text-secondary)]'
                            }`}
                          >
                            {h.shares_change !== null && h.shares_change !== undefined
                              ? `${h.shares_change > 0 ? '+' : ''}${fmtNum(h.shares_change)}`
                              : '—'}
                          </td>
                          <td className="px-3 py-2.5">
                            <div className="flex items-center gap-1.5">
                              <FollowInvestorStar
                                holder={h}
                                followed={isFollowed}
                                busy={followBusyKey === `investor:${investorId}`}
                                onToggle={() => void toggleFollowInvestor(h)}
                                compact
                              />
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  navigate(`/portfolio/${encodeURIComponent(investorId)}`);
                                }}
                                className="inline-flex items-center gap-1 px-2 py-1 text-[11px] font-medium rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--accent)] hover:bg-[var(--bg-surface)] whitespace-nowrap"
                              >
                                <span>پرتفوی</span>
                                <ExternalLink className="w-3 h-3" aria-hidden="true" />
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            {unquantifiedNames.length > 0 && (
              <div className="px-4 py-3 border-t border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-xs text-[var(--text-secondary)]">
                <strong>سهام‌داران بدون تعداد سهام ثبت‌شده در این تاریخ:</strong>{' '}
                {unquantifiedNames.join('، ')}
              </div>
            )}
          </Surface>

          {/* Corporate Actions & Data Quality */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <Surface className="overflow-hidden">
              <SectionHeader
                title="رویدادهای شرکتی و افزایش سرمایه"
                subtitle="تغییرات ثبت‌شده سرمایه جهت تفسیر صحیح درصدهای تاریخی"
              />
              {actions.length === 0 ? (
                <div className="p-4 text-xs text-[var(--text-secondary)]">
                  رویداد شرکتی برای این نماد ثبت نشده است.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-right text-xs">
                    <thead className="bg-[var(--bg-elevated)] border-b border-[var(--border-hairline)] text-[var(--text-secondary)]">
                      <tr>
                        <th className="px-3 py-2">تاریخ رویداد</th>
                        <th className="px-3 py-2">نوع</th>
                        <th className="px-3 py-2">سهام قبل</th>
                        <th className="px-3 py-2">سهام جدید</th>
                        <th className="px-3 py-2">نسبت</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-hairline)]">
                      {actions.map((ca, idx) => (
                        <tr key={idx}>
                          <td className="px-3 py-2 num">
                            {fmtDate(ca.event_date_jalali, dateMode)}
                          </td>
                          <td className="px-3 py-2">
                            {ACTION_TYPE_FA[ca.action_type] || ca.action_type}
                          </td>
                          <td className="px-3 py-2 num">{fmtNum(ca.old_total_shares)}</td>
                          <td className="px-3 py-2 num">{fmtNum(ca.new_total_shares)}</td>
                          <td className="px-3 py-2 num font-semibold">
                            {fmtNum(ca.share_ratio_new_over_old, 2)}×
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Surface>

            <Surface className="overflow-hidden">
              <SectionHeader
                title="گزارش کیفیت و شکاف‌های داده"
                subtitle="بازه‌های بدون مشاهده و اقلام تطبیق هویت"
              />
              <div className="p-4 space-y-4 text-xs">
                <div>
                  <h4 className="font-bold text-[var(--text-primary)] mb-2">شکاف‌های ثبت‌شده</h4>
                  {quality.data_gaps.length === 0 ? (
                    <p className="text-[var(--text-secondary)]">شکاف داده‌ای ثبت نشده است.</p>
                  ) : (
                    <ul className="space-y-2">
                      {quality.data_gaps.map((g, i) => (
                        <li
                          key={i}
                          className="p-2.5 rounded bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
                        >
                          <div className="num font-semibold text-[var(--warn)]">
                            {fmtDate(g.date_from, dateMode)} تا {fmtDate(g.date_to, dateMode)}
                          </div>
                          <div className="text-[var(--text-secondary)] mt-0.5">
                            {g.reason || g.field}
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div>
                  <h4 className="font-bold text-[var(--text-primary)] mb-2">موارد تطبیق و بازبینی</h4>
                  {quality.reconciliation.length === 0 ? (
                    <p className="text-[var(--text-secondary)]">مورد بازبینی ثبت نشده است.</p>
                  ) : (
                    <ul className="space-y-2">
                      {quality.reconciliation.map((rec, i) => (
                        <li
                          key={i}
                          className="p-2.5 rounded bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
                        >
                          <div className="flex justify-between gap-2 text-[var(--text-muted)]">
                            <span>{rec.category}</span>
                            <span className="num">{fmtDate(rec.date_jalali, dateMode)}</span>
                          </div>
                          <p className="text-[var(--text-primary)] mt-1">{rec.description}</p>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            </Surface>
          </div>
        </>
      )}
    </div>
  );
}
