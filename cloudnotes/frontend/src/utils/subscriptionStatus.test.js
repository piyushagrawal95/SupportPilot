import test from "node:test";
import assert from "node:assert/strict";
import { fetchSubscriptionWithRetry, STATUS_RETRY_DELAYS_MS } from "./subscriptionStatus.js";

test("retries up to 3 times with 2s, 5s, 10s backoff on 503/network error and succeeds", async () => {
  const sleepCalls = [];
  let wakingUpCount = 0;
  let attempt = 0;

  const result = await fetchSubscriptionWithRetry({
    fetcher: async () => {
      attempt += 1;
      if (attempt === 1) throw new TypeError("Failed to fetch");
      if (attempt === 2) return { ok: false, status: 503 };
      if (attempt === 3) return { ok: false, status: 502 };
      return {
        ok: true,
        status: 200,
        json: async () => ({ subscribed: true, plan: "Pro", price: "$20 / month" }),
      };
    },
    sleep: async (ms) => {
      sleepCalls.push(ms);
    },
    onWakingUp: () => {
      wakingUpCount += 1;
    },
  });

  assert.equal(result.ok, true);
  assert.equal(result.data.plan, "Pro");
  assert.deepEqual(sleepCalls, STATUS_RETRY_DELAYS_MS);
  assert.equal(wakingUpCount, 3);
});

test("returns waking-up message after exhausting 3 retries on 504", async () => {
  const sleepCalls = [];
  const result = await fetchSubscriptionWithRetry({
    fetcher: async () => ({ ok: false, status: 504 }),
    sleep: async (ms) => {
      sleepCalls.push(ms);
    },
  });

  assert.equal(result.ok, false);
  assert.equal(result.wakingUp, true);
  assert.equal(result.message, "Server is waking up, please wait");
  assert.deepEqual(sleepCalls, [2000, 5000, 10000]);
});

test("stops immediately on 401 without retrying", async () => {
  const sleepCalls = [];
  const result = await fetchSubscriptionWithRetry({
    fetcher: async () => ({ ok: false, status: 401 }),
    sleep: async (ms) => {
      sleepCalls.push(ms);
    },
  });

  assert.equal(result.unauthorized, true);
  assert.deepEqual(sleepCalls, []);
});
