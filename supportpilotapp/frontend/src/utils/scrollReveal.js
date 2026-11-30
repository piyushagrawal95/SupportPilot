/**
 * Attaches an IntersectionObserver + MutationObserver to reveal cards, sections,
 * and data rows with a smooth slide-up + fade-in animation as the user scrolls.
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
          root: rootEl,
          threshold: 0.04,
          rootMargin: "0px 0px -16px 0px",
        }
      )
    : null;

  const registerElement = (el, indexHint = 0) => {
    if (!el || observed.has(el)) return;
    if (el.closest("[role='dialog']") || el.closest(".fixed")) return;
    observed.add(el);

    el.classList.add("scroll-reveal");
    if (!el.style.getPropertyValue("--reveal-delay")) {
      const delay = Math.min(indexHint, 6) * 45;
      el.style.setProperty("--reveal-delay", `${delay}ms`);
    }

    if (!io) {
      el.classList.add("is-visible");
      return;
    }

    // Check if already inside the scroll container viewport on initial render
    const rootRect = rootEl.getBoundingClientRect();
    const elRect = el.getBoundingClientRect();
    if (elRect.top < rootRect.bottom - 10 && elRect.bottom > rootRect.top) {
      requestAnimationFrame(() => el.classList.add("is-visible"));
    } else {
      io.observe(el);
    }
  };

  const scan = () => {
    const nodes = rootEl.querySelectorAll(SELECTOR);
    nodes.forEach((node, idx) => registerElement(node, idx % 6));
  };

  scan();

  const mo = new MutationObserver((mutations) => {
    let added = false;
    for (const m of mutations) {
      if (m.addedNodes.length > 0) {
        added = true;
        break;
      }
    }
    if (added) {
      requestAnimationFrame(scan);
    }
  });

  mo.observe(rootEl, { childList: true, subtree: true });

  return () => {
    mo.disconnect();
    if (io) io.disconnect();
  };
}
