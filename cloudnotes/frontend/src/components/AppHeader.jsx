import { Spinner } from "./Spinner";

export default function AppHeader({
  notice,
  toneClass,
  onDismissNotice,
  mobileMenuOpen,
  setMobileMenuOpen,
  authChecking,
  session,
  subLoading,
  planBadgeText,
  onOpenAccount,
  onSignOut,
  onOpenAuth,
}) {
  return (
    <>
      {notice && (
        <div
          className={`py-2.5 px-4 text-center text-xs font-semibold border-b ${toneClass} flex items-center justify-center gap-2`}
        >
          <span>{notice.text}</span>
          {notice.onAction && notice.actionLabel && (
            <button
              type="button"
              onClick={notice.onAction}
              className="px-2.5 py-0.5 rounded-lg bg-white/80 border border-current/25 text-[11px] font-bold hover:bg-white transition cursor-pointer"
            >
              {notice.actionLabel}
            </button>
          )}
          <button onClick={onDismissNotice} className="ml-2 font-bold hover:opacity-75">
            ✕
          </button>
        </div>
      )}

      <header className="border-b border-line bg-paper/95 backdrop-blur sticky top-0 z-40">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-2 px-3 sm:px-6 py-3 sm:py-4">
          <div className="flex items-center gap-2 sm:gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileMenuOpen((v) => !v)}
              aria-label="Toggle navigation menu"
              aria-expanded={mobileMenuOpen}
              className="md:hidden p-1.5 rounded-lg border border-line bg-white text-ink hover:border-accent shrink-0 cursor-pointer"
            >
              <svg className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24">
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d={mobileMenuOpen ? "M6 18L18 6M6 6l12 12" : "M4 6h16M4 12h16M4 18h16"}
                />
              </svg>
            </button>
            <div className="h-8 w-8 sm:h-9 sm:w-9 rounded-xl bg-accent text-white flex items-center justify-center font-display font-black text-base sm:text-xl shadow-md shadow-accent/20 shrink-0">
              C
            </div>
            <span className="font-display text-lg sm:text-2xl font-bold tracking-tight text-ink truncate">
              CloudNotes
            </span>
          </div>

          <nav className="hidden md:flex items-center gap-7 text-xs font-semibold text-muted">
            <a href="#products" className="hover:text-ink transition">Products</a>
            <a href="#demo" className="hover:text-ink transition">Live Workspace</a>
            <a href="#pricing" className="hover:text-ink transition">Pricing</a>
            <a href="#faq" className="hover:text-ink transition">FAQ</a>
          </nav>

          <div className="flex items-center gap-1.5 sm:gap-3 shrink-0">
            {authChecking ? (
              <div className="flex items-center gap-2 rounded-xl border border-line bg-white px-3 py-1.5 text-xs font-medium text-muted">
                <Spinner size="xs" className="text-accent" />
                <span className="hidden sm:inline">Please wait…</span>
              </div>
            ) : session ? (
              <div className="flex items-center gap-1.5 sm:gap-2">
                <button
                  onClick={onOpenAccount}
                  className="rounded-xl border border-line bg-white px-2.5 sm:px-3.5 py-1.5 text-xs font-semibold text-ink hover:border-accent transition flex items-center gap-1.5 sm:gap-2 shadow-sm max-w-[175px] sm:max-w-none"
                >
                  <span className="h-2 w-2 rounded-full bg-emerald-500 shrink-0" />
                  <span className="max-w-[75px] sm:max-w-[120px] truncate">{session.user.email}</span>
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-accent/10 text-accent font-bold inline-flex items-center gap-1 shrink-0">
                    {subLoading ? (
                      <>
                        <Spinner size="xs" className="text-accent" />
                        <span className="hidden sm:inline">Syncing…</span>
                      </>
                    ) : (
                      planBadgeText
                    )}
                  </span>
                </button>
                <button
                  onClick={onSignOut}
                  className="rounded-xl border border-line px-2.5 sm:px-3 py-1.5 text-xs font-semibold text-muted hover:text-rose-600 hover:bg-white transition whitespace-nowrap"
                >
                  Log out
                </button>
              </div>
            ) : (
              <div className="flex items-center gap-1 sm:gap-2">
                <button
                  onClick={() => onOpenAuth("login")}
                  className="whitespace-nowrap shrink-0 px-2.5 sm:px-3.5 py-1.5 text-xs font-semibold text-ink hover:text-accent transition cursor-pointer"
                >
                  Sign In
                </button>
                <button
                  onClick={() => onOpenAuth("signup")}
                  className="whitespace-nowrap shrink-0 rounded-xl bg-[#635BFF] hover:bg-[#5248F5] px-2.5 sm:px-4 py-1.5 sm:py-2 text-xs font-semibold text-white transition shadow-xs cursor-pointer"
                >
                  <span className="sm:hidden">Get Started</span>
                  <span className="hidden sm:inline">Get Started Free</span>
                </button>
              </div>
            )}
          </div>
        </div>

        {mobileMenuOpen && (
          <nav
            aria-label="Mobile navigation"
            className="md:hidden border-t border-line bg-white px-4 py-3 flex flex-col gap-2 text-xs font-semibold text-ink"
          >
            <a href="#products" onClick={() => setMobileMenuOpen(false)} className="py-1.5 hover:text-accent">Products</a>
            <a href="#demo" onClick={() => setMobileMenuOpen(false)} className="py-1.5 hover:text-accent">Live Workspace</a>
            <a href="#pricing" onClick={() => setMobileMenuOpen(false)} className="py-1.5 hover:text-accent">Pricing</a>
            <a href="#faq" onClick={() => setMobileMenuOpen(false)} className="py-1.5 hover:text-accent">FAQ</a>
          </nav>
        )}
      </header>
    </>
  );
}
