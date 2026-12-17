/**
 * Shared response and error normalizer for SupportPilot approval decisions.
 * Never treats HTTP 200 with `{ ok: false }` or unconfirmed statuses as a successful refund.
 */

export function normalizeApprovalDecisionResponse(res, decision) {
  if (!res || typeof res !== "object" || typeof res.ok !== "boolean") {
    return {
      ok: false,
      state: "invalid_response",
      approvalStatus: null,
      tone: "error",
      stripeRef: null,
      message:
        "Unexpected response from server. Please refresh and check the approval status before retrying.",
      closeModal: false,
      preserveReason: true,
    };
  }

  if (res.ok === false) {
    const rawAppStatus = (res.approval_status || "").toLowerCase();
    const rawStatus = (res.status || "").toLowerCase();
    const isStale = rawAppStatus === "stale" || rawStatus === "stale";
    const errDetail = res.error || res.detail || "Execution was unsuccessful.";
    if (isStale) {
      return {
        ok: false,
        state: "stale",
        approvalStatus: "stale",
        tone: "warning",
        stripeRef: res.stripe_ref || null,
        message: `Approval could not be executed (stale billing state): ${errDetail}`,
        closeModal: true,
        preserveReason: true,
        suggestedFilter: "stale",
      };
    }
    return {
      ok: false,
      state: "execution_failed",
      approvalStatus: rawAppStatus || "failed",
      tone: "error",
      stripeRef: res.stripe_ref || null,
      message: `Approval failed: ${errDetail}`,
      closeModal: true,
      preserveReason: true,
      suggestedFilter: "failed",
    };
  }

  const status = (res.status || "").toLowerCase();
  const refundStatus = (res.refund_status || "").toLowerCase();
  const actionStatus = (res.action_status || "").toLowerCase();

  if (decision === "rejected" || status === "rejected") {
    return {
      ok: true,
      state: "rejected",
      approvalStatus: "rejected",
      tone: "info",
      stripeRef: null,
      message: "Request rejected and recorded in the audit log.",
      closeModal: true,
      preserveReason: false,
    };
  }

  if (status === "pending") {
    return {
      ok: false,
      state: "pending",
      approvalStatus: "pending",
      tone: "warning",
      stripeRef: null,
      message: "Approval is still pending execution. Please refresh and verify status.",
      closeModal: false,
      preserveReason: true,
    };
  }

  if (
    refundStatus === "already_done" ||
    actionStatus === "already_done" ||
    status === "already_done" ||
    status === "already_processed"
  ) {
    const refNote = res.stripe_ref ? ` (Stripe ref: ${res.stripe_ref})` : "";
    return {
      ok: true,
      state: "already_done",
      approvalStatus: "approved",
      tone: "info",
      stripeRef: res.stripe_ref || null,
      message: `Action was already completed earlier on Stripe${refNote}. No duplicate refund was issued.`,
      closeModal: true,
      preserveReason: false,
    };
  }

  if (status === "approved") {
    const refNote = res.stripe_ref ? ` (Stripe ref: ${res.stripe_ref})` : "";
    const msg =
      res.action_type === "cancel_subscription"
        ? `Approval confirmed and subscription update executed successfully${refNote}.`
        : `Approval confirmed and Stripe refund executed successfully${refNote}.`;
    return {
      ok: true,
      state: "success",
      approvalStatus: "approved",
      tone: "success",
      stripeRef: res.stripe_ref || null,
      message: msg,
      closeModal: true,
      preserveReason: false,
    };
  }

  return {
    ok: false,
    state: "invalid_response",
    approvalStatus: status || null,
    tone: "error",
    stripeRef: null,
    message: `Unconfirmed approval outcome (${status || "unknown"}). Please refresh and inspect the ticket.`,
    closeModal: false,
    preserveReason: true,
  };
}

export function normalizeApprovalError(err) {
  const status = err?.status;
  const rawMsg = err?.message || "Failed to submit decision.";

  if (status === 401 || status === 403) {
    return {
      tone: "error",
      message: `Authorization error: ${rawMsg}`,
      closeModal: false,
      preserveReason: true,
      shouldRefresh: false,
    };
  }
  if (status === 409) {
    return {
      tone: "warning",
      message: `Already processed: ${rawMsg}`,
      closeModal: true,
      preserveReason: false,
      shouldRefresh: true,
    };
  }
  if (status === 400 || status === 410) {
    return {
      tone: "warning",
      message: rawMsg,
      closeModal: true,
      preserveReason: true,
      shouldRefresh: true,
    };
  }
  return {
    tone: "error",
    message: `${rawMsg} Your reason was preserved so you can safely retry.`,
    closeModal: false,
    preserveReason: true,
    shouldRefresh: true,
  };
}

export function extractApprovalExecutionError(ap) {
  if (!ap) return null;
  if (ap.action_error) return ap.action_error;
  const reason = ap.decision_reason || "";
  const marker = reason.match(/\|\s*Execution\s+(?:failed|stale):\s*(.+)$/i);
  if (marker && marker[1]) return marker[1].trim();
  return null;
}

export const APPROVAL_STATUS_STYLES = {
  approved: {
    label: "Approved",
    cls: "bg-emerald-100 text-emerald-800 border border-emerald-300",
  },
  failed: {
    label: "Failed",
    cls: "bg-rose-100 text-rose-800 border border-rose-300",
  },
  rejected: {
    label: "Rejected",
    cls: "bg-rose-100 text-rose-800 border border-rose-300",
  },
  stale: {
    label: "Stale",
    cls: "bg-orange-100 text-orange-800 border border-orange-300",
  },
  expired: {
    label: "Expired",
    cls: "bg-orange-100 text-orange-800 border border-orange-300",
  },
  cancelled: {
    label: "Cancelled",
    cls: "bg-slate-100 text-slate-700 border border-slate-300",
  },
  pending: {
    label: "Pending",
    cls: "bg-slate-100 text-slate-700 border border-slate-300",
  },
  processing: {
    label: "Processing",
    cls: "bg-blue-100 text-blue-800 border border-blue-300",
  },
};
