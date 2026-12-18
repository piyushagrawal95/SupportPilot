export const CHAT_RETRY_DELAYS_MS = [3000, 5000];

export function isTransientChatFailure(status, err) {
  if (status === 502 || status === 503 || status === 504) return true;
  if (err && (err.name === "TypeError" || err.name === "AbortError" || !status)) return true;
  return false;
}

export async function fetchChatWithColdStartRetry({
  fetcher,
  onWakingUp,
  sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  delaysMs = CHAT_RETRY_DELAYS_MS,
}) {
  let lastRes = null;
  let lastErr = null;

  for (let attempt = 0; attempt <= delaysMs.length; attempt += 1) {
    lastErr = null;
    try {
      const res = await fetcher();
      lastRes = res;
      if (res.ok || !isTransientChatFailure(res.status, null)) {
        return { res, err: null };
      }
    } catch (err) {
      lastRes = null;
      lastErr = err;
      if (!isTransientChatFailure(0 , err)) {
        return { res: null, err };
      }
    }

    if (attempt < delaysMs.length) {
      if (typeof onWakingUp === "function") {
        onWakingUp(attempt + 1);
      }
      await sleep(delaysMs[attempt]);
    }
  }

  return { res: lastRes, err: lastErr };
}
