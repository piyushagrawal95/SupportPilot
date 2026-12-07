/**
 * Attaches an IntersectionObserver + MutationObserver to reveal cards, sections,
 * and data rows smoothly without ever trapping offscreen or tall elements at opacity: 0.
 */
export function initScrollReveal(rootEl) {
  if (!rootEl) return () => {};

  const SELECTOR =
    ".scroll-reveal, [data-reveal], main > div > .rounded-2xl, main > div > div > .rounded-2xl, main tbody tr";

  const supportsIO = typeof IntersectionObserver !== "undefined";
  const observed = new WeakSet();

  const io = supportsIO
    ? new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            if (entry.isIntersecting) {
              entry.target.classList.add("is-visible");
              io.unobserve(entry.target);
            }
          }
        },
        {
          root: null,
          threshold: 0,
          rootMargin: "120px 0px 120px 0px",
        }
      )
    : null;

  const registerElement = (el, indexHint = 0) => {
    if (!el || observed.has(el)) return;
    if (el.closest("[role='dialog']") || el.closest(".fixed")) return;
    observed.add(el);

    el.classList.add("scroll-reveal");
    if (!el.style.getPropertyValue("--reveal-delay")) {
      const delay = Math.min(indexHint, 4) * 30;
      el.style.setProperty("--reveal-delay", `${delay}ms`);
    }

    if (!io) {
      el.classList.add("is-visible");
      return;
    }

    io.observe(el);
    // Safety fallback so elements are never stuck hidden in headless/tall containers
    setTimeout(() => el.classList.add("is-visible"), 350);
  };

  const scan = () => {
    const nodes = rootEl.querySelectorAll(SELECTOR);
    nodes.forEach((node, idx) => registerElement(node, idx % 6));
  };

  scan();

  const mo = new MutationObserver((mutations) => {
    for (const m of mutations) {
      if (m.addedNodes.length > 0) {
        requestAnimationFrame(scan);
        break;
      }
    }
  });

  mo.observe(rootEl, { childList: true, subtree: true });

  return () => {
    mo.disconnect();
    if (io) io.disconnect();
  };
}
