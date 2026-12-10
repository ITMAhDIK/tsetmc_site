import { Star } from 'lucide-react';
import type { ShareholderGroup } from '../../types/api';

export function FollowInvestorStar({
  holder,
  followed,
  busy,
  onToggle,
  compact = false,
}: {
  holder: Pick<ShareholderGroup, 'id_scheme' | 'shareholder_id' | 'shareholder_name' | 'unresolved'>;
  followed: boolean;
  busy?: boolean;
  onToggle: () => void;
  compact?: boolean;
}) {
  const validKey =
    Boolean(holder.id_scheme) &&
    holder.shareholder_id !== null &&
    holder.shareholder_id !== undefined &&
    holder.shareholder_id !== '' &&
    !holder.unresolved;

  const title = !validKey
    ? 'هویت این سهام‌دار هنوز یکتا و پایدار نشده است'
    : followed
      ? 'حذف از فهرست دنبال‌شده‌ها'
      : 'افزودن به پورتفوی من';

  return (
    <button
      type="button"
      disabled={!validKey || busy}
      onClick={(e) => {
        e.stopPropagation();
        onToggle();
      }}
      title={title}
      aria-label={`${title}: ${holder.shareholder_name || ''}`}
      aria-pressed={followed}
      className={`inline-flex items-center justify-center rounded border transition-colors whitespace-nowrap shrink-0 ${
        compact ? 'p-1.5' : 'px-2.5 py-1.5 gap-1.5 text-xs'
      } ${
        !validKey
          ? 'border-[var(--border-hairline)] text-[var(--text-muted)] opacity-50 cursor-not-allowed'
          : followed
            ? 'border-[var(--warn)]/60 bg-[var(--warn-soft)] text-[var(--warn)]'
            : 'border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--border-strong)]'
      }`}
    >
      <Star className={`w-3.5 h-3.5 ${followed ? 'fill-current' : ''}`} aria-hidden="true" />
      {!compact && <span>{followed ? 'دنبال‌شده' : 'دنبال‌کردن'}</span>}
    </button>
  );
}
