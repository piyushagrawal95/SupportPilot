/**
 * Attaches an IntersectionObserver + MutationObserver to reveal CloudNotes sections,
 * product cards, pricing tiers, FAQs, and note cards smoothly as the user scrolls.
 */
export function initCloudNotesScrollReveal() {
  const SELECTOR =
    ".scroll-reveal, [data-reveal], main > section, #products .rounded-2xl, #pricing .rounded-2xl, #faq .rounded-2xl, footer";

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
          threshold: 0.08,
          rootMargin: "0px 0px -30px 0px",
        }
      )
    : null;

  const registerElement = (el, indexHint = 0) => {
    if (!el || observed.has(el)) return;
    if (el.closest("[role='dialog']") || el.closest(".fixed")) return;
    observed.add(el);

    el.classList.add("scroll-reveal");
    if (!el.style.getPropertyValue("--reveal-delay")) {
      const delay = Math.min(indexHint, 5) * 60;
      el.style.setProperty("--reveal-delay", `${delay}ms`);
    }

    if (!io) {
      el.classList.add("is-visible");
      return;
    }

    const rect = el.getBoundingClientRect();
    if (rect.top < window.innerHeight - 20 && rect.bottom > 0) {
      requestAnimationFrame(() => el.classList.add("is-visible"));
    } else {
      io.observe(el);
    }
  };

  const scan = () => {
    const nodes = document.querySelectorAll(SELECTOR);
    nodes.forEach((node, idx) => registerElement(node, idx % 5));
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

  mo.observe(document.body, { childList: true, subtree: true });

  return () => {
    mo.disconnect();
    if (io) io.disconnect();
  };
}
