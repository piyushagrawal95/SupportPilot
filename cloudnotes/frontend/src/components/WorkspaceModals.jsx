import { Spinner, LoadingNotice } from "./Spinner";

export function LegalModal({ legalModal, onClose }) {
  if (!legalModal) return null;
  return (
    <div role="dialog" aria-modal="true" className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white border border-line rounded-2xl max-w-lg w-full p-6 shadow-2xl space-y-4 text-xs text-ink">
        <div className="flex items-center justify-between border-b border-line pb-3">
          <h3 className="font-display text-lg font-bold">
            {legalModal === "privacy" ? "CloudNotes Privacy Policy" : "CloudNotes Terms of Service"}
          </h3>
          <button type="button" onClick={onClose} className="text-muted hover:text-ink p-1 cursor-pointer">
            ✕
          </button>
        </div>
        {legalModal === "privacy" ? (
          <div className="space-y-2.5 text-muted leading-relaxed">
            <p>CloudNotes collects only the account email and workspace notes you explicitly create, authenticated via Supabase JWT.</p>
            <p>Billing and subscription payments are processed securely by Stripe; card numbers are never stored on CloudNotes servers.</p>
            <p>Support conversations are isolated strictly to your signed-in account and reviewed only by authorized SupportPilot staff. Account deletion requests are always handled by a human support specialist.</p>
          </div>
        ) : (
          <div className="space-y-2.5 text-muted leading-relaxed">
            <p>CloudNotes Pro is billed at $20/month via Stripe. Standard cancellation ends your plan at the end of the current billing period.</p>
            <p>Refund policy: full refund within 7 days of payment; prorated unused-period refund within 8–30 days; duplicate charges refunded in full within 60 days. Refunds always return to the original payment method.</p>
            <p>Abusive automation, unauthorized account access attempts, or payment fraud may result in human review and account suspension.</p>
          </div>
        )}
        <div className="flex justify-end pt-2">
          <button type="button" onClick={onClose} className="px-4 py-2 rounded-xl bg-accent text-white font-semibold cursor-pointer">
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

export function AccountModal({
  open,
  session,
  subscription,
  cancelEndDate,
  subLoading,
  subWakingUp,
  subError,
  onRetrySubscription,
  busy,
  onUpgrade,
  onClose,
}) {
  if (!open || !session) return null;
  return (
    <div className="fixed inset-0 z-50 overflow-y-auto overscroll-contain bg-black/60 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="my-auto bg-white border border-line rounded-3xl p-6 sm:p-8 max-w-md w-full shadow-2xl space-y-6">
          <div className="flex items-center justify-between border-b border-line pb-4">
            <div>
              <h3 className="font-display text-2xl font-bold text-ink">Your Account</h3>
              <p className="text-xs text-muted">CloudNotes Workspace Membership</p>
            </div>
            <button
              onClick={onClose}
              className="text-muted hover:text-ink text-sm p-1.5 rounded-full hover:bg-paper transition"
            >
              ✕
            </button>
          </div>

          <dl className="space-y-3.5 text-xs">
            <div className="flex justify-between py-2 border-b border-line/50">
              <dt className="text-muted font-medium">Email Address</dt>
              <dd className="font-semibold text-ink">{session.user.email}</dd>
            </div>
            <div className="flex justify-between py-2 border-b border-line/50">
              <dt className="text-muted font-medium">Current Subscription</dt>
              <dd className="font-bold text-accent font-sans">
                {subscription.cancel_at_period_end
                  ? `${subscription.plan} (Cancels on ${cancelEndDate || "period end"})`
                  : subscription.plan}
              </dd>
            </div>
            <div className="flex justify-between py-2">
              <dt className="text-muted font-medium">Billed Rate</dt>
              <dd className="font-semibold text-ink">{subscription.price}</dd>
            </div>
          </dl>

          {subLoading && subWakingUp && (
            <LoadingNotice inline message="Server is waking up, please wait…" />
          )}

          {!subLoading && subError && (
            <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 flex items-center justify-between gap-2 text-xs text-amber-900">
              <span>{subError}</span>
              <button
                type="button"
                onClick={onRetrySubscription}
                className="px-3 py-1 rounded-lg bg-amber-600 text-white font-semibold hover:bg-amber-700 transition shrink-0"
              >
                Retry
              </button>
            </div>
          )}

          <div className="pt-2 space-y-2">
            {!subscription.subscribed ? (
              <button
                onClick={onUpgrade}
                disabled={busy}
                className="w-full py-3 rounded-xl bg-accent text-white font-bold text-xs hover:bg-accent-dark transition shadow-md shadow-accent/25 inline-flex items-center justify-center gap-2 disabled:opacity-70"
              >
                {busy && <Spinner size="xs" className="text-white" />}
                <span>{busy ? "Please wait a moment…" : "Upgrade to Pro ($20 / month)"}</span>
              </button>
            ) : subscription.cancel_at_period_end ? (
              <div className="p-3 bg-amber-50 rounded-xl border border-amber-200 text-xs text-amber-900 text-center">
                Your Pro plan stays active until {cancelEndDate || "the end of your current billing period"}, with no further charges.
              </div>
            ) : (
              <div className="p-3 bg-paper rounded-xl border border-line text-xs text-muted text-center">
                Your Pro plan is active. To change or cancel your subscription, click the chat in the bottom right corner.
              </div>
            )}
            <button
              onClick={onClose}
              className="w-full py-2.5 rounded-xl border border-line text-xs font-semibold text-muted hover:text-ink transition"
            >
              Close
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export function ProPromptModal({ proPrompt, busy, onUpgrade, onClose }) {
  if (!proPrompt) return null;
  return (
    <div className="fixed inset-0 z-50 overflow-y-auto overscroll-contain bg-black/60 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="my-auto bg-white border border-line rounded-3xl p-6 sm:p-8 max-w-md w-full shadow-2xl space-y-6">
          <div className="flex items-center justify-between border-b border-line pb-4">
            <div className="flex items-center gap-2.5">
              <div className="h-8 w-8 rounded-xl bg-accent/10 text-accent flex items-center justify-center font-bold text-sm">
                ✨
              </div>
              <div>
                <h3 className="font-display text-xl font-bold text-ink">{proPrompt.title}</h3>
                <span className="text-[10px] uppercase font-bold tracking-wider text-accent">CloudNotes Pro</span>
              </div>
            </div>
            <button
              onClick={onClose}
              className="text-muted hover:text-ink text-sm p-1.5 rounded-full hover:bg-paper transition"
            >
              ✕
            </button>
          </div>

          <p className="text-xs text-muted leading-relaxed">{proPrompt.message}</p>

          <div className="p-4 bg-paper rounded-2xl border border-line space-y-2 text-xs">
            <span className="font-bold text-ink block text-[11px] uppercase tracking-wider">
              What you get with Pro ($20/month):
            </span>
            <div className="space-y-1.5 text-muted">
              <div className="flex items-center gap-2">
                <span className="text-accent font-bold">✓</span>
                <span>Unlimited personal notes (no 10-note limit)</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-accent font-bold">✓</span>
                <span>Pin important notes & create custom tags</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-accent font-bold">✓</span>
                <span>1-click Markdown document export</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-accent font-bold">✓</span>
                <span>Instant multi-device cloud synchronization</span>
              </div>
            </div>
          </div>

          <div className="pt-2 space-y-2">
            <button
              onClick={onUpgrade}
              disabled={busy}
              className="w-full py-3 rounded-xl bg-accent text-white font-bold text-xs hover:bg-accent-dark transition shadow-md shadow-accent/25 inline-flex items-center justify-center gap-2 disabled:opacity-70"
            >
              {busy && <Spinner size="xs" className="text-white" />}
              <span>{busy ? "Please wait a moment…" : "Upgrade to Pro ($20 / month)"}</span>
            </button>
            <button
              onClick={onClose}
              className="w-full py-2.5 rounded-xl border border-line text-xs font-semibold text-muted hover:text-ink transition"
            >
              Maybe Later
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export function AiGeneratorModal({
  open,
  aiPrompt,
  setAiPrompt,
  aiStyle,
  setAiStyle,
  aiGenerating,
  aiError,
  onGenerate,
  onClose,
}) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 overflow-y-auto overscroll-contain bg-black/60 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="my-auto bg-white border border-line rounded-3xl p-6 sm:p-8 max-w-lg w-full shadow-2xl space-y-6">
          <div className="flex items-center justify-between border-b border-line pb-4">
            <div className="flex items-center gap-2.5">
              <div className="h-9 w-9 rounded-xl bg-purple-100 text-purple-700 flex items-center justify-center font-bold text-base shadow-sm">
                ✨
              </div>
              <div>
                <h3 className="font-display text-xl font-bold text-ink">AI Note Generator</h3>
                <p className="text-[11px] text-muted">CloudNotes Copilot • Powered by Groq LLM</p>
              </div>
            </div>
            <button
              onClick={onClose}
              className="text-muted hover:text-ink text-sm p-1.5 rounded-full hover:bg-paper transition"
            >
              ✕
            </button>
          </div>

          <div className="space-y-4">
            <div className="space-y-1.5">
              <label className="text-xs font-bold text-ink">What should this note be about?</label>
              <textarea
                rows={4}
                value={aiPrompt}
                onChange={(e) => setAiPrompt(e.target.value)}
                placeholder="e.g. 'Overview of Kubernetes vs Docker Swarm with pros, cons and architecture', or paste messy meeting notes / rough ideas here..."
                className="w-full bg-paper rounded-xl p-3 text-xs border border-line text-ink placeholder:text-muted focus:outline-none focus:bg-white focus:border-accent transition resize-none"
              />
            </div>

            <div className="space-y-2">
              <label className="text-xs font-bold text-ink">Note Format / Style</label>
              <div className="grid grid-cols-2 gap-2 text-xs">
                {[
                  { id: "notes", label: "📝 Structured Notes", desc: "Headings & key takeaways" },
                  { id: "summary", label: "⚡ Executive Summary", desc: "Core points & bullet takeaways" },
                  { id: "action_items", label: "✅ Action Items", desc: "Tasks & to-do checklist" },
                  { id: "study_guide", label: "📚 Study Guide", desc: "Definitions & key concepts" },
                ].map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => setAiStyle(s.id)}
                    className={`p-2.5 rounded-xl border text-left transition ${
                      aiStyle === s.id
                        ? "bg-purple-50 border-purple-400 text-purple-900 shadow-xs"
                        : "bg-paper/70 border-line text-muted hover:bg-white"
                    }`}
                  >
                    <p className="font-bold text-[11px] text-ink">{s.label}</p>
                    <p className="text-[10px] text-muted">{s.desc}</p>
                  </button>
                ))}
              </div>
            </div>

            {aiGenerating && (
              <LoadingNotice inline message="Generating your note with AI — please wait a moment…" />
            )}

            {aiError && (
              <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700">
                {aiError}
              </div>
            )}
          </div>

          <div className="pt-2 flex items-center justify-end gap-3 border-t border-line/60">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2.5 rounded-xl border border-line text-xs font-semibold text-muted hover:text-ink transition"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={onGenerate}
              disabled={aiGenerating || !aiPrompt.trim()}
              className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-700 hover:to-indigo-700 text-white font-bold text-xs transition shadow-md shadow-purple-500/20 disabled:opacity-50 flex items-center gap-2 cursor-pointer"
            >
              {aiGenerating ? (
                <>
                  <Spinner size="xs" className="text-white" />
                  <span>Please wait a moment…</span>
                </>
              ) : (
                <>
                  <span>✨</span>
                  <span>Generate Note</span>
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export function AiAssistPreviewModal({ preview, onConfirm, onCancel }) {
  if (!preview) return null;
  const actionLabels = {
    polish: "Polish & Fix Grammar",
    expand: "Expand Details",
    summarize: "Add Executive Summary",
    action_items: "Extract Action Items",
  };
  return (
    <div role="dialog" aria-modal="true" className="fixed inset-0 z-50 overflow-y-auto overscroll-contain bg-black/60 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="my-auto bg-white border border-line rounded-3xl p-6 sm:p-8 max-w-3xl w-full shadow-2xl space-y-5">
          <div className="flex items-center justify-between border-b border-line pb-4">
            <div>
              <h3 className="font-display text-lg font-bold text-ink">
                Review AI Assist Changes
              </h3>
              <p className="text-xs text-muted">
                {actionLabels[preview.action] || preview.action} — preview before updating your note
              </p>
            </div>
            <button
              type="button"
              onClick={onCancel}
              className="text-muted hover:text-ink text-sm p-1.5 rounded-full hover:bg-paper transition"
            >
              ✕
            </button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
            <div className="space-y-1.5">
              <p className="font-bold text-muted uppercase tracking-wide text-[10px]">Current Note</p>
              <pre className="whitespace-pre-wrap break-words bg-paper border border-line rounded-xl p-3 max-h-72 overflow-y-auto font-sans text-ink/80 leading-relaxed">
                {preview.originalBody}
              </pre>
            </div>
            <div className="space-y-1.5">
              <p className="font-bold text-purple-700 uppercase tracking-wide text-[10px]">AI Proposal</p>
              <pre className="whitespace-pre-wrap break-words bg-purple-50/50 border border-purple-200 rounded-xl p-3 max-h-72 overflow-y-auto font-sans text-ink leading-relaxed">
                {preview.proposedBody}
              </pre>
            </div>
          </div>

          <div className="pt-2 flex items-center justify-end gap-3 border-t border-line/60">
            <button
              type="button"
              onClick={onCancel}
              className="px-4 py-2.5 rounded-xl border border-line text-xs font-semibold text-muted hover:text-ink transition cursor-pointer"
            >
              Keep Original
            </button>
            <button
              type="button"
              onClick={onConfirm}
              className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-700 hover:to-indigo-700 text-white font-bold text-xs transition shadow-md shadow-purple-500/20 cursor-pointer"
            >
              Apply to Note
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
