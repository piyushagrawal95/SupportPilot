import test from "node:test";
import assert from "node:assert/strict";
import { fetchChatWithColdStartRetry } from "./chatRetry.js";

test("fetchChatWithColdStartRetry retries on 503 and succeeds", async () => {
  let calls = 0;
  let wakes = 0;
  const { res, err } = await fetchChatWithColdStartRetry({
    fetcher: async () => {
      calls += 1;
      if (calls < 3) return { ok: false, status: 503 };
      return { ok: true, status: 200 };
    },
    onWakingUp: () => {
      wakes += 1;
    },
    sleep: async () => {},
  });

  assert.equal(err, null);
  assert.equal(res.status, 200);
  assert.equal(calls, 3);
  assert.equal(wakes, 2);
});

test("fetchChatWithColdStartRetry does not retry on 401 or 429", async () => {
  let calls = 0;
  const { res, err } = await fetchChatWithColdStartRetry({
    fetcher: async () => {
      calls += 1;
      return { ok: false, status: 429 };
    },
    sleep: async () => {},
  });

  assert.equal(err, null);
  assert.equal(res.status, 429);
  assert.equal(calls, 1);
});

test("fetchChatWithColdStartRetry retries on network TypeError", async () => {
  let calls = 0;
  const { res, err } = await fetchChatWithColdStartRetry({
    fetcher: async () => {
      calls += 1;
      if (calls === 1) throw new TypeError("Failed to fetch");
      return { ok: true, status: 200 };
    },
    sleep: async () => {},
  });

  assert.equal(err, null);
  assert.equal(res.status, 200);
  assert.equal(calls, 2);
});
