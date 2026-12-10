import React from 'react';
import { AlertTriangle, CheckCircle2, HelpCircle, Inbox, Loader2, ShieldAlert } from 'lucide-react';
import { useApp } from '../../store/AppContext';
import { IDENTITY_STATUS_FA } from '../../utils/ownership';

export function Surface({
  children,
  className = '',
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`bg-[var(--bg-surface)] border border-[var(--border-hairline)] rounded-lg ${className}`}
    >
      {children}
    </section>
  );
}

export function SectionHeader({
  title,
  subtitle,
  actions,
}: {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-b border-[var(--border-hairline)]">
      <div className="min-w-0">
        <h2 className="text-sm font-bold text-[var(--text-primary)] truncate">{title}</h2>
        {subtitle && (
          <p className="text-xs text-[var(--text-secondary)] mt-0.5 leading-relaxed">{subtitle}</p>
        )}
      </div>
      {actions && <div className="flex items-center gap-2 shrink-0">{actions}</div>}
    </div>
  );
}

export function IdentityStatusText({ status }: { status: string | null | undefined }) {
  if (!status) return <span className="text-xs text-[var(--text-muted)]">نامشخص</span>;
  const label = IDENTITY_STATUS_FA[status] || status;
  if (status === 'verified_same_source_row') {
    return (
      <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--up)]">
        <CheckCircle2 className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        <span>{label}</span>
      </span>
    );
  }
  if (status === 'inferred_exact_match') {
    return (
      <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--accent)]">
        <HelpCircle className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
        <span>{label}</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--warn)]">
      <AlertTriangle className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}

export function ErrorBanner({
  error,
  isBackendMissing = false,
  onRetry,
}: {
  error: string | null | undefined;
  isBackendMissing?: boolean;
  onRetry?: () => void;
}) {
  const { enablePreviewMode, previewMode } = useApp();
  if (!error) return null;

  return (
    <div
      role="alert"
      className="bg-[var(--bg-surface)] border border-[var(--down)]/40 rounded-lg p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
    >
      <div className="flex items-start gap-3">
        <ShieldAlert className="w-5 h-5 text-[var(--down)] shrink-0 mt-0.5" aria-hidden="true" />
        <div className="space-y-1">
          <p className="text-sm font-bold text-[var(--text-primary)]">{error}</p>
          {isBackendMissing && !previewMode && (
            <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
              این محیط تنها لایهٔ فرانت‌اند را اجرا می‌کند و سرویس داده‌های بازار TSETMC متصل نیست. می‌توانید به API واقعی متصل شوید یا محیط پیش‌نمایش آزمایشی را باز کنید.
            </p>
          )}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 shrink-0">
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="px-3 py-1.5 text-xs font-medium rounded-md border border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-primary)] hover:bg-[var(--bg-hover)] whitespace-nowrap"
          >
            تلاش مجدد
          </button>
        )}
        {isBackendMissing && !previewMode && (
          <button
            type="button"
            onClick={enablePreviewMode}
            className="px-3 py-1.5 text-xs font-bold rounded-md bg-[var(--accent)] text-white hover:opacity-90 whitespace-nowrap"
          >
            نمایش پیش‌نمایش تعاملی (دادهٔ آزمایشی)
          </button>
        )}
      </div>
    </div>
  );
}

export function EmptyState({
  title,
  hint,
  action,
}: {
  title: string;
  hint?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="py-12 px-4 text-center flex flex-col items-center justify-center gap-2">
      <Inbox className="w-7 h-7 text-[var(--text-muted)]" aria-hidden="true" />
      <p className="text-sm font-bold text-[var(--text-primary)]">{title}</p>
      {hint && <p className="text-xs text-[var(--text-secondary)] max-w-md leading-relaxed">{hint}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function LoadingState({ label = 'در حال بارگذاری…' }: { label?: string }) {
  return (
    <div className="py-12 px-4 flex flex-col items-center justify-center gap-2.5 text-[var(--text-secondary)]">
      <Loader2 className="w-5 h-5 animate-spin text-[var(--accent)]" aria-hidden="true" />
      <span className="text-xs font-medium">{label}</span>
    </div>
  );
}

export function SkeletonRows({ cols, rows = 8 }: { cols: number; rows?: number }) {
  return (
    <>
      {Array.from({ length: rows }).map((_, rIdx) => (
        <tr key={rIdx} className="border-t border-[var(--border-hairline)]">
          {Array.from({ length: cols }).map((__, cIdx) => (
            <td key={cIdx} className="px-3 py-2.5">
              <div className="h-3.5 rounded bg-[var(--bg-elevated)] animate-pulse" />
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

export function PremiumChartGate({ onUpgrade }: { onUpgrade: () => void }) {
  return (
    <div className="relative rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-elevated)] p-6 text-center space-y-3">
      <p className="text-sm font-bold text-[var(--text-primary)]">
        این نمودار ویژهٔ کاربران دارای اشتراک است
      </p>
      <p className="text-xs text-[var(--text-secondary)] max-w-md mx-auto leading-relaxed">
        دسترسی به نمودارهای قیمت، روند مالکیت و تاریخچهٔ سهام‌داران با اشتراک ویژه فعال می‌شود.
      </p>
      <button
        type="button"
        onClick={onUpgrade}
        className="px-4 py-2 text-xs font-bold rounded-md bg-[var(--accent)] text-white hover:opacity-90 whitespace-nowrap"
      >
        مشاهدهٔ طرح‌های اشتراک
      </button>
    </div>
  );
}
