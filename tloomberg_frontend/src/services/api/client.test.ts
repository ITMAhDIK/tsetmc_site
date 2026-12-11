import test from 'node:test';
import assert from 'node:assert/strict';
import { apiFetch, setPreviewMode } from './client';
import type { MarketOverviewResponse, MarketWatchResponse } from '../../types/api';

test('apiFetch returns preview market data when explicit preview mode is enabled', async () => {
  setPreviewMode(true);
  try {
    const overview = await apiFetch<MarketOverviewResponse>('/api/v1/market/overview');
    assert.equal(overview.summary.total_companies, 742);
    assert.ok(overview.top_ownership_changes.length > 0);

    const watch = await apiFetch<MarketWatchResponse>('/api/v1/market/watch?market=IFB');
    assert.ok(watch.rows.every((row) => row.market === 'IFB'));
  } finally {
    setPreviewMode(false);
  }
});

test('apiFetch preserves 501 status for unimplemented admin actions in preview mode', async () => {
  setPreviewMode(true);
  try {
    await assert.rejects(
      () => apiFetch('/api/v1/admin/ingestion/trigger', { method: 'POST' }),
      (err: unknown) =>
        typeof err === 'object' &&
        err !== null &&
        'status' in err &&
        (err as { status: number }).status === 501,
    );
  } finally {
    setPreviewMode(false);
  }
});
