import type {
  HistoricalSymbolSummary,
  ShareholderGroup,
  StockShareholdersResponse,
} from '../types/api';

export const BASIS_FA: Record<string, string> = {
  verified: 'تأییدشده (ردیف منبع)',
  inferred: 'استنتاج‌شده (تطابق دقیق)',
  majority_twin: 'دوقلوی اکثریت',
  over100_exact_pair: 'تطبیق دقیق برای رفع بیش‌شماری',
  single: 'تک‌رکورد',
};

export const IDENTITY_STATUS_FA: Record<string, string> = {
  verified_same_source_row: 'تأییدشده (هم‌ردیف منبع)',
  inferred_exact_match: 'تطبیق دقیق استنتاجی',
  unlinked_record_id: 'شناسه منفرد (تأییدنشده)',
  ambiguous_not_linked: 'مبهم / پیوند نشده',
  source_id: 'شناسه مستقیم منبع',
  unresolved: 'احراز نشده',
};

export const CHANGE_TYPE_FA: Record<string, string> = {
  new: 'جدید',
  increase: 'افزایش',
  decrease: 'کاهش',
  unchanged: 'بدون تغییر',
  unknown: 'نامشخص',
};

export const ACTION_TYPE_FA: Record<string, string> = {
  capital_increase: 'افزایش سرمایه',
  price_adjustment: 'تعدیل قیمت',
};

export const COMPLETENESS_FA: Record<string, string> = {
  complete_by_reported_percent: 'کامل (بر اساس درصد گزارش‌شده)',
  partial_major_holders_only: 'فقط سهام‌داران عمده',
  inconsistent_sum_over_100_percent: 'جمع مالکیت بیش از ۱۰۰٪ (داده تکراری)',
  no_holder_observations: 'بدون مشاهده سهام‌دار',
  holders_only_total_shares_unavailable: 'بدون کل سهام شرکت',
};

/**
 * Maps backend identity-resolved groups into table rows without ever merging
 * investors by display name (two rows labeled "شخص حقیقی" remain distinct unless
 * the backend assigned them the same stable group_key).
 */
export function groupToRow(g: ShareholderGroup): ShareholderGroup {
  const parts = String(g.group_key || '').split(':');
  return {
    ...g,
    id_scheme: g.id_scheme || parts[0],
    shareholder_id: g.shareholder_id ?? parts.slice(1).join(':'),
    _merged: g.merged_count || 1,
    ownership_percent_calculated:
      g.ownership_percent_calculated ?? g.ownership_percent ?? null,
  };
}

export function resolvedHolders(
  res: StockShareholdersResponse | null | undefined,
): ShareholderGroup[] {
  if (res && Array.isArray(res.groups) && res.groups.length > 0) {
    return res.groups.map(groupToRow);
  }
  return (res?.rows || []).map((h) => ({
    ...h,
    _merged: 1,
    group_key: h.group_key || `${h.id_scheme}:${h.shareholder_id}`,
    basis: h.basis || 'single',
    unresolved: Boolean(h.unresolved),
    merged_count: h.merged_count || 1,
    members:
      h.members ||
      (h.id_scheme && h.shareholder_id !== undefined
        ? [{ id_scheme: h.id_scheme, shareholder_id: h.shareholder_id }]
        : []),
  }));
}

export function unquantifiedHolders(
  res: StockShareholdersResponse | null | undefined,
): string[] {
  if (res && Array.isArray(res.groups)) {
    return res.groups
      .filter((g) => g.shares === null || g.shares === undefined)
      .map((g) => g.shareholder_name || g.group_key);
  }
  const names: string[] = [];
  for (const h of res?.rows || []) {
    if (h.shares === null || h.shares === undefined) {
      names.push(h.shareholder_name || `${h.id_scheme}:${h.shareholder_id}`);
    }
  }
  return names;
}

export function historyExitLabel(item: HistoricalSymbolSummary): {
  label: string;
  tone: 'neutral' | 'warn' | 'up';
} {
  if (item.exit_status === 'currently_disclosed') {
    return { label: 'در ترکیب فعلی افشاشده', tone: 'up' };
  }
  if (item.exit_status === 'assumed_sold') {
    return { label: 'خروج از فهرست عمده (فروش فرضی)', tone: 'warn' };
  }
  return { label: 'وضعیت نامشخص', tone: 'neutral' };
}

export const SCREENER_ENUMS: Record<string, Array<[string, string]>> = {
  shareholder_type: [
    ['legal', 'حقوقی'],
    ['individual', 'حقیقی'],
  ],
  market: [
    ['TSE', 'بورس (TSE)'],
    ['IFB', 'فرابورس (IFB)'],
    ['UNKNOWN', 'تعیین‌نشده'],
  ],
  change_type: [
    ['new', 'جدید'],
    ['increase', 'افزایش'],
    ['decrease', 'کاهش'],
    ['unchanged', 'بدون تغییر'],
    ['unknown', 'نامشخص'],
  ],
  entry_status: [
    ['first_observed_unconfirmed', 'اولین مشاهده (تأییدنشده)'],
    ['reappeared_after_not_disclosed', 'بازگشت پس از عدم افشا'],
  ],
  identity_status: [
    ['verified_same_source_row', 'تأییدشده (هم‌ردیف منبع)'],
    ['inferred_exact_match', 'تطبیق دقیق استنتاجی'],
    ['unlinked_record_id', 'شناسه منفرد (تأییدنشده)'],
    ['ambiguous_not_linked', 'مبهم / پیوند نشده'],
    ['source_id', 'بدون اطلاعات پیوند (منبع)'],
  ],
  data_completeness: [
    ['complete_by_reported_percent', 'کامل (بر اساس درصد گزارش‌شده)'],
    ['partial_major_holders_only', 'فقط سهام‌داران عمده'],
    ['inconsistent_sum_over_100_percent', 'جمع مالکیت بیش از ۱۰۰٪'],
    ['no_holder_observations', 'بدون مشاهده سهام‌دار'],
    ['holders_only_total_shares_unavailable', 'بدون کل سهام شرکت'],
  ],
};

export interface ScreenerFieldMeta {
  key: string;
  label: string;
  kind: 'number' | 'enum' | 'date';
}

export const SCREENER_FIELDS: ScreenerFieldMeta[] = [
  { key: 'ownership_percent_calculated', label: 'درصد مالکیت', kind: 'number' },
  { key: 'disclosed_shareholder_count', label: 'تعداد سهام‌دار عمده', kind: 'number' },
  { key: 'disclosed_ownership_percent_sum', label: 'تمرکز مالکیت عمده٪', kind: 'number' },
  { key: 'shares_change', label: 'تغییر سهام', kind: 'number' },
  { key: 'change_type', label: 'نوع تغییر', kind: 'enum' },
  { key: 'entry_status', label: 'وضعیت ورود', kind: 'enum' },
  { key: 'shareholder_type', label: 'نوع سهام‌دار', kind: 'enum' },
  { key: 'identity_status', label: 'وضعیت احراز هویت', kind: 'enum' },
  { key: 'data_completeness', label: 'تکمیل بودن داده', kind: 'enum' },
  { key: 'market', label: 'بازار', kind: 'enum' },
  { key: 'has_corporate_action', label: 'تعداد افزایش سرمایه', kind: 'number' },
  { key: 'date_gregorian', label: 'تاریخ میلادی (YYYY-MM-DD)', kind: 'date' },
];
