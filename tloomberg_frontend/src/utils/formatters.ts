import type { CurrencyMode, DateMode } from '../types/api';

const FA_DIGITS = ['۰', '۱', '۲', '۳', '۴', '۵', '۶', '۷', '۸', '۹'];

export function toFa(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  return String(value).replace(/\d/g, (d) => FA_DIGITS[Number(d)]);
}

export function toEnDigits(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return '';
  return String(value)
    .replace(/[۰-۹]/g, (d) => String('۰۱۲۳۴۵۶۷۸۹'.indexOf(d)))
    .replace(/[٠-٩]/g, (d) => String('٠١٢٣٤٥٦٧٨٩'.indexOf(d)));
}

function div(a: number, b: number): number {
  return Math.trunc(a / b);
}

function mod(a: number, b: number): number {
  return a - div(a, b) * b;
}

function jalCal(jy: number): { leap: number; gy: number; march: number } {
  const breaks = [
    -61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210, 1635, 2060, 2097,
    2192, 2262, 2324, 2394, 2456, 3178,
  ];
  const gy = jy + 621;
  let leapJ = -14;
  let jp = breaks[0];
  let jump = 0;

  for (let i = 1; i < breaks.length; i += 1) {
    const jm = breaks[i];
    jump = jm - jp;
    if (jy < jm) break;
    leapJ = leapJ + div(jump, 33) * 8 + div(mod(jump, 33), 4);
    jp = jm;
  }

  let n = jy - jp;
  leapJ = leapJ + div(n, 33) * 8 + div(mod(n, 33) + 3, 4);
  if (mod(jump, 33) === 4 && jump - n === 4) leapJ += 1;

  const leapG = div(gy, 4) - div((div(gy, 100) + 1) * 3, 4) - 150;
  const march = 20 + leapJ - leapG;

  if (jump - n < 6) n = n - jump + div(jump + 4, 33) * 33;
  let leap = mod(mod(n + 1, 33) - 1, 4);
  if (leap === -1) leap = 4;
  return { leap, gy, march };
}

function gregorianToJdn(gy: number, gm: number, gd: number): number {
  let d =
    div((gy + div(gm - 8, 6) + 100100) * 1461, 4) +
    div(153 * mod(gm + 9, 12) + 2, 5) +
    gd -
    34840408;
  d = d - div(div(gy + 100100 + div(gm - 8, 6), 100) * 3, 4) + 752;
  return d;
}

function jdnToGregorian(jdn: number): { gy: number; gm: number; gd: number } {
  let j = 4 * jdn + 139361631;
  j = j + div(div(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908;
  const i = div(mod(j, 1461), 4) * 5 + 308;
  const gd = div(mod(i, 153), 5) + 1;
  const gm = mod(div(i, 153), 12) + 1;
  const gy = div(j, 1461) - 100100 + div(8 - gm, 6);
  return { gy, gm, gd };
}

function jalaliToJdn(jy: number, jm: number, jd: number): number {
  const r = jalCal(jy);
  return (
    gregorianToJdn(r.gy, 3, r.march) +
    (jm - 1) * 31 -
    div(jm - 1, 7) * (jm - 7) +
    jd -
    1
  );
}

function jdnToJalali(jdn: number): { jy: number; jm: number; jd: number } {
  const gy = jdnToGregorian(jdn).gy;
  let jy = gy - 621;
  const r = jalCal(jy);
  const jdn1f = gregorianToJdn(gy, 3, r.march);
  let k = jdn - jdn1f;
  if (k >= 0) {
    if (k <= 185) {
      return { jy, jm: 1 + div(k, 31), jd: mod(k, 31) + 1 };
    }
    k -= 186;
  } else {
    jy -= 1;
    k += 179;
    if (r.leap === 1) k += 1;
  }
  return { jy, jm: 7 + div(k, 30), jd: mod(k, 30) + 1 };
}

const pad2 = (n: number): string => String(n).padStart(2, '0');

export function gregorianToJalali(gy: number, gm: number, gd: number) {
  return jdnToJalali(gregorianToJdn(gy, gm, gd));
}

export function jalaliToGregorian(jy: number, jm: number, jd: number) {
  return jdnToGregorian(jalaliToJdn(jy, jm, jd));
}

export function fmtDate(
  jalaliStr: string | null | undefined,
  dateMode: DateMode = 'jalali',
): string {
  if (jalaliStr === null || jalaliStr === undefined || jalaliStr === '') return '—';
  const s = toEnDigits(String(jalaliStr)).replace(/\//g, '-').slice(0, 10);
  const parts = s.split('-').map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return toFa(s);
  if (dateMode === 'gregorian') {
    const g = jalaliToGregorian(parts[0], parts[1], parts[2]);
    return toFa(`${g.gy}-${pad2(g.gm)}-${pad2(g.gd)}`);
  }
  return toFa(`${parts[0]}/${pad2(parts[1])}/${pad2(parts[2])}`);
}

export function fmtGregorianDate(
  gregStr: string | null | undefined,
  dateMode: DateMode = 'jalali',
): string {
  if (gregStr === null || gregStr === undefined || gregStr === '') return '—';
  const s = toEnDigits(String(gregStr)).replace(/\//g, '-').slice(0, 10);
  const parts = s.split('-').map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return toFa(s);
  if (dateMode === 'gregorian') return toFa(s);
  const j = gregorianToJalali(parts[0], parts[1], parts[2]);
  return toFa(`${j.jy}/${pad2(j.jm)}/${pad2(j.jd)}`);
}

export function fmtDateTime(
  iso: string | null | undefined,
  dateMode: DateMode = 'jalali',
): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  const tehran = new Date(d.getTime() + 3.5 * 3600 * 1000);
  const ds = `${tehran.getUTCFullYear()}-${pad2(tehran.getUTCMonth() + 1)}-${pad2(tehran.getUTCDate())}`;
  const ts = `${pad2(tehran.getUTCHours())}:${pad2(tehran.getUTCMinutes())}`;
  return `${fmtGregorianDate(ds, dateMode)} · ${toFa(ts)}`;
}

export function fmtNum(
  val: number | null | undefined,
  decimals = 0,
): string {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return '—';
  const n = Number(val);
  const abs = Math.abs(n);
  const formatted = abs.toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
  const sign = n < 0 ? '-' : '';
  return toFa(sign + formatted);
}

export function fmtPct(
  val: number | null | undefined,
  decimals = 2,
): string {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return '—';
  const n = Number(val);
  const sign = n < 0 ? '-' : '';
  return `${toFa(sign + Math.abs(n).toFixed(decimals))}٪`;
}

/**
 * Formats a Rial-denominated backend monetary value into human-readable IRR or IRT.
 * Rial remains the underlying calculation unit; Toman conversion (÷ 10) happens strictly here.
 */
export function fmtMoney(
  rialValue: number | null | undefined,
  currency: CurrencyMode = 'IRR',
  compact = true,
): string {
  if (rialValue === null || rialValue === undefined || !Number.isFinite(Number(rialValue))) {
    return '—';
  }
  const baseVal = currency === 'IRT' ? Number(rialValue) / 10 : Number(rialValue);
  const unit = currency === 'IRT' ? 'تومان' : 'ریال';
  const abs = Math.abs(baseVal);
  const sign = baseVal < 0 ? '-' : '';

  if (!compact) {
    return `${toFa(sign + Math.round(abs).toLocaleString('en-US'))} ${unit}`;
  }

  // 1 Hemmat (همت) = 10^12 Toman; 1 Hemr (همر) = 10^12 Rial
  if (abs >= 1e12) {
    const bigUnit = currency === 'IRT' ? 'همت' : 'همر';
    return `${toFa(sign + (abs / 1e12).toFixed(2))} ${bigUnit}`;
  }
  if (abs >= 1e9) {
    return `${toFa(sign + (abs / 1e9).toFixed(2))} میلیارد ${unit}`;
  }
  if (abs >= 1e6) {
    return `${toFa(sign + (abs / 1e6).toFixed(1))} میلیون ${unit}`;
  }
  return `${toFa(sign + Math.round(abs).toLocaleString('en-US'))} ${unit}`;
}

export function fmtChartValue(
  rialValue: number,
  currency: CurrencyMode,
): number {
  const base = currency === 'IRT' ? rialValue / 10 : rialValue;
  return Number((base / 1e12).toFixed(4));
}

export function normalizeIranianPhone(value: string): string {
  const phone = toEnDigits(String(value || '')).replace(/[\s().-]/g, '');
  if (/^09\d{9}$/.test(phone)) return '+98' + phone.slice(1);
  if (/^9\d{9}$/.test(phone)) return '+98' + phone;
  if (/^989\d{9}$/.test(phone)) return '+' + phone;
  if (/^\+989\d{9}$/.test(phone)) return phone;
  return '';
}
