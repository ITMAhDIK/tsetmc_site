import { useState } from 'react';
import { Download, Play, Plus, Trash2 } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { EmptyState, ErrorBanner, SkeletonRows, Surface } from '../../components/ui/Primitives';
import { screenerApi } from '../../services/api/endpoints';
import type { ScreenerCondition, ScreenerRow } from '../../types/api';
import { fmtNum, fmtPct } from '../../utils/formatters';
import { SCREENER_ENUMS, SCREENER_FIELDS } from '../../utils/ownership';

const PRESETS: Array<{ label: string; logic: 'AND' | 'OR'; conds: ScreenerCondition[] }> = [
  {
    label: 'مالکان بالای ۵٪',
    logic: 'AND',
    conds: [{ field: 'ownership_percent_calculated', op: '>=', value: 5 }],
  },
  {
    label: 'ورود جدید حقوقی',
    logic: 'AND',
    conds: [
      { field: 'shareholder_type', op: '=', value: 'legal' },
      { field: 'change_type', op: '=', value: 'new' },
    ],
  },
  {
    label: 'فرابورس · تمرکز بالای ۵۰٪',
    logic: 'AND',
    conds: [
      { field: 'market', op: '=', value: 'IFB' },
      { field: 'disclosed_ownership_percent_sum', op: '>=', value: 50 },
    ],
  },
];

export function AdvancedScreenerPanel() {
  const navigate = useNavigate();
  const [logic, setLogic] = useState<'AND' | 'OR'>('AND');
  const [conds, setConds] = useState<ScreenerCondition[]>([
    { field: 'ownership_percent_calculated', op: '>=', value: 5 },
  ]);
  const [sortBy, setSortBy] = useState('ownership_percent_calculated');
  const [results, setResults] = useState<ScreenerRow[]>([]);
  const [hasQueried, setHasQueried] = useState(false);
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState('');

  const runQuery = async () => {
    setLoading(true);
    setError('');
    try {
      const res = await screenerApi.query({
        logic,
        conditions: conds,
        sort_by: sortBy,
        sort_dir: 'DESC',
      });
      setResults(res.rows || []);
      setHasQueried(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'اجرای فیلتر پیشرفته ناموفق بود.');
    } finally {
      setLoading(false);
    }
  };

  const exportXlsx = async () => {
    setExporting(true);
    setError('');
    try {
      const blob = await screenerApi.exportXlsx({
        logic,
        conditions: conds,
        sort_by: sortBy,
        sort_dir: 'DESC',
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'tloomberg_shareholder_screener.xlsx';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1500);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'ساخت فایل اکسل ناموفق بود.');
    } finally {
      setExporting(false);
    }
  };

  const updateCondition = (index: number, patch: Partial<ScreenerCondition>) => {
    setConds((prev) => prev.map((c, i) => (i === index ? { ...c, ...patch } : c)));
  };

  return (
    <div className="space-y-4">
      <Surface className="p-4 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-bold text-[var(--text-primary)]">
              فیلترساز پیشرفتهٔ بازار و سهام‌داران
            </h2>
            <p className="text-xs text-[var(--text-secondary)] mt-1">
              تنها فیلدها و عملگرهای پشتیبانی‌شده توسط سرویس Screener نمایش داده می‌شوند. نتایج به صفحهٔ نماد متصل هستند.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              value={logic}
              onChange={(e) => setLogic(e.target.value as 'AND' | 'OR')}
              aria-label="منطق ترکیب شرط‌ها"
              className="px-2.5 py-1.5 text-xs font-bold rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
            >
              <option value="AND">AND (همهٔ شرط‌ها)</option>
              <option value="OR">OR (حداقل یک شرط)</option>
            </select>

            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
              aria-label="ستون مرتب‌سازی نتایج"
              className="px-2.5 py-1.5 text-xs rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
            >
              <option value="ownership_percent_calculated">مرتب‌سازی: درصد مالکیت</option>
              <option value="shares_change">مرتب‌سازی: تغییر سهام</option>
              <option value="disclosed_ownership_percent_sum">مرتب‌سازی: تمرکز مالکیت</option>
            </select>

            <button
              type="button"
              onClick={() =>
                setConds((prev) => [
                  ...prev,
                  { field: 'shareholder_type', op: '=', value: 'legal' },
                ])
              }
              className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)] whitespace-nowrap"
            >
              <Plus className="w-3.5 h-3.5" aria-hidden="true" />
              <span>افزودن شرط</span>
            </button>

            <button
              type="button"
              onClick={() => void runQuery()}
              disabled={loading || conds.length === 0}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-bold rounded-md bg-[var(--accent)] text-white hover:opacity-90 disabled:opacity-50 whitespace-nowrap"
            >
              <Play className="w-3.5 h-3.5" aria-hidden="true" />
              <span>{loading ? 'در حال اجرا…' : 'اجرای فیلتر'}</span>
            </button>

            <button
              type="button"
              onClick={() => void exportXlsx()}
              disabled={exporting || loading || conds.length === 0}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border border-[var(--up)]/40 bg-[var(--up-soft)] text-[var(--up)] hover:opacity-90 disabled:opacity-50 whitespace-nowrap"
            >
              <Download className="w-3.5 h-3.5" aria-hidden="true" />
              <span>{exporting ? 'در حال ساخت اکسل…' : 'خروجی اکسل'}</span>
            </button>
          </div>
        </div>

        {/* Quick Presets */}
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-[var(--text-muted)]">الگوهای آماده:</span>
          {PRESETS.map((p) => (
            <button
              key={p.label}
              type="button"
              onClick={() => {
                setLogic(p.logic);
                setConds(p.conds);
              }}
              className="px-2.5 py-1 rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--border-strong)]"
            >
              {p.label}
            </button>
          ))}
        </div>

        {/* Condition Rows */}
        <div className="space-y-2">
          {conds.map((c, idx) => {
            const meta = SCREENER_FIELDS.find((f) => f.key === c.field) || SCREENER_FIELDS[0];
            const enumOpts = SCREENER_ENUMS[c.field];
            return (
              <div
                key={idx}
                className="flex flex-wrap items-center gap-2 p-2.5 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] text-xs"
              >
                <select
                  value={c.field}
                  aria-label={`فیلد شرط ${idx + 1}`}
                  onChange={(e) => {
                    const nf = e.target.value;
                    const nMeta = SCREENER_FIELDS.find((f) => f.key === nf);
                    if (nMeta?.kind === 'enum') {
                      updateCondition(idx, {
                        field: nf,
                        op: '=',
                        value: (SCREENER_ENUMS[nf] || [['', '']])[0][0],
                      });
                    } else {
                      updateCondition(idx, { field: nf, op: '>=', value: '' });
                    }
                  }}
                  className="px-2.5 py-1.5 rounded bg-[var(--bg-surface)] border border-[var(--border-hairline)]"
                >
                  {SCREENER_FIELDS.map((f) => (
                    <option key={f.key} value={f.key}>
                      {f.label}
                    </option>
                  ))}
                </select>

                {meta.kind === 'enum' ? (
                  <span className="px-2.5 py-1.5 rounded bg-[var(--bg-surface)] border border-[var(--border-hairline)] text-[var(--text-secondary)] num">
                    =
                  </span>
                ) : (
                  <select
                    value={c.op}
                    aria-label={`عملگر شرط ${idx + 1}`}
                    onChange={(e) =>
                      updateCondition(idx, {
                        op: e.target.value as ScreenerCondition['op'],
                      })
                    }
                    className="px-2.5 py-1.5 rounded bg-[var(--bg-surface)] border border-[var(--border-hairline)] num"
                  >
                    <option value=">=">&gt;=</option>
                    <option value="<=">&lt;=</option>
                    <option value="=">=</option>
                    <option value=">">&gt;</option>
                    <option value="<">&lt;</option>
                  </select>
                )}

                {meta.kind === 'enum' ? (
                  <select
                    value={String(c.value)}
                    aria-label={`مقدار شرط ${idx + 1}`}
                    onChange={(e) => updateCondition(idx, { value: e.target.value })}
                    className="px-2.5 py-1.5 rounded bg-[var(--bg-surface)] border border-[var(--border-hairline)] min-w-[200px]"
                  >
                    {(enumOpts || []).map(([val, label]) => (
                      <option key={val} value={val}>
                        {label}
                      </option>
                    ))}
                  </select>
                ) : meta.kind === 'date' ? (
                  <input
                    type="date"
                    value={String(c.value || '')}
                    aria-label={`تاریخ شرط ${idx + 1}`}
                    onChange={(e) => updateCondition(idx, { value: e.target.value })}
                    className="px-2.5 py-1.5 rounded bg-[var(--bg-surface)] border border-[var(--border-hairline)] w-40 num"
                  />
                ) : (
                  <input
                    type="number"
                    value={c.value}
                    aria-label={`مقدار عددی شرط ${idx + 1}`}
                    onChange={(e) => {
                      const v = e.target.value;
                      updateCondition(idx, { value: v === '' ? '' : Number(v) });
                    }}
                    placeholder="عدد…"
                    className="px-2.5 py-1.5 rounded bg-[var(--bg-surface)] border border-[var(--border-hairline)] w-36 num"
                  />
                )}

                <button
                  type="button"
                  onClick={() => setConds((prev) => prev.filter((_, i) => i !== idx))}
                  disabled={conds.length <= 1}
                  aria-label={`حذف شرط ${idx + 1}`}
                  className="p-1.5 rounded text-[var(--down)] hover:bg-[var(--down-soft)] disabled:opacity-30"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            );
          })}
        </div>
      </Surface>

      <ErrorBanner error={error} />

      <Surface className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-right text-xs">
            <thead className="bg-[var(--bg-elevated)] border-b border-[var(--border-hairline)] text-[var(--text-secondary)]">
              <tr>
                <th className="px-3 py-2.5">نماد</th>
                <th className="px-3 py-2.5">بازار</th>
                <th className="px-3 py-2.5">سهام‌دار</th>
                <th className="px-3 py-2.5">درصد مالکیت</th>
                <th className="px-3 py-2.5">تغییر سهام</th>
                <th className="px-3 py-2.5">تمرکز شرکت٪</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-hairline)]">
              {loading ? (
                <SkeletonRows cols={6} rows={6} />
              ) : results.length === 0 ? (
                <tr>
                  <td colSpan={6}>
                    <EmptyState
                      title={
                        hasQueried
                          ? 'نتیجه‌ای با این شرط‌ها پیدا نشد'
                          : 'شرط‌های مورد نظر را تنظیم و دکمه «اجرای فیلتر» را بزنید'
                      }
                      hint="حداکثر ۵٬۰۰۰ ردیف در خروجی اکسل و ۲۰۰ ردیف در جدول برگردانده می‌شود."
                    />
                  </td>
                </tr>
              ) : (
                results.map((r, i) => (
                  <tr
                    key={`${r.symbol}-${r.shareholder_name}-${i}`}
                    onClick={() => navigate(`/stocks/${encodeURIComponent(r.symbol)}`)}
                    className="hover:bg-[var(--bg-hover)] cursor-pointer transition-colors"
                  >
                    <td className="px-3 py-2.5 font-bold text-[var(--accent)]">{r.symbol}</td>
                    <td className="px-3 py-2.5">{r.market}</td>
                    <td className="px-3 py-2.5 font-medium">{r.shareholder_name}</td>
                    <td className="px-3 py-2.5 num font-semibold">
                      {fmtPct(r.ownership_percent_calculated)}
                    </td>
                    <td
                      className={`px-3 py-2.5 num ${
                        (r.shares_change || 0) > 0
                          ? 'text-[var(--up)]'
                          : (r.shares_change || 0) < 0
                            ? 'text-[var(--down)]'
                            : ''
                      }`}
                    >
                      {fmtNum(r.shares_change)}
                    </td>
                    <td className="px-3 py-2.5 num">
                      {fmtPct(r.disclosed_ownership_percent_sum)}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Surface>
    </div>
  );
}
