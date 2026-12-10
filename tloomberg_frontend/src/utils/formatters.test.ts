import test from 'node:test';
import assert from 'node:assert/strict';
import {
  fmtDate,
  fmtGregorianDate,
  fmtMoney,
  fmtNum,
  fmtPct,
  gregorianToJalali,
  jalaliToGregorian,
  normalizeIranianPhone,
  toFa,
} from './formatters';
import { resolvedHolders, unquantifiedHolders } from './ownership';

test('Jalali and Gregorian calendar conversions round-trip accurately', () => {
  const j = gregorianToJalali(2025, 3, 21);
  assert.deepEqual(j, { jy: 1404, jm: 1, jd: 1 });
  const g = jalaliToGregorian(1404, 1, 1);
  assert.deepEqual(g, { gy: 2025, gm: 3, gd: 21 });

  assert.equal(fmtDate('1404/01/01', 'jalali'), '۱۴۰۴/۰۱/۰۱');
  assert.equal(fmtDate('1404/01/01', 'gregorian'), '۲۰۲۵-۰۳-۲۱');
  assert.equal(fmtGregorianDate('2025-03-21', 'jalali'), '۱۴۰۴/۰۱/۰۱');
});

test('Rial to Toman formatting preserves underlying value semantics', () => {
  assert.equal(fmtMoney(null, 'IRR'), '—');
  assert.equal(fmtMoney(10_000_000_000_000, 'IRR'), '۱۰.۰۰ همر');
  assert.equal(fmtMoney(10_000_000_000_000, 'IRT'), '۱.۰۰ همت');
  assert.equal(fmtMoney(500_000_000, 'IRR'), '۵۰۰.۰ میلیون ریال');
  assert.equal(fmtMoney(500_000_000, 'IRT'), '۵۰.۰ میلیون تومان');
  assert.equal(fmtPct(12.345), '۱۲.۳۵٪');
  assert.equal(fmtNum(-42000), '-۴۲,۰۰۰');
  assert.equal(toFa('2026'), '۲۰۲۶');
});

test('Iranian phone validation normalizes valid formats and rejects invalid ones', () => {
  assert.equal(normalizeIranianPhone('۰۹۳۰۶۳۱۱۴۶۱'), '+989306311461');
  assert.equal(normalizeIranianPhone('9306311461'), '+989306311461');
  assert.equal(normalizeIranianPhone('+98 930 631 1461'), '+989306311461');
  assert.equal(normalizeIranianPhone('12345'), '');
});

test('resolvedHolders never merges distinct backend identities with identical display names', () => {
  const response = {
    total: 2,
    date_jalali: '1404/08/10',
    resolved_shareholder_count: 2,
    unquantified_count: 0,
    resolved_shares: 3000,
    resolved_ownership_percent_sum: 3.0,
    unresolved_count: 0,
    status: 'ok',
    status_note: null,
    rows: [],
    groups: [
      {
        group_key: 'share_id:101',
        shareholder_name: 'شخص حقیقی',
        shareholder_type: 'individual',
        shares: 1000,
        ownership_percent: 1.0,
        shares_change: 0,
        change_type: 'unchanged',
        basis: 'single',
        unresolved: false,
        merged_count: 1,
      },
      {
        group_key: 'share_id:202',
        shareholder_name: 'شخص حقیقی',
        shareholder_type: 'individual',
        shares: 2000,
        ownership_percent: 2.0,
        shares_change: 500,
        change_type: 'increase',
        basis: 'single',
        unresolved: false,
        merged_count: 1,
      },
    ],
  };

  const holders = resolvedHolders(response);
  assert.equal(holders.length, 2);
  assert.equal(holders[0].group_key, 'share_id:101');
  assert.equal(holders[1].group_key, 'share_id:202');
  assert.equal(holders[1].ownership_percent_calculated, 2.0);
  assert.deepEqual(unquantifiedHolders(response), []);
});
