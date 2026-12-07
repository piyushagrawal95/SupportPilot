export const STATUS_RETRY_DELAYS_MS = [2000, 5000, 10000];

export function isWakingUpFailure(status, err) {
  if (status === 502 || status === 503 || status === 504) return true;
  if (err && (err.name === "TypeError" || err.name === "AbortError" || !status)) return true;
  return false;
}

export async function fetchSubscriptionWithRetry({
  fetcher,
  sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  delaysMs = STATUS_RETRY_DELAYS_MS,
  onWakingUp,
  isCancelled = () => false,
}) {
  let lastWakingUp = false;

  for (let attempt = 0; attempt <= delaysMs.length; attempt += 1) {
    if (isCancelled()) return { cancelled: true };

    let status = 0;
    try {
      const res = await fetcher();
      status = res?.status || 0;

      if (status === 401) {
        return { unauthorized: true };
      }
      if (res.ok) {
        const data = await res.json();
        return { ok: true, data };
      }

      lastWakingUp = isWakingUpFailure(status, null);
    } catch (err) {
      lastWakingUp = isWakingUpFailure(0, err);
    }

    if (lastWakingUp && typeof onWakingUp === "function") {
      onWakingUp();
    }

    if (attempt < delaysMs.length) {
      await sleep(delaysMs[attempt]);
    }
  }

  return {
    ok: false,
    wakingUp: lastWakingUp,
    message: lastWakingUp
      ? "Server is waking up, please wait"
      : "Could not refresh subscription status right now.",
  };
}
