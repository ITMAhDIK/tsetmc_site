import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { BookmarkPlus, Search, Trash2 } from 'lucide-react';
import { ApiRequestError } from '../../services/api/client';
import { marketApi, watchlistApi } from '../../services/api/endpoints';
import { useApp } from '../../store/AppContext';
import type { MarketWatchRow, StockSearchResult } from '../../types/api';
import { fmtMoney, fmtNum, fmtPct, toFa } from '../../utils/formatters';
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
  SectionHeader,
  Surface,
} from '../../components/ui/Primitives';

export default function WatchlistPage() {
  const { currency, previewMode, reportBackendMissing } = useApp();
  const [items, setItems] = useState<MarketWatchRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ msg: string; missing: boolean } | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  const [query, setQuery] = useState('');
  const [suggestions, setSuggestions] = useState<StockSearchResult[]>([]);
  const [adding, setAdding] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await watchlistApi.getDefault();
      setItems(res.items || []);
      reportBackendMissing(false);
    } catch (err) {
      if (err instanceof ApiRequestError) {
        if (err.isBackendMissing) reportBackendMissing(true);
        setError({ msg: err.message, missing: err.isBackendMissing });
      } else {
        setError({ msg: 'خطا در دریافت دیده‌بان پایه', missing: false });
      }
    } finally {
      setLoading(false);
    }
  }, [reportBackendMissing]);

  useEffect(() => {
    void load();
  }, [load, previewMode]);

  useEffect(() => {
    const trimmed = query.trim();
    if (!trimmed) {
      setSuggestions([]);
      return;
    }
    const ctrl = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const res = await marketApi.searchStocks(trimmed, 8, ctrl.signal);
        setSuggestions(res.results || []);
      } catch {
        setSuggestions([]);
      }
    }, 200);
    return () => {
      ctrl.abort();
      window.clearTimeout(timer);
    };
  }, [query]);

  const handleAdd = async (symbol: string) => {
    const clean = symbol.trim();
    if (!clean) return;
    setAdding(true);
    setActionNotice(null);
    try {
      await watchlistApi.addSymbol(clean);
      setQuery('');
      setSuggestions([]);
      await load();
    } catch (err) {
      if (err instanceof ApiRequestError && err.status === 403) {
        setActionNotice('این سامانه در حالت فقط‌خواندنی عمومی است و تغییر دیده‌بان پایه مجاز نیست (HTTP 403).');
      } else {
        setActionNotice(err instanceof Error ? err.message : 'افزودن نماد ناموفق بود.');
      }
    } finally {
      setAdding(false);
    }
  };

  const handleRemove = async (symbol: string) => {
    setActionNotice(null);
    try {
      await watchlistApi.removeSymbol(symbol);
      await load();
    } catch (err) {
      if (err instanceof ApiRequestError && err.status === 403) {
        setActionNotice('حذف نماد در حالت فقط‌خواندنی عمومی مجاز نیست (HTTP 403).');
      } else {
        setActionNotice(err instanceof Error ? err.message : 'حذف نماد ناموفق بود.');
      }
    }
  };

  return (
    <div className="space-y-4">
      {error && (
        <ErrorBanner
          error={error.msg}
          isBackendMissing={error.missing}
          onRetry={() => void load()}
        />
      )}

      {actionNotice && (
        <div
          role="status"
          className="bg-[var(--warn-soft)] border border-[var(--warn)]/40 rounded-lg px-4 py-2.5 text-xs text-[var(--text-primary)]"
        >
          {actionNotice}
        </div>
      )}

      <Surface>
        <SectionHeader
          title="افزودن نماد به دیده‌بان پایه"
          subtitle="نگهداری فهرست نمادهای منتخب در پایگاه محلی سامانه (برای واچ‌لیست‌های چندگانه و یادداشت، از واچ‌لیست حرفه‌ای استفاده کنید)."
        />
        <div className="p-4">
          <div className="relative max-w-md">
            <div className="flex gap-2">
              <div className="relative flex-1">
                <Search
                  className="w-4 h-4 text-[var(--text-muted)] absolute right-3 top-1/2 -translate-y-1/2"
                  aria-hidden="true"
                />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && query.trim()) {
                      void handleAdd(query);
                    }
                  }}
                  placeholder="جستجوی نماد یا نام شرکت (مثلاً فولاد)…"
                  className="w-full pr-9 pl-3 py-2 text-xs rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-primary)] focus:outline-none focus:border-[var(--accent)]"
                />
              </div>
              <button
                type="button"
                disabled={adding || !query.trim()}
                onClick={() => void handleAdd(query)}
                className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-bold rounded-md bg-[var(--accent)] text-white hover:opacity-90 disabled:opacity-40 whitespace-nowrap"
              >
                <BookmarkPlus className="w-3.5 h-3.5" aria-hidden="true" />
                <span>افزودن</span>
              </button>
            </div>

            {suggestions.length > 0 && (
              <ul
                role="listbox"
                aria-label="پیشنهاد نمادها"
                className="absolute z-20 left-0 right-0 mt-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] shadow-lg max-h-60 overflow-y-auto divide-y divide-[var(--border-hairline)]"
              >
                {suggestions.map((s) => (
                  <li key={s.symbol}>
                    <button
                      type="button"
                      onClick={() => void handleAdd(s.symbol)}
                      className="w-full px-3 py-2 text-right flex items-center justify-between gap-3 text-xs hover:bg-[var(--bg-hover)]"
                    >
                      <span className="font-bold text-[var(--text-primary)]">{s.symbol}</span>
                      <span className="text-[var(--text-secondary)] truncate">{s.company_name || '—'}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </Surface>

      <Surface>
        <SectionHeader
          title={`نمادهای دیده‌بان پایه (${toFa(items.length)})`}
          actions={
            <Link
              to="/watchlist-pro"
              className="text-xs font-medium text-[var(--accent)] hover:underline whitespace-nowrap"
            >
              مدیریت واچ‌لیست حرفه‌ای
            </Link>
          }
        />
        {loading ? (
          <LoadingState />
        ) : items.length === 0 ? (
          <EmptyState
            title="دیده‌بان پایه خالی است"
            hint="از کادر جستجوی بالا نمادهای موردنظر خود را اضافه کنید."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-[var(--border-hairline)] text-[var(--text-secondary)] text-right">
                  <th className="px-3 py-2.5 font-semibold">نماد</th>
                  <th className="px-3 py-2.5 font-semibold">شرکت</th>
                  <th className="px-3 py-2.5 font-semibold">بازار</th>
                  <th className="px-3 py-2.5 font-semibold">آخرین قیمت</th>
                  <th className="px-3 py-2.5 font-semibold">ارزش بازار</th>
                  <th className="px-3 py-2.5 font-semibold">تعداد عمده یکتا</th>
                  <th className="px-3 py-2.5 font-semibold">مالکیت عمده٪</th>
                  <th className="px-3 py-2.5 font-semibold w-16">عملیات</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-hairline)]">
                {items.map((row) => (
                  <tr key={row.symbol} className="hover:bg-[var(--bg-hover)]">
                    <td className="px-3 py-2.5 font-bold">
                      <Link
                        to={`/stocks/${encodeURIComponent(row.symbol)}`}
                        className="text-[var(--accent)] hover:underline"
                      >
                        {row.symbol}
                      </Link>
                    </td>
                    <td className="px-3 py-2.5 text-[var(--text-primary)]">{row.company_name || '—'}</td>
                    <td className="px-3 py-2.5 text-[var(--text-secondary)]">
                      {row.market === 'TSE' ? 'بورس' : row.market === 'IFB' ? 'فرابورس' : row.market}
                    </td>
                    <td className="px-3 py-2.5 num">{fmtMoney(row.latest_price, currency, false)}</td>
                    <td className="px-3 py-2.5 num">{fmtMoney(row.market_value, currency, true)}</td>
                    <td className="px-3 py-2.5 num">
                      {fmtNum(row.resolved_shareholder_count ?? row.disclosed_shareholder_count)}
                    </td>
                    <td className="px-3 py-2.5 num">
                      {fmtPct(row.resolved_ownership_percent_sum ?? row.disclosed_ownership_percent_sum)}
                    </td>
                    <td className="px-3 py-2.5">
                      <button
                        type="button"
                        onClick={() => void handleRemove(row.symbol)}
                        aria-label={`حذف ${row.symbol} از دیده‌بان`}
                        className="p-1.5 rounded text-[var(--text-muted)] hover:text-[var(--down)] hover:bg-[var(--down-soft)]"
                      >
                        <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Surface>
    </div>
  );
}
