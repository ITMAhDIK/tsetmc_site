import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Bell, Briefcase, ExternalLink, Lock, Plus, Trash2 } from 'lucide-react';
import { ApiRequestError } from '../../services/api/client';
import { workspaceApi } from '../../services/api/endpoints';
import { useApp } from '../../store/AppContext';
import type {
  PortfolioDetailResponse,
  WorkspaceAlertEvent,
  WorkspaceAlertRule,
  WorkspaceEntity,
  WorkspaceSummaryResponse,
} from '../../types/api';
import { fmtDateTime, fmtMoney, fmtNum, fmtPct, toFa } from '../../utils/formatters';
import {
  EmptyState,
  ErrorBanner,
  IdentityStatusText,
  LoadingState,
  SectionHeader,
  Surface,
} from '../../components/ui/Primitives';

const EVENT_TYPE_FA: Record<string, string> = {
  position_change_pct: 'تغییر درصد مالکیت',
  portfolio_value_change_pct: 'تغییر ارزش پرتفوی',
  new_position: 'ورود به نماد جدید',
};

const SCOPE_FA: Record<string, string> = {
  global: 'کل بازار / عمومی',
  watchlist: 'واچ‌لیست',
  entity: 'سرمایه‌گذار یا شرکت دنبال‌شده',
};

export function ProWorkspaceLocked({
  unavailable,
  onEnablePreview,
  showPreviewCta,
}: {
  unavailable: boolean;
  onEnablePreview: () => void;
  showPreviewCta: boolean;
}) {
  return (
    <Surface className="p-6 max-w-2xl mx-auto">
      <div className="flex items-start gap-3">
        <Lock className="w-5 h-5 text-[var(--warn)] shrink-0 mt-0.5" aria-hidden="true" />
        <div className="space-y-2.5">
          <h2 className="text-base font-bold text-[var(--text-primary)]">
            {unavailable
              ? 'سرویس فضای کاری شخصی (Pro Workspace) در دسترس نیست'
              : 'دسترسی به پورتفوی من نیازمند حساب کاربری و اشتراک ویژه است'}
          </h2>
          <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
            {unavailable
              ? 'اتصال به سرویس user_workspace برقرار نشد. از فعال بودن سرویس فضای کاری یا نشست معتبر اطمینان حاصل کنید.'
              : 'در این بخش می‌توانید سرمایه‌گذاران و نمادها را دنبال کنید، پرونده تحلیلی سرمایه‌گذاران را با تفکیک مالکیت تأییدشده و احتمالی بررسی کنید و قواعد هشدار بسازید.'}
          </p>
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <Link
              to="/account"
              className="px-3.5 py-2 text-xs font-bold rounded-md bg-[var(--accent)] text-white hover:opacity-90 whitespace-nowrap"
            >
              مدیریت حساب و اشتراک
            </Link>
            {showPreviewCta && (
              <button
                type="button"
                onClick={onEnablePreview}
                className="px-3.5 py-2 text-xs font-medium rounded-md border border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-primary)] hover:bg-[var(--bg-hover)] whitespace-nowrap"
              >
                مشاهده پیش‌نمایش تعاملی Pro
              </button>
            )}
          </div>
        </div>
      </div>
    </Surface>
  );
}

export default function ProWorkspacePage() {
  const {
    proEntitled,
    workspaceUnavailable,
    currency,
    dateMode,
    previewMode,
    enablePreviewMode,
    backendMissing,
    reportBackendMissing,
  } = useApp();

  const [tab, setTab] = useState<'overview' | 'entities' | 'alerts' | 'events'>('overview');
  const [summary, setSummary] = useState<WorkspaceSummaryResponse | null>(null);
  const [entities, setEntities] = useState<WorkspaceEntity[]>([]);
  const [rules, setRules] = useState<WorkspaceAlertRule[]>([]);
  const [events, setEvents] = useState<WorkspaceAlertEvent[]>([]);
  const [selectedEntityId, setSelectedEntityId] = useState<string | null>(null);
  const [dossier, setDossier] = useState<(PortfolioDetailResponse & { entity: WorkspaceEntity }) | null>(
    null,
  );
  const [dossierLoading, setDossierLoading] = useState(false);
  const [dossierError, setDossierError] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ msg: string; missing: boolean } | null>(null);

  // Alert creation state
  const [alertScope, setAlertScope] = useState<'entity' | 'global'>('entity');
  const [alertScopeId, setAlertScopeId] = useState<string>('');
  const [alertEventType, setAlertEventType] = useState<string>('position_change_pct');
  const [alertMinPct, setAlertMinPct] = useState<string>('0.5');
  const [creatingAlert, setCreatingAlert] = useState(false);
  const [alertNotice, setAlertNotice] = useState<string | null>(null);

  const loadWorkspace = useCallback(async () => {
    if (!proEntitled) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [sumRes, entRes, ruleRes, evRes] = await Promise.all([
        workspaceApi.summary(),
        workspaceApi.entities(),
        workspaceApi.alerts(),
        workspaceApi.alertEvents(50, 0),
      ]);
      setSummary(sumRes);
      setEntities(entRes.entities || []);
      setRules(ruleRes.rules || []);
      setEvents(evRes.events || []);
      if (!alertScopeId && entRes.entities?.length) {
        setAlertScopeId(entRes.entities[0].id);
      }
      reportBackendMissing(false);
    } catch (err) {
      if (err instanceof ApiRequestError) {
        if (err.isBackendMissing) reportBackendMissing(true);
        setError({ msg: err.message, missing: err.isBackendMissing });
      } else {
        setError({ msg: 'خطا در بارگذاری فضای کاری Pro', missing: false });
      }
    } finally {
      setLoading(false);
    }
  }, [proEntitled, reportBackendMissing, alertScopeId]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace, previewMode]);

  const loadDossier = async (entity: WorkspaceEntity) => {
    setSelectedEntityId(entity.id);
    setDossier(null);
    setDossierError(null);
    if (entity.entity_type === 'company') {
      setDossierError('پرونده تجمیعی سرمایه‌گذاری برای شرکت‌های دنبال‌شده هنوز در سرور پیاده‌سازی نشده است (HTTP 501). برای مشاهده جزئیات نماد به صفحه نماد مراجعه کنید.');
      return;
    }
    setDossierLoading(true);
    try {
      const res = await workspaceApi.entityDossier(entity.id);
      setDossier(res);
    } catch (err) {
      if (err instanceof ApiRequestError && err.status === 501) {
        setDossierError('این پرونده هنوز در سرور پیاده‌سازی نشده است (HTTP 501).');
      } else {
        setDossierError(err instanceof Error ? err.message : 'دریافت پرونده ناموفق بود.');
      }
    } finally {
      setDossierLoading(false);
    }
  };

  const handleUnfollow = async (entityId: string) => {
    try {
      await workspaceApi.unfollowEntity(entityId);
      if (selectedEntityId === entityId) {
        setSelectedEntityId(null);
        setDossier(null);
      }
      await loadWorkspace();
    } catch (err) {
      setAlertNotice(err instanceof Error ? err.message : 'حذف موجودیت ناموفق بود.');
    }
  };

  const handleCreateAlert = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreatingAlert(true);
    setAlertNotice(null);
    try {
      await workspaceApi.createAlert({
        scope: alertScope,
        scope_id: alertScope === 'entity' ? alertScopeId || null : null,
        event_type: alertEventType,
        threshold: { min_pct_delta: Number(alertMinPct || 0.5) },
        cooldown_seconds: 86400,
        channels: ['in_app'],
      });
      await loadWorkspace();
      setAlertNotice('قاعده هشدار با موفقیت ثبت شد. ارزیابی هشدارها توسط پردازشگر پس‌زمینه سرور انجام می‌شود.');
    } catch (err) {
      setAlertNotice(err instanceof Error ? err.message : 'ثبت قاعده هشدار ناموفق بود.');
    } finally {
      setCreatingAlert(false);
    }
  };

  if (!proEntitled) {
    return (
      <ProWorkspaceLocked
        unavailable={workspaceUnavailable}
        onEnablePreview={enablePreviewMode}
        showPreviewCta={backendMissing || !previewMode}
      />
    );
  }

  const investors = entities.filter((e) => e.entity_type === 'investor');
  const companies = entities.filter((e) => e.entity_type === 'company');

  return (
    <div className="space-y-4">
      {error && (
        <ErrorBanner
          error={error.msg}
          isBackendMissing={error.missing}
          onRetry={() => void loadWorkspace()}
        />
      )}

      {/* Navigation Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-hairline)] pb-3">
        <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="بخش‌های پورتفوی من">
          {(
            [
              ['overview', 'نمای کلی'],
              ['entities', `دنبال‌شده‌ها (${toFa(entities.length)})`],
              ['alerts', `قواعد هشدار (${toFa(rules.length)})`],
              ['events', `رویدادهای هشدار (${toFa(events.length)})`],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={tab === key}
              onClick={() => setTab(key)}
              className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap ${
                tab === key
                  ? 'bg-[var(--accent)] text-white font-bold'
                  : 'bg-[var(--bg-surface)] border border-[var(--border-hairline)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <Link
          to="/watchlist-pro"
          className="text-xs font-medium text-[var(--accent)] hover:underline whitespace-nowrap"
        >
          مدیریت واچ‌لیست‌های حرفه‌ای
        </Link>
      </div>

      {loading ? (
        <Surface>
          <LoadingState />
        </Surface>
      ) : (
        <>
          {tab === 'overview' && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                <Surface className="p-4">
                  <div className="text-xs text-[var(--text-secondary)]">واچ‌لیست‌های فعال</div>
                  <div className="text-xl font-bold mt-1 num">{fmtNum(summary?.watchlists)}</div>
                </Surface>
                <Surface className="p-4">
                  <div className="text-xs text-[var(--text-secondary)]">نمادهای واچ‌لیست</div>
                  <div className="text-xl font-bold mt-1 num">{fmtNum(summary?.watchlist_symbols)}</div>
                </Surface>
                <Surface className="p-4">
                  <div className="text-xs text-[var(--text-secondary)]">سرمایه‌گذاران دنبال‌شده</div>
                  <div className="text-xl font-bold mt-1 num">
                    {fmtNum(summary?.followed_entities?.investor)}
                  </div>
                </Surface>
                <Surface className="p-4">
                  <div className="text-xs text-[var(--text-secondary)]">شرکت‌های دنبال‌شده</div>
                  <div className="text-xl font-bold mt-1 num">
                    {fmtNum(summary?.followed_entities?.company)}
                  </div>
                </Surface>
              </div>

              <Surface className="p-4 text-xs text-[var(--text-secondary)] leading-relaxed">
                <strong className="text-[var(--text-primary)] ml-1">توضیح معنایی:</strong>
                ارزش‌های محاسبه‌شده در پرونده سرمایه‌گذاران صرفاً بر اساس موقعیت‌های سهام عمده افشاشده در کدال/بورس و آخرین قیمت مرجع است و بیانگر ارزش خالص دارایی (NAV) یا کل پرتفوی پنهان نیست. به دلیل احتمال هم‌پوشانی و عدم تجمیع مستقیم، ارزش موقعیت‌های سرمایه‌گذاران دنبال‌شده با هم جمع زده نمی‌شود.
              </Surface>

              <Surface>
                <SectionHeader
                  title="سرمایه‌گذاران دنبال‌شده و دسترسی سریع به پرونده"
                  actions={
                    <button
                      type="button"
                      onClick={() => setTab('entities')}
                      className="text-xs text-[var(--accent)] hover:underline"
                    >
                      مشاهده همه
                    </button>
                  }
                />
                {investors.length === 0 ? (
                  <EmptyState
                    title="هنوز سرمایه‌گذاری دنبال نکرده‌اید"
                    hint="از صفحه نماد یا تحلیل سهام‌داران، با زدن دکمه ستاره سهام‌داران موردنظر را اضافه کنید."
                  />
                ) : (
                  <div className="divide-y divide-[var(--border-hairline)]">
                    {investors.map((ent) => (
                      <div
                        key={ent.id}
                        className="px-4 py-3 flex flex-wrap items-center justify-between gap-3 hover:bg-[var(--bg-hover)]"
                      >
                        <div>
                          <div className="text-xs font-bold text-[var(--text-primary)]">
                            {ent.display_snapshot}
                          </div>
                          <div className="text-[11px] text-[var(--text-muted)] num mt-0.5">
                            {ent.stable_entity_key}
                          </div>
                        </div>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => {
                              setTab('entities');
                              void loadDossier(ent);
                            }}
                            className="px-3 py-1.5 text-xs font-bold rounded bg-[var(--accent-soft)] text-[var(--accent)] hover:opacity-90"
                          >
                            پرونده تحلیلی
                          </button>
                          <Link
                            to={`/portfolio?investor=${encodeURIComponent(`${ent.id_scheme}:${ent.shareholder_id}`)}`}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs rounded border border-[var(--border-hairline)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                          >
                            <span>پرتفوی کامل</span>
                            <ExternalLink className="w-3 h-3" aria-hidden="true" />
                          </Link>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Surface>
            </div>
          )}

          {tab === 'entities' && (
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
              <Surface className="lg:col-span-5">
                <SectionHeader
                  title="فهرست موجودیت‌های دنبال‌شده"
                  subtitle="شناسه پایدار backend بدون ادغام بر اساس نام نمایشی"
                />
                {entities.length === 0 ? (
                  <EmptyState title="موردی ثبت نشده است" />
                ) : (
                  <div className="divide-y divide-[var(--border-hairline)]">
                    {[...investors, ...companies].map((ent) => {
                      const active = selectedEntityId === ent.id;
                      return (
                        <div
                          key={ent.id}
                          className={`p-3.5 flex items-start justify-between gap-2 transition-colors ${
                            active ? 'bg-[var(--accent-soft)]' : 'hover:bg-[var(--bg-hover)]'
                          }`}
                        >
                          <button
                            type="button"
                            onClick={() => void loadDossier(ent)}
                            className="text-right flex-1 min-w-0"
                          >
                            <div className="flex items-center gap-2">
                              <Briefcase className="w-3.5 h-3.5 text-[var(--accent)] shrink-0" aria-hidden="true" />
                              <span className="text-xs font-bold text-[var(--text-primary)] truncate">
                                {ent.display_snapshot}
                              </span>
                            </div>
                            <div className="text-[11px] text-[var(--text-secondary)] mt-1">
                              نوع: {ent.entity_type === 'investor' ? 'سرمایه‌گذار' : 'شرکت'} ·{' '}
                              <span className="num">{ent.stable_entity_key}</span>
                            </div>
                            {ent.note && (
                              <p className="text-[11px] text-[var(--text-muted)] mt-1 line-clamp-2">
                                {ent.note}
                              </p>
                            )}
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleUnfollow(ent.id)}
                            aria-label={`لغو دنبال‌کردن ${ent.display_snapshot}`}
                            className="p-1.5 rounded text-[var(--text-muted)] hover:text-[var(--down)]"
                          >
                            <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                          </button>
                        </div>
                      );
                    })}
                  </div>
                )}
              </Surface>

              <Surface className="lg:col-span-7">
                <SectionHeader title="پرونده تحلیلی موجودیت (Entity Dossier)" />
                <div className="p-4">
                  {dossierLoading ? (
                    <LoadingState />
                  ) : dossierError ? (
                    <div className="rounded-md border border-[var(--warn)]/40 bg-[var(--warn-soft)] p-3 text-xs text-[var(--text-primary)] leading-relaxed">
                      {dossierError}
                    </div>
                  ) : !dossier ? (
                    <EmptyState
                      title="موجودیتی انتخاب نشده است"
                      hint="برای مشاهده موقعیت‌های تأییدشده، احتمالی و وضعیت هویت، یک سرمایه‌گذار را از ستون کناری انتخاب کنید."
                    />
                  ) : (
                    <div className="space-y-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <h3 className="text-sm font-bold text-[var(--text-primary)]">
                            {dossier.investor.canonical_name}
                          </h3>
                          <div className="mt-1">
                            <IdentityStatusText status={dossier.investor.verification_status} />
                          </div>
                        </div>
                        <Link
                          to={`/portfolio?investor=${encodeURIComponent(dossier.investor.id)}`}
                          className="text-xs font-medium text-[var(--accent)] hover:underline"
                        >
                          گشودن در ماژول پرتفوی
                        </Link>
                      </div>

                      <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                        <div className="p-3 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]">
                          <div className="text-[11px] text-[var(--text-secondary)]">ارزش تأییدشده</div>
                          <div className="text-sm font-bold mt-1 num">
                            {fmtMoney(dossier.summary.confirmed_combined_value_rial, currency, true)}
                          </div>
                        </div>
                        <div className="p-3 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]">
                          <div className="text-[11px] text-[var(--text-secondary)]">ارزش احتمالی (استنتاجی)</div>
                          <div className="text-sm font-bold mt-1 num">
                            {fmtMoney(dossier.summary.probable_combined_value_rial, currency, true)}
                          </div>
                        </div>
                        <div className="p-3 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]">
                          <div className="text-[11px] text-[var(--text-secondary)]">شرکت‌های تأییدشده / احتمالی</div>
                          <div className="text-sm font-bold mt-1 num">
                            {fmtNum(dossier.summary.confirmed_companies_count)} /{' '}
                            {fmtNum(dossier.summary.probable_companies_count)}
                          </div>
                        </div>
                      </div>

                      <div className="overflow-x-auto border border-[var(--border-hairline)] rounded-md">
                        <table className="w-full text-xs">
                          <thead>
                            <tr className="border-b border-[var(--border-hairline)] text-[var(--text-secondary)] text-right bg-[var(--bg-elevated)]">
                              <th className="px-3 py-2 font-semibold">نماد</th>
                              <th className="px-3 py-2 font-semibold">سهام</th>
                              <th className="px-3 py-2 font-semibold">درصد مالکیت</th>
                              <th className="px-3 py-2 font-semibold">ارزش تخمینی</th>
                              <th className="px-3 py-2 font-semibold">احراز</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-[var(--border-hairline)]">
                            {[...dossier.confirmed_positions, ...dossier.probable_positions].map((pos, idx) => (
                              <tr key={`${pos.symbol}-${pos.shareholder_id}-${idx}`}>
                                <td className="px-3 py-2 font-bold">
                                  <Link
                                    to={`/stocks/${encodeURIComponent(pos.symbol)}`}
                                    className="text-[var(--accent)] hover:underline"
                                  >
                                    {pos.symbol}
                                  </Link>
                                </td>
                                <td className="px-3 py-2 num">{fmtNum(pos.shares)}</td>
                                <td className="px-3 py-2 num">{fmtPct(pos.ownership_percent_calculated)}</td>
                                <td className="px-3 py-2 num">
                                  {fmtMoney(pos.holding_value_rial, currency, true)}
                                </td>
                                <td className="px-3 py-2">
                                  <IdentityStatusText status={pos.identity_status} />
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </div>
              </Surface>
            </div>
          )}

          {tab === 'alerts' && (
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
              <Surface className="lg:col-span-5">
                <SectionHeader
                  title="تعریف قاعده هشدار جدید"
                  subtitle="ثبت قاعده در پایگاه workspace؛ زمان‌بندی بررسی بر عهده سرور است."
                />
                <form onSubmit={handleCreateAlert} className="p-4 space-y-3">
                  <div>
                    <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1">
                      محدوده پایش
                    </label>
                    <select
                      value={alertScope}
                      onChange={(e) => setAlertScope(e.target.value as 'entity' | 'global')}
                      className="w-full px-3 py-2 text-xs rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                    >
                      <option value="entity">موجودیت دنبال‌شده</option>
                      <option value="global">سراسر بازار</option>
                    </select>
                  </div>

                  {alertScope === 'entity' && (
                    <div>
                      <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1">
                        موجودیت هدف
                      </label>
                      <select
                        value={alertScopeId}
                        onChange={(e) => setAlertScopeId(e.target.value)}
                        className="w-full px-3 py-2 text-xs rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                      >
                        {entities.length === 0 ? (
                          <option value="">ابتدا سرمایه‌گذار یا نمادی را دنبال کنید</option>
                        ) : (
                          entities.map((ent) => (
                            <option key={ent.id} value={ent.id}>
                              {ent.display_snapshot}
                            </option>
                          ))
                        )}
                      </select>
                    </div>
                  )}

                  <div>
                    <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1">
                      نوع رویداد
                    </label>
                    <select
                      value={alertEventType}
                      onChange={(e) => setAlertEventType(e.target.value)}
                      className="w-full px-3 py-2 text-xs rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                    >
                      <option value="position_change_pct">تغییر درصد مالکیت</option>
                      <option value="portfolio_value_change_pct">تغییر درصد ارزش پرتفوی</option>
                      <option value="new_position">ورود به موقعیت سهام عمده جدید</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1">
                      آستانه تغییر (درصد)
                    </label>
                    <input
                      type="number"
                      step="0.1"
                      value={alertMinPct}
                      onChange={(e) => setAlertMinPct(e.target.value)}
                      className="w-full px-3 py-2 text-xs rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-primary)] num"
                    />
                  </div>

                  <button
                    type="submit"
                    disabled={creatingAlert || (alertScope === 'entity' && !alertScopeId)}
                    className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 text-xs font-bold rounded-md bg-[var(--accent)] text-white hover:opacity-90 disabled:opacity-40"
                  >
                    <Plus className="w-3.5 h-3.5" aria-hidden="true" />
                    <span>ثبت قاعده هشدار</span>
                  </button>

                  {alertNotice && (
                    <p className="text-xs text-[var(--text-secondary)] leading-relaxed pt-1">
                      {alertNotice}
                    </p>
                  )}
                </form>
              </Surface>

              <Surface className="lg:col-span-7">
                <SectionHeader
                  title="قواعد فعال ثبت‌شده"
                  subtitle="ویرایش و حذف تکی قواعد در نسخه فعلی API بک‌اند پیاده‌سازی نشده است."
                />
                {rules.length === 0 ? (
                  <EmptyState title="قاعده‌ای تعریف نشده است" />
                ) : (
                  <div className="divide-y divide-[var(--border-hairline)]">
                    {rules.map((r) => (
                      <div key={r.id} className="p-4 flex flex-wrap items-center justify-between gap-2 text-xs">
                        <div className="space-y-1">
                          <div className="font-bold text-[var(--text-primary)] flex items-center gap-2">
                            <Bell className="w-3.5 h-3.5 text-[var(--accent)]" aria-hidden="true" />
                            <span>{EVENT_TYPE_FA[r.event_type] || r.event_type}</span>
                          </div>
                          <div className="text-[var(--text-secondary)]">
                            محدوده: {SCOPE_FA[r.scope] || r.scope} · کانال: داخلی (In-App)
                          </div>
                        </div>
                        <div className="text-left">
                          <div className={r.is_enabled ? 'text-[var(--up)] font-medium' : 'text-[var(--text-muted)]'}>
                            {r.is_enabled ? 'فعال' : 'غیرفعال'}
                          </div>
                          <div className="text-[11px] text-[var(--text-muted)] num">
                            {fmtDateTime(r.created_at, dateMode)}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Surface>
            </div>
          )}

          {tab === 'events' && (
            <Surface>
              <SectionHeader
                title="رویدادهای رخ‌داده هشدار"
                subtitle="خروجی ثبت‌شده توسط سرویس ارزیاب هشدارها در بک‌اند"
              />
              {events.length === 0 ? (
                <EmptyState title="رویدادی ثبت نشده است" />
              ) : (
                <div className="divide-y divide-[var(--border-hairline)]">
                  {events.map((ev) => (
                    <div key={ev.id} className="p-4 flex flex-wrap items-center justify-between gap-2 text-xs">
                      <div className="space-y-1">
                        <div className="font-bold text-[var(--text-primary)]">
                          {ev.payload?.title || ev.event_key}
                        </div>
                        {ev.source_event_ref && (
                          <div className="text-[var(--text-secondary)]">{ev.source_event_ref}</div>
                        )}
                      </div>
                      <div className="text-[11px] text-[var(--text-muted)] num">
                        {fmtDateTime(ev.observed_at, dateMode)}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Surface>
          )}
        </>
      )}
    </div>
  );
}
