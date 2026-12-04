import React, { useState, useEffect } from "react";
import { ScrollText, RefreshCw, Filter, Sparkles, UserCheck, User, Mail, DollarSign, ShieldAlert, CheckCircle2 } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../context/AuthContext";
import { LoadingState } from "../components/ui";

export default function ActivityLogView({ onSelectTicket }) {
  const { isAdmin } = useAuth();
  const [data, setData] = useState({ actions: [], emails: [], total: 0 });
  const [alerts, setAlerts] = useState([]);
  const [auditLogs, setAuditLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [executedByFilter, setExecutedByFilter] = useState("all");
  const [actionTypeFilter, setActionTypeFilter] = useState("all");
  const [tab, setTab] = useState("actions"); // 'actions' | 'emails' | 'alerts' | 'audit'

  const fetchActivity = async () => {
    setLoading(true);
    try {
      const params = {};
      if (executedByFilter !== "all") params.executed_by = executedByFilter;
      if (actionTypeFilter !== "all") params.action_type = actionTypeFilter;
      const [res, alertRes, auditRes] = await Promise.all([
        api.getActivity(params),
        api.getSecurityAlerts().catch(() => ({ alerts: [] })),
        api.getAuditLogs().catch(() => ({ logs: [] })),
      ]);
      setData(res);
      setAlerts(alertRes.alerts || []);
      setAuditLogs(auditRes.logs || []);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  const handleResolveAlert = async (alertId) => {
    const note = window.prompt("Resolution note for audit record:", "Reviewed and verified");
    if (!note || !note.trim()) return;
    try {
      await api.resolveSecurityAlert(alertId, "resolved", note.trim());
      await fetchActivity();
    } catch (err) {
      alert(err.message || "Could not resolve alert");
    }
  };

  useEffect(() => {
    fetchActivity();
  }, [executedByFilter, actionTypeFilter]);

  const executorBadges = {
    ai_auto: {
      label: "AI on its own",
      color: "bg-emerald-50 text-emerald-700 border-emerald-200",
      icon: Sparkles,
    },
    ai_after_approval: {
      label: "AI after approval",
      color: "bg-amber-50 text-amber-700 border-amber-200",
      icon: UserCheck,
    },
    human: {
      label: "Human manually",
      color: "bg-blue-50 text-blue-700 border-blue-200",
      icon: User,
    },
  };

  return (
    <div className="p-4 sm:p-6 space-y-5 max-w-[1440px] mx-auto text-[#111827]">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-[#111827] tracking-tight flex items-center gap-2.5">
            <span className="h-9 w-9 rounded-xl bg-indigo-50 border border-indigo-200 flex items-center justify-center text-[#635BFF]">
              <ScrollText className="h-4.5 w-4.5" />
            </span>
            <span>Activity & Audit Log</span>
          </h1>
          <p className="text-xs text-[#64748B] mt-1">
            Immutable audit trail of every refund, subscription update, and customer email dispatched.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex flex-wrap bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl p-1 text-xs">
            <button
              type="button"
              onClick={() => setTab("actions")}
              className={`px-3 py-1.5 rounded-lg font-semibold transition cursor-pointer ${
                tab === "actions"
                  ? "bg-white text-[#635BFF] shadow-xs"
                  : "text-[#64748B] hover:text-[#111827]"
              }`}
            >
              Financial Actions ({data.actions.length})
            </button>
            <button
              type="button"
              onClick={() => setTab("emails")}
              className={`px-3 py-1.5 rounded-lg font-semibold transition cursor-pointer ${
                tab === "emails"
                  ? "bg-white text-[#635BFF] shadow-xs"
                  : "text-[#64748B] hover:text-[#111827]"
              }`}
            >
              Email Outbox ({data.emails.length})
            </button>
            <button
              type="button"
              onClick={() => setTab("alerts")}
              className={`px-3 py-1.5 rounded-lg font-semibold transition cursor-pointer inline-flex items-center gap-1.5 ${
                tab === "alerts"
                  ? "bg-white text-[#635BFF] shadow-xs"
                  : "text-[#64748B] hover:text-[#111827]"
              }`}
            >
              <ShieldAlert className="h-3.5 w-3.5 text-rose-500" />
              <span>Security Alerts ({alerts.filter((a) => a.status === "open").length})</span>
            </button>
            <button
              type="button"
              onClick={() => setTab("audit")}
              className={`px-3 py-1.5 rounded-lg font-semibold transition cursor-pointer ${
                tab === "audit"
                  ? "bg-white text-[#635BFF] shadow-xs"
                  : "text-[#64748B] hover:text-[#111827]"
              }`}
            >
              Auth & Security Audit ({auditLogs.length})
            </button>
          </div>

          <button
            type="button"
            onClick={fetchActivity}
            title="Refresh"
            className="p-2 rounded-xl border border-[#E2E8F0] bg-white text-[#64748B] hover:text-[#111827] hover:bg-slate-50 shadow-xs transition cursor-pointer"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin text-[#635BFF]" : ""}`} />
          </button>
        </div>
      </div>

      {/* Filter Row */}
      {tab === "actions" && (
        <div className="flex items-center gap-3 overflow-x-auto pb-2 border-b border-[#E2E8F0] text-xs">
          <div className="flex items-center gap-2">
            <span className="text-slate-600 font-medium">Executed By:</span>
            <select
              value={executedByFilter}
              onChange={(e) => setExecutedByFilter(e.target.value)}
              className="bg-white border border-[#E2E8F0] rounded-xl px-3 py-1.5 text-slate-700 focus:outline-none focus:border-blue-500 shadow-sm"
            >
              <option value="all">All Actors</option>
              <option value="ai_auto">AI on its own</option>
              <option value="ai_after_approval">AI after approval</option>
              <option value="human">Human manually</option>
            </select>
          </div>

          <div className="flex items-center gap-2">
            <span className="text-slate-600 font-medium">Action Type:</span>
            <select
              value={actionTypeFilter}
              onChange={(e) => setActionTypeFilter(e.target.value)}
              className="bg-white border border-[#E2E8F0] rounded-xl px-3 py-1.5 text-slate-700 focus:outline-none focus:border-blue-500 shadow-sm"
            >
              <option value="all">All Actions</option>
              <option value="refund">Refunds</option>
              <option value="cancel_subscription">Cancellations</option>
              <option value="send_update_card_link">Update Card Link</option>
            </select>
          </div>
        </div>
      )}

      {/* Table Section */}
      <div className="bg-white border border-[#E2E8F0] rounded-2xl shadow-sm overflow-hidden">
        {tab === "actions" ? (
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-[11px] font-semibold uppercase tracking-wider text-slate-600">
                <th className="py-3.5 px-4 w-16">ID</th>
                <th className="py-3.5 px-4">Action</th>
                <th className="py-3.5 px-4">Ticket / Customer</th>
                <th className="py-3.5 px-4">Amount</th>
                <th className="py-3.5 px-4">Who Took It</th>
                <th className="py-3.5 px-4">Status / Stripe Ref</th>
                <th className="py-3.5 px-4 text-right">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {loading ? (
                <tr>
                  <td colSpan={7}>
                    <LoadingState message="Loading activity records — please wait a moment…" />
                  </td>
                </tr>
              ) : data.actions.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-12 text-center text-slate-400">
                    No actions match the criteria.
                  </td>
                </tr>
              ) : (
                data.actions.map((a) => {
                  const exec = executorBadges[a.executed_by] || executorBadges.ai_auto;
                  const ExecIcon = exec.icon;

                  return (
                    <tr key={a.id} className="hover:bg-[#F8FAFC] transition">
                      <td className="py-3.5 px-4 font-mono font-bold text-slate-400">
                        #{a.id}
                      </td>
                      <td className="py-3.5 px-4 font-semibold text-slate-800 capitalize">
                        {a.action_type.replace("_", " ")}
                      </td>
                      <td className="py-3.5 px-4">
                        <button
                          onClick={() => onSelectTicket(a.ticket_id)}
                          className="font-mono text-blue-600 hover:underline font-bold"
                        >
                          Ticket #{a.ticket_id}
                        </button>
                        <p className="text-[10px] text-slate-500 truncate">{a.customer_email}</p>
                      </td>
                      <td className="py-3.5 px-4 font-mono font-bold text-slate-800">
                        {a.amount_cents > 0 ? `$${(a.amount_cents / 100).toFixed(2)}` : "—"}
                      </td>
                      <td className="py-3.5 px-4">
                        <span
                          className={`text-[11px] px-2.5 py-1 rounded-full border font-medium inline-flex items-center gap-1.5 ${exec.color}`}
                        >
                          <ExecIcon className="h-3 w-3" />
                          <span>{exec.label}</span>
                        </span>
                        {a.decided_by_name && (
                          <p className="text-[10px] text-slate-500 mt-0.5">By {a.decided_by_name}</p>
                        )}
                      </td>
                      <td className="py-3.5 px-4">
                        <span
                          className={`text-[10px] font-bold px-2 py-0.5 rounded font-mono ${
                            a.status === "done"
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                              : "bg-rose-50 text-rose-700 border border-rose-200"
                          }`}
                        >
                          {a.status}
                        </span>
                        {a.stripe_ref && (
                          <p className="font-mono text-[10px] text-slate-500 mt-0.5">{a.stripe_ref}</p>
                        )}
                      </td>
                      <td className="py-3.5 px-4 text-right font-mono text-[#64748B] text-[11px]">
                        {new Date(a.created_at).toLocaleString([], {
                          month: "short",
                          day: "numeric",
                          hour: "2-digit",
                          minute: "2-digit",
                        })}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        ) : tab === "emails" ? (
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                <th className="py-3.5 px-4 w-16">ID</th>
                <th className="py-3.5 px-4">Recipient</th>
                <th className="py-3.5 px-4">Subject</th>
                <th className="py-3.5 px-4">Provider</th>
                <th className="py-3.5 px-4">Status</th>
                <th className="py-3.5 px-4 text-right">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {data.emails.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-12 text-center text-[#64748B]">
                    No emails logged in outbox.
                  </td>
                </tr>
              ) : (
                data.emails.map((e) => (
                  <tr key={e.id} className="hover:bg-[#F8FAFC] transition">
                    <td className="py-3.5 px-4 font-mono font-semibold text-[#64748B]">#{e.id}</td>
                    <td className="py-3.5 px-4 font-mono text-[#111827]">{e.to_email}</td>
                    <td className="py-3.5 px-4 font-medium text-[#111827]">{e.subject}</td>
                    <td className="py-3.5 px-4 uppercase font-mono text-[#64748B] text-[10px]">{e.provider}</td>
                    <td className="py-3.5 px-4">
                      <span
                        className={`text-[10px] font-semibold px-2.5 py-0.5 rounded-full font-mono border ${
                          e.status === "sent"
                            ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                            : "bg-rose-50 text-rose-700 border-rose-200"
                        }`}
                      >
                        {e.status}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-right font-mono text-[#64748B] text-[11px]">
                      {new Date(e.created_at).toLocaleString([], {
                        month: "short",
                        day: "numeric",
                        hour: "2-digit",
                        minute: "2-digit",
                      })}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        ) : tab === "alerts" ? (
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                <th className="py-3.5 px-4">Severity / Type</th>
                <th className="py-3.5 px-4">Actor / Subject</th>
                <th className="py-3.5 px-4">Summary</th>
                <th className="py-3.5 px-4">Status</th>
                <th className="py-3.5 px-4 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {alerts.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-12 text-center text-[#64748B]">
                    No suspicious activity or security alerts detected.
                  </td>
                </tr>
              ) : (
                alerts.map((al) => (
                  <tr key={al.id} className="hover:bg-[#F8FAFC] transition">
                    <td className="py-3.5 px-4 space-y-1">
                      <span
                        className={`inline-block text-[10px] font-bold uppercase px-2 py-0.5 rounded-full border ${
                          al.severity === "high" || al.severity === "critical"
                            ? "bg-rose-50 text-rose-700 border-rose-200"
                            : "bg-amber-50 text-amber-800 border-amber-200"
                        }`}
                      >
                        {al.severity} · {al.kind.replaceAll("_", " ")}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 font-mono text-[11px] text-[#111827]">{al.actor_ref || "—"}</td>
                    <td className="py-3.5 px-4 text-[#111827]">
                      <p className="font-medium">{al.summary}</p>
                      {al.ticket_id && (
                        <button
                          type="button"
                          onClick={() => onSelectTicket(al.ticket_id)}
                          className="text-[11px] font-mono text-[#635BFF] hover:underline mt-0.5 cursor-pointer"
                        >
                          Inspect Ticket #{al.ticket_id}
                        </button>
                      )}
                    </td>
                    <td className="py-3.5 px-4">
                      <span
                        className={`text-[10px] font-semibold uppercase px-2.5 py-0.5 rounded-full border ${
                          al.status === "open"
                            ? "bg-rose-50 text-rose-700 border-rose-200"
                            : "bg-emerald-50 text-emerald-700 border-emerald-200"
                        }`}
                      >
                        {al.status}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-right">
                      {al.status === "open" && isAdmin ? (
                        <button
                          type="button"
                          onClick={() => handleResolveAlert(al.id)}
                          className="px-3 py-1 rounded-lg bg-[#635BFF] hover:bg-[#5248F5] text-white text-[11px] font-semibold cursor-pointer inline-flex items-center gap-1"
                        >
                          <CheckCircle2 className="h-3 w-3" />
                          <span>Resolve</span>
                        </button>
                      ) : (
                        <span className="text-[11px] text-[#64748B] font-mono">
                          {new Date(al.created_at).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}
                        </span>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        ) : (
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                <th className="py-3.5 px-4">Action</th>
                <th className="py-3.5 px-4">Actor / Role</th>
                <th className="py-3.5 px-4">Target / Ticket</th>
                <th className="py-3.5 px-4">Status</th>
                <th className="py-3.5 px-4 text-right">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {auditLogs.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-12 text-center text-[#64748B]">
                    No immutable security audit records yet.
                  </td>
                </tr>
              ) : (
                auditLogs.map((log) => (
                  <tr key={log.id} className="hover:bg-[#F8FAFC] transition">
                    <td className="py-3.5 px-4 font-mono font-semibold text-[#111827]">{log.action}</td>
                    <td className="py-3.5 px-4 text-[#111827]">
                      <span>{log.actor_email || log.actor_id || log.actor_type}</span>
                      {log.actor_role && (
                        <span className="ml-1.5 text-[10px] font-mono uppercase px-1.5 py-0.5 rounded bg-indigo-50 text-[#635BFF]">
                          {log.actor_role}
                        </span>
                      )}
                    </td>
                    <td className="py-3.5 px-4 font-mono text-[11px] text-[#64748B]">
                      {log.ticket_id ? `Ticket #${log.ticket_id}` : log.target_type ? `${log.target_type}:${log.target_id || ""}` : "—"}
                    </td>
                    <td className="py-3.5 px-4">
                      <span
                        className={`text-[10px] font-semibold px-2.5 py-0.5 rounded-full font-mono border ${
                          log.status === "ok" || log.status === "done"
                            ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                            : log.status === "pending"
                            ? "bg-amber-50 text-amber-800 border-amber-200"
                            : "bg-rose-50 text-rose-700 border-rose-200"
                        }`}
                      >
                        {log.status}
                      </span>
                    </td>
                    <td className="py-3.5 px-4 text-right font-mono text-[#64748B] text-[11px]">
                      {new Date(log.created_at).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
