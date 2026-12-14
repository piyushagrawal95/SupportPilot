export function formatApiError(data, fallback = "Something went wrong. Please try again.") {
  if (!data) return fallback;
  if (typeof data === "string") return data || fallback;

  const detail = data.detail !== undefined ? data.detail : data.message;
  if (typeof detail === "string") {
    return detail || fallback;
  }
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object") {
          const msg = item.msg || item.message;
          const loc = Array.isArray(item.loc)
            ? item.loc.filter((part) => part !== "body").join(".")
            : "";
          if (msg && loc) return `${loc}: ${msg}`;
          if (msg) return String(msg);
        }
        return null;
      })
      .filter(Boolean);
    return parts.length > 0 ? parts.join("; ") : fallback;
  }
  if (detail && typeof detail === "object") {
    if (typeof detail.message === "string" && detail.message) {
      return detail.message;
    }
  }
  if (typeof data.message === "string" && data.message) {
    return data.message;
  }
  return fallback;
}
