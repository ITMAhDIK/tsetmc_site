import { useCallback, useEffect, useState } from 'react';
import { ArrowLeft, RefreshCw, Search } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import {
  EmptyState,
  ErrorBanner,
  SectionHeader,
  SkeletonRows,
  Surface,
} from '../../components/ui/Primitives';
import { SortHeader } from '../../components/ui/SortHeader';
import { ApiRequestError } from '../../services/api/client';
import { marketApi } from '../../services/api/endpoints';
import { useApp } from '../../store/AppContext';
import type { MarketOverviewResponse, MarketWatchResponse } from '../../types/api';
import {
  fmtDate,
  fmtDateTime,
  fmtGregorianDate,
  fmtMoney,
  fmtNum,
  fmtPct,
  toFa,
} from '../../utils/formatters';

const MARKET_TABS = [
  { id: 'ALL', label: 'همه بازارها' },
  { id: 'TSE', label: 'بورس تهران' },
  { id: 'IFB', label: 'فرابورس' },
  { id: 'UNKNOWN', label: 'سایر / نامشخص' },
];

export function MarketOverviewPage() {
  const { currency, dateMode, previewMode } = useApp();
  const navigate = useNavigate();

  const [overview, setOverview] = useState<MarketOverviewResponse | null>(null);
  const [watch, setWatch] = useState<MarketWatchResponse>({ total: 0, rows: [] });
  const [q, setQ] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  const [market, setMarket] = useState('ALL');
  const [sortBy, setSortBy] = useState('market_value');
  const [sortDir, setSortDir] = useState<'ASC' | 'DESC'>('DESC');
  const [limit] = useState(30);
  const [offset, setOffset] = useState(0);
  const [loadingOverview, setLoadingOverview] = useState(true);
  const [loadingWatch, setLoadingWatch] = useState(true);
  const [error, setError] = useState<{ message: string; isBackendMissing: boolean } | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  useEffect(() => {
    const t = window.setTimeout(() => {
      setDebouncedQ(q.trim());
      setOffset(0);
    }, 240);
    return () => window.clearTimeout(t);
  }, [q]);

  const loadOverview = useCallback(
    async (signal: AbortSignal) => {
      setLoadingOverview(true);
      try {
        const res = await marketApi.overview(signal);
        if (!signal.aborted) {
          setOverview(res);
          setError(null);
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        const missing = err instanceof ApiRequestError ? err.isBackendMissing : false;
        setError({
          message: err instanceof Error ? err.message : 'دریافت خلاصه بازار ناموفق بود.',
          isBackendMissing: missing,
        });
      } finally {
        if (!signal.aborted) setLoadingOverview(false);
      }
    },
    [],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadOverview(controller.signal);
    return () => controller.abort();
  }, [loadOverview, previewMode, reloadNonce]);

  useEffect(() => {
    const controller = new AbortController();
    setLoadingWatch(true);
    marketApi
      .watch(
        {
          q: debouncedQ,
          market,
          sort_by: sortBy,
          sort_dir: sortDir,
          limit,
          offset,
        },
        controller.signal,
      )
      .then((res) => {
        if (!controller.signal.aborted) {
          setWatch(res);
          setError(null);
        }
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        const missing = err instanceof ApiRequestError ? err.isBackendMissing : false;
        setError({
          message: err instanceof Error ? err.message : 'بارگذاری دیده‌بان بازار ناموفق بود.',
          isBackendMissing: missing,
        });
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingWatch(false);
      });
    return () => controller.abort();
  }, [debouncedQ, market, sortBy, sortDir, limit, offset, previewMode, reloadNonce]);

  const handleSort = (col: string) => {
    if (sortBy === col) {
      setSortDir((d) => (d === 'DESC' ? 'ASC' : 'DESC'));
    } else {
      setSortBy(col);
      setSortDir('DESC');
    }
    setOffset(0);
  };

  const summary = overview?.summary;

  return (
    <div className="space-y-5">
      <ErrorBanner
        error={error?.message}
        isBackendMissing={error?.isBackendMissing}
        onRetry={() => setReloadNonce((n) => n + 1)}
      />

      {/* Compact Market Metrics Strip */}
      <Surface>
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 divide-y md:divide-y-0 md:divide-x md:divide-x-reverse divide-[var(--border-hairline)]">
          <div className="p-4">
            <div className="text-xs text-[var(--text-secondary)]">کل نمادها</div>
            <div className="text-lg font-bold mt-1 num">
              {loadingOverview && !summary ? '…' : fmtNum(summary?.total_companies)}
            </div>
          </div>
          <div className="p-4">
            <div className="text-xs text-[var(--text-secondary)]">بورس تهران (TSE)</div>
            <div className="text-lg font-bold mt-1 num">
              {loadingOverview && !summary ? '…' : fmtNum(summary?.tse_companies)}
            </div>
          </div>
          <div className="p-4">
            <div className="text-xs text-[var(--text-secondary)]">فرابورس (IFB)</div>
            <div className="text-lg font-bold mt-1 num">
              {loadingOverview && !summary ? '…' : fmtNum(summary?.ifb_companies)}
            </div>
          </div>
          <div className="p-4">
            <div className="text-xs text-[var(--text-secondary)]">رکوردهای مالکیت</div>
            <div className="text-lg font-bold mt-1 num">
              {loadingOverview && !summary ? '…' : fmtNum(summary?.total_holdings_rows)}
            </div>
          </div>
          <div className="p-4">
            <div className="text-xs text-[var(--text-secondary)]">آخرین تاریخ افشا</div>
            <div className="text-sm font-bold mt-1.5 num">
              {fmtDate(summary?.latest_date_jalali, dateMode)}
            </div>
          </div>
          <div className="p-4 flex items-center justify-between gap-2">
            <div>
              <div className="text-xs text-[var(--text-secondary)]">آخرین به‌روزرسانی</div>
              <div className="text-xs font-semibold mt-1.5 num text-[var(--text-primary)]">
                {fmtDateTime(summary?.last_updated_at, dateMode)}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setReloadNonce((n) => n + 1)}
              aria-label="به‌روزرسانی داده‌های بازار"
              className="p-2 rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              <RefreshCw className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </Surface>

      {/* Main Grid: Market Watch Table + Intelligence Highlights */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Market Watch Table (8 cols) */}
        <Surface className="lg:col-span-8 overflow-hidden">
          <div className="p-4 border-b border-[var(--border-hairline)] flex flex-wrap items-center justify-between gap-3">
            <div
              className="flex flex-wrap items-center gap-1 p-1 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
              role="tablist"
              aria-label="فیلتر بازار"
            >
              {MARKET_TABS.map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={market === tab.id}
                  onClick={() => {
                    setMarket(tab.id);
                    setOffset(0);
                  }}
                  className={`px-3 py-1.5 text-xs font-medium rounded transition-colors whitespace-nowrap ${
                    market === tab.id
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs font-bold'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <div className="relative w-full sm:w-64">
              <Search
                className="w-3.5 h-3.5 text-[var(--text-muted)] absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none"
                aria-hidden="true"
              />
              <input
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="جستجوی نماد یا نام شرکت…"
                aria-label="جستجوی نماد در دیده‌بان بازار"
                className="w-full pr-8 pl-3 py-1.5 text-xs rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent)]"
              />
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-right text-xs">
              <thead className="bg-[var(--bg-elevated)] border-b border-[var(--border-hairline)] text-[var(--text-secondary)]">
                <tr>
                  <SortHeader col="symbol" label="نماد" sortBy={sortBy} sortDir={sortDir} onSort={handleSort} />
                  <th scope="col" className="px-2.5 py-2.5 font-semibold whitespace-nowrap">
                    نام شرکت
                  </th>
                  <th scope="col" className="px-2.5 py-2.5 font-semibold hidden sm:table-cell whitespace-nowrap">
                    بازار
                  </th>
                  <SortHeader
                    col="total_shares"
                    label="کل سهام"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                    className="hidden 2xl:table-cell px-2.5"
                  />
                  <SortHeader
                    col="market_value"
                    label="ارزش بازار"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                    className="px-2.5"
                  />
                  <SortHeader
                    col="disclosed_count"
                    label="سهام‌دار عمده"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                    className="hidden md:table-cell px-2.5"
                  />
                  <SortHeader
                    col="disclosed_pct"
                    label="مالکیت عمده٪"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                    className="px-2.5"
                  />
                  <SortHeader
                    col="latest_date"
                    label="آخرین تاریخ"
                    sortBy={sortBy}
                    sortDir={sortDir}
                    onSort={handleSort}
                    className="hidden md:table-cell px-2.5"
                  />
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-hairline)]">
                {loadingWatch ? (
                  <SkeletonRows cols={8} rows={10} />
                ) : watch.rows.length === 0 ? (
                  <tr>
                    <td colSpan={8}>
                      <EmptyState
                        title={
                          q || market !== 'ALL'
                            ? 'نمادی با این فیلتر پیدا نشد'
                            : 'داده‌ای برای نمایش وجود ندارد'
                        }
                        hint={
                          q || market !== 'ALL'
                            ? 'عبارت جستجو را تغییر دهید یا فیلتر بازار را روی «همه» بگذارید.'
                            : 'در صورت اتصال به سرور بازار، فهرست نمادها در این جدول نمایش داده می‌شود.'
                        }
                        action={
                          q || market !== 'ALL' ? (
                            <button
                              type="button"
                              onClick={() => {
                                setQ('');
                                setMarket('ALL');
                                setOffset(0);
                              }}
                              className="px-3 py-1.5 text-xs font-medium rounded-md border border-[var(--border-strong)] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)]"
                            >
                              پاک‌کردن فیلترها
                            </button>
                          ) : null
                        }
                      />
                    </td>
                  </tr>
                ) : (
                  watch.rows.map((r) => {
                    const hasDedupDiff =
                      r.raw_ownership_percent_sum !== null &&
                      r.resolved_ownership_percent_sum !== null &&
                      Math.abs(r.raw_ownership_percent_sum - r.resolved_ownership_percent_sum) > 0.001;

                    return (
                      <tr
                        key={r.symbol}
                        onClick={() => navigate(`/stocks/${encodeURIComponent(r.symbol)}`)}
                        className="hover:bg-[var(--bg-hover)] cursor-pointer transition-colors"
                      >
                        <td className="px-2.5 py-2.5 font-bold text-[var(--accent)] whitespace-nowrap">
                          {r.symbol}
                        </td>
                        <td className="px-2.5 py-2.5 text-[var(--text-primary)] max-w-[140px] truncate">
                          {r.company_name || '—'}
                        </td>
                        <td className="px-2.5 py-2.5 text-[var(--text-secondary)] hidden sm:table-cell whitespace-nowrap">
                          {r.market}
                        </td>
                        <td className="px-2.5 py-2.5 num hidden 2xl:table-cell">
                          {fmtNum(r.total_company_shares)}
                        </td>
                        <td
                          className="px-2.5 py-2.5 font-medium whitespace-nowrap"
                          title={
                            r.latest_price
                              ? `آخرین قیمت: ${fmtNum(r.latest_price)} ریال (${fmtGregorianDate(r.latest_price_date, dateMode)})`
                              : 'قیمت موجود نیست'
                          }
                        >
                          {r.market_value !== null && r.market_value !== undefined
                            ? fmtMoney(r.market_value, currency)
                            : '—'}
                        </td>
                        <td className="px-2.5 py-2.5 hidden md:table-cell whitespace-nowrap">
                          <span className="num">{toFa(r.resolved_shareholder_count)}</span>
                          {r.resolved_status === 'review' && (
                            <span
                              className="text-[var(--warn)] mr-1"
                              title={r.resolved_status_note || 'رکورد تکراری حل‌نشده'}
                            >
                              (بازبینی)
                            </span>
                          )}
                        </td>
                        <td
                          className="px-2.5 py-2.5 num font-semibold whitespace-nowrap"
                          title={
                            hasDedupDiff
                              ? `جمع خام پیش از یکتاسازی: ${fmtPct(r.raw_ownership_percent_sum)}`
                              : undefined
                          }
                        >
                          {fmtPct(r.resolved_ownership_percent_sum)}
                        </td>
                        <td className="px-2.5 py-2.5 num text-[var(--text-secondary)] hidden md:table-cell whitespace-nowrap">
                          {fmtDate(r.latest_date_jalali, dateMode)}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          <div className="px-4 py-3 border-t border-[var(--border-hairline)] flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="text-[var(--text-secondary)] num">
              نمایش {fmtNum(watch.total === 0 ? 0 : offset + 1)} تا{' '}
              {fmtNum(Math.min(offset + limit, watch.total))} از {fmtNum(watch.total)} نماد
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={offset === 0}
                onClick={() => setOffset((o) => Math.max(0, o - limit))}
                className="px-3 py-1.5 rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] disabled:opacity-40 hover:bg-[var(--bg-hover)] whitespace-nowrap"
              >
                صفحه قبل
              </button>
              <button
                type="button"
                disabled={offset + limit >= watch.total}
                onClick={() => setOffset((o) => o + limit)}
                className="px-3 py-1.5 rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] disabled:opacity-40 hover:bg-[var(--bg-hover)] whitespace-nowrap"
              >
                صفحه بعد
              </button>
            </div>
          </div>
        </Surface>

        {/* Intelligence Highlights Column (4 cols) */}
        <div className="lg:col-span-4 space-y-5">
          <Surface>
            <SectionHeader
              title={`بزرگ‌ترین تغییرات مالکیت ${overview?.top_changes_date_jalali ? `(${fmtDate(overview.top_changes_date_jalali, dateMode)})` : ''}`}
              subtitle="مبتنی بر افشاهای روزانه سهام‌داران عمده"
            />
            <div className="divide-y divide-[var(--border-hairline)]">
              {(overview?.top_ownership_changes || []).length === 0 ? (
                <div className="p-4 text-xs text-[var(--text-secondary)]">
                  تغییری برای آخرین تاریخ ثبت نشده است.
                </div>
              ) : (
                overview!.top_ownership_changes.map((item, idx) => (
                  <button
                    key={`${item.symbol}-${idx}`}
                    type="button"
                    onClick={() => navigate(`/stocks/${encodeURIComponent(item.symbol)}`)}
                    className="w-full text-right px-4 py-3 hover:bg-[var(--bg-hover)] transition-colors block space-y-1"
                  >
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="font-bold text-[var(--accent)]">{item.symbol}</span>
                      <span
                        className={`num font-bold ${
                          item.shares_change > 0
                            ? 'text-[var(--up)]'
                            : item.shares_change < 0
                              ? 'text-[var(--down)]'
                              : 'text-[var(--text-secondary)]'
                        }`}
                      >
                        {item.shares_change > 0 ? '+' : ''}
                        {fmtNum(item.shares_change)} سهم
                      </span>
                    </div>
                    <div className="text-xs text-[var(--text-primary)] truncate">
                      {item.shareholder_name}
                    </div>
                    {item.value_rial !== null && item.value_rial !== undefined && (
                      <div className="text-[11px] text-[var(--text-secondary)] num">
                        ارزش برآوردی تغییر: {fmtMoney(item.value_rial, currency)}
                      </div>
                    )}
                  </button>
                ))
              )}
            </div>
          </Surface>

          <Surface>
            <SectionHeader
              title="سهام‌داران عمده تازه‌مشاهده‌شده"
              subtitle="کلیک برای بررسی پرتفوی سرمایه‌گذار یا نماد"
            />
            <div className="divide-y divide-[var(--border-hairline)]">
              {(overview?.recently_observed_shareholders || []).length === 0 ? (
                <div className="p-4 text-xs text-[var(--text-secondary)]">
                  مورد جدیدی ثبت نشده است.
                </div>
              ) : (
                overview!.recently_observed_shareholders.map((item, idx) => (
                  <div
                    key={`${item.symbol}-${idx}`}
                    className="px-4 py-3 flex items-center justify-between gap-3 hover:bg-[var(--bg-hover)] transition-colors"
                  >
                    <button
                      type="button"
                      onClick={() => {
                        if (item.id_scheme && item.shareholder_id !== undefined) {
                          navigate(
                            `/portfolio/${encodeURIComponent(`${item.id_scheme}:${item.shareholder_id}`)}`,
                          );
                        } else {
                          navigate(`/stocks/${encodeURIComponent(item.symbol)}`);
                        }
                      }}
                      className="text-right min-w-0 flex-1 space-y-0.5"
                    >
                      <div className="text-xs font-semibold text-[var(--text-primary)] truncate">
                        {item.shareholder_name}
                      </div>
                      <div className="text-[11px] text-[var(--text-secondary)]">
                        نماد {item.symbol} ·{' '}
                        <span className="num">{fmtPct(item.ownership_percent_calculated)}</span>
                      </div>
                    </button>
                    <button
                      type="button"
                      onClick={() => navigate(`/stocks/${encodeURIComponent(item.symbol)}`)}
                      className="px-2.5 py-1 text-[11px] font-medium rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--accent)] hover:bg-[var(--bg-surface)] whitespace-nowrap shrink-0"
                    >
                      صفحه نماد
                    </button>
                  </div>
                ))
              )}
            </div>
          </Surface>

          <Surface className="p-4 flex items-center justify-between gap-3">
            <div>
              <h3 className="text-xs font-bold text-[var(--text-primary)]">شاخص‌های صنعتی بازار</h3>
              <p className="text-[11px] text-[var(--text-secondary)] mt-0.5">
                نمای ساختار شاخص‌های هم‌وزن و ارزش‌وزن گروه‌ها
              </p>
            </div>
            <button
              type="button"
              onClick={() => navigate('/indices')}
              className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)] whitespace-nowrap"
            >
              <span>مشاهده</span>
              <ArrowLeft className="w-3.5 h-3.5" aria-hidden="true" />
            </button>
          </Surface>
        </div>
      </div>
    </div>
  );
}
