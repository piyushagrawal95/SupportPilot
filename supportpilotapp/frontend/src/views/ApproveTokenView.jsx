import React, { useState, useEffect } from "react";
import { CheckCircle2, XCircle, AlertCircle, Shield, ArrowRight } from "lucide-react";
import { api } from "../api";
import { LoadingState, Spinner } from "../components/ui";
import {
  normalizeApprovalDecisionResponse,
  normalizeApprovalError,
} from "../utils/approvalResponse";

export default function ApproveTokenView({ token }) {
  const [loading, setLoading] = useState(true);
  const [approval, setApproval] = useState(null);
  const [error, setError] = useState(null);
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const [completed, setCompleted] = useState(null);

  useEffect(() => {
    if (!token) {
      setError("No approval token found in link.");
      setLoading(false);
      return;
    }
    api
      .getApprovalByToken(token)
      .then((data) => {
        setApproval(data);
        setReason(data.ai_suggestion ? `Approved based on AI policy check: ${data.ai_suggestion}` : "Approved via 1-click email authorization.");
      })
      .catch((err) => {
        setError(err.message || "Invalid or expired approval token.");
      })
      .finally(() => setLoading(false));
  }, [token]);

  const handleDecision = async (decision) => {
    if (!reason.trim()) {
      setSubmitError("Please provide a brief reason for this decision.");
      return;
    }
    setSubmitting(true);
    setSubmitError(null);
    try {
      const res = await api.decideApprovalByToken(token, decision, reason.trim());
      const outcome = normalizeApprovalDecisionResponse(res, decision);
      if (!outcome.ok) {
        if (outcome.closeModal) {
          setCompleted({
            decision: outcome.approvalStatus || "failed",
            tone: outcome.tone,
            message: `${outcome.message} The ticket has been transferred to our support team for manual follow-up.`,
          });
        } else {
          setSubmitError(outcome.message);
        }
      } else {
        setCompleted({
          decision: outcome.approvalStatus || decision,
          tone: outcome.tone,
          message: outcome.message,
        });
      }
    } catch (err) {
      const errOutcome = normalizeApprovalError(err);
      if (errOutcome.closeModal) {
        setCompleted({
          decision: "error",
          tone: errOutcome.tone,
          message: errOutcome.message,
        });
      } else {
        setSubmitError(errOutcome.message);
      }
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) {
    return (
      <LoadingState
        fullScreen
        message="Verifying secure approval token — please wait a moment…"
      />
    );
  }

  if (error) {
    return (
      <div className="min-h-screen bg-[#F8FAFC] flex flex-col items-center justify-center p-4">
        <div className="max-w-md w-full bg-white border border-[#E2E8F0] rounded-2xl p-6 text-center shadow-sm">
          <AlertCircle className="h-11 w-11 text-rose-600 mx-auto mb-3" />
          <h2 className="text-lg font-semibold text-[#111827] mb-2">Approval Link Invalid or Expired</h2>
          <p className="text-xs text-[#64748B] mb-6">{error}</p>
          <a
            href="/"
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#635BFF] hover:bg-[#5248F5] text-white text-xs font-semibold transition"
          >
            Go to Staff Portal <ArrowRight className="h-4 w-4" />
          </a>
        </div>
      </div>
    );
  }

  if (completed) {
    return (
      <div className="min-h-screen bg-[#F8FAFC] flex flex-col items-center justify-center p-4">
        <div className="max-w-md w-full bg-white border border-[#E2E8F0] rounded-2xl p-6 text-center shadow-sm">
          {completed.decision === "approved" ? (
            <CheckCircle2 className="h-11 w-11 text-emerald-600 mx-auto mb-3" />
          ) : (
            <XCircle className="h-11 w-11 text-rose-600 mx-auto mb-3" />
          )}
          <h2 className="text-lg font-semibold text-[#111827] mb-2">
            Decision Recorded: {completed.decision.toUpperCase()}
          </h2>
          <p className="text-xs text-[#64748B] mb-6">{completed.message}</p>
          <a
            href="/"
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#635BFF] hover:bg-[#5248F5] text-white text-xs font-semibold transition"
          >
            Open SupportPilot Console <ArrowRight className="h-4 w-4" />
          </a>
        </div>
      </div>
    );
  }

  const amt = (approval?.amount_cents || 0) / 100;
  const isExpired = approval?.status === "expired" || new Date(approval?.expires_at) < new Date();
  const isReactivate = approval?.evidence?.mode === "reactivate";

  return (
    <div className="min-h-screen bg-[#F8FAFC] flex flex-col items-center justify-center p-4">
      <div className="max-w-xl w-full bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-sm">
        <div className="flex items-center justify-between pb-4 border-b border-[#E2E8F0] mb-5">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-xl bg-indigo-50 border border-indigo-200 flex items-center justify-center text-[#635BFF]">
              <Shield className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-semibold text-[#111827]">SupportPilot Authorization</h1>
              <p className="text-xs text-[#64748B]">Ticket #{approval.ticket_id} • Decision Gate</p>
            </div>
          </div>
          <span className="text-xs px-2.5 py-1 rounded-full bg-amber-50 border border-amber-200 text-amber-700 font-medium">
            Pending Decision
          </span>
        </div>

        <div className="grid grid-cols-2 gap-3 mb-5">
          <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
            <span className="text-[11px] text-[#64748B] block mb-0.5">Action Type</span>
            <span className="text-sm font-semibold text-[#111827] capitalize">
              {isReactivate
                ? "Subscription Reactivation"
                : approval.action_type === "cancel_subscription"
                ? "Cancel Subscription"
                : "Stripe Refund"}
            </span>
          </div>
          <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
            <span className="text-[11px] text-[#64748B] block mb-0.5">Amount</span>
            <span className="text-sm font-semibold text-emerald-700 font-mono">
              {amt > 0 ? `$${amt.toFixed(2)} USD` : "$0.00"}
            </span>
          </div>
          <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
            <span className="text-[11px] text-[#64748B] block mb-0.5">Customer Email</span>
            <span className="text-sm text-[#111827] truncate block">{approval.customer_email || "N/A"}</span>
          </div>
          <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
            <span className="text-[11px] text-[#64748B] block mb-0.5">Use Case</span>
            <span className="text-sm text-[#111827] capitalize">{approval.use_case || "Support Inquiry"}</span>
          </div>
        </div>

        <div className="mb-5 p-3.5 rounded-xl bg-indigo-50/70 border border-indigo-200">
          <span className="text-xs font-semibold text-[#635BFF] block mb-1">AI Recommendation & Evidence</span>
          <p className="text-xs text-[#111827] leading-relaxed">{approval.ai_suggestion}</p>
        </div>

        {submitError && (
          <div role="alert" className="mb-4 p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800">
            {submitError}
          </div>
        )}

        <div className="space-y-3 mb-6">
          {approval.token_approver_email && (
            <div className="p-2.5 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] text-xs text-[#111827] flex items-center justify-between">
              <span className="text-[#64748B]">Authorized Approver</span>
              <span className="font-medium text-[#635BFF]">{approval.token_approver_email}</span>
            </div>
          )}

          <div>
            <label className="block text-xs font-medium text-[#111827] mb-1">Decision Reason / Audit Note</label>
            <textarea
              rows={2}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              className="w-full text-xs bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl p-2.5 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
              placeholder="State the justification for approving or declining this action..."
            />
          </div>
        </div>

        <div className="flex gap-3">
          <button
            disabled={submitting || isExpired}
            onClick={() => handleDecision("approved")}
            className="flex-1 flex items-center justify-center gap-2 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white text-xs font-semibold shadow-sm transition"
          >
            {submitting ? <Spinner size="xs" className="text-white" /> : <CheckCircle2 className="h-4 w-4" />}
            <span>{submitting ? "Please wait…" : "Approve Action"}</span>
          </button>
          <button
            disabled={submitting || isExpired}
            onClick={() => handleDecision("rejected")}
            className="flex-1 flex items-center justify-center gap-2 py-2.5 rounded-xl bg-white hover:bg-rose-50 hover:text-rose-700 hover:border-rose-300 disabled:opacity-50 text-[#111827] text-xs font-semibold border border-[#E2E8F0] transition"
          >
            <XCircle className="h-4 w-4" />
            Reject Request
          </button>
        </div>
      </div>
    </div>
  );
}
