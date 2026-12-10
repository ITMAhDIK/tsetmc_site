import { useEffect, useState } from 'react';
import { ExternalLink, Search } from 'lucide-react';
import { useNavigate, useParams } from 'react-router-dom';
import { MarketChart, type SimplePoint } from '../../components/charts/MarketChart';
import {
  EmptyState,
  ErrorBanner,
  IdentityStatusText,
  LoadingState,
  SectionHeader,
  Surface,
} from '../../components/ui/Primitives';
import { ApiRequestError } from '../../services/api/client';
import { portfolioApi } from '../../services/api/endpoints';
import { useApp } from '../../store/AppContext';
import type {
  PortfolioDetailResponse,
  PortfolioHistoryResponse,
  PortfolioInvestorListItem,
} from '../../types/api';
import {
  fmtChartValue,
  fmtDate,
  fmtMoney,
  fmtNum,
  fmtPct,
  toFa,
} from '../../utils/formatters';
import { CHANGE_TYPE_FA, historyExitLabel } from '../../utils/ownership';

export function PortfolioReconstructionPage({
  historyView = false,
}: {
  historyView?: boolean;
}) {
  const { investorId: routeInvestorId } = useParams<{ investorId?: string }>();
  const navigate = useNavigate();
  const { currency, dateMode, previewMode } = useApp();

  const [invQuery, setInvQuery] = useState(
    routeInvestorId ? decodeURIComponent(routeInvestorId) : '',
  );
  const [investors, setInvestors] = useState<PortfolioInvestorListItem[]>([]);
  const [selectedId, setSelectedId] = useState(
    routeInvestorId ? decodeURIComponent(routeInvestorId) : '',
  );
  const [asOfDate, setAsOfDate] = useState('');
  const [portfolio, setPortfolio] = useState<PortfolioDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<{ message: string; isBackendMissing: boolean } | null>(null);

  const [historyInsCode, setHistoryInsCode] = useState('');
  const [historyOffset, setHistoryOffset] = useState(0);
  const [historyData, setHistoryData] = useState<PortfolioHistoryResponse | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);

  useEffect(() => {
    if (routeInvestorId) {
      const decoded = decodeURIComponent(routeInvestorId);
      setSelectedId(decoded);
      setInvQuery(decoded);
    }
  }, [routeInvestorId]);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      portfolioApi
        .investors(invQuery.trim(), 30, controller.signal)
        .then((res) => {
          if (controller.signal.aborted) return;
          const list = res.investors || [];
          setInvestors(list);
          if (!selectedId && list.length > 0) {
            setSelectedId(list[0].id);
          }
        })
        .catch((err) => {
          if (err instanceof DOMException && err.name === 'AbortError') return;
          const missing = err instanceof ApiRequestError ? err.isBackendMissing : false;
          setError({
            message: err instanceof Error ? err.message : 'جستجوی سرمایه‌گذار انجام نشد.',
            isBackendMissing: missing,
          });
        });
    }, 220);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [invQuery, previewMode]);

  useEffect(() => {
    if (!selectedId) return;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setHistoryInsCode('');
    setHistoryData(null);

    portfolioApi
      .detail(selectedId, asOfDate || undefined, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setPortfolio(res);
        if (res.historical_symbols?.length > 0) {
          setHistoryInsCode(res.historical_symbols[0].ins_code);
          setHistoryOffset(0);
        }
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setPortfolio(null);
        const missing = err instanceof ApiRequestError ? err.isBackendMissing : false;
        setError({
          message: err instanceof Error ? err.message : 'دریافت پرتفوی سرمایه‌گذار انجام نشد.',
          isBackendMissing: missing,
        });
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [selectedId, asOfDate, previewMode]);

  useEffect(() => {
    if (!selectedId || !historyInsCode) return;
    const controller = new AbortController();
    setHistoryLoading(true);
    portfolioApi
      .history(
        selectedId,
        {
          ins_code: historyInsCode,
          as_of_date: asOfDate || undefined,
          limit: 100,
          offset: historyOffset,
        },
        controller.signal,
      )
      .then((res) => {
        if (!controller.signal.aborted) setHistoryData(res);
      })
      .catch(() => {
        if (!controller.signal.aborted) setHistoryData(null);
      })
      .finally(() => {
        if (!controller.signal.aborted) setHistoryLoading(false);
      });
    return () => controller.abort();
  }, [selectedId, historyInsCode, asOfDate, historyOffset, previewMode]);

  const valueChartPoints: SimplePoint[] = (portfolio?.history_series || []).map((p) => ({
    time: p.time,
    value: fmtChartValue(p.value, currency),
  }));

  return (
    <div className="space-y-5">
      <ErrorBanner
        error={error?.message}
        isBackendMissing={error?.isBackendMissing}
        onRetry={() => {
          if (selectedId) setAsOfDate((d) => d);
        }}
      />

      {/* Investor Search & As-Of Date Toolbar */}
      <Surface className="p-4 grid grid-cols-1 md:grid-cols-12 gap-4 items-end text-xs">
        <div className="md:col-span-5 space-y-1.5">
          <label htmlFor="portfolio-investor-search" className="block font-bold text-[var(--text-secondary)]">
            جستجوی سرمایه‌گذار
          </label>
          <div className="relative">
            <Search
              className="w-3.5 h-3.5 text-[var(--text-muted)] absolute right-3 top-1/2 -translate-y-1/2"
              aria-hidden="true"
            />
            <input
              id="portfolio-investor-search"
              value={invQuery}
              onChange={(e) => setInvQuery(e.target.value)}
              placeholder="شناسه شرکت یا سرمایه گذار"
              className="w-full pr-8 pl-3 py-2 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
            />
          </div>
        </div>

        <div className="md:col-span-4 space-y-1.5">
          <label htmlFor="portfolio-investor-select" className="block font-bold text-[var(--text-secondary)]">
            انتخاب از نتایج ({toFa(investors.length)})
          </label>
          <select
            id="portfolio-investor-select"
            value={selectedId}
            onChange={(e) => setSelectedId(e.target.value)}
            className="w-full px-3 py-2 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
          >
            {investors.length === 0 && <option value="">سرمایه‌گذاری یافت نشد</option>}
            {investors.map((inv) => (
              <option key={inv.id} value={inv.id}>
                {inv.canonical_name} ({inv.id})
              </option>
            ))}
          </select>
        </div>

        <div className="md:col-span-3 space-y-1.5">
          <label htmlFor="portfolio-as-of-date" className="block font-bold text-[var(--text-secondary)]">
            بازسازی در تاریخ مبنا (اختیاری)
          </label>
          <div className="flex items-center gap-1.5">
            <input
              id="portfolio-as-of-date"
              type="date"
              value={asOfDate}
              onChange={(e) => setAsOfDate(e.target.value)}
              className="w-full px-2.5 py-2 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] num"
            />
            {asOfDate && (
              <button
                type="button"
                onClick={() => setAsOfDate('')}
                className="px-2 py-2 rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] whitespace-nowrap"
              >
                پاک
              </button>
            )}
          </div>
        </div>
      </Surface>

      {loading && <LoadingState label="در حال بازسازی پرتفوی و تاریخچه سرمایه‌گذار…" />}

      {!loading && portfolio && (
        <>
          {/* Investor Header & Summary */}
          <Surface className="overflow-hidden">
            <div className="p-4 border-b border-[var(--border-hairline)] flex flex-wrap items-center justify-between gap-3">
              <div className="space-y-1">
                <h2 className="text-base font-bold text-[var(--text-primary)]">
                  {portfolio.investor.canonical_name}
                </h2>
                <div className="flex flex-wrap items-center gap-3 text-xs text-[var(--text-secondary)]">
                  <span className="num">{portfolio.investor.id}</span>
                  <IdentityStatusText status={portfolio.investor.verification_status} />
                </div>
              </div>
              {historyView ? (
                <button
                  type="button"
                  onClick={() => navigate(`/portfolio/${encodeURIComponent(portfolio.investor.id)}`)}
                  className="px-3 py-1.5 text-xs font-medium rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--accent)]"
                >
                  نمای کامل ترکیب پرتفوی
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => navigate('/investor-history')}
                  className="px-3 py-1.5 text-xs font-medium rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--accent)]"
                >
                  تحلیل عمیق تاریخچه و گرایش بخشی
                </button>
              )}
            </div>

            <div className="grid grid-cols-2 lg:grid-cols-4 divide-y lg:divide-y-0 lg:divide-x lg:divide-x-reverse divide-[var(--border-hairline)]">
              <div className="p-4">
                <div className="text-xs text-[var(--text-secondary)]">ارزش پوزیشن‌های تأییدشده</div>
                <div className="text-base font-bold mt-1 num">
                  {fmtMoney(portfolio.summary.confirmed_combined_value_rial, currency)}
                </div>
                <div className="text-[11px] text-[var(--text-muted)] mt-0.5 num">
                  {toFa(portfolio.summary.confirmed_companies_count)} شرکت
                </div>
              </div>
              <div className="p-4">
                <div className="text-xs text-[var(--text-secondary)]">ارزش پیوندهای احتمالی</div>
                <div className="text-base font-bold mt-1 num">
                  {fmtMoney(portfolio.summary.probable_combined_value_rial, currency)}
                </div>
                <div className="text-[11px] text-[var(--text-muted)] mt-0.5 num">
                  {toFa(portfolio.summary.probable_companies_count)} شرکت
                </div>
              </div>
              <div className="p-4">
                <div className="text-xs text-[var(--text-secondary)]">پوزیشن‌های بدون قیمت معتبر</div>
                <div className="text-base font-bold mt-1 num text-[var(--warn)]">
                  {toFa(portfolio.summary.positions_missing_price_count)}
                </div>
                <div className="text-[11px] text-[var(--text-muted)] mt-0.5">
                  صفر در نظر گرفته نشده‌اند
                </div>
              </div>
              <div className="p-4">
                <div className="text-xs text-[var(--text-secondary)]">رکوردهای غیرقطعی</div>
                <div className="text-base font-bold mt-1 num">
                  {toFa(portfolio.summary.uncertain_candidates_count)}
                </div>
                <div className="text-[11px] text-[var(--text-muted)] mt-0.5">
                  خارج از جمع ارزش کل
                </div>
              </div>
            </div>
          </Surface>

          {/* Valuation Curve */}
          <Surface className="overflow-hidden">
            <SectionHeader
              title={`منحنی ارزش مشاهده‌شدهٔ پرتفوی (${currency === 'IRT' ? 'همت' : 'همر'})`}
              subtitle="ارزش بر مبنای افشاهای سهام‌داری عمده و قیمت‌های پایانی معتبر محاسبه شده و بیانگر کل دارایی یا NAV حساب معاملاتی نیست."
            />
            <div className="p-4">
              <MarketChart
                type="area"
                data={valueChartPoints}
                height={260}
                color="#3b82f6"
                unitLabel={currency === 'IRT' ? 'همت' : 'همر'}
              />
            </div>
          </Surface>

          {/* Sector Affinity */}
          {portfolio.sector_affinity && (
            <Surface className="portfolio-sector-affinity overflow-hidden">
              <SectionHeader
                title="گرایش و چرخش بخشی (گروه‌های رسمی TSETMC)"
                subtitle="تخصیص فعلی، گرایش تاریخی وزن‌دار زمانی و چرخش خالص ۹۰ روزه بر اساس گروه‌های رسمی بورس"
              />
              {portfolio.sector_affinity.status === 'registry_missing' ? (
                <div className="p-4 text-xs text-[var(--warn)]">
                  مرجع گروه‌های رسمی ابزارها در این محیط ساخته نشده است؛ سیستم گروه را حدس نمی‌زند.
                </div>
              ) : portfolio.sector_affinity.status === 'no_valued_history' ? (
                <div className="p-4 text-xs text-[var(--text-secondary)]">
                  در تاریخچه، ترکیب تعداد سهام و قیمت مرجع معتبر برای محاسبه گرایش بخشی یافت نشد.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-right text-xs">
                    <thead className="bg-[var(--bg-elevated)] border-b border-[var(--border-hairline)] text-[var(--text-secondary)]">
                      <tr>
                        <th className="px-3 py-2.5">گروه بورسی</th>
                        <th className="px-3 py-2.5">تخصیص فعلی</th>
                        <th className="px-3 py-2.5">گرایش تاریخی</th>
                        <th className="px-3 py-2.5">چرخش خالص ۹۰ روز</th>
                        <th className="px-3 py-2.5">امتیاز علاقه</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-hairline)]">
                      {(portfolio.sector_affinity.official_groups || []).length === 0 ? (
                        <tr>
                          <td colSpan={5} className="px-4 py-6 text-center text-[var(--text-secondary)]">
                            گروه رسمی قابل‌محاسبه‌ای وجود ندارد.
                          </td>
                        </tr>
                      ) : (
                        portfolio.sector_affinity.official_groups.map((g) => (
                          <tr key={g.code}>
                            <td className="px-3 py-2.5 font-semibold">{g.label || 'گروه نامشخص'}</td>
                            <td className="px-3 py-2.5 num">{fmtPct(g.current_weight_pct, 2)}</td>
                            <td className="px-3 py-2.5 num">{fmtPct(g.historical_affinity_pct, 2)}</td>
                            <td className="px-3 py-2.5">
                              <span
                                className={
                                  g.rotation_direction === 'increasing'
                                    ? 'text-[var(--up)] font-medium'
                                    : g.rotation_direction === 'decreasing'
                                      ? 'text-[var(--down)] font-medium'
                                      : 'text-[var(--text-secondary)]'
                                }
                              >
                                {g.rotation_direction === 'increasing'
                                  ? 'افزایش خالص'
                                  : g.rotation_direction === 'decreasing'
                                    ? 'کاهش خالص'
                                    : 'خنثی'}
                              </span>
                              <div className="text-[11px] num text-[var(--text-muted)]">
                                {fmtMoney(g.recent_net_change_value_rial, currency)}
                              </div>
                            </td>
                            <td className="px-3 py-2.5 num font-bold">{fmtNum(g.interest_score)}</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              )}
            </Surface>
          )}

          {/* Confirmed & Probable Positions (shown in Portfolio view) */}
          {!historyView && (
            <>
              <Surface className="portfolio-table-panel overflow-hidden">
                <SectionHeader
                  title="پوزیشن‌های مستقیم تأییدشده (رکورد همین شناسه)"
                  subtitle="رکوردهای ثبت‌شده مستقیماً تحت شناسهٔ اصلی یا پیوندهای هم‌ردیف منبع"
                />
                <div className="overflow-x-auto">
                  <table className="w-full text-right text-xs">
                    <thead className="bg-[var(--bg-elevated)] border-b border-[var(--border-hairline)] text-[var(--text-secondary)]">
                      <tr>
                        <th className="px-3 py-2.5">نماد</th>
                        <th className="px-3 py-2.5">تاریخ مشاهده</th>
                        <th className="px-3 py-2.5">تعداد سهام</th>
                        <th className="px-3 py-2.5">درصد مالکیت</th>
                        <th className="px-3 py-2.5">قیمت مرجع</th>
                        <th className="px-3 py-2.5">ارزش برآوردی</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-hairline)]">
                      {portfolio.confirmed_positions.length === 0 ? (
                        <tr>
                          <td colSpan={6}>
                            <EmptyState title="پوزیشن مستقیمی برای این شناسه ثبت نشده است" />
                          </td>
                        </tr>
                      ) : (
                        portfolio.confirmed_positions.map((p) => (
                          <tr
                            key={`${p.symbol}-${p.id_scheme}-${p.shareholder_id}`}
                            onClick={() => navigate(`/stocks/${encodeURIComponent(p.symbol)}`)}
                            className="hover:bg-[var(--bg-hover)] cursor-pointer"
                          >
                            <td className="px-3 py-2.5 font-bold text-[var(--accent)]">{p.symbol}</td>
                            <td className="px-3 py-2.5 num">
                              {fmtDate(p.observation_date_jalali, dateMode)}
                            </td>
                            <td className="px-3 py-2.5 num">{fmtNum(p.shares)}</td>
                            <td className="px-3 py-2.5 num">
                              {fmtPct(p.ownership_percent_calculated)}
                            </td>
                            <td className="px-3 py-2.5 num">
                              {p.price ? fmtMoney(p.price, currency, false) : '—'}
                            </td>
                            <td className="px-3 py-2.5 num font-semibold">
                              {p.holding_value_rial !== null
                                ? fmtMoney(p.holding_value_rial, currency)
                                : 'بدون قیمت معتبر'}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </Surface>

              <Surface className="portfolio-table-panel overflow-hidden">
                <SectionHeader
                  title="پوزیشن‌های محتمل (تطبیق دقیق استنتاجی)"
                  subtitle="این ردیف‌ها با تطابق دقیق عددی و نام به این سرمایه‌گذار پیوند خورده‌اند و جدا از رکورد مستقیم گزارش می‌شوند."
                />
                <div className="overflow-x-auto">
                  <table className="w-full text-right text-xs">
                    <thead className="bg-[var(--bg-elevated)] border-b border-[var(--border-hairline)] text-[var(--text-secondary)]">
                      <tr>
                        <th className="px-3 py-2.5">نماد</th>
                        <th className="px-3 py-2.5">تاریخ مشاهده</th>
                        <th className="px-3 py-2.5">تعداد سهام</th>
                        <th className="px-3 py-2.5">درصد مالکیت</th>
                        <th className="px-3 py-2.5">قیمت مرجع</th>
                        <th className="px-3 py-2.5">ارزش برآوردی</th>
                        <th className="px-3 py-2.5">وضعیت هویت</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-hairline)]">
                      {(portfolio.probable_positions || []).length === 0 ? (
                        <tr>
                          <td colSpan={7} className="px-4 py-6 text-center text-[var(--text-secondary)]">
                            پوزیشن محتملی برای این سرمایه‌گذار ثبت نشده است.
                          </td>
                        </tr>
                      ) : (
                        portfolio.probable_positions.map((p) => (
                          <tr
                            key={`${p.symbol}-${p.id_scheme}-${p.shareholder_id}`}
                            onClick={() => navigate(`/stocks/${encodeURIComponent(p.symbol)}`)}
                            className="hover:bg-[var(--bg-hover)] cursor-pointer"
                          >
                            <td className="px-3 py-2.5 font-bold text-[var(--accent)]">{p.symbol}</td>
                            <td className="px-3 py-2.5 num">
                              {fmtDate(p.observation_date_jalali, dateMode)}
                            </td>
                            <td className="px-3 py-2.5 num">{fmtNum(p.shares)}</td>
                            <td className="px-3 py-2.5 num">
                              {fmtPct(p.ownership_percent_calculated)}
                            </td>
                            <td className="px-3 py-2.5 num">
                              {p.price ? fmtMoney(p.price, currency, false) : '—'}
                            </td>
                            <td className="px-3 py-2.5 num font-semibold">
                              {p.holding_value_rial !== null
                                ? fmtMoney(p.holding_value_rial, currency)
                                : 'بدون قیمت معتبر'}
                            </td>
                            <td className="px-3 py-2.5">
                              <IdentityStatusText status={p.identity_status} />
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </Surface>
            </>
          )}

          {/* Historical Symbols & Paginated Observation Ledger */}
          {portfolio.historical_summary && (
            <Surface className="portfolio-history-panel overflow-hidden">
              <SectionHeader
                title="تاریخچهٔ تمام نمادهای مشاهده‌شده و دفتر رویدادها"
                subtitle="اگر پس از آخرین مشاهدهٔ سهام‌دار، snapshot جدیدی از شرکت بدون نام او ثبت شود، وضعیت «خروج از فهرست عمده (فروش فرضی)» درج می‌شود؛ این فرض به معنای اثبات معامله نیست و ممکن است به زیر آستانهٔ افشا رسیده باشد."
              />

              <div className="grid grid-cols-2 md:grid-cols-4 divide-y md:divide-y-0 md:divide-x md:divide-x-reverse divide-[var(--border-hairline)] border-b border-[var(--border-hairline)]">
                <div className="p-3">
                  <div className="text-[11px] text-[var(--text-secondary)]">نمادهای تاریخی</div>
                  <div className="text-base font-bold num mt-0.5">
                    {toFa(portfolio.historical_summary.symbols_count)}
                  </div>
                </div>
                <div className="p-3">
                  <div className="text-[11px] text-[var(--text-secondary)]">کل مشاهدات</div>
                  <div className="text-base font-bold num mt-0.5">
                    {toFa(portfolio.historical_summary.observations_count)}
                  </div>
                </div>
                <div className="p-3">
                  <div className="text-[11px] text-[var(--text-secondary)]">تغییرات خالص</div>
                  <div className="text-base font-bold num mt-0.5">
                    {toFa(portfolio.historical_summary.change_events_count)}
                  </div>
                </div>
                <div className="p-3">
                  <div className="text-[11px] text-[var(--text-secondary)]">تعارض هویت</div>
                  <div className="text-base font-bold num mt-0.5">
                    {toFa(portfolio.historical_summary.identity_conflicts_count)}
                  </div>
                </div>
              </div>

              <div className="overflow-x-auto border-b border-[var(--border-hairline)]">
                <table className="w-full text-right text-xs">
                  <thead className="bg-[var(--bg-elevated)] border-b border-[var(--border-hairline)] text-[var(--text-secondary)]">
                    <tr>
                      <th className="px-3 py-2">نماد</th>
                      <th className="px-3 py-2">اولین مشاهده</th>
                      <th className="px-3 py-2">آخرین مشاهده</th>
                      <th className="px-3 py-2">آخرین تعداد سهام</th>
                      <th className="px-3 py-2">وضعیت خروج</th>
                      <th className="px-3 py-2">تعداد رکورد</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-hairline)]">
                    {(portfolio.historical_symbols || []).map((item) => {
                      const exit = historyExitLabel(item);
                      const active = historyInsCode === item.ins_code;
                      return (
                        <tr
                          key={item.ins_code}
                          onClick={() => {
                            setHistoryInsCode(item.ins_code);
                            setHistoryOffset(0);
                          }}
                          className={`cursor-pointer transition-colors ${
                            active ? 'bg-[var(--accent-soft)]' : 'hover:bg-[var(--bg-hover)]'
                          }`}
                        >
                          <td className="px-3 py-2.5 whitespace-nowrap">
                            <span className="font-bold text-[var(--accent)]">{item.symbol}</span>
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                navigate(`/stocks/${encodeURIComponent(item.symbol)}`);
                              }}
                              aria-label={`بازکردن صفحه نماد ${item.symbol}`}
                              className="mr-2 text-[var(--text-muted)] hover:text-[var(--text-primary)] inline-flex align-middle"
                            >
                              <ExternalLink className="w-3 h-3" />
                            </button>
                          </td>
                          <td className="px-3 py-2.5 num">
                            {fmtDate(item.first_observation_date_jalali, dateMode)}
                          </td>
                          <td className="px-3 py-2.5 num">
                            {fmtDate(item.last_observation_date_jalali, dateMode)}
                          </td>
                          <td className="px-3 py-2.5 num">
                            {item.last_observation_shares === null
                              ? 'افشا نشده'
                              : fmtNum(item.last_observation_shares)}
                          </td>
                          <td
                            className={`px-3 py-2.5 ${
                              exit.tone === 'up'
                                ? 'text-[var(--up)]'
                                : exit.tone === 'warn'
                                  ? 'text-[var(--warn)]'
                                  : 'text-[var(--text-secondary)]'
                            }`}
                          >
                            {exit.label}
                          </td>
                          <td className="px-3 py-2.5 num">{toFa(item.observations_count)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {/* Per-Symbol Ledger Rows */}
              {historyInsCode && (
                <div className="p-4 space-y-3">
                  <div className="flex items-center justify-between text-xs">
                    <h4 className="font-bold text-[var(--text-primary)]">
                      دفتر مشاهدات تاریخی نماد منتخب
                    </h4>
                    {historyData && (
                      <span className="text-[var(--text-secondary)] num">
                        مجموع رکوردها: {toFa(historyData.total)}
                      </span>
                    )}
                  </div>
                  {historyLoading ? (
                    <LoadingState label="در حال بارگذاری دفتر مشاهدات…" />
                  ) : !historyData || historyData.rows.length === 0 ? (
                    <p className="text-xs text-[var(--text-secondary)]">
                      رکوردی برای این نماد یافت نشد.
                    </p>
                  ) : (
                    <div className="overflow-x-auto border border-[var(--border-hairline)] rounded-md">
                      <table className="w-full text-right text-xs">
                        <thead className="bg-[var(--bg-elevated)] border-b border-[var(--border-hairline)] text-[var(--text-secondary)]">
                          <tr>
                            <th className="px-3 py-2">تاریخ</th>
                            <th className="px-3 py-2">نوع رویداد</th>
                            <th className="px-3 py-2">تعداد سهام</th>
                            <th className="px-3 py-2">تغییر سهام</th>
                            <th className="px-3 py-2">درصد مالکیت</th>
                            <th className="px-3 py-2">ارزش برآوردی</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[var(--border-hairline)]">
                          {historyData.rows.map((r, i) => (
                            <tr key={`${r.date}-${i}`}>
                              <td className="px-3 py-2 num">{fmtDate(r.date_jalali, dateMode)}</td>
                              <td className="px-3 py-2">
                                {CHANGE_TYPE_FA[r.change_type || ''] || r.change_type || '—'}
                              </td>
                              <td className="px-3 py-2 num">{fmtNum(r.shares)}</td>
                              <td
                                className={`px-3 py-2 num ${
                                  (r.shares_change || 0) > 0
                                    ? 'text-[var(--up)]'
                                    : (r.shares_change || 0) < 0
                                      ? 'text-[var(--down)]'
                                      : ''
                                }`}
                              >
                                {fmtNum(r.shares_change)}
                              </td>
                              <td className="px-3 py-2 num">
                                {fmtPct(r.ownership_percent_calculated)}
                              </td>
                              <td className="px-3 py-2 num">
                                {fmtMoney(r.estimated_holding_value_rial, currency)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </Surface>
          )}

          {/* Uncertain Candidates */}
          {portfolio.uncertain_candidates.length > 0 && (
            <Surface className="portfolio-uncertain-panel p-4 space-y-2 border-[var(--warn)]/40">
              <h3 className="text-xs font-bold text-[var(--warn)]">
                رکوردهای سهام‌داری غیرقطعی (محاسبه‌نشده در جمع کل)
              </h3>
              <div className="space-y-1.5 text-xs">
                {portfolio.uncertain_candidates.map((u, i) => (
                  <div
                    key={i}
                    className="p-2.5 rounded bg-[var(--bg-elevated)] flex items-center justify-between"
                  >
                    <button
                      type="button"
                      onClick={() => navigate(`/stocks/${encodeURIComponent(u.symbol)}`)}
                      className="font-bold text-[var(--accent)]"
                    >
                      {u.symbol} ({u.id_scheme}:{u.shareholder_id})
                    </button>
                    <span className="num">سهام: {fmtNum(u.shares)}</span>
                  </div>
                ))}
              </div>
            </Surface>
          )}

          {/* Identity Evidence Panel (Last panel per integrity design) */}
          {portfolio.identity_evidence && (
            <Surface className="portfolio-identity-panel p-4 space-y-2 text-xs">
              <h3 className="text-sm font-bold text-[var(--text-primary)]">
                شواهد و سطح اطمینان هویت
              </h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-[var(--text-secondary)]">
                <div>
                  وضعیت در رجیستری هویت:{' '}
                  <IdentityStatusText status={portfolio.identity_evidence.registry_identity_status} />
                </div>
                <div>
                  نوع سهام‌دار:{' '}
                  {portfolio.identity_evidence.shareholder_type === 'legal'
                    ? 'حقوقی'
                    : portfolio.identity_evidence.shareholder_type === 'individual'
                      ? 'حقیقی'
                      : '—'}
                </div>
                <div>
                  بازه فعالیت:{' '}
                  <span className="num">
                    {fmtDate(portfolio.identity_evidence.first_seen_date_jalali, dateMode)} تا{' '}
                    {fmtDate(portfolio.identity_evidence.last_seen_date_jalali, dateMode)}
                  </span>
                </div>
                <div>
                  رکوردهای پیوندخورده:{' '}
                  <span className="num font-bold">
                    {toFa(portfolio.identity_evidence.linked_records_count)}
                  </span>{' '}
                  (تأییدشده: {toFa(portfolio.identity_evidence.verified_links_count)}، استنتاجی:{' '}
                  {toFa(portfolio.identity_evidence.inferred_links_count)})
                </div>
              </div>
              <p className="text-[11px] text-[var(--text-muted)] leading-relaxed pt-1">
                شناسه‌های ادغام‌شده بر اساس قواعد منبع و تطابق دقیق عددی بوده و هرگز بر مبنای تشابه اسمی ترکیب نشده‌اند.
              </p>
            </Surface>
          )}
        </>
      )}
    </div>
  );
}
