import { useEffect, useState } from 'react';
import { Search, TrendingUp, Users, X } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { marketApi, portfolioApi } from '../../services/api/endpoints';
import { useApp } from '../../store/AppContext';
import type { PortfolioInvestorListItem, StockSearchResult } from '../../types/api';
import { toFa } from '../../utils/formatters';

export function CommandSearchModal() {
  const { commandSearchOpen, setCommandSearchOpen } = useApp();
  const navigate = useNavigate();
  const [query, setQuery] = useState('');
  const [stocks, setStocks] = useState<StockSearchResult[]>([]);
  const [investors, setInvestors] = useState<PortfolioInvestorListItem[]>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!commandSearchOpen) {
      setQuery('');
      return;
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setCommandSearchOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [commandSearchOpen, setCommandSearchOpen]);

  useEffect(() => {
    if (!commandSearchOpen) return;
    const trimmed = query.trim();
    if (!trimmed) {
      setStocks([]);
      setInvestors([]);
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setLoading(true);
      try {
        const [stRes, invRes] = await Promise.allSettled([
          marketApi.searchStocks(trimmed, 6, controller.signal),
          portfolioApi.investors(trimmed, 5, controller.signal),
        ]);
        if (controller.signal.aborted) return;
        setStocks(stRes.status === 'fulfilled' ? stRes.value.results || [] : []);
        setInvestors(invRes.status === 'fulfilled' ? invRes.value.investors || [] : []);
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }, 220);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query, commandSearchOpen]);

  if (!commandSearchOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-start justify-center pt-16 px-4"
      role="dialog"
      aria-modal="true"
      aria-label="جستجوی سریع نماد و سرمایه‌گذار"
      onClick={() => setCommandSearchOpen(false)}
    >
      <div
        className="w-full max-w-xl bg-[var(--bg-surface)] border border-[var(--border-strong)] rounded-lg shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-3 px-4 py-3 border-b border-[var(--border-hairline)]">
          <Search className="w-4 h-4 text-[var(--text-muted)] shrink-0" aria-hidden="true" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="نام نماد، شرکت یا شناسه سرمایه‌گذار را بنویسید…"
            aria-label="عبارت جستجوی سریع"
            className="w-full bg-transparent text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none"
          />
          <button
            type="button"
            onClick={() => setCommandSearchOpen(false)}
            aria-label="بستن جستجو"
            className="p-1 rounded text-[var(--text-muted)] hover:text-[var(--text-primary)]"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="max-h-96 overflow-y-auto divide-y divide-[var(--border-hairline)]">
          {!query.trim() ? (
            <div className="p-6 text-center text-xs text-[var(--text-secondary)]">
              برای پرش سریع به صفحهٔ نماد یا پرتفوی سرمایه‌گذار تایپ کنید.
            </div>
          ) : loading ? (
            <div className="p-6 text-center text-xs text-[var(--text-secondary)]">
              در حال جستجو…
            </div>
          ) : stocks.length === 0 && investors.length === 0 ? (
            <div className="p-6 text-center text-xs text-[var(--text-secondary)]">
              نتیجه‌ای برای «{query}» یافت نشد.
            </div>
          ) : (
            <>
              {stocks.length > 0 && (
                <div className="p-2">
                  <div className="px-2 py-1 text-[11px] font-bold text-[var(--text-muted)] flex items-center gap-1.5">
                    <TrendingUp className="w-3.5 h-3.5" aria-hidden="true" />
                    <span>نمادهای بازار</span>
                  </div>
                  {stocks.map((s) => (
                    <button
                      key={s.symbol}
                      type="button"
                      onClick={() => {
                        setCommandSearchOpen(false);
                        navigate(`/stocks/${encodeURIComponent(s.symbol)}`);
                      }}
                      className="w-full flex items-center justify-between gap-3 px-3 py-2 rounded-md text-right hover:bg-[var(--bg-hover)] transition-colors"
                    >
                      <span className="text-sm font-bold text-[var(--accent)]">{s.symbol}</span>
                      <span className="text-xs text-[var(--text-secondary)] truncate">
                        {s.company_name || '—'} · {s.market}
                      </span>
                    </button>
                  ))}
                </div>
              )}
              {investors.length > 0 && (
                <div className="p-2">
                  <div className="px-2 py-1 text-[11px] font-bold text-[var(--text-muted)] flex items-center gap-1.5">
                    <Users className="w-3.5 h-3.5" aria-hidden="true" />
                    <span>سرمایه‌گذاران</span>
                  </div>
                  {investors.map((inv) => (
                    <button
                      key={inv.id}
                      type="button"
                      onClick={() => {
                        setCommandSearchOpen(false);
                        navigate(`/portfolio/${encodeURIComponent(inv.id)}`);
                      }}
                      className="w-full flex items-center justify-between gap-3 px-3 py-2 rounded-md text-right hover:bg-[var(--bg-hover)] transition-colors"
                    >
                      <span className="text-xs font-semibold text-[var(--text-primary)] truncate">
                        {inv.canonical_name}
                      </span>
                      <span className="text-[11px] text-[var(--text-muted)] num shrink-0">
                        {inv.id} ({toFa(inv.linked_records_count)} رکورد)
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
