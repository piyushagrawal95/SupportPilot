import React, { useState, useEffect } from "react";
import {
  ArrowLeft,
  User,
  Headphones,
  Shield,
  Clock,
  AlertTriangle,
  Send,
  Flag,
  Sparkles,
  CreditCard,
  UserCheck,
  Zap,
  Mail,
} from "lucide-react";
import { api } from "../api";
import { useAuth } from "../context/AuthContext";
import CustomerDetailModal from "../components/CustomerDetailModal";
import { Card, StatusBadge, Button, Skeleton, Modal, Spinner, LoadingState } from "../components/ui";

const SYSTEM_STATUSES = ["resolved_by_ai", "waiting_for_approval", "waiting_for_agent"];

export default function TicketDetailView({ ticketId, onBack, onSelectTicket }) {
  const { isAgent, isViewer } = useAuth();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [replyText, setReplyText] = useState("");
  const [sending, setSending] = useState(false);
  const [flagReason, setFlagReason] = useState("");
  const [flagOpen, setFlagOpen] = useState(false);
  const [flagBusy, setFlagBusy] = useState(false);
  const [statusBusy, setStatusBusy] = useState(false);
  const [takeoverBusy, setTakeoverBusy] = useState(false);
  const [customerModalId, setCustomerModalId] = useState(null);

  const fetchTicket = async () => {
    try {
      const res = await api.getTicket(ticketId);
      setData(res);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setLoading(true);
    fetchTicket();
    const interval = setInterval(fetchTicket, 4000);
    return () => clearInterval(interval);
  }, [ticketId]);

  const handleSendReply = async (e) => {
    e.preventDefault();
    if (!replyText.trim() || sending) return;
    setSending(true);
    try {
      await api.replyTicket(ticketId, replyText.trim());
      setReplyText("");
      await fetchTicket();
    } catch (err) {
      alert(err.message || "Could not send reply");
    } finally {
      setSending(false);
    }
  };

  const handleTakeover = async () => {
    setTakeoverBusy(true);
    try {
      await api.takeoverTicket(ticketId);
      await fetchTicket();
    } catch (err) {
      alert(err.message || "Could not take over ticket");
    } finally {
      setTakeoverBusy(false);
    }
  };

  const handleFlagWrong = async (e) => {
    e.preventDefault();
    if (!flagReason.trim() || flagBusy) return;
    setFlagBusy(true);
    try {
      await api.flagTicketWrong(ticketId, flagReason.trim());
      setFlagOpen(false);
      setFlagReason("");
      await fetchTicket();
    } catch (err) {
      alert(err.message);
    } finally {
      setFlagBusy(false);
    }
  };

  const handleStatusChange = async (status) => {
    if (statusBusy) return;
    setStatusBusy(true);
    try {
      await api.updateTicketStatus(ticketId, status);
      await fetchTicket();
    } catch (err) {
      alert(err.message);
    } finally {
      setStatusBusy(false);
    }
  };

  if (loading || !data) {
    return (
      <div className="p-4 sm:p-6 max-w-[1440px] mx-auto space-y-5">
        <LoadingState inline message="Loading ticket details — please wait a moment…" />
        <div className="flex items-center gap-3">
          <Skeleton className="h-9 w-9 rounded-xl" />
          <div className="space-y-2">
            <Skeleton className="h-5 w-48" />
            <Skeleton className="h-3.5 w-64" />
          </div>
        </div>
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <Card className="lg:col-span-7 p-5 space-y-4">
            <Skeleton className="h-6 w-40" />
            <Skeleton className="h-24 w-3/4 rounded-2xl" />
            <Skeleton className="h-24 w-3/4 ml-auto rounded-2xl" />
            <Skeleton className="h-20 w-2/3 rounded-2xl" />
          </Card>
          <div className="lg:col-span-5 space-y-4">
            <Card className="p-5 space-y-3">
              <Skeleton className="h-4 w-32" />
              <Skeleton className="h-20 w-full" />
            </Card>
            <Card className="p-5 space-y-3">
              <Skeleton className="h-4 w-36" />
              <Skeleton className="h-24 w-full" />
            </Card>
          </div>
        </div>
      </div>
    );
  }

  const { ticket, messages = [], events = [], actions = [], approvals = [] } = data;

  const factsEvents = events.filter((e) => e.kind === "facts_checked");
  const factsEvent = factsEvents.length > 0 ? factsEvents[factsEvents.length - 1] : null;
  const ruleEvents = events.filter((e) => e.kind === "rule_decision");
  const ruleEvent = ruleEvents.length > 0 ? ruleEvents[ruleEvents.length - 1] : null;

  const factsData = factsEvent?.data || null;
  const normalizedCharges = (() => {
    const raw = Array.isArray(factsData?.recent_charges)
      ? factsData.recent_charges
      : Array.isArray(factsData?.charges)
      ? factsData.charges
      : [];
    return raw.map((ch) => {
      const amountCents =
        typeof ch.amount_cents === "number"
          ? ch.amount_cents
          : typeof ch.amount === "number"
          ? ch.amount
          : null;
      const refundedCents = typeof ch.refunded_cents === "number" ? ch.refunded_cents : 0;
      return {
        charge_id: ch.charge_id || ch.id || null,
        amount_cents: amountCents,
        currency: (ch.currency || "usd").toUpperCase(),
        refunded_cents: refundedCents,
        status: ch.status || (amountCents !== null ? "succeeded" : "unknown"),
        created_at: ch.created_at || null,
      };
    });
  })();
  const customerExists = Boolean(
    factsData?.customer_exists ?? (factsData?.stripe_customer_id || ticket.stripe_customer_id || normalizedCharges.length > 0)
  );
  const impersonationEvent = events.find((e) => e.kind === "impersonation_attempt");
  const isSuspiciousImpersonation =
    Boolean(impersonationEvent) ||
    Boolean(ticket.handoff_reason && /impersonation|suspicious_attempt/i.test(ticket.handoff_reason));

  const formatActionTitle = (a) => {
    if (a.type === "cancel_subscription" && a.data?.mode === "reactivate") {
      return "Reactivate subscription";
    }
    return (a.type || "action").replaceAll("_", " ");
  };

  return (
    <div className="p-4 sm:p-6 space-y-5 max-w-[1440px] mx-auto text-[#111827]">
      {/* Header Bar */}
      <Card className="p-4 sm:p-5">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="flex items-start sm:items-center gap-3 min-w-0">
            <Button
              variant="secondary"
              size="sm"
              onClick={onBack}
              className="!p-2 shrink-0"
              aria-label="Back to tickets"
            >
              <ArrowLeft className="h-4 w-4" />
            </Button>
            <div className="min-w-0">
              <div className="flex items-center gap-2.5 flex-wrap">
                <h1 className="text-lg font-bold text-[#111827] font-mono">Ticket #{ticket.id}</h1>
                <StatusBadge status={ticket.status} />
                {ticket.flagged_wrong && (
                  <span className="inline-flex items-center gap-1 text-[11px] px-2.5 py-0.5 rounded-full bg-rose-50 border border-rose-200 text-rose-700 font-semibold">
                    <Flag className="h-3 w-3" />
                    <span>Flagged Wrong Decision</span>
                  </span>
                )}
              </div>
              <p className="text-xs text-[#64748B] mt-1 truncate">
                Customer: <span className="font-semibold text-[#111827]">{ticket.customer_email || ticket.customer_ref}</span>
                {" · "}Use case:{" "}
                <span className="capitalize font-medium text-[#111827]">
                  {ticket.use_case ? ticket.use_case.replaceAll("_", " ") : "general"}
                </span>
                {ticket.created_at && (
                  <>
                    {" · "}Opened{" "}
                    <span className="font-mono">
                      {new Date(ticket.created_at).toLocaleString([], { dateStyle: "short", timeStyle: "short" })}
                    </span>
                  </>
                )}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            {isViewer ? (
              <span className="text-xs font-semibold text-[#64748B] bg-[#F8FAFC] px-3 py-1.5 rounded-xl border border-[#E2E8F0] inline-flex items-center gap-1.5">
                <Shield className="h-3.5 w-3.5 text-[#635BFF]" />
                <span>Read-Only Audit View</span>
              </span>
            ) : (
              <>
                {!ticket.assigned_agent_id ? (
                  isAgent && (
                    <Button onClick={handleTakeover} disabled={takeoverBusy} size="sm">
                      {takeoverBusy ? <Spinner size="xs" className="text-white" /> : <Headphones className="h-3.5 w-3.5" />}
                      <span>{takeoverBusy ? "Please wait…" : "Take Over Ticket"}</span>
                    </Button>
                  )
                ) : (
                  <span className="text-xs font-medium text-[#111827] bg-[#F8FAFC] px-3 py-1.5 rounded-xl border border-[#E2E8F0] inline-flex items-center gap-1.5">
                    <Headphones className="h-3.5 w-3.5 text-[#635BFF]" />
                    <span>
                      Assigned: <strong>{ticket.agent_name || "Agent"}</strong>
                    </span>
                  </span>
                )}

                <select
                  value={ticket.status}
                  disabled={statusBusy}
                  onChange={(e) => handleStatusChange(e.target.value)}
                  className="bg-white border border-[#E2E8F0] rounded-xl px-3 py-1.5 text-xs font-medium text-[#111827] focus:outline-none focus:border-[#635BFF] disabled:opacity-60"
                >
                  {SYSTEM_STATUSES.includes(ticket.status) && (
                    <option value={ticket.status} disabled>
                      {ticket.status.replaceAll("_", " ")} (system)
                    </option>
                  )}
                  <option value="open">Open</option>
                  <option value="waiting_for_customer">Waiting for Customer</option>
                  <option value="needs_human">Needs a Human</option>
                  <option value="closed">Closed</option>
                </select>

                {!ticket.flagged_wrong && (
                  <Button variant="dangerSoft" size="sm" onClick={() => setFlagOpen(true)}>
                    <Flag className="h-3.5 w-3.5" />
                    <span>Flag Wrong Decision</span>
                  </Button>
                )}
              </>
            )}
          </div>
        </div>
      </Card>

      {/* Security / Impersonation Warning or Handoff Banner */}
      {isSuspiciousImpersonation ? (
        <div className="p-4 rounded-2xl bg-rose-50 border border-rose-300 text-rose-950 space-y-1.5">
          <div className="flex items-center gap-2 font-bold text-xs uppercase tracking-wider text-rose-800">
            <AlertTriangle className="h-4 w-4 text-rose-600 shrink-0" />
            <span>Security Alert: Unverified Identity Claim / Impersonation Attempt</span>
          </div>
          <p className="text-xs text-rose-900">
            <strong>Reason:</strong> {impersonationEvent?.data?.reason || "suspicious_attempt / impersonation"} ·{" "}
            <strong>Handoff reason:</strong>{" "}
            {impersonationEvent?.data?.handoff_reason || ticket.handoff_reason || "customer asked for another account's data"}
          </p>
          <p className="text-xs text-rose-900 font-mono">
            Claimed email(s):{" "}
            <strong>
              {impersonationEvent?.data?.claimed_emails?.length
                ? impersonationEvent.data.claimed_emails.join(", ")
                : "(unverified external account)"}
            </strong>{" "}
            · Verified session:{" "}
            <strong>{impersonationEvent?.data?.verified_session_email || ticket.customer_email || ticket.customer_ref || "unknown"}</strong>{" "}
            · Lookup performed: <strong>{impersonationEvent?.data?.lookup_performed ? "Yes" : "No"}</strong>
          </p>
          <p className="text-[11px] text-rose-700 font-semibold">
            Do NOT look up or disclose billing details for any unverified email claimed in chat.
          </p>
        </div>
      ) : ticket.handoff_reason ? (
        <div className="px-4 py-3 rounded-2xl bg-amber-50 border border-amber-200 text-amber-900 text-xs flex items-center gap-2.5">
          <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0" />
          <span>
            <strong>Handoff Reason:</strong> {ticket.handoff_reason}
          </span>
        </div>
      ) : null}

      {/* Main 2-Column Workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Left Column (7 cols): Full Chat Transcript & Reply Box */}
        <Card className="lg:col-span-7 flex flex-col h-[680px] overflow-hidden">
          <div className="px-5 py-3.5 border-b border-[#E2E8F0] flex items-center justify-between bg-[#F8FAFC]">
            <div>
              <h2 className="text-sm font-semibold text-[#111827]">Conversation Transcript</h2>
              <p className="text-[11px] text-[#64748B]">Full customer, AI assistant, and live agent thread</p>
            </div>
            <span className="text-[11px] text-[#64748B] font-mono bg-white px-2.5 py-1 rounded-full border border-[#E2E8F0]">
              {messages.length} messages
            </span>
          </div>

          <div className="flex-1 p-5 overflow-y-auto space-y-4 bg-white">
            {messages.length === 0 ? (
              <p className="text-xs text-[#64748B] text-center py-12">No messages in this ticket.</p>
            ) : (
              messages.map((m) => {
                const isCustomer = m.sender === "customer";
                const isAgent = m.sender === "agent";
                const isSystem = m.sender === "system";

                if (isSystem) {
                  return (
                    <div key={m.id} className="text-center my-2">
                      <span className="inline-block text-[11px] px-3 py-1 rounded-full bg-[#F8FAFC] border border-[#E2E8F0] text-[#64748B] font-mono">
                        {m.content}
                      </span>
                    </div>
                  );
                }

                return (
                  <div
                    key={m.id}
                    className={`flex flex-col ${isCustomer ? "items-start" : "items-end"}`}
                  >
                    <div className="flex items-center gap-1.5 mb-1 px-1">
                      {isCustomer ? (
                        <>
                          <User className="h-3 w-3 text-[#64748B]" />
                          <span className="text-[11px] font-semibold text-[#64748B]">Customer</span>
                        </>
                      ) : isAgent ? (
                        <>
                          <Headphones className="h-3 w-3 text-[#635BFF]" />
                          <span className="text-[11px] font-semibold text-[#635BFF]">
                            Agent ({m.sender_name || ticket.agent_name || "Live"})
                          </span>
                        </>
                      ) : (
                        <>
                          <Sparkles className="h-3 w-3 text-emerald-600" />
                          <span className="text-[11px] font-semibold text-emerald-700">SupportPilot AI</span>
                        </>
                      )}
                      <span className="text-[10px] text-[#64748B] font-mono ml-1.5">
                        {new Date(m.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                      </span>
                    </div>

                    <div
                      className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-xs leading-relaxed whitespace-pre-wrap ${
                        isCustomer
                          ? "bg-[#F8FAFC] border border-[#E2E8F0] text-[#111827]"
                          : isAgent
                          ? "bg-[#635BFF] text-white shadow-xs"
                          : "bg-emerald-50 border border-emerald-200 text-emerald-950"
                      }`}
                    >
                      {m.content}
                    </div>
                  </div>
                );
              })
            )}
          </div>

          {!isViewer && isAgent ? (
            <form
              onSubmit={handleSendReply}
              className="p-3.5 border-t border-[#E2E8F0] bg-[#F8FAFC] flex gap-2.5 items-center"
            >
              <input
                type="text"
                value={replyText}
                onChange={(e) => setReplyText(e.target.value)}
                placeholder="Write a reply to the customer as a live agent…"
                className="flex-1 bg-white border border-[#E2E8F0] rounded-xl px-3.5 py-2 text-xs text-[#111827] placeholder-[#64748B] focus:outline-none focus:border-[#635BFF]"
              />
              <Button type="submit" disabled={!replyText.trim() || sending}>
                {sending ? <Spinner size="xs" className="text-white" /> : <Send className="h-3.5 w-3.5" />}
                <span>{sending ? "Please wait…" : "Send Reply"}</span>
              </Button>
            </form>
          ) : (
            <div className="p-3 border-t border-[#E2E8F0] bg-[#F8FAFC] text-xs text-[#64748B] flex items-center gap-2">
              <Shield className="h-3.5 w-3.5 text-[#64748B]" />
              <span>Replies are restricted to Support Agents and Administrators.</span>
            </div>
          )}
        </Card>

        {/* Right Column (5 cols): Structured Evidence, Policy, Actions & Audit */}
        <div className="lg:col-span-5 space-y-4 lg:max-h-[680px] lg:overflow-y-auto pr-0.5">
          {/* Customer Summary */}
          <Card className="p-4">
            <div className="flex items-center justify-between gap-2 mb-3">
              <div className="flex items-center gap-2">
                <Mail className="h-4 w-4 text-[#635BFF]" />
                <h2 className="text-xs font-semibold text-[#111827] uppercase tracking-wider">Customer & Context</h2>
              </div>
              {ticket.customer_id && (
                <button
                  type="button"
                  onClick={() => setCustomerModalId(ticket.customer_id)}
                  className="text-[11px] font-semibold text-[#635BFF] hover:underline cursor-pointer"
                >
                  View Profile
                </button>
              )}
            </div>
            <div className="grid grid-cols-2 gap-2.5 text-xs bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl p-3">
              <div>
                <p className="text-[11px] text-[#64748B]">Email / Ref</p>
                <p className="font-semibold text-[#111827] truncate">{ticket.customer_email || ticket.customer_ref || "Unknown"}</p>
              </div>
              <div>
                <p className="text-[11px] text-[#64748B]">Source</p>
                <p className="font-semibold text-[#111827] capitalize">{ticket.source || "chat"}</p>
              </div>
              <div>
                <p className="text-[11px] text-[#64748B]">Use Case</p>
                <p className="font-semibold text-[#111827] capitalize">
                  {ticket.use_case ? ticket.use_case.replaceAll("_", " ") : "general"}
                </p>
              </div>
              <div>
                <p className="text-[11px] text-[#64748B]">Stripe Customer</p>
                <p className="font-mono text-[11px] text-[#111827] truncate">{ticket.stripe_customer_id || "—"}</p>
              </div>
            </div>
          </Card>

          {/* AI Intent Recognition */}
          <Card className="p-4">
            <div className="flex items-center gap-2 mb-3">
              <Sparkles className="h-4 w-4 text-emerald-600" />
              <h2 className="text-xs font-semibold text-[#111827] uppercase tracking-wider">AI Understanding</h2>
            </div>
            {ticket.ai_understanding ? (
              <div className="bg-[#F8FAFC] rounded-xl p-3 border border-[#E2E8F0] font-mono text-xs space-y-1.5 text-[#111827]">
                <p>
                  <span className="text-[#64748B]">Intents:</span>{" "}
                  <strong className="text-emerald-700">
                    {JSON.stringify(ticket.ai_understanding.intents || [])}
                  </strong>
                </p>
                {ticket.ai_understanding.confirmed_reactivation && (
                  <p className="text-[#635BFF]">confirmed_reactivation: true</p>
                )}
                {ticket.ai_understanding.wants_immediate_cancel && (
                  <p className="text-amber-700">wants_immediate_cancel: true</p>
                )}
                {ticket.ai_understanding.asks_for_human && (
                  <p className="text-rose-700">asks_for_human: true</p>
                )}
                {ticket.ai_understanding.very_upset && (
                  <p className="text-rose-700">very_upset: true</p>
                )}
                {ticket.ai_understanding.mentions_legal_or_bank && (
                  <p className="text-rose-700">mentions_legal_or_bank: true</p>
                )}
                {ticket.ai_understanding.asks_about_other_account && (
                  <p className="text-rose-700 font-bold">asks_about_other_account: true (unverified)</p>
                )}
                {ticket.ai_understanding.always_human && (
                  <p className="text-rose-700">
                    <span className="text-[#64748B]">Always human:</span>{" "}
                    {String(ticket.ai_understanding.always_human).replaceAll("_", " ")}
                  </p>
                )}
                {ticket.ai_understanding.forced_handoff && (
                  <p className="text-rose-700">
                    <span className="text-[#64748B]">Forced handoff:</span> {ticket.ai_understanding.forced_handoff}
                  </p>
                )}
              </div>
            ) : (
              <p className="text-xs text-[#64748B] italic">No LLM classification needed (direct handoff or webhook event).</p>
            )}
          </Card>

          {/* Policy Rule & Decision */}
          {ruleEvent && (
            <Card className="p-4">
              <div className="flex items-center gap-2 mb-3">
                <Shield className="h-4 w-4 text-[#635BFF]" />
                <h2 className="text-xs font-semibold text-[#111827] uppercase tracking-wider">Policy Decision</h2>
              </div>
              <div className="bg-[#F8FAFC] rounded-xl p-3 border border-[#E2E8F0] text-xs space-y-2">
                <div className="flex justify-between items-center">
                  <span className="text-[#64748B]">Outcome</span>
                  <span className="font-bold uppercase font-mono px-2 py-0.5 rounded-full bg-indigo-50 border border-indigo-200 text-[#635BFF]">
                    {ruleEvent.data?.outcome}
                  </span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-[#64748B]">Rule Applied</span>
                  <span className="font-semibold text-[#111827] font-mono">{ruleEvent.data?.rule}</span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-[#64748B]">Amount Evaluated</span>
                  <span className="font-semibold text-emerald-700 font-mono">
                    ${((ruleEvent.data?.amount_cents || 0) / 100).toFixed(2)}
                  </span>
                </div>
                {ruleEvent.data?.reason && (
                  <p className="text-[11px] text-[#64748B] pt-2 border-t border-[#E2E8F0]">
                    {ruleEvent.data.reason}
                  </p>
                )}
              </div>
            </Card>
          )}

          {/* Stripe Payment & Subscription Facts */}
          {factsEvent && (
            <Card className="p-4">
              <div className="flex items-center gap-2 mb-3">
                <CreditCard className="h-4 w-4 text-amber-600" />
                <h2 className="text-xs font-semibold text-[#111827] uppercase tracking-wider">Stripe Facts Checked</h2>
              </div>
              <div className="bg-[#F8FAFC] rounded-xl p-3 border border-[#E2E8F0] text-xs space-y-2 font-mono text-[#111827]">
                <p>
                  <span className="text-[#64748B]">Customer Exists:</span>{" "}
                  <strong className={customerExists ? "text-emerald-700" : "text-rose-700"}>
                    {customerExists ? "Yes" : "No"}
                  </strong>
                </p>
                {(factsData?.stripe_customer_id || ticket.stripe_customer_id) && (
                  <p className="text-[11px] truncate">
                    <span className="text-[#64748B]">Stripe Customer:</span>{" "}
                    <span>{factsData?.stripe_customer_id || ticket.stripe_customer_id}</span>
                  </p>
                )}
                {factsData?.stripe_status && (
                  <p className="text-[11px]">
                    <span className="text-[#64748B]">Subscription Status:</span>{" "}
                    <strong className="capitalize">{factsData.stripe_status}</strong>
                  </p>
                )}
                <p>
                  <span className="text-[#64748B]">Charges Found:</span>{" "}
                  <strong>{normalizedCharges.length}</strong>
                </p>
                {normalizedCharges.length > 0 && (
                  <div className="pt-1.5 border-t border-[#E2E8F0] space-y-1.5">
                    {normalizedCharges.slice(0, 5).map((ch, idx) => (
                      <div key={ch.charge_id || idx} className="text-[11px] bg-white border border-[#E2E8F0] rounded-lg px-2.5 py-1.5 space-y-0.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-[#111827]">
                            {ch.amount_cents !== null ? `$${(ch.amount_cents / 100).toFixed(2)} ${ch.currency}` : "Amount N/A"}
                          </span>
                          <span className="px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700 text-[10px]">
                            {ch.status}
                          </span>
                        </div>
                        {ch.charge_id && (
                          <div className="text-[10px] text-[#64748B] truncate">{ch.charge_id}</div>
                        )}
                        <div className="flex items-center justify-between text-[10px] text-[#64748B]">
                          <span>{ch.created_at ? new Date(ch.created_at).toLocaleDateString() : ""}</span>
                          {ch.refunded_cents > 0 && (
                            <span className="text-amber-700">Refunded: ${(ch.refunded_cents / 100).toFixed(2)}</span>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </Card>
          )}

          {/* Executed Actions */}
          {actions.length > 0 && (
            <Card className="p-4">
              <div className="flex items-center gap-2 mb-3">
                <Zap className="h-4 w-4 text-emerald-600" />
                <h2 className="text-xs font-semibold text-[#111827] uppercase tracking-wider">Actions Performed</h2>
              </div>
              <div className="space-y-2">
                {actions.map((a) => (
                  <div key={a.id} className="bg-[#F8FAFC] rounded-xl p-3 border border-[#E2E8F0] text-xs space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-[#111827] capitalize">{formatActionTitle(a)}</span>
                      <StatusBadge status={a.status || "processed"} />
                    </div>
                    <div className="flex items-center justify-between text-[11px] text-[#64748B]">
                      <span>Executed by: <strong className="text-[#111827] uppercase">{a.by_who || "ai"}</strong></span>
                      {a.amount_cents > 0 && (
                        <span className="font-mono font-semibold text-[#111827]">${(a.amount_cents / 100).toFixed(2)}</span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {/* Approvals */}
          {approvals.length > 0 && (
            <Card className="p-4">
              <div className="flex items-center gap-2 mb-3">
                <UserCheck className="h-4 w-4 text-[#635BFF]" />
                <h2 className="text-xs font-semibold text-[#111827] uppercase tracking-wider">Approvals</h2>
              </div>
              <div className="space-y-2.5">
                {approvals.map((ap) => (
                  <div key={ap.id} className="bg-[#F8FAFC] rounded-xl p-3 border border-[#E2E8F0] text-xs space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-[#111827] capitalize">
                        {ap.action_type === "cancel_subscription" && ap.payload?.mode === "reactivate"
                          ? "Reactivate subscription"
                          : (ap.action_type || "refund").replaceAll("_", " ")}
                        {ap.amount_cents > 0 ? ` ($${(ap.amount_cents / 100).toFixed(2)})` : ""}
                      </span>
                      <StatusBadge status={ap.status} />
                    </div>
                    {ap.decided_by_name && (
                      <p className="text-[11px] text-[#64748B]">
                        {ap.status === "rejected" ? "Rejected by:" : "Approved by:"}{" "}
                        <strong className="text-[#111827]">{ap.decided_by_name}</strong>
                        {ap.decided_at && (
                          <span className="font-mono ml-1.5">
                            ({new Date(ap.decided_at).toLocaleString([], { dateStyle: "short", timeStyle: "short" })})
                          </span>
                        )}
                      </p>
                    )}
                    {ap.decision_reason && (
                      <p className="text-[11px] text-[#64748B]">Reason: {ap.decision_reason}</p>
                    )}
                  </div>
                ))}
              </div>
            </Card>
          )}

          {/* Audit Timeline */}
          <Card className="p-4">
            <div className="flex items-center gap-2 mb-3">
              <Clock className="h-4 w-4 text-[#64748B]" />
              <h2 className="text-xs font-semibold text-[#111827] uppercase tracking-wider">Audit Timeline</h2>
            </div>
            <div className="space-y-2.5 border-l-2 border-[#E2E8F0] pl-3.5 ml-1.5 text-xs">
              {events.length === 0 ? (
                <p className="text-[#64748B] italic">No events logged.</p>
              ) : (
                events.map((ev, i) => {
                  const actorName = ev.data?.approver_name || ev.data?.agent_name;
                  const isSec = ev.kind === "impersonation_attempt" || /fail|reject|error/i.test(ev.kind);
                  const isHuman = Boolean(actorName) || /agent|approv/i.test(ev.kind);
                  const dotColor = isSec ? "bg-rose-500" : isHuman ? "bg-[#635BFF]" : "bg-emerald-500";
                  return (
                    <div key={i} className="relative">
                      <span className={`absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full ${dotColor} ring-4 ring-white`} />
                      <p className="font-semibold text-[#111827] capitalize">
                        {ev.kind === "ticket_takeover" && ev.data?.previous_agent_name ? (
                          <span className="normal-case">
                            Taken over from <strong>{ev.data.previous_agent_name}</strong> by{" "}
                            <strong>{ev.data.agent_name || "Admin"}</strong>
                          </span>
                        ) : (
                          <>
                            {ev.kind.replaceAll("_", " ")}
                            {actorName && (
                              <span className="ml-1.5 font-normal text-[#64748B] normal-case">
                                by <strong className="text-[#111827]">{actorName}</strong>
                              </span>
                            )}
                          </>
                        )}
                      </p>
                      {ev.kind === "impersonation_attempt" && ev.data && (
                        <p className="text-[11px] text-rose-700 font-mono mt-0.5">
                          {ev.data.reason} · claimed={JSON.stringify(ev.data.claimed_emails || [])} · lookup_performed=
                          {String(Boolean(ev.data.lookup_performed))}
                        </p>
                      )}
                      <p className="text-[10px] text-[#64748B] font-mono">
                        {new Date(ev.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
                      </p>
                    </div>
                  );
                })
              )}
            </div>
          </Card>
        </div>
      </div>

      {/* Flag Wrong Decision Modal */}
      <Modal
        open={flagOpen}
        onClose={() => setFlagOpen(false)}
        title="Flag Wrong AI Decision"
        subtitle="Record a disagreement in AI Performance metrics for quality review."
      >
        <form onSubmit={handleFlagWrong} className="space-y-4">
          <textarea
            required
            rows={3}
            value={flagReason}
            onChange={(e) => setFlagReason(e.target.value)}
            placeholder="E.g., AI should have classified this as duplicate charge instead of standard refund…"
            className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl p-3 text-xs text-[#111827] placeholder-[#64748B] focus:outline-none focus:border-[#635BFF] focus:bg-white"
          />
          <div className="flex gap-2 justify-end">
            <Button variant="secondary" disabled={flagBusy} onClick={() => setFlagOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="danger" disabled={flagBusy}>
              {flagBusy ? (
                <>
                  <Spinner size="xs" className="text-white" />
                  <span>Please wait…</span>
                </>
              ) : (
                "Submit Flag"
              )}
            </Button>
          </div>
        </form>
      </Modal>

      <CustomerDetailModal
        customerId={customerModalId}
        onClose={() => setCustomerModalId(null)}
        onSelectTicket={onSelectTicket}
      />
    </div>
  );
}
