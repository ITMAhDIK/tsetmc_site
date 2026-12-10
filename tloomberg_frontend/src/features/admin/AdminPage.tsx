import { useCallback, useEffect, useState } from 'react';
import { Database, FileWarning, Lock, Play, RefreshCw, ShieldCheck } from 'lucide-react';
import { ApiRequestError } from '../../services/api/client';
import { adminApi } from '../../services/api/endpoints';
import { useApp } from '../../store/AppContext';
import type {
  AdminErrorRow,
  AdminIdentityQueueRow,
  AdminManifestRow,
  AdminOverviewResponse,
} from '../../types/api';
import { fmtDateTime, fmtNum, toFa } from '../../utils/formatters';
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
  SectionHeader,
  Surface,
} from '../../components/ui/Primitives';

const MANIFEST_STATUS_FA: Record<string, string> = {
  completed: 'تکمیل‌شده',
  failed: 'ناموفق / ناقص',
  pending: 'در صف',
  processing: 'در حال پردازش',
};

export default function AdminPage() {
  const { dateMode, previewMode, reportBackendMissing } = useApp();
  const [overview, setOverview] = useState<AdminOverviewResponse | null>(null);
  const [manifests, setManifests] = useState<AdminManifestRow[]>([]);
  const [errors, setErrors] = useState<AdminErrorRow[]>([]);
  const [queue, setQueue] = useState<AdminIdentityQueueRow[]>([]);

  const [statusFilter, setStatusFilter] = useState<string>('ALL');
  const [manifestQuery, setManifestQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [accessDenied, setAccessDenied] = useState<string | null>(null);
  const [error, setError] = useState<{ msg: string; missing: boolean } | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    setAccessDenied(null);
    try {
      const [ov, man, errRes, qRes] = await Promise.all([
        adminApi.overview(),
        adminApi.manifests({ status: statusFilter, q: manifestQuery, limit: 50 }),
        adminApi.errors(30),
        adminApi.identityQueue(30),
      ]);
      setOverview(ov);
      setManifests(man.rows || []);
      setErrors(errRes.errors || []);
      setQueue(qRes.queue || []);
      reportBackendMissing(false);
    } catch (err) {
      if (err instanceof ApiRequestError) {
        if (err.status === 401 || err.status === 403 || err.status === 404) {
          setAccessDenied(
            err.status === 404
              ? 'مسیرهای مدیریتی در حالت فقط‌خواندنی عمومی غیرفعال هستند (HTTP 404).'
              : 'دسترسی به کنسول مدیریت نیازمند احراز هویت ادمین در سرور است.',
          );
        } else {
          if (err.isBackendMissing) reportBackendMissing(true);
          setError({ msg: err.message, missing: err.isBackendMissing });
        }
      } else {
        setError({ msg: 'خطا در دریافت وضعیت سامانه', missing: false });
      }
    } finally {
      setLoading(false);
    }
  }, [statusFilter, manifestQuery, reportBackendMissing]);

  useEffect(() => {
    void loadAll();
  }, [loadAll, previewMode]);

  if (accessDenied) {
    return (
      <Surface className="p-6 max-w-2xl mx-auto">
        <div className="flex items-start gap-3">
          <Lock className="w-5 h-5 text-[var(--warn)] shrink-0 mt-0.5" aria-hidden="true" />
          <div className="space-y-2">
            <h2 className="text-sm font-bold text-[var(--text-primary)]">دسترسی مدیریتی محدود شده است</h2>
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{accessDenied}</p>
          </div>
        </div>
      </Surface>
    );
  }

  return (
    <div className="space-y-4">
      {error && (
        <ErrorBanner
          error={error.msg}
          isBackendMissing={error.missing}
          onRetry={() => void loadAll()}
        />
      )}

      {/* Operations Header & Explicit 501 Guard */}
      <Surface className="p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="text-xs font-bold text-[var(--text-primary)]">
            کنسول پایش استخراج داده و کیفیت تطبیق هویت
          </div>
          <p className="text-xs text-[var(--text-secondary)]">
            عملیات نوشتاری (شروع ایمپورت و تأیید دستی هویت) در سرور هنوز پیاده‌سازی نشده‌اند (HTTP 501) و به صورت عمدی غیرفعال نگه داشته شده‌اند.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled
            aria-disabled="true"
            title="HTTP 501 Not Implemented — فعال‌سازی نیازمند خط لوله استخراج سرور است"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-muted)] cursor-not-allowed whitespace-nowrap"
          >
            <Play className="w-3.5 h-3.5" aria-hidden="true" />
            <span>شروع ایمپورت (غیرفعال — ۵۰۱)</span>
          </button>
          <button
            type="button"
            onClick={() => void loadAll()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-bold rounded-md bg-[var(--accent)] text-white hover:opacity-90 whitespace-nowrap"
          >
            <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
            <span>بروزرسانی آمار</span>
          </button>
        </div>
      </Surface>

      {loading ? (
        <Surface>
          <LoadingState />
        </Surface>
      ) : (
        <>
          {overview && (
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              <Surface className="p-4">
                <div className="text-xs text-[var(--text-secondary)]">سلامت پایگاه SQLite</div>
                <div className="text-base font-bold mt-1 flex items-center gap-1.5">
                  <Database className="w-4 h-4 text-[var(--up)]" aria-hidden="true" />
                  <span className={overview.sqlite_health.healthy ? 'text-[var(--up)]' : 'text-[var(--down)]'}>
                    {overview.sqlite_health.healthy ? 'سالم' : 'نیازمند بررسی'}
                  </span>
                </div>
                <div className="text-[11px] text-[var(--text-muted)] mt-1 num">
                  {fmtNum(overview.sqlite_health.unique_symbols)} نماد یکتا
                </div>
              </Surface>

              <Surface className="p-4">
                <div className="text-xs text-[var(--text-secondary)]">کل رکوردهای سهام‌داری</div>
                <div className="text-base font-bold mt-1 num">
                  {fmtNum(overview.sqlite_health.holdings_records)}
                </div>
              </Surface>

              <Surface className="p-4">
                <div className="text-xs text-[var(--text-secondary)]">فایل‌های تکمیل‌شده / خطا</div>
                <div className="text-base font-bold mt-1 num">
                  {fmtNum(overview.manifests_by_status.completed)} /{' '}
                  <span className="text-[var(--down)]">{fmtNum(overview.manifests_by_status.failed)}</span>
                </div>
              </Surface>

              <Surface className="p-4">
                <div className="text-xs text-[var(--text-secondary)]">آخرین استخراج موفق</div>
                <div className="text-xs font-bold mt-2 num">
                  {fmtDateTime(overview.totals.last_successful_ingestion, dateMode)}
                </div>
              </Surface>
            </div>
          )}

          {/* Manifests */}
          <Surface>
            <SectionHeader
              title="فهرست فایل‌های پردازش‌شده (Manifests)"
              actions={
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    value={manifestQuery}
                    onChange={(e) => setManifestQuery(e.target.value)}
                    placeholder="جستجوی نماد یا نام فایل…"
                    className="px-2.5 py-1.5 text-xs rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                  />
                  <select
                    value={statusFilter}
                    onChange={(e) => setStatusFilter(e.target.value)}
                    className="px-2.5 py-1.5 text-xs rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                  >
                    <option value="ALL">همه وضعیت‌ها</option>
                    <option value="completed">تکمیل‌شده</option>
                    <option value="failed">ناموفق</option>
                    <option value="pending">در صف</option>
                  </select>
                </div>
              }
            />
            {manifests.length === 0 ? (
              <EmptyState title="فایلی مطابق فیلتر یافت نشد" />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-[var(--border-hairline)] text-[var(--text-secondary)] text-right">
                      <th className="px-3 py-2.5 font-semibold">فایل</th>
                      <th className="px-3 py-2.5 font-semibold">نماد</th>
                      <th className="px-3 py-2.5 font-semibold">تعداد ردیف</th>
                      <th className="px-3 py-2.5 font-semibold">مرحله</th>
                      <th className="px-3 py-2.5 font-semibold">وضعیت</th>
                      <th className="px-3 py-2.5 font-semibold">پیام خطا</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-hairline)]">
                    {manifests.map((m, idx) => (
                      <tr key={`${m.file_name}-${idx}`} className="hover:bg-[var(--bg-hover)]">
                        <td className="px-3 py-2.5 font-mono text-[11px] text-[var(--text-primary)]" dir="ltr">
                          {m.file_name}
                        </td>
                        <td className="px-3 py-2.5 font-bold">{m.symbol || '—'}</td>
                        <td className="px-3 py-2.5 num">{fmtNum(m.holdings_rows)}</td>
                        <td className="px-3 py-2.5 text-[var(--text-secondary)]">{m.last_stage}</td>
                        <td
                          className={`px-3 py-2.5 font-medium ${
                            m.status === 'failed'
                              ? 'text-[var(--down)]'
                              : m.status === 'completed'
                                ? 'text-[var(--up)]'
                                : 'text-[var(--warn)]'
                          }`}
                        >
                          {MANIFEST_STATUS_FA[m.status] || m.status}
                        </td>
                        <td className="px-3 py-2.5 text-[var(--text-secondary)] max-w-md truncate">
                          {m.last_error || '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Surface>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Errors */}
            <Surface>
              <SectionHeader title={`هشدارها و خطاهای ردیفی (${toFa(errors.length)})`} />
              {errors.length === 0 ? (
                <EmptyState title="خطایی ثبت نشده است" />
              ) : (
                <div className="divide-y divide-[var(--border-hairline)]">
                  {errors.map((e) => (
                    <div key={e.id} className="p-3.5 space-y-1 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-1.5 font-bold text-[var(--text-primary)]">
                          <FileWarning className="w-3.5 h-3.5 text-[var(--warn)]" aria-hidden="true" />
                          <span>{e.file_name || 'فایل نامشخص'}</span>
                        </span>
                        <span className="text-[11px] text-[var(--text-muted)] num">
                          ردیف {fmtNum(e.row_number)}
                        </span>
                      </div>
                      <p className="text-[var(--text-secondary)] leading-relaxed">{e.error_message}</p>
                    </div>
                  ))}
                </div>
              )}
            </Surface>

            {/* Identity Queue */}
            <Surface>
              <SectionHeader
                title={`صف بازبینی هویت سهام‌داران (${toFa(queue.length)})`}
                subtitle="تأیید یا رد پیوند هویتی نیازمند فعال‌سازی سرویس HTTP 501 است"
              />
              {queue.length === 0 ? (
                <EmptyState title="موردی در صف بازبینی نیست" />
              ) : (
                <div className="divide-y divide-[var(--border-hairline)]">
                  {queue.map((q, idx) => (
                    <div key={q.id ?? idx} className="p-3.5 space-y-2 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-[var(--text-primary)]">
                          {q.observed_name || q.symbol || q.ins_code}
                        </span>
                        <span className="text-[11px] text-[var(--warn)] font-medium">
                          {q.status === 'review' ? 'نیازمند بازبینی' : q.status}
                        </span>
                      </div>
                      <div className="text-[11px] text-[var(--text-secondary)] num" dir="ltr">
                        {q.scheme_a}:{q.id_a} ⇄ {q.scheme_b}:{q.id_b}
                      </div>
                      {q.evidence && (
                        <p className="text-[var(--text-secondary)] leading-relaxed">{q.evidence}</p>
                      )}
                      <div>
                        <button
                          type="button"
                          disabled
                          aria-disabled="true"
                          title="HTTP 501 Not Implemented"
                          className="inline-flex items-center gap-1 px-2.5 py-1 text-[11px] rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-muted)] cursor-not-allowed"
                        >
                          <ShieldCheck className="w-3 h-3" aria-hidden="true" />
                          <span>تأیید هویت (غیرفعال — ۵۰۱)</span>
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Surface>
          </div>
        </>
      )}
    </div>
  );
}
