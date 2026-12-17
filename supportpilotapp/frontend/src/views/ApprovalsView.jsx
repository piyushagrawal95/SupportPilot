import React, { useState, useEffect } from "react";
import { createPortal } from "react-dom";
import {
  CheckCircle2,
  XCircle,
  AlertTriangle,
  RefreshCw,
  Sparkles,
  ExternalLink,
} from "lucide-react";
import { api } from "../api";
import { useAuth } from "../context/AuthContext";
import { Spinner, LoadingState } from "../components/ui";
import {
  APPROVAL_STATUS_STYLES,
  extractApprovalExecutionError,
  normalizeApprovalDecisionResponse,
  normalizeApprovalError,
} from "../utils/approvalResponse";

const STATUS_TABS = [
  { id: "pending", label: "Pending" },
  { id: "approved", label: "Approved" },
  { id: "failed", label: "Failed" },
  { id: "stale", label: "Stale" },
  { id: "rejected", label: "Rejected" },
  { id: "expired", label: "Expired" },
  { id: "all", label: "All Records" },
];

export default function ApprovalsView({ onSelectTicket, liveSignature }) {
  const { isApprover } = useAuth();
  const [approvals, setApprovals] = useState([]);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState("pending");
  const [decidingId, setDecidingId] = useState(null);
  const [decisionModal, setDecisionModal] = useState(null); // { id, decision, approval }
  const [reason, setReason] = useState("");
  const [banner, setBanner] = useState(null); // { tone: 'success'|'info'|'warning'|'error', message, suggestedFilter?, ticketId? }
  const [modalError, setModalError] = useState(null);

  const fetchApprovals = async (silent = false, overrideFilter = null) => {
    const targetFilter = overrideFilter || statusFilter;
    if (!silent) setLoading(true);
    try {
      const data = await api.getApprovals(targetFilter);
      setApprovals(Array.isArray(data) ? data : []);
    } catch (err) {
      if (!silent) {
        setBanner({
          tone: "error",
          message: err.message || "Failed to load approvals.",
        });
      }
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    fetchApprovals(false);
  }, [statusFilter]);

  useEffect(() => {
    if (liveSignature !== undefined) {
      fetchApprovals(true);
    }
  }, [liveSignature]);

  useEffect(() => {
    const timer = setInterval(() => fetchApprovals(true), 5000);
    return () => clearInterval(timer);
  }, [statusFilter]);

  const openDecisionModal = (approval, decision) => {
    const defaultReason =
      decision === "approved"
        ? `Confirmed facts for $${((approval.amount_cents || 0) / 100).toFixed(2)} ${
            approval.action_type === "cancel_subscription" ? "subscription action" : "refund"
          }`
        : "Does not meet approval guidelines";
    setReason(defaultReason);
    setModalError(null);
    setDecisionModal({ id: approval.id, decision, approval });
  };

  const handleConfirmDecision = async (e) => {
    e.preventDefault();
    if (!decisionModal || !reason.trim() || decidingId) return;
    const targetId = decisionModal.id;
    const targetTicketId = decisionModal.approval?.ticket_id;
    const decision = decisionModal.decision;

    setDecidingId(targetId);
    setModalError(null);
    setBanner(null);

    try {
      const res = await api.decideApproval(targetId, decision, reason.trim());
      const outcome = normalizeApprovalDecisionResponse(res, decision);

      setBanner({
        tone: outcome.tone,
        message: outcome.message,
        suggestedFilter: outcome.suggestedFilter || null,
        ticketId: targetTicketId,
      });

      if (outcome.closeModal) {
        setDecisionModal(null);
      } else {
        setModalError(outcome.message);
      }
      if (!outcome.preserveReason) {
        setReason("");
      }

      await fetchApprovals(false);
    } catch (err) {
      const errOutcome = normalizeApprovalError(err);
      setBanner({
        tone: errOutcome.tone,
        message: errOutcome.message,
        ticketId: targetTicketId,
      });
      if (errOutcome.closeModal) {
        setDecisionModal(null);
      } else {
        setModalError(errOutcome.message);
      }
      if (!errOutcome.preserveReason) {
        setReason("");
      }
      if (errOutcome.shouldRefresh) {
        await fetchApprovals(false);
      }
    } finally {
      setDecidingId(null);
    }
  };

  const bannerCls = {
    success: "bg-emerald-50 border-emerald-300 text-emerald-900",
    info: "bg-sky-50 border-sky-300 text-sky-900",
    warning: "bg-orange-50 border-orange-300 text-orange-900",
    error: "bg-rose-50 border-rose-300 text-rose-900",
  };

  return (
    <div className="p-6 space-y-5 max-w-7xl mx-auto text-slate-800">
      {/* Top Header */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight flex items-center gap-2.5">
            <CheckCircle2 className="h-5 w-5 text-emerald-600" />
            <span>Human-in-the-Loop Approvals</span>
          </h1>
          <p className="text-xs text-slate-500 mt-0.5">
            Risky financial actions (refunds &gt; $50, watching mode, repeat requests) waiting for finance verification.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex flex-wrap bg-white border border-[#E2E8F0] rounded-xl p-1 text-xs shadow-sm gap-0.5">
            {STATUS_TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setStatusFilter(tab.id)}
                className={`px-2.5 py-1.5 rounded-lg font-semibold transition cursor-pointer ${
                  statusFilter === tab.id
                    ? "bg-[#635BFF] text-white shadow-sm"
                    : "text-slate-600 hover:text-slate-900 hover:bg-slate-50"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => fetchApprovals(false)}
            title="Refresh"
            className="p-2 rounded-xl border border-[#E2E8F0] bg-white text-slate-600 hover:text-slate-900 hover:bg-blue-50 shadow-sm transition cursor-pointer"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin text-blue-600" : ""}`} />
          </button>
        </div>
      </div>

      {banner && (
        <div
          role={banner.tone === "error" || banner.tone === "warning" ? "alert" : "status"}
          className={`p-3.5 border rounded-xl text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2 ${
            bannerCls[banner.tone] || bannerCls.info
          }`}
        >
          <div className="flex items-start gap-2">
            {banner.tone === "success" ? (
              <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" />
            ) : banner.tone === "warning" ? (
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
            ) : (
              <XCircle className="h-4 w-4 shrink-0 mt-0.5" />
            )}
            <span className="font-medium leading-relaxed">{banner.message}</span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {banner.suggestedFilter && statusFilter !== banner.suggestedFilter && (
              <button
                type="button"
                onClick={() => setStatusFilter(banner.suggestedFilter)}
                className="px-2.5 py-1 rounded-lg bg-white/90 border border-current/20 font-semibold hover:bg-white cursor-pointer"
              >
                View {banner.suggestedFilter === "stale" ? "Stale" : "Failed"} Records
              </button>
            )}
            {banner.ticketId && (
              <button
                type="button"
                onClick={() => onSelectTicket(banner.ticketId)}
                className="px-2.5 py-1 rounded-lg bg-white/90 border border-current/20 font-semibold hover:bg-white cursor-pointer inline-flex items-center gap-1"
              >
                <span>Open Ticket #{banner.ticketId}</span>
                <ExternalLink className="h-3 w-3" />
              </button>
            )}
            <button
              type="button"
              onClick={() => setBanner(null)}
              aria-label="Dismiss notification"
              className="px-1.5 py-0.5 opacity-70 hover:opacity-100 cursor-pointer"
            >
              ✕
            </button>
          </div>
        </div>
      )}

      {/* Approvals Cards Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
        {loading ? (
          <div className="col-span-full">
            <LoadingState message="Loading approval queue — please wait a moment…" />
          </div>
        ) : approvals.length === 0 ? (
          <div className="col-span-full py-16 text-center text-slate-500 bg-white rounded-2xl border border-[#E2E8F0] p-8 space-y-2 shadow-sm">
            <CheckCircle2 className="h-10 w-10 text-emerald-500 mx-auto" />
            <p className="text-sm font-semibold text-slate-900">
              No {statusFilter === "all" ? "" : statusFilter} approvals
            </p>
            <p className="text-xs text-slate-500">
              {statusFilter === "pending"
                ? "All pending requests have been reviewed. Switch filters above to inspect approved, failed, or stale records."
                : `No approval records currently have status '${statusFilter}'.`}
            </p>
          </div>
        ) : (
          approvals.map((ap) => {
            const isPending = ap.status === "pending";
            const isProcessing = decidingId === ap.id;
            const visualKey = isProcessing ? "processing" : (ap.status || "pending").toLowerCase();
            const badgeMeta = APPROVAL_STATUS_STYLES[visualKey] || {
              label: ap.status || "Unknown",
              cls: "bg-slate-100 text-slate-700 border border-slate-300",
            };
            const amountFormatted = `$${((ap.amount_cents || 0) / 100).toFixed(2)}`;
            const execError = extractApprovalExecutionError(ap);

            return (
              <div
                key={ap.id}
                className="bg-white border border-[#E2E8F0] rounded-2xl p-5 shadow-sm flex flex-col justify-between space-y-3.5 hover:border-blue-300 transition"
              >
                <div>
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-xs font-mono font-bold text-blue-600">
                      Approval #{ap.id}
                    </span>
                    <span
                      className={`text-[10px] font-bold px-2.5 py-0.5 rounded-full uppercase tracking-wider ${badgeMeta.cls}`}
                    >
                      {badgeMeta.label}
                    </span>
                  </div>

                  <div className="bg-[#F8FAFC] rounded-xl p-3.5 border border-[#E2E8F0] space-y-2 mb-3">
                    <div className="flex justify-between items-baseline gap-2">
                      <span className="text-xs text-[#64748B] font-medium capitalize">
                        {ap.action_type === "cancel_subscription" && ap.evidence?.mode === "reactivate"
                          ? "Reactivate Subscription"
                          : ap.action_type.replaceAll("_", " ")}
                      </span>
                      <span className="text-base font-bold text-[#111827] tabular-nums shrink-0">
                        {amountFormatted}
                      </span>
                    </div>
                    <div className="text-xs text-[#64748B] leading-snug">
                      <span className="text-[11px] font-medium text-[#64748B]">Customer: </span>
                      <span className="font-semibold text-[#111827] break-all">
                        {ap.customer_email || ap.customer_ref}
                      </span>
                      {ap.customer_id && (
                        <span className="text-[11px] text-[#64748B] ml-1">(#{ap.customer_id})</span>
                      )}
                    </div>
                    {ap.stripe_charge_id && (
                      <p className="text-[11px] text-[#64748B] font-mono break-all">
                        Charge ID: {ap.stripe_charge_id}
                      </p>
                    )}
                    {ap.stripe_ref && (
                      <p className="text-[11px] text-emerald-700 font-mono break-all">
                        Stripe Ref: {ap.stripe_ref}
                      </p>
                    )}
                    {ap.evidence?.customer_reason && (
                      <p className="text-xs text-slate-700 bg-white px-2.5 py-1.5 rounded-lg border border-[#E2E8F0] line-clamp-2">
                        "{ap.evidence.customer_reason}"
                      </p>
                    )}
                  </div>

                  {/* AI Suggestion & Evidence */}
                  <div className="space-y-1.5 text-xs">
                    <div className="flex items-center gap-1.5 text-emerald-700 font-semibold text-[11px]">
                      <Sparkles className="h-3 w-3" />
                      <span>AI Recommendation</span>
                    </div>
                    <p className="text-[#111827] bg-indigo-50/50 p-2.5 rounded-xl border border-indigo-100 text-[11px] leading-relaxed">
                      {ap.ai_suggestion || "Action requested by SupportPilot policy rule."}
                    </p>

                    {ap.evidence?.rule && (
                      <p className="text-[10px] text-[#64748B] font-mono">
                        Rule: <strong className="text-[#635BFF]">{ap.evidence.rule}</strong>
                      </p>
                    )}

                    {(ap.status === "failed" || ap.status === "stale") && execError && (
                      <div
                        className={`p-2.5 rounded-xl border text-[11px] leading-relaxed ${
                          ap.status === "stale"
                            ? "bg-orange-50 border-orange-200 text-orange-900"
                            : "bg-rose-50 border-rose-200 text-rose-900"
                        }`}
                      >
                        <span className="font-bold uppercase text-[10px] block mb-0.5">
                          {ap.status === "stale" ? "Stale State Details" : "Execution Error"}
                        </span>
                        <span className="break-words">{execError}</span>
                      </div>
                    )}

                    {(ap.decided_by_name || ap.decided_at) && (
                      <div className="text-[10px] text-[#64748B] pt-1.5 border-t border-[#E2E8F0] space-y-0.5">
                        {ap.decided_by_name && (
                          <p>
                            Decided by: <strong className="text-[#111827]">{ap.decided_by_name}</strong>
                            {ap.decision_reason && ` ("${ap.decision_reason}")`}
                          </p>
                        )}
                        {ap.decided_at && (
                          <p className="font-mono">
                            Decided at: {new Date(ap.decided_at).toLocaleString()}
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                </div>

                {/* Footer Controls */}
                <div className="pt-3 border-t border-[#E2E8F0] flex items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => onSelectTicket(ap.ticket_id)}
                    className="text-xs text-[#635BFF] hover:text-[#5248F5] font-semibold cursor-pointer"
                  >
                    {(ap.status === "failed" || ap.status === "stale")
                      ? `Recover in Ticket #${ap.ticket_id}`
                      : `View Ticket #${ap.ticket_id}`}
                  </button>

                  {isPending && isApprover && (
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={isProcessing}
                        onClick={() => openDecisionModal(ap, "rejected")}
                        className="px-3 py-1.5 bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 rounded-xl text-xs font-semibold transition cursor-pointer disabled:opacity-50"
                      >
                        Reject
                      </button>
                      <button
                        type="button"
                        disabled={isProcessing}
                        onClick={() => openDecisionModal(ap, "approved")}
                        className="px-3.5 py-1.5 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-xs font-semibold transition cursor-pointer disabled:opacity-50"
                      >
                        Approve
                      </button>
                    </div>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Decision Modal */}
      {decisionModal && typeof document !== "undefined" && createPortal(
        <div className="fixed inset-0 z-[9999] bg-slate-950/50 backdrop-blur-[2px] flex items-center justify-center p-4">
          <div className="bg-white border border-[#E2E8F0] rounded-2xl max-w-md w-full p-6 shadow-2xl text-[#111827]">
            <h3 className="text-base font-bold text-[#111827] mb-2 flex items-center gap-2">
              {decisionModal.decision === "approved" ? (
                <>
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  <span>
                    Confirm Approval —{" "}
                    {decisionModal.approval?.action_type === "cancel_subscription" &&
                    decisionModal.approval?.evidence?.mode === "reactivate"
                      ? "Reactivate Subscription"
                      : (decisionModal.approval?.action_type || "Action").replaceAll("_", " ")}
                  </span>
                </>
              ) : (
                <>
                  <XCircle className="h-4 w-4 text-rose-600" />
                  <span>Reject Action Request</span>
                </>
              )}
            </h3>
            <p className="text-xs text-[#64748B] mb-4">
              {decisionModal.decision === "approved"
                ? "SupportPilot will re-verify current facts with Stripe before executing and notifying the customer."
                : "This will decline the requested action and record your decision reason in the audit log."}
            </p>

            {modalError && (
              <div role="alert" className="mb-3 p-2.5 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800">
                {modalError}
              </div>
            )}

            <form onSubmit={handleConfirmDecision} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-[#111827] mb-1">Decision Reason / Note</label>
                <textarea
                  required
                  rows={3}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl p-3 text-xs text-[#111827] placeholder-[#64748B] focus:outline-none focus:border-[#635BFF] focus:bg-white"
                />
              </div>

              <div className="flex gap-2 justify-end">
                <button
                  type="button"
                  disabled={decidingId !== null}
                  onClick={() => {
                    setDecisionModal(null);
                    setModalError(null);
                  }}
                  className="px-3.5 py-2 text-xs font-medium text-[#64748B] hover:text-[#111827] hover:bg-slate-100 rounded-xl cursor-pointer disabled:opacity-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={decidingId !== null}
                  className={`px-4 py-2 rounded-xl text-xs font-semibold text-white transition cursor-pointer disabled:opacity-60 inline-flex items-center gap-1.5 ${
                    decisionModal.decision === "approved"
                      ? "bg-emerald-600 hover:bg-emerald-700"
                      : "bg-rose-600 hover:bg-rose-700"
                  }`}
                >
                  {decidingId && <Spinner size="xs" className="text-white" />}
                  <span>
                    {decidingId
                      ? "Processing…"
                      : `Confirm ${decisionModal.decision === "approved" ? "Approval" : "Rejection"}`}
                  </span>
                </button>
              </div>
            </form>
          </div>
        </div>,
        document.body
      )}
    </div>
  );
}
