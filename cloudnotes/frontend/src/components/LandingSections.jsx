import { Spinner, LoadingNotice } from "./Spinner";

const PRODUCTS_LIST = [
  {
    id: "editor",
    title: "CloudNotes Canvas & Editor",
    badge: "Core App",
    tagline: "Distraction-free Markdown, KaTeX math, and syntax-highlighted workspace",
    features: [
      "Full GFM Markdown with headings, tables, checklists, and links",
      "Full KaTeX mathematical formula and symbol rendering",
      "Syntax-highlighted code blocks with 1-click copy-to-clipboard",
      "800ms debounced cloud autosave with 30-snapshot version history",
    ],
    previewHeadline: "Craft your thoughts without boundaries.",
    previewSnippet:
      "Write in rich Markdown with instant live preview, KaTeX math formulas, syntax-highlighted code blocks, tags, and note pinning.",
  },
  {
    id: "ai",
    title: "CloudNotes AI Copilot",
    badge: "Intelligent Add-on",
    tagline: "Contextual assistant that drafts, summarizes, polishes, and extracts actions",
    features: [
      "Instant bullet executive summaries of lengthy notes and transcripts",
      "Auto-extract action items and Markdown task checklists",
      "Polish & format rough drafts or expand key concepts with 1-click Undo",
      "Generate structured study guides, summaries, or meeting notes from prompts",
    ],
    previewHeadline: "An intellect that lives inside your personal notebook.",
    previewSnippet:
      "Turn rough meeting bullets into structured Markdown notes, extract action checklists, or summarize complex topics in seconds.",
  },
  {
    id: "collab",
    title: "CloudNotes Team Workspaces",
    badge: "Coming Soon",
    tagline: "Shared organization vaults & centralized billing (early access waitlist)",
    features: [
      "Everything in CloudNotes Pro plus team workspace administration",
      "Centralized seat and invoice management (on roadmap)",
      "Enterprise authentication & compliance controls (in planning)",
      "Dedicated human onboarding via CloudNotes Support",
    ],
    previewHeadline: "Team workspaces designed for growing organizations.",
    previewSnippet:
      "Team & Enterprise plans are currently in early access. Open the support chat to request team onboarding updates.",
  },
  {
    id: "vault",
    title: "CloudNotes Backup & Export",
    badge: "Security",
    tagline: "Row-level isolated cloud storage, version snapshots, and multi-format export",
    features: [
      "Per-user Supabase JWT & Postgres Row-Level Security isolation",
      "Automatic note version history with 1-click snapshot restore",
      "Device registration & active session management (2 devices on Starter)",
      "Export to Markdown, HTML, JSON, or Print/PDF anytime on Pro",
    ],
    previewHeadline: "Your notes stay yours — portable and recoverable.",
    previewSnippet:
      "Every edit automatically records a recoverable snapshot, and Pro users can export any note to Markdown, HTML, JSON, or PDF.",
  },
];

const FAQS = [
  {
    q: "How does the CloudNotes Pro subscription work?",
    a: "CloudNotes Pro ($20/month) gives you unlimited notes, AI summaries, and instantaneous multi-device sync. Payments are processed securely via Stripe. You can adjust, manage, or cancel anytime using the support chat in the corner.",
  },
  {
    q: "Can I cancel my subscription anytime?",
    a: "Yes, there are zero lock-ins. Simply open the chat widget in the bottom right corner and let our team know you want to cancel. By default, your plan remains active until the end of your billing cycle.",
  },
  {
    q: "What is your refund policy?",
    a: "Duplicate charges reported within 60 days are refunded in full. General refund requests within 7 days of payment receive a 100% full refund. Requests between 8 and 30 days receive a prorated refund for the unused days of the period.",
  },
  {
    q: "How does the floating support chat work?",
    a: "When signed in, open the chat in the bottom right corner. Our system immediately verifies your account, diagnoses your billing or product question, and provides instant answers or connects you to a live support team member.",
  },
];

export function HeroSection({
  session,
  subscription,
  busy,
  onSubscribe,
  subLoading,
  subWakingUp,
  subError,
  onRetrySubscription,
  planBadgeText,
  notesLoading,
  planInfo,
  creatingNote,
  onCreateNote,
  onOpenSignup,
}) {
  return (
    <section className="grid gap-10 lg:gap-12 lg:grid-cols-[1.1fr_1fr] lg:items-center pt-2 sm:pt-4">
      <div className="space-y-6 min-w-0">
        <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full border border-line bg-white text-xs font-semibold text-muted shadow-sm max-w-full">
          <span className="h-2 w-2 rounded-full bg-accent animate-pulse shrink-0" />
          <span className="truncate">Next-Gen Markdown & Thought Management</span>
        </div>

        <h1 className="font-display text-3xl sm:text-5xl font-bold leading-[1.08] text-ink lg:text-6xl tracking-tight break-words">
          Think clearer. Write faster. Remember everything.
        </h1>

        <p className="max-w-lg text-lg leading-relaxed text-muted font-sans">
          CloudNotes is the distraction-free workspace built for thinkers, engineers, and creators. Write with zero lag, sync instantly across all devices, and get help whenever you need it.
        </p>

        <div className="flex flex-wrap items-center gap-4 pt-2">
          <button
            onClick={onSubscribe}
            disabled={busy}
            className="rounded-xl bg-accent px-6 py-3.5 font-bold text-white text-sm hover:bg-accent-dark transition shadow-lg shadow-accent/25 hover:scale-[1.02] active:scale-[0.98] inline-flex items-center gap-2 disabled:opacity-70"
          >
            {busy && <Spinner size="sm" className="text-white" />}
            <span>
              {subscription.subscribed
                ? "Manage Pro Plan"
                : busy
                ? "Please wait a moment…"
                : "Subscribe for $20 / month"}
            </span>
          </button>
          <a
            href="#demo"
            className="rounded-xl border border-line bg-white px-5 py-3.5 font-semibold text-xs text-ink hover:bg-paper transition"
          >
            Try Interactive Demo ↓
          </a>
        </div>

        <div className="flex items-center gap-6 pt-2 text-xs text-muted font-medium">
          <div className="flex items-center gap-1.5">
            <span className="text-emerald-600 font-bold">✓</span>
            <span>Sub-16ms typing latency</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="text-emerald-600 font-bold">✓</span>
            <span>End-to-end encrypted</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="text-emerald-600 font-bold">✓</span>
            <span>30-day money-back guarantee</span>
          </div>
        </div>
      </div>

      <div className="rounded-3xl border border-line bg-white p-6 shadow-xl space-y-5 relative overflow-hidden group">
        <div className="flex items-center justify-between border-b border-line pb-3">
          <div className="flex items-center gap-2">
            <span className="h-3 w-3 rounded-full bg-rose-400" />
            <span className="h-3 w-3 rounded-full bg-amber-400" />
            <span className="h-3 w-3 rounded-full bg-emerald-400" />
            <span className="text-[11px] font-mono text-muted ml-2">cloudnotes://workspace</span>
          </div>
          <span className="text-[10px] font-bold uppercase tracking-wider text-accent bg-accent/10 px-2 py-0.5 rounded-full">
            {session ? "Workspace Active" : "Instant Cloud Notes"}
          </span>
        </div>

        {session ? (
          <div className="space-y-4">
            <div className="p-4 rounded-2xl bg-paper border border-line space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-ink">Signed in as</span>
                <span className="text-[11px] px-2 py-0.5 rounded-full bg-accent/10 text-accent font-bold inline-flex items-center gap-1">
                  {subLoading ? (
                    <>
                      <Spinner size="xs" className="text-accent" />
                      <span>Checking plan…</span>
                    </>
                  ) : (
                    planBadgeText
                  )}
                </span>
              </div>
              <p className="font-mono text-xs text-muted truncate">{session.user.email}</p>
              <div className="pt-2 flex items-center justify-between text-xs text-ink/80 border-t border-line/60">
                <span>Stored Notes</span>
                <span className="font-bold font-mono inline-flex items-center gap-1.5">
                  {notesLoading ? (
                    <>
                      <Spinner size="xs" className="text-accent" />
                      <span className="font-sans font-medium text-muted">Syncing…</span>
                    </>
                  ) : (
                    <>
                      {planInfo.count} {planInfo.limit ? `/ ${planInfo.limit} max` : "unlimited"}
                    </>
                  )}
                </span>
              </div>
            </div>

            {(subLoading || notesLoading) && (
              <LoadingNotice
                inline
                message={
                  subWakingUp
                    ? "Server is waking up, please wait…"
                    : "Syncing your workspace — please wait a moment…"
                }
              />
            )}

            {!subLoading && subError && (
              <div className="p-2.5 rounded-xl bg-amber-50 border border-amber-200 flex items-center justify-between gap-2 text-xs text-amber-900">
                <span>{subError}</span>
                <button
                  type="button"
                  onClick={onRetrySubscription}
                  className="px-2.5 py-1 rounded-lg bg-amber-600 text-white font-semibold hover:bg-amber-700 transition shrink-0"
                >
                  Retry
                </button>
              </div>
            )}

            <div className="grid grid-cols-2 gap-3">
              <button
                disabled={creatingNote}
                onClick={() => {
                  onCreateNote();
                  const el = document.getElementById("demo");
                  if (el) el.scrollIntoView({ behavior: "smooth" });
                }}
                className="py-3 px-4 rounded-xl bg-accent text-white font-bold text-xs hover:bg-accent-dark transition flex items-center justify-center gap-1.5 shadow-md shadow-accent/20 disabled:opacity-70"
              >
                {creatingNote ? (
                  <>
                    <Spinner size="xs" className="text-white" />
                    <span>Please wait…</span>
                  </>
                ) : (
                  <span>+ New Note</span>
                )}
              </button>
              <a
                href="#demo"
                className="py-3 px-4 rounded-xl border border-line bg-paper hover:bg-white text-ink font-semibold text-xs transition flex items-center justify-center text-center"
              >
                Open Workspace ↓
              </a>
            </div>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="space-y-2">
              <h3 className="font-display text-lg font-bold text-ink">Free Personal Workspace</h3>
              <p className="text-xs text-muted leading-relaxed">
                Write in distraction-free Markdown, search with zero latency, and organize your ideas seamlessly.
              </p>
            </div>

            <div className="space-y-2 p-3 bg-paper rounded-xl border border-line text-xs font-medium text-ink/90">
              <div className="flex items-center gap-2">
                <span className="text-accent font-bold">✓</span>
                <span>10 Personal Notes included on Free Tier</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-accent font-bold">✓</span>
                <span>800ms Cloud Autosave with version history</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-accent font-bold">✓</span>
                <span>Pro upgrade available for unlimited notes</span>
              </div>
            </div>

            <div className="pt-1 flex items-center gap-3">
              <button
                onClick={onOpenSignup}
                className="flex-1 py-3 rounded-xl bg-accent text-white font-bold text-xs hover:bg-accent-dark transition text-center shadow-md shadow-accent/20"
              >
                Get Started Free →
              </button>
              <a
                href="#demo"
                className="py-3 px-4 rounded-xl border border-line bg-paper hover:bg-white text-xs font-semibold text-ink transition text-center"
              >
                View Demo
              </a>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

export function ProductsSection({ selectedProduct, setSelectedProduct, onSubscribe }) {
  const prod = PRODUCTS_LIST.find((p) => p.id === selectedProduct) || PRODUCTS_LIST[0];

  return (
    <section id="products" className="space-y-8 scroll-mt-24">
      <div className="text-center max-w-2xl mx-auto space-y-2">
        <span className="text-xs font-bold uppercase tracking-wider text-accent">Product Suite</span>
        <h2 className="font-display text-3xl font-bold text-ink md:text-4xl">
          Everything you need to capture, organize, and create.
        </h2>
        <p className="text-sm text-muted">
          Four specialized products unified under one seamless subscription.
        </p>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 border-b border-line pb-4">
        {PRODUCTS_LIST.map((p) => {
          const active = selectedProduct === p.id;
          return (
            <button
              key={p.id}
              onClick={() => setSelectedProduct(p.id)}
              className={`p-3.5 rounded-2xl text-left transition border ${
                active ? "bg-white border-accent shadow-sm" : "bg-paper/80 border-line hover:bg-white"
              }`}
            >
              <span className="text-[10px] font-bold uppercase tracking-wider text-accent block mb-1">
                {p.badge}
              </span>
              <p className="font-display font-bold text-xs text-ink">{p.title}</p>
            </button>
          );
        })}
      </div>

      <div className="bg-white rounded-3xl border border-line p-8 shadow-sm grid md:grid-cols-12 gap-8 items-center">
        <div className="md:col-span-6 space-y-4">
          <span className="text-xs font-bold uppercase px-3 py-1 rounded-full bg-accent/10 text-accent inline-block">
            {prod.badge}
          </span>
          <h3 className="font-display text-2xl font-bold text-ink">{prod.previewHeadline}</h3>
          <p className="text-sm text-muted leading-relaxed">{prod.previewSnippet}</p>

          <div className="space-y-2 pt-2">
            {prod.features.map((f, i) => (
              <div key={i} className="flex items-center gap-2 text-xs font-medium text-ink">
                <span className="text-accent font-bold">✓</span>
                <span>{f}</span>
              </div>
            ))}
          </div>

          <div className="pt-4">
            <button
              onClick={onSubscribe}
              className="px-5 py-2.5 rounded-xl bg-ink text-white font-semibold text-xs hover:bg-black transition shadow-sm"
            >
              Included with $20/mo Pro Plan →
            </button>
          </div>
        </div>

        <div className="md:col-span-6 bg-paper rounded-2xl border border-line p-6 shadow-inner font-mono text-xs space-y-3">
          <div className="flex items-center justify-between pb-2 border-b border-line/60">
            <div className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-red-400" />
              <span className="h-2.5 w-2.5 rounded-full bg-amber-400" />
              <span className="h-2.5 w-2.5 rounded-full bg-emerald-400" />
            </div>
            <span className="text-[10px] text-muted">cloudnotes://app/{prod.id}</span>
          </div>

          <div className="space-y-2 text-ink/80 text-[11px] leading-relaxed">
            <p className="font-bold text-ink"># {prod.title}</p>
            <p className="text-muted italic">{prod.tagline}</p>
            <div className="p-3 bg-white rounded-xl border border-line font-sans text-xs">
              {prod.previewSnippet}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

export function PricingSection({ session, subscription, busy, onSubscribe, onOpenSignup }) {
  const plans = [
    {
      name: "Starter Tier",
      price: "$0",
      period: "forever free",
      desc: "Ideal for personal thought capture and daily journals.",
      features: [
        "Up to 10 personal notes",
        "Sync across 2 devices",
        "Standard markdown & code blocks",
        "Community & chat support",
      ],
      cta: session && !subscription.subscribed ? "Current Active Plan" : "Get Started Free",
      action: () => {
        if (!session) onOpenSignup();
      },
      featured: false,
    },
    {
      name: "CloudNotes Pro",
      price: "$20",
      period: "per month",
      desc: "The complete professional workspace with unlimited sync and priority support.",
      features: [
        "Unlimited notes & notebooks",
        "Instant sync across unlimited devices",
        "CloudNotes AI Copilot integrated",
        "Full version history & snapshot restores",
        "Fast billing & chat assistance in widget",
      ],
      cta: subscription.subscribed
        ? "Active Pro Plan ✓"
        : busy
        ? "Opening Checkout…"
        : "Subscribe for $20 / month",
      action: onSubscribe,
      featured: true,
      badge: "Recommended",
    },
    {
      name: "Team & Enterprise",
      price: "$45",
      period: "per user / month (Coming Soon)",
      desc: "Planned for engineering organizations and research teams. Reach out via support for early access.",
      features: [
        "Everything in CloudNotes Pro",
        "Shared team workspaces (Roadmap)",
        "Centralized seat & invoice management (Roadmap)",
        "Priority human support onboarding",
      ],
      cta: "Inquire via Support Chat",
      action: () => window.dispatchEvent(new CustomEvent("cloudnotes_open_support")),
      featured: false,
    },
  ];

  return (
    <section id="pricing" className="space-y-8 scroll-mt-24">
      <div className="text-center max-w-xl mx-auto space-y-2">
        <span className="text-xs font-bold uppercase tracking-wider text-accent">Transparent Pricing</span>
        <h2 className="font-display text-3xl font-bold text-ink md:text-4xl">
          Simple, predictable plans.
        </h2>
        <p className="text-sm text-muted">
          Need to cancel or ask about a refund? Use the support chat in the bottom right corner anytime.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {plans.map((p, idx) => (
          <div
            key={idx}
            className={`rounded-3xl border p-8 shadow-sm flex flex-col justify-between transition-all ${
              p.featured
                ? "bg-white border-accent ring-2 ring-accent/20 relative"
                : "bg-white/80 border-line hover:border-line/80"
            }`}
          >
            <div>
              <div className="flex items-center justify-between mb-3">
                <h3 className="font-display text-xl font-bold text-ink">{p.name}</h3>
                {p.badge && (
                  <span className="text-[10px] font-bold px-2.5 py-0.5 rounded-full bg-accent text-white uppercase">
                    {p.badge}
                  </span>
                )}
              </div>

              <p className="text-xs text-muted leading-relaxed mb-6">{p.desc}</p>

              <div className="flex items-baseline gap-1.5 mb-6">
                <span className="font-display text-4xl font-extrabold text-ink">{p.price}</span>
                <span className="text-xs text-muted font-medium">{p.period}</span>
              </div>

              <div className="space-y-2.5 text-xs text-ink/90 border-t border-line/60 pt-5">
                {p.features.map((f, i) => (
                  <div key={i} className="flex items-start gap-2">
                    <span className="text-accent font-bold">✓</span>
                    <span className="leading-tight">{f}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="pt-8">
              <button
                onClick={p.action}
                disabled={p.featured && busy}
                className={`w-full py-3 rounded-xl text-xs font-bold transition shadow-sm inline-flex items-center justify-center gap-2 disabled:opacity-70 ${
                  p.featured
                    ? "bg-accent text-white hover:bg-accent-dark shadow-accent/25"
                    : "bg-paper border border-line text-ink hover:bg-white"
                }`}
              >
                {p.featured && busy && <Spinner size="xs" className="text-white" />}
                <span>{p.featured && busy ? "Please wait a moment…" : p.cta}</span>
              </button>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

export function FaqSection({ activeFaq, setActiveFaq }) {
  return (
    <section id="faq" className="space-y-6 max-w-3xl mx-auto scroll-mt-24">
      <div className="text-center space-y-2">
        <span className="text-xs font-bold uppercase tracking-wider text-accent">Got Questions?</span>
        <h2 className="font-display text-3xl font-bold text-ink">Frequently Asked Questions</h2>
      </div>

      <div className="space-y-3">
        {FAQS.map((f, i) => {
          const isOpen = activeFaq === i;
          return (
            <div
              key={i}
              className="rounded-2xl border border-line bg-white overflow-hidden shadow-sm transition"
            >
              <button
                type="button"
                aria-expanded={isOpen}
                onClick={() => setActiveFaq(isOpen ? null : i)}
                className="w-full p-5 text-left flex items-center justify-between text-xs font-bold text-ink hover:bg-paper/50 transition cursor-pointer"
              >
                <span>{f.q}</span>
                <span className="text-muted ml-4">{isOpen ? "−" : "+"}</span>
              </button>
              {isOpen && (
                <div className="px-5 pb-5 text-xs text-muted leading-relaxed border-t border-line/50 pt-3">
                  {f.a}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}

export function AppFooter({ onOpenLegal }) {
  return (
    <footer className="border-t border-line py-8 pb-24 sm:pb-10 bg-white/50 text-xs text-muted">
      <div className="max-w-6xl mx-auto px-4 sm:px-6 flex flex-col md:flex-row items-center justify-between gap-4">
        <div className="flex items-center gap-2">
          <div className="h-6 w-6 rounded-lg bg-accent text-white flex items-center justify-center font-display font-black text-xs">
            C
          </div>
          <span className="font-display font-bold text-ink text-sm">CloudNotes Inc.</span>
        </div>
        <nav aria-label="Footer navigation" className="flex flex-wrap items-center justify-center gap-4 sm:gap-6 font-medium text-ink">
          <a href="#pricing" className="hover:text-accent transition">Pricing</a>
          <a href="#faq" className="hover:text-accent transition">FAQ</a>
          <a
            href="#support"
            onClick={(e) => {
              e.preventDefault();
              window.dispatchEvent(new CustomEvent("cloudnotes_open_support"));
            }}
            className="hover:text-accent transition"
          >
            Support
          </a>
          <a
            href="#privacy"
            onClick={(e) => {
              e.preventDefault();
              onOpenLegal("privacy");
            }}
            className="hover:text-accent transition"
          >
            Privacy Policy
          </a>
          <a
            href="#terms"
            onClick={(e) => {
              e.preventDefault();
              onOpenLegal("terms");
            }}
            className="hover:text-accent transition"
          >
            Terms of Service
          </a>
        </nav>
        <span className="text-center">© 2026 CloudNotes. Distraction-free workspace for modern thinkers.</span>
      </div>
    </footer>
  );
}
