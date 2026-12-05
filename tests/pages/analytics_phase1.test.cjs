const test = require("node:test");
const assert = require("node:assert/strict");
const { createAnalyticsSdk } = require("../../docs/analytics.js");

function fakeWindow() {
  let n = 0;
  return {
    location: { origin: "https://pages.example.test" },
    crypto: { randomUUID: () => "00000000-0000-4000-8000-" + String(++n).padStart(12, "0") },
    setInterval: () => 1,
    clearInterval: () => {},
    addEventListener() {},
    removeEventListener() {},
  };
}
function response(status, data) {
  return { ok: status >= 200 && status < 300, status, json: async () => data };
}

test("v1 events carry stable instance identity, monotonic sequence and occurrence timestamps", async () => {
  const calls = [];
  const fetchImpl = async (url, options = {}) => {
    calls.push({ url, options });
    if (url.endsWith("/analytics/consent")) return response(200, { consent: { product_analytics: true } });
    if (url.endsWith("/analytics/events")) {
      const events = JSON.parse(options.body).events;
      return response(200, { event_results: events.map(e => ({ client_event_id: e.client_event_id, status: "accepted" })) });
    }
    return response(404, {});
  };
  const sdk = createAnalyticsSdk({ windowRef: fakeWindow(), documentRef: null,
    config: { apiBase: "https://api.example.test" }, fetchImpl });
  await sdk.init();
  await sdk.flush();
  const post = calls.find(c => c.url.endsWith("/analytics/events"));
  assert.ok(post);
  const events = JSON.parse(post.options.body).events;
  assert.equal(events.length, 3);
  assert.ok(events.every(e => e.event_schema_version === 1));
  assert.ok(events.every(e => e.client_instance_id === events[0].client_instance_id));
  assert.deepEqual(events.map(e => e.client_sequence), [1, 2, 3]);
  assert.ok(events.every(e => typeof e.client_event_id === "string" && typeof e.client_occurred_at === "string"));
  assert.ok(events.every(e => !("user_id" in e) && !("session_id" in e)));
});

test("retry preserves the exact event IDs, client timestamps, instance and sequence", async () => {
  const posts = [];
  let fail = true;
  const fetchImpl = async (url, options = {}) => {
    if (url.endsWith("/analytics/consent")) return response(200, { consent: { product_analytics: true } });
    if (url.endsWith("/analytics/events")) {
      posts.push(options.body);
      if (fail) { fail = false; return response(503, {}); }
      const events = JSON.parse(options.body).events;
      return response(200, { event_results: events.map(e => ({ client_event_id: e.client_event_id, status: "accepted" })) });
    }
    return response(404, {});
  };
  const sdk = createAnalyticsSdk({ windowRef: fakeWindow(), documentRef: null,
    config: { apiBase: "https://api.example.test" }, fetchImpl });
  await sdk.init();
  await sdk.flush();
  assert.equal(sdk.getState().queuedEvents, 3);
  const originalNow = Date.now;
  Date.now = () => originalNow() + 120000;
  try { await sdk.flush(); } finally { Date.now = originalNow; }
  assert.equal(posts.length, 2);
  assert.equal(posts[0], posts[1]);
  assert.equal(sdk.getState().queuedEvents, 0);
});

test("partial acknowledgement removes only terminally acknowledged events", async () => {
  let postCount = 0;
  const fetchImpl = async (url, options = {}) => {
    if (url.endsWith("/analytics/consent")) return response(200, { consent: { product_analytics: true } });
    if (url.endsWith("/analytics/events")) {
      postCount += 1;
      const events = JSON.parse(options.body).events;
      const selected = postCount === 1 ? events.slice(0, 1) : events;
      return response(200, { event_results: selected.map(e => ({ client_event_id: e.client_event_id, status: "accepted" })) });
    }
    return response(404, {});
  };
  const sdk = createAnalyticsSdk({ windowRef: fakeWindow(), documentRef: null,
    config: { apiBase: "https://api.example.test" }, fetchImpl });
  await sdk.init();
  await sdk.flush();
  assert.equal(sdk.getState().queuedEvents, 2);
  await sdk.flush();
  assert.equal(sdk.getState().queuedEvents, 0);
});

test("queue overflow never silently evicts older unacknowledged events", async () => {
  const fetchImpl = async (url) => {
    if (url.endsWith("/analytics/consent")) return response(200, { consent: { product_analytics: true } });
    if (url.endsWith("/analytics/events")) return new Promise(() => {});
    return response(404, {});
  };
  const sdk = createAnalyticsSdk({ windowRef: fakeWindow(), documentRef: null,
    config: { apiBase: "https://api.example.test", maxQueueSize: 50 }, fetchImpl });
  await sdk.init();
  for (let i = 0; i < 47; i += 1) sdk.trackClick("button-" + i, "button");
  assert.equal(sdk.getState().queuedEvents, 50);
  assert.equal(sdk.trackClick("overflow", "button"), false);
  assert.equal(sdk.getState().queuedEvents, 50);
  assert.equal(sdk.getState().queueOverflowCount, 1);
  sdk.destroy();
});


test("automatic retries stop after eight failures but retain events for manual retry", async () => {
  let postCalls = 0;
  const fetchImpl = async (url) => {
    if (url.endsWith("/analytics/consent")) return response(200, { consent: { product_analytics: true } });
    if (url.endsWith("/analytics/events")) {
      postCalls += 1;
      return response(503, {});
    }
    return response(404, {});
  };
  const sdk = createAnalyticsSdk({ windowRef: fakeWindow(), documentRef: null,
    config: { apiBase: "https://api.example.test" }, fetchImpl });
  await sdk.init();
  const originalNow = Date.now;
  let current = originalNow();
  Date.now = () => current;
  try {
    for (let i = 0; i < 8; i += 1) {
      current += 120000;
      await sdk.flush(false);
    }
    assert.equal(sdk.getState().retryExhausted, true);
    assert.equal(sdk.getState().queuedEvents, 3);
    const callsAtExhaustion = postCalls;
    await sdk.flush(false);
    assert.equal(postCalls, callsAtExhaustion);
    await sdk.flush();
    assert.equal(postCalls, callsAtExhaustion + 1);
    assert.equal(sdk.getState().queuedEvents, 3);
  } finally {
    Date.now = originalNow;
  }
});
