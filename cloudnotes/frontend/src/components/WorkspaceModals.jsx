import { useState } from "react";
import { Spinner, LoadingNotice } from "./Spinner";
import PasswordChecklist from "./PasswordChecklist";
import { checkPasswordRules, PASSWORD_POLICY_MESSAGE } from "../utils/passwordRules";

export function LegalModal({ legalModal, onClose }) {
  if (!legalModal) return null;
  return (
    <div role="dialog" aria-modal="true" className="fixed inset-0 z-[60] bg-black/60 backdrop-blur-xs flex items-center justify-center p-4">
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
  devices = [],
  deviceLimit = 2,
  currentDeviceId = "",
  devicesLoading = false,
  onRefreshDevices,
  onRevokeDevice,
  onUpdateProfileName,
  onUpdatePassword,
  onRequestAccountDeletion,
}) {
  const [tab, setTab] = useState("overview"); // "overview" | "security" | "devices"
  const [fullName, setFullName] = useState(session?.user?.user_metadata?.full_name || "");
  const [profileBusy, setProfileBusy] = useState(false);
  const [profileMsg, setProfileMsg] = useState(null);

  const [newPassword, setNewPassword] = useState("");
  const [pwBusy, setPwBusy] = useState(false);
  const [pwMsg, setPwMsg] = useState(null);

  const [revokingId, setRevokingId] = useState(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteMsg, setDeleteMsg] = useState(null);

  if (!open || !session) return null;

  const handleSaveName = async (e) => {
    e.preventDefault();
    if (!onUpdateProfileName || profileBusy) return;
    const clean = fullName.trim();
    if (clean.length < 2) {
      setProfileMsg({ ok: false, text: "Please enter at least 2 characters for your name." });
      return;
    }
    setProfileBusy(true);
    setProfileMsg(null);
    const res = await onUpdateProfileName(clean);
    setProfileMsg(res);
    setProfileBusy(false);
  };

  const handleSavePassword = async (e) => {
    e.preventDefault();
    if (!onUpdatePassword || pwBusy) return;
    if (!checkPasswordRules(newPassword).isValid) {
      setPwMsg({ ok: false, text: PASSWORD_POLICY_MESSAGE });
      return;
    }
    setPwBusy(true);
    setPwMsg(null);
    const res = await onUpdatePassword(newPassword);
    setPwMsg(res);
    if (res?.ok) setNewPassword("");
    setPwBusy(false);
  };

  const handleDeleteRequest = async () => {
    if (!onRequestAccountDeletion || deleteBusy) return;
    setDeleteBusy(true);
    setDeleteMsg(null);
    const res = await onRequestAccountDeletion();
    setDeleteMsg(res);
    setDeleteBusy(false);
    if (res?.ok) setConfirmDelete(false);
  };

  return (
    <div role="dialog" aria-modal="true" aria-label="Your Account" className="fixed inset-0 z-[60] overflow-y-auto overscroll-contain bg-black/60 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="my-auto bg-white border border-line rounded-3xl p-6 sm:p-8 max-w-lg w-full shadow-2xl space-y-5">
          <div className="flex items-center justify-between border-b border-line pb-4">
            <div>
              <h3 className="font-display text-2xl font-bold text-ink">Your Account</h3>
              <p className="text-xs text-muted">CloudNotes Membership, Profile &amp; Devices</p>
            </div>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close account modal"
              className="text-muted hover:text-ink text-sm p-1.5 rounded-full hover:bg-paper transition cursor-pointer"
            >
              ✕
            </button>
          </div>

          <div className="flex bg-paper p-1 rounded-xl border border-line text-xs font-semibold">
            {[
              { id: "overview", label: "Plan & Profile" },
              { id: "security", label: "Password & Data" },
              { id: "devices", label: `Devices (${devices.length}${deviceLimit ? `/${deviceLimit}` : ""})` },
            ].map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className={`flex-1 py-2 rounded-lg transition cursor-pointer ${
                  tab === t.id ? "bg-white text-ink shadow-xs" : "text-muted hover:text-ink"
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          {tab === "overview" && (
            <div className="space-y-5">
              <dl className="space-y-3 text-xs">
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

              <form onSubmit={handleSaveName} className="space-y-2 pt-2 border-t border-line/60">
                <label className="block text-xs font-semibold text-ink">Display Name</label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Your full name"
                    maxLength={80}
                    className="flex-1 rounded-xl border border-line bg-paper px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent focus:bg-white"
                  />
                  <button
                    type="submit"
                    disabled={profileBusy}
                    className="px-3.5 py-2 rounded-xl bg-ink text-white text-xs font-semibold hover:bg-black transition disabled:opacity-60 cursor-pointer"
                  >
                    {profileBusy ? "Saving…" : "Save"}
                  </button>
                </div>
                {profileMsg && (
                  <p className={`text-[11px] font-medium ${profileMsg.ok ? "text-emerald-700" : "text-rose-700"}`}>
                    {profileMsg.text}
                  </p>
                )}
              </form>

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

              <div className="pt-1 space-y-2">
                {!subscription.subscribed ? (
                  <button
                    type="button"
                    onClick={onUpgrade}
                    disabled={busy}
                    className="w-full py-3 rounded-xl bg-accent text-white font-bold text-xs hover:bg-accent-dark transition shadow-md shadow-accent/25 inline-flex items-center justify-center gap-2 disabled:opacity-70 cursor-pointer"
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
              </div>
            </div>
          )}

          {tab === "security" && (
            <div className="space-y-5">
              <form onSubmit={handleSavePassword} className="space-y-3">
                <label className="block text-xs font-semibold text-ink">Change Password</label>
                <input
                  type="password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="Enter new strong password"
                  className="w-full rounded-xl border border-line bg-paper px-3 py-2 text-xs text-ink focus:outline-none focus:border-accent focus:bg-white"
                />
                <PasswordChecklist password={newPassword} />
                {pwMsg && (
                  <p className={`text-[11px] font-medium ${pwMsg.ok ? "text-emerald-700" : "text-rose-700"}`}>
                    {pwMsg.text}
                  </p>
                )}
                <button
                  type="submit"
                  disabled={pwBusy}
                  className="w-full py-2.5 rounded-xl bg-accent text-white font-bold text-xs hover:bg-accent-dark transition disabled:opacity-60 cursor-pointer"
                >
                  {pwBusy ? "Updating Password…" : "Update Password"}
                </button>
              </form>

              <div className="pt-4 border-t border-line space-y-2.5">
                <p className="text-xs font-bold text-rose-700">Account Deletion</p>
                <p className="text-[11px] text-muted leading-relaxed">
                  For billing &amp; security protection, account deletions are reviewed and completed by a human support specialist.
                </p>
                {deleteMsg && (
                  <div
                    className={`p-2.5 rounded-xl text-[11px] border ${
                      deleteMsg.ok
                        ? "bg-emerald-50 border-emerald-200 text-emerald-900"
                        : "bg-rose-50 border-rose-200 text-rose-800"
                    }`}
                  >
                    {deleteMsg.text}
                  </div>
                )}
                {!confirmDelete ? (
                  <button
                    type="button"
                    onClick={() => setConfirmDelete(true)}
                    className="px-3.5 py-2 rounded-xl border border-rose-200 bg-rose-50 text-rose-700 text-xs font-semibold hover:bg-rose-100 transition cursor-pointer"
                  >
                    Request Account Deletion
                  </button>
                ) : (
                  <div className="p-3 rounded-xl border border-rose-300 bg-rose-50 space-y-2.5">
                    <p className="text-[11px] font-semibold text-rose-900">
                      Confirm: Create an account deletion support request for {session.user.email}?
                    </p>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        disabled={deleteBusy}
                        onClick={handleDeleteRequest}
                        className="px-3 py-1.5 rounded-lg bg-rose-600 text-white text-xs font-semibold hover:bg-rose-700 disabled:opacity-60 cursor-pointer"
                      >
                        {deleteBusy ? "Submitting…" : "Yes, Submit Request"}
                      </button>
                      <button
                        type="button"
                        disabled={deleteBusy}
                        onClick={() => setConfirmDelete(false)}
                        className="px-3 py-1.5 rounded-lg bg-white border border-line text-xs font-semibold text-muted hover:text-ink cursor-pointer"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}

          {tab === "devices" && (
            <div className="space-y-3 text-xs">
              <div className="flex items-center justify-between">
                <p className="text-muted">
                  {deviceLimit
                    ? `Starter plan allows syncing up to ${deviceLimit} devices.`
                    : "Pro plan includes unlimited registered devices."}
                </p>
                {onRefreshDevices && (
                  <button
                    type="button"
                    onClick={onRefreshDevices}
                    className="text-accent font-semibold hover:underline cursor-pointer"
                  >
                    Refresh
                  </button>
                )}
              </div>

              {devicesLoading ? (
                <LoadingNotice inline message="Loading registered devices…" />
              ) : devices.length === 0 ? (
                <p className="p-4 rounded-xl bg-paper border border-line text-muted text-center">
                  No devices registered yet.
                </p>
              ) : (
                <div className="space-y-2 max-h-60 overflow-y-auto">
                  {devices.map((d) => {
                    const isCurrent = d.device_id === currentDeviceId;
                    return (
                      <div
                        key={d.device_id}
                        className="p-3 rounded-xl border border-line bg-paper flex items-center justify-between gap-2"
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-ink truncate">{d.device_name}</span>
                            {isCurrent && (
                              <span className="px-1.5 py-0.5 rounded bg-emerald-50 border border-emerald-200 text-emerald-700 text-[10px] font-semibold">
                                This device
                              </span>
                            )}
                          </div>
                          <p className="text-[10px] text-muted font-mono">
                            Last active: {d.last_seen_at ? new Date(d.last_seen_at).toLocaleString() : "Just now"}
                          </p>
                        </div>
                        {onRevokeDevice && (
                          <button
                            type="button"
                            disabled={revokingId === d.device_id}
                            onClick={async () => {
                              setRevokingId(d.device_id);
                              await onRevokeDevice(d.device_id);
                              setRevokingId(null);
                            }}
                            className="px-2.5 py-1 rounded-lg border border-rose-200 text-rose-700 hover:bg-rose-50 text-[11px] font-semibold shrink-0 cursor-pointer disabled:opacity-50"
                          >
                            {revokingId === d.device_id ? "…" : "Revoke"}
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          <button
            type="button"
            onClick={onClose}
            className="w-full py-2.5 rounded-xl border border-line text-xs font-semibold text-muted hover:text-ink transition cursor-pointer"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

export function ProPromptModal({ proPrompt, busy, onUpgrade, onClose }) {
  if (!proPrompt) return null;
  return (
    <div role="dialog" aria-modal="true" className="fixed inset-0 z-[60] overflow-y-auto overscroll-contain bg-black/60 backdrop-blur-sm animate-in fade-in duration-200">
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
    <div role="dialog" aria-modal="true" className="fixed inset-0 z-[60] overflow-y-auto overscroll-contain bg-black/60 backdrop-blur-sm animate-in fade-in duration-200">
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
    <div role="dialog" aria-modal="true" className="fixed inset-0 z-[60] overflow-y-auto overscroll-contain bg-black/60 backdrop-blur-sm animate-in fade-in duration-200">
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

export function VersionHistoryModal({
  open,
  noteTitle,
  versions = [],
  loading = false,
  restoringId = null,
  onRestore,
  onClose,
}) {
  if (!open) return null;
  return (
    <div role="dialog" aria-modal="true" aria-label="Note Version History" className="fixed inset-0 z-[60] overflow-y-auto overscroll-contain bg-black/60 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="my-auto bg-white border border-line rounded-3xl p-6 sm:p-8 max-w-2xl w-full shadow-2xl space-y-5">
          <div className="flex items-center justify-between border-b border-line pb-4">
            <div className="min-w-0">
              <h3 className="font-display text-lg font-bold text-ink truncate">
                Version History — {noteTitle || "Untitled"}
              </h3>
              <p className="text-xs text-muted">
                Saved automatically whenever title or content changes (up to 30 snapshots).
              </p>
            </div>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close version history"
              className="text-muted hover:text-ink text-sm p-1.5 rounded-full hover:bg-paper transition cursor-pointer shrink-0"
            >
              ✕
            </button>
          </div>

          {loading ? (
            <LoadingNotice inline message="Loading saved versions…" />
          ) : versions.length === 0 ? (
            <p className="py-8 text-center text-xs text-muted bg-paper rounded-2xl border border-line">
              No previous versions saved for this note yet. Edit and autosave to create a snapshot.
            </p>
          ) : (
            <div className="space-y-3 max-h-[55vh] overflow-y-auto pr-1">
              {versions.map((v) => (
                <div key={v.id} className="p-3.5 rounded-2xl border border-line bg-paper space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-xs font-bold text-ink truncate">{v.title}</p>
                      <p className="text-[10px] font-mono text-muted">
                        {v.created_at ? new Date(v.created_at).toLocaleString() : "Snapshot"}
                      </p>
                    </div>
                    <button
                      type="button"
                      disabled={restoringId === v.id}
                      onClick={() => onRestore(v.id)}
                      className="px-3 py-1.5 rounded-xl bg-accent text-white text-xs font-semibold hover:bg-accent-dark transition disabled:opacity-60 shrink-0 cursor-pointer"
                    >
                      {restoringId === v.id ? "Restoring…" : "Restore"}
                    </button>
                  </div>
                  <pre className="whitespace-pre-wrap break-words text-[11px] text-ink/80 bg-white border border-line rounded-xl p-2.5 max-h-28 overflow-y-auto font-sans">
                    {v.body || "(empty body)"}
                  </pre>
                </div>
              ))}
            </div>
          )}

          <div className="flex justify-end pt-2 border-t border-line/60">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-xl border border-line text-xs font-semibold text-muted hover:text-ink transition cursor-pointer"
            >
              Close
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export function DeviceLimitModal({
  deviceLimitError,
  busy,
  onRevokeAndRetry,
  onUpgrade,
  onClose,
}) {
  if (!deviceLimitError) return null;
  const devices = deviceLimitError.devices || [];
  return (
    <div role="dialog" aria-modal="true" aria-label="Device Sync Limit Reached" className="fixed inset-0 z-[60] overflow-y-auto overscroll-contain bg-black/60 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="my-auto bg-white border border-line rounded-3xl p-6 sm:p-8 max-w-md w-full shadow-2xl space-y-5">
          <div className="flex items-center justify-between border-b border-line pb-3">
            <div>
              <h3 className="font-display text-lg font-bold text-ink">Device Sync Limit Reached</h3>
              <p className="text-xs text-muted">Starter Tier ({deviceLimitError.limit || 2} devices max)</p>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="text-muted hover:text-ink text-sm p-1.5 rounded-full hover:bg-paper transition cursor-pointer"
            >
              ✕
            </button>
          </div>
          <p className="text-xs text-muted leading-relaxed">{deviceLimitError.message}</p>
          <div className="space-y-2 max-h-48 overflow-y-auto">
            {devices.map((d) => (
              <div key={d.device_id} className="p-2.5 rounded-xl border border-line bg-paper flex items-center justify-between gap-2 text-xs">
                <div className="min-w-0">
                  <p className="font-semibold text-ink truncate">{d.device_name}</p>
                  <p className="text-[10px] font-mono text-muted">
                    {d.last_seen_at ? new Date(d.last_seen_at).toLocaleString() : ""}
                  </p>
                </div>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => onRevokeAndRetry(d.device_id)}
                  className="px-2.5 py-1 rounded-lg bg-rose-600 text-white text-[11px] font-semibold hover:bg-rose-700 disabled:opacity-50 shrink-0 cursor-pointer"
                >
                  Remove
                </button>
              </div>
            ))}
          </div>
          <div className="space-y-2 pt-2">
            <button
              type="button"
              onClick={onUpgrade}
              disabled={busy}
              className="w-full py-2.5 rounded-xl bg-accent text-white font-bold text-xs hover:bg-accent-dark transition cursor-pointer"
            >
              Upgrade to Pro (Unlimited Devices)
            </button>
            <button
              type="button"
              onClick={onClose}
              className="w-full py-2 rounded-xl border border-line text-xs font-semibold text-muted hover:text-ink transition cursor-pointer"
            >
              Dismiss
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
