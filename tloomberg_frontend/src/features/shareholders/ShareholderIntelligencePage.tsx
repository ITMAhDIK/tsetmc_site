import { useEffect, useState } from 'react';
import { ExternalLink, Search } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { MarketChart, type SimplePoint } from '../../components/charts/MarketChart';
import {
  EmptyState,
  ErrorBanner,
  SkeletonRows,
  Surface,
} from '../../components/ui/Primitives';
import { ApiRequestError } from '../../services/api/client';
import { portfolioApi, shareholdersApi } from '../../services/api/endpoints';
import { useApp } from '../../store/AppContext';
import type { PortfolioDetailResponse, ShareholderSearchGroup } from '../../types/api';
import { fmtChartValue, fmtDate, fmtMoney, fmtNum, fmtPct, toFa } from '../../utils/formatters';
import { AdvancedScreenerPanel } from './AdvancedScreenerPanel';

export function ShareholderIntelligencePage() {
  const { currency, dateMode, previewMode } = useApp();
  const navigate = useNavigate();

  const [tab, setTab] = useState<'search' | 'screener'>('search');
  const [q, setQ] = useState('');
  const [symbol, setSymbol] = useState('');
  const [stype, setStype] = useState('ALL');
  const [minPct, setMinPct] = useState('');
  const [multiOnly, setMultiOnly] = useState(false);
  const [offset, setOffset] = useState(0);

  const [rows, setRows] = useState<ShareholderSearchGroup[]>([]);
  const [selected, setSelected] = useState<ShareholderSearchGroup | null>(null);
  const [selectedPortfolio, setSelectedPortfolio] = useState<PortfolioDetailResponse | null>(null);
  const [symbolHistories, setSymbolHistories] = useState<Record<string, SimplePoint[]>>({});
  const [activeChart, setActiveChart] = useState<'combined' | string>('combined');

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isBackendMissing: boolean } | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  useEffect(() => {
    if (tab !== 'search') return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setLoading(true);
      shareholdersApi
        .search(
          {
            q: q.trim(),
            symbol: symbol.trim(),
            shareholder_type: stype,
            min_ownership: minPct.trim(),
            multi_company_only: multiOnly,
            limit: 40,
            offset,
          },
          controller.signal,
        )
        .then((res) => {
          if (controller.signal.aborted) return;
          const list = res.rows || [];
          setRows(list);
          setError(null);
          if (list.length > 0 && !selected) {
            setSelected(list[0]);
          }
        })
        .catch((err) => {
          if (err instanceof DOMException && err.name === 'AbortError') return;
          const missing = err instanceof ApiRequestError ? err.isBackendMissing : false;
          setError({
            message: err instanceof Error ? err.message : 'جستجوی سهام‌داران ناموفق بود.',
            isBackendMissing: missing,
          });
        })
        .finally(() => {
          if (!controller.signal.aborted) setLoading(false);
        });
    }, 240);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [tab, q, symbol, stype, minPct, multiOnly, offset, previewMode, reloadNonce]);

  useEffect(() => {
    if (!selected) {
      setSelectedPortfolio(null);
      setSymbolHistories({});
      return;
    }
    const controller = new AbortController();
    setActiveChart('combined');

    portfolioApi
      .detail(selected.group_id, undefined, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setSelectedPortfolio(res);
      })
      .catch(() => {
        if (!controller.signal.aborted) setSelectedPortfolio(null);
      });

    // Fetch per-symbol observation histories (bounded to first 6 symbols)
    const syms = (selected.symbols || []).slice(0, 6);
    Promise.allSettled(
      syms.map((s) =>
        shareholdersApi
          .observationHistory(
            {
              symbol: s.symbol,
              id_scheme: s.id_scheme,
              shareholder_id: s.shareholder_id,
            },
            controller.signal,
          )
          .then((r) => [s.symbol, r.history || []] as const),
      ),
    ).then((results) => {
      if (controller.signal.aborted) return;
      const map: Record<string, SimplePoint[]> = {};
      for (const r of results) {
        if (r.status === 'fulfilled') {
          map[r.value[0]] = r.value[1];
        }
      }
      setSymbolHistories(map);
    });

    return () => controller.abort();
  }, [selected]);

  const combinedSeries: SimplePoint[] = (selectedPortfolio?.history_series || []).map((p) => ({
    time: p.time,
    value: fmtChartValue(p.value, currency),
  }));

  const totalValue = selectedPortfolio
    ? selectedPortfolio.summary.confirmed_combined_value_rial +
      selectedPortfolio.summary.probable_combined_value_rial
    : null;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          className="inline-flex items-center gap-1 p-1 rounded-md bg-[var(--bg-surface)] border border-[var(--border-hairline)]"
          role="tablist"
          aria-label="بخش‌های تحلیل سهام‌داران"
        >
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'search'}
            onClick={() => setTab('search')}
            className={`px-3.5 py-1.5 text-xs font-medium rounded transition-colors ${
              tab === 'search'
                ? 'bg-[var(--accent)] text-white font-bold'
                : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
            }`}
          >
            جستجو و تحلیل سهام‌داران
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'screener'}
            onClick={() => setTab('screener')}
            className={`px-3.5 py-1.5 text-xs font-medium rounded transition-colors ${
              tab === 'screener'
                ? 'bg-[var(--accent)] text-white font-bold'
                : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
            }`}
          >
            فیلتر پیشرفتهٔ بازار (Screener)
          </button>
        </div>
      </div>

      {tab === 'screener' ? (
        <AdvancedScreenerPanel />
      ) : (
        <>
          <ErrorBanner
            error={error?.message}
            isBackendMissing={error?.isBackendMissing}
            onRetry={() => setReloadNonce((n) => n + 1)}
          />

          {/* Search & Filters Bar */}
          <Surface className="p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 text-xs">
            <div className="relative">
              <Search
                className="w-3.5 h-3.5 text-[var(--text-muted)] absolute right-3 top-1/2 -translate-y-1/2"
                aria-hidden="true"
              />
              <input
                value={q}
                onChange={(e) => {
                  setQ(e.target.value);
                  setOffset(0);
                }}
                placeholder="نام سهام‌دار یا شناسه…"
                aria-label="جستجوی نام سهام‌دار یا شناسه"
                className="w-full pr-8 pl-3 py-2 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
              />
            </div>

            <input
              value={symbol}
              onChange={(e) => {
                setSymbol(e.target.value);
                setOffset(0);
              }}
              placeholder="فیلتر نماد (مثلاً فولاد)…"
              aria-label="فیلتر بر اساس نماد"
              className="px-3 py-2 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
            />

            <select
              value={stype}
              onChange={(e) => {
                setStype(e.target.value);
                setOffset(0);
              }}
              aria-label="فیلتر نوع سهام‌دار"
              className="px-3 py-2 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
            >
              <option value="ALL">همه انواع سهام‌دار</option>
              <option value="legal">حقوقی</option>
              <option value="individual">حقیقی</option>
            </select>

            <input
              type="number"
              min="0"
              step="0.5"
              value={minPct}
              onChange={(e) => {
                setMinPct(e.target.value);
                setOffset(0);
              }}
              placeholder="حداقل درصد مالکیت٪…"
              aria-label="حداقل درصد مالکیت"
              className="px-3 py-2 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] num"
            />

            <label className="flex items-center gap-2 px-3 py-2 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] cursor-pointer">
              <input
                type="checkbox"
                checked={multiOnly}
                onChange={(e) => {
                  setMultiOnly(e.target.checked);
                  setOffset(0);
                }}
                className="accent-[var(--accent)]"
              />
              <span>فقط سهام‌داران چندشرکتی</span>
            </label>
          </Surface>

          {/* Split Table + Detail Inspector */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
            <Surface className="lg:col-span-7 overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-right text-xs">
                  <thead className="bg-[var(--bg-elevated)] border-b border-[var(--border-hairline)] text-[var(--text-secondary)]">
                    <tr>
                      <th className="px-3 py-2.5">سهام‌دار</th>
                      <th className="px-3 py-2.5">شرکت‌ها</th>
                      <th className="px-3 py-2.5">شناسه</th>
                      <th className="px-3 py-2.5">بیشترین مالکیت٪</th>
                      <th className="px-3 py-2.5">آخرین تغییر</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-hairline)]">
                    {loading ? (
                      <SkeletonRows cols={5} rows={8} />
                    ) : rows.length === 0 ? (
                      <tr>
                        <td colSpan={5}>
                          <EmptyState
                            title="سهام‌داری با این فیلتر پیدا نشد"
                            hint="نام یا شناسه را کوتاه‌تر کنید یا فیلتر حداقل درصد را کاهش دهید."
                          />
                        </td>
                      </tr>
                    ) : (
                      rows.map((r) => {
                        const active = selected?.group_id === r.group_id;
                        return (
                          <tr
                            key={r.group_id}
                            onClick={() => setSelected(r)}
                            className={`cursor-pointer transition-colors ${
                              active ? 'bg-[var(--accent-soft)]' : 'hover:bg-[var(--bg-hover)]'
                            }`}
                          >
                            <td className="px-3 py-2.5 font-semibold text-[var(--text-primary)]">
                              {r.shareholder_name || 'نامشخص'}
                            </td>
                            <td className="px-3 py-2.5">
                              <span className="font-bold text-[var(--accent)]">
                                {toFa(r.n_companies)} شرکت
                              </span>
                              <div className="text-[11px] text-[var(--text-secondary)]">
                                {(r.symbols || [])
                                  .slice(0, 3)
                                  .map((s) => s.symbol)
                                  .join('، ')}
                                {(r.symbols || []).length > 3 ? '…' : ''}
                              </div>
                            </td>
                            <td className="px-3 py-2.5 num text-[var(--text-secondary)]">
                              {r.group_id}
                            </td>
                            <td className="px-3 py-2.5 num font-bold">
                              {fmtPct(r.latest_ownership_pct)}
                            </td>
                            <td
                              className={`px-3 py-2.5 num ${
                                (r.latest_shares_change || 0) > 0
                                  ? 'text-[var(--up)]'
                                  : (r.latest_shares_change || 0) < 0
                                    ? 'text-[var(--down)]'
                                    : ''
                              }`}
                            >
                              {fmtNum(r.latest_shares_change)}
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>

              <div className="px-4 py-3 border-t border-[var(--border-hairline)] flex items-center justify-between text-xs">
                <button
                  type="button"
                  disabled={offset === 0}
                  onClick={() => setOffset((o) => Math.max(0, o - 40))}
                  className="px-3 py-1.5 rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] disabled:opacity-40"
                >
                  صفحه قبل
                </button>
                <button
                  type="button"
                  disabled={rows.length < 40}
                  onClick={() => setOffset((o) => o + 40)}
                  className="px-3 py-1.5 rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] disabled:opacity-40"
                >
                  صفحه بعد
                </button>
              </div>
            </Surface>

            {/* Right Inspector */}
            <Surface className="lg:col-span-5 p-4 space-y-4 lg:sticky lg:top-20">
              {selected ? (
                <>
                  <div className="flex items-start justify-between gap-2 pb-3 border-b border-[var(--border-hairline)]">
                    <div className="min-w-0 space-y-1">
                      <h3 className="text-sm font-bold text-[var(--text-primary)]">
                        {selected.shareholder_name || 'نامشخص'}
                      </h3>
                      <div className="text-xs text-[var(--text-secondary)]">
                        {selected.shareholder_type === 'legal'
                          ? 'حقوقی'
                          : selected.shareholder_type === 'individual'
                            ? 'حقیقی'
                            : 'نامشخص'}{' '}
                        · بازه مشاهده:{' '}
                        <span className="num">
                          {fmtDate(selected.first_observed_date_jalali, dateMode)} تا{' '}
                          {fmtDate(selected.last_observed_date_jalali, dateMode)}
                        </span>
                      </div>
                      <div className="text-xs">
                        ارزش برآوردی افشاشده:{' '}
                        <span className="font-bold num">
                          {totalValue !== null ? fmtMoney(totalValue, currency) : '…'}
                        </span>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => navigate(`/portfolio/${encodeURIComponent(selected.group_id)}`)}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium rounded border border-[var(--accent)]/40 text-[var(--accent)] hover:bg-[var(--accent-soft)] whitespace-nowrap shrink-0"
                    >
                      <span>پرتفوی کامل</span>
                      <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" />
                    </button>
                  </div>

                  <div className="space-y-2">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-bold">
                        {activeChart === 'combined'
                          ? `روند ارزش تجمیعی (${currency === 'IRT' ? 'همت' : 'همر'})`
                          : `روند درصد مالکیت در ${activeChart}`}
                      </span>
                      {activeChart !== 'combined' && (
                        <button
                          type="button"
                          onClick={() => setActiveChart('combined')}
                          className="text-[var(--accent)] hover:underline"
                        >
                          بازگشت به نمودار تجمیعی
                        </button>
                      )}
                    </div>
                    <MarketChart
                      type="area"
                      data={
                        activeChart === 'combined'
                          ? combinedSeries
                          : symbolHistories[activeChart] || []
                      }
                      height={220}
                      color="#10b981"
                      unitLabel={
                        activeChart === 'combined' ? (currency === 'IRT' ? 'همت' : 'همر') : '٪'
                      }
                    />
                  </div>

                  <div className="space-y-2">
                    <h4 className="text-xs font-bold text-[var(--text-secondary)]">
                      نمادهای در اختیار ({toFa(selected.n_companies)})
                    </h4>
                    <div className="divide-y divide-[var(--border-hairline)] border border-[var(--border-hairline)] rounded-md">
                      {(selected.symbols || []).map((s) => (
                        <div
                          key={`${s.symbol}-${s.ins_code}`}
                          onClick={() => setActiveChart(s.symbol)}
                          className={`p-2.5 flex items-center justify-between gap-2 text-xs cursor-pointer transition-colors ${
                            activeChart === s.symbol
                              ? 'bg-[var(--accent-soft)]'
                              : 'hover:bg-[var(--bg-hover)]'
                          }`}
                        >
                          <div className="flex items-center gap-2">
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                navigate(`/stocks/${encodeURIComponent(s.symbol)}`);
                              }}
                              className="font-bold text-[var(--accent)] hover:underline"
                            >
                              {s.symbol}
                            </button>
                            <span className="num text-[var(--text-secondary)]">
                              {fmtNum(s.shares)} سهم
                            </span>
                          </div>
                          <span className="num font-bold">{fmtPct(s.latest_ownership_pct)}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                </>
              ) : (
                <EmptyState title="یک سهام‌دار را از جدول انتخاب کنید" />
              )}
            </Surface>
          </div>
        </>
      )}
    </div>
  );
}
