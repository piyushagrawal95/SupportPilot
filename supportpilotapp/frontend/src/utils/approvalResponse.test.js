import test from "node:test";
import assert from "node:assert/strict";
import {
  APPROVAL_STATUS_STYLES,
  extractApprovalExecutionError,
  normalizeApprovalDecisionResponse,
  normalizeApprovalError,
} from "./approvalResponse.js";

test("handles successful newly executed refund", () => {
  const out = normalizeApprovalDecisionResponse(
    { ok: true, status: "approved", refund_status: "done", stripe_ref: "re_123" },
    "approved"
  );
  assert.equal(out.ok, true);
  assert.equal(out.state, "success");
  assert.equal(out.tone, "success");
  assert.match(out.message, /executed successfully/i);
  assert.match(out.message, /re_123/);
  assert.equal(out.closeModal, true);
});

test("distinguishes already_done from newly executed refund", () => {
  const out = normalizeApprovalDecisionResponse(
    { ok: true, status: "approved", refund_status: "already_done", stripe_ref: "re_old" },
    "approved"
  );
  assert.equal(out.ok, true);
  assert.equal(out.state, "already_done");
  assert.equal(out.tone, "info");
  assert.match(out.message, /already completed earlier/i);
  assert.match(out.message, /No duplicate refund/i);
});

test("treats HTTP 200 with ok: false execution_failed as error and never success", () => {
  const out = normalizeApprovalDecisionResponse(
    {
      ok: false,
      status: "execution_failed",
      approval_status: "failed",
      error: "Stripe execution failed: card_declined",
    },
    "approved"
  );
  assert.equal(out.ok, false);
  assert.equal(out.state, "execution_failed");
  assert.equal(out.approvalStatus, "failed");
  assert.equal(out.tone, "error");
  assert.equal(out.suggestedFilter, "failed");
  assert.match(out.message, /Approval failed: Stripe execution failed: card_declined/);
  assert.equal(out.preserveReason, true);
});

test("treats HTTP 200 with ok: false stale as stale warning", () => {
  const out = normalizeApprovalDecisionResponse(
    {
      ok: false,
      status: "execution_failed",
      approval_status: "stale",
      error: "Charge was already refunded on Stripe",
    },
    "approved"
  );
  assert.equal(out.ok, false);
  assert.equal(out.state, "stale");
  assert.equal(out.approvalStatus, "stale");
  assert.equal(out.tone, "warning");
  assert.equal(out.suggestedFilter, "stale");
  assert.match(out.message, /stale/i);
});

test("never claims success for pending or invalid API responses", () => {
  const pendingOut = normalizeApprovalDecisionResponse({ ok: true, status: "pending" }, "approved");
  assert.equal(pendingOut.ok, false);
  assert.equal(pendingOut.state, "pending");
  assert.equal(pendingOut.closeModal, false);

  const invalidOut = normalizeApprovalDecisionResponse(null, "approved");
  assert.equal(invalidOut.ok, false);
  assert.equal(invalidOut.state, "invalid_response");
  assert.equal(invalidOut.closeModal, false);
  assert.equal(invalidOut.preserveReason, true);
});

test("handles network and auth failures safely while preserving reason", () => {
  const netErr = normalizeApprovalError(new Error("Network error"));
  assert.equal(netErr.closeModal, false);
  assert.equal(netErr.preserveReason, true);
  assert.equal(netErr.shouldRefresh, true);

  const authErr = normalizeApprovalError(Object.assign(new Error("Forbidden"), { status: 403 }));
  assert.equal(authErr.closeModal, false);
  assert.equal(authErr.preserveReason, true);
  assert.match(authErr.message, /Authorization error/i);

  const conflictErr = normalizeApprovalError(
    Object.assign(new Error("Approval has already been decided: failed"), { status: 409 })
  );
  assert.equal(conflictErr.closeModal, true);
  assert.equal(conflictErr.shouldRefresh, true);
});

test("extracts execution error and exposes distinct status indicator styles", () => {
  assert.equal(
    extractApprovalExecutionError({
      decision_reason: "Verified | Execution failed: Stripe error 502",
    }),
    "Stripe error 502"
  );
  assert.equal(
    extractApprovalExecutionError({ action_error: "Disputed charge", decision_reason: "ok" }),
    "Disputed charge"
  );
  assert.match(APPROVAL_STATUS_STYLES.approved.cls, /emerald/);
  assert.match(APPROVAL_STATUS_STYLES.failed.cls, /rose/);
  assert.match(APPROVAL_STATUS_STYLES.stale.cls, /orange/);
  assert.match(APPROVAL_STATUS_STYLES.pending.cls, /slate/);
  assert.match(APPROVAL_STATUS_STYLES.processing.cls, /blue/);
});
