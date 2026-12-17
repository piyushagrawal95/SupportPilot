import React, { useState, useEffect } from "react";
import {
  TrendingUp,
  Sparkles,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  Clock,
  ShieldAlert,
  ArrowRight,
  Flag,
  FlaskConical,
} from "lucide-react";
import { api } from "../api";
import { LoadingState } from "../components/ui";
import LiveTestingDashboard from "../components/LiveTestingDashboard";

export default function AIPerformanceView({ onSelectTicket }) {
  const [sectionTab, setSectionTab] = useState("telemetry"); // telemetry | live_testing
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [range, setRange] = useState("all");

  const fetchPerformance = async (rKey = range) => {
    setLoading(true);
    try {
      const res = await api.getPerformance(rKey);
      setData(res);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchPerformance(range);
  }, [range]);

  if (sectionTab === "telemetry" && (loading || !data)) {
    return (
      <div className="p-8 flex items-center justify-center min-h-[50vh]">
        <LoadingState message="Analyzing AI performance — please wait a moment…" />
      </div>
    );
  }

  const aiOwn = data?.ai_own_actions || { count: 0, total_dollars: 0 };
  const approved = data?.approved_actions || { count: 0, total_dollars: 0 };
  const rejected = data?.rejected_actions || { count: 0 };
  const disagreementRate = data?.disagreement_rate_pct || 0;
  const flaggedCount = data?.flagged_wrong_count || 0;
  const avgTimeSeconds = data?.average_resolution_seconds || 0;

  return (
    <div className="p-4 sm:p-8 space-y-8 max-w-7xl mx-auto min-w-0 w-full">
      {/* Header & Section Tabs */}
      <div className="flex flex-col gap-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-xl font-bold text-slate-900 tracking-tight flex items-center gap-2.5">
              <TrendingUp className="h-5 w-5 text-blue-600" />
              <span>AI Governance, Evaluation &amp; Trust Telemetry</span>
            </h1>
            <p className="text-xs text-slate-500 mt-1">
              Trust telemetry, LLM-as-a-Judge quality evaluation, offline calibration, and live end-to-end test execution.
            </p>
          </div>
          {sectionTab === "telemetry" && (
            <div className="inline-flex bg-[#F8FAFC] p-1 rounded-xl border border-[#E2E8F0] text-xs font-semibold">
              {[
                { id: "all", label: "All Time" },
                { id: "today", label: "Today" },
                { id: "7d", label: "7 Days" },
                { id: "30d", label: "30 Days" },
              ].map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setRange(opt.id)}
                  className={`px-3 py-1.5 rounded-lg transition cursor-pointer ${
                    range === opt.id ? "bg-white text-[#635BFF] shadow-xs" : "text-[#64748B] hover:text-[#111827]"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="flex items-center gap-2 border-b border-[#E2E8F0] pb-1">
          <button
            type="button"
            onClick={() => setSectionTab("telemetry")}
            className={`px-4 py-2 rounded-t-xl text-xs font-semibold inline-flex items-center gap-2 border-b-2 transition cursor-pointer ${
              sectionTab === "telemetry"
                ? "border-[#635BFF] text-[#635BFF] bg-indigo-50/40"
                : "border-transparent text-[#64748B] hover:text-[#111827]"
            }`}
          >
            <TrendingUp className="h-3.5 w-3.5" />
            <span>Trust &amp; Telemetry</span>
          </button>
          <button
            type="button"
            onClick={() => setSectionTab("live_testing")}
            className={`px-4 py-2 rounded-t-xl text-xs font-semibold inline-flex items-center gap-2 border-b-2 transition cursor-pointer ${
              sectionTab === "live_testing"
                ? "border-[#635BFF] text-[#635BFF] bg-indigo-50/40"
                : "border-transparent text-[#64748B] hover:text-[#111827]"
            }`}
          >
            <FlaskConical className="h-3.5 w-3.5" />
            <span>Complete Product QA &amp; AI Evaluation</span>
          </button>
        </div>
      </div>

      {sectionTab === "live_testing" ? (
        <LiveTestingDashboard />
      ) : (
        <>

      {/* Top 5 Metrics Cards (including Watching Mode Agreement) */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-4">
        {/* Metric 1: Autonomous AI Actions */}
        <div className="bg-gradient-to-br from-emerald-50/70 via-white to-white border border-emerald-100 rounded-2xl p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-600 uppercase tracking-wider">AI on its own</span>
            <div className="p-2 rounded-xl bg-emerald-100 text-emerald-700">
              <Sparkles className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-3">
            <span className="text-3xl font-black text-slate-900 font-mono">{aiOwn.count}</span>
            <p className="text-xs text-emerald-700 font-mono font-semibold mt-0.5">${aiOwn.total_dollars.toFixed(2)} refunded automatically</p>
          </div>
        </div>

        {/* Metric 2: Actions Approved by Humans */}
        <div className="bg-gradient-to-br from-blue-50/70 via-white to-white border border-blue-100 rounded-2xl p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-600 uppercase tracking-wider">Approved by Human</span>
            <div className="p-2 rounded-xl bg-blue-100 text-blue-700">
              <CheckCircle2 className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-3">
            <span className="text-3xl font-black text-blue-700 font-mono">{approved.count}</span>
            <p className="text-xs text-slate-500 font-mono mt-0.5">${approved.total_dollars.toFixed(2)} approved payout</p>
          </div>
        </div>

        {/* Metric 3: Human Disagreement Rate */}
        <div className="bg-gradient-to-br from-rose-50/70 via-white to-white border border-rose-100 rounded-2xl p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-600 uppercase tracking-wider">Disagreement Rate</span>
            <div className={`p-2 rounded-xl ${disagreementRate > 10 ? "bg-rose-100 text-rose-700" : "bg-emerald-100 text-emerald-700"}`}>
              <ShieldAlert className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-3">
            <span className={`text-3xl font-black font-mono ${disagreementRate > 10 ? "text-rose-600" : "text-slate-900"}`}>
              {disagreementRate}%
            </span>
            <p className="text-xs text-slate-500 mt-0.5">
              {rejected.count} rejected + {flaggedCount} flagged wrong
            </p>
          </div>
        </div>

        {/* Metric 4: Average Resolution Time */}
        <div className="bg-gradient-to-br from-indigo-50/70 via-white to-white border border-indigo-100 rounded-2xl p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-600 uppercase tracking-wider">Avg Resolution Time</span>
            <div className="p-2 rounded-xl bg-indigo-100 text-indigo-700">
              <Clock className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-3">
            <span className="text-3xl font-black text-slate-900 font-mono">
              {avgTimeSeconds > 60 ? `${Math.round(avgTimeSeconds / 60)}m` : `${avgTimeSeconds}s`}
            </span>
            <p className="text-xs text-slate-500 mt-0.5">from first message to resolution</p>
          </div>
        </div>

        {/* Metric 5: Watching Mode Agreement */}
        <div className="bg-gradient-to-br from-amber-50/70 via-white to-white border border-amber-100 rounded-2xl p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-600 uppercase tracking-wider">Watching Mode</span>
            <div className="p-2 rounded-xl bg-amber-100 text-amber-700">
              <CheckCircle2 className="h-4 w-4" />
            </div>
          </div>
          <div className="mt-3">
            <span className="text-3xl font-black text-amber-700 font-mono">
              {data.watching_mode?.agreement_rate_pct !== null && data.watching_mode?.agreement_rate_pct !== undefined
                ? `${data.watching_mode.agreement_rate_pct}%`
                : "N/A"}
            </span>
            <p className="text-xs text-slate-500 mt-0.5">
              {data.watching_mode?.agreed ?? 0} agreed / {data.watching_mode?.total_suggestions ?? 0} reviewed
            </p>
          </div>
        </div>
      </div>

      {/* Middle Section: Money Refunded Auto vs With Approval & Hand-off Breakdown */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Money Refunded Comparison */}
        <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-sm">
          <h2 className="text-sm font-bold text-slate-900 uppercase tracking-wider mb-4">
            Financial Exposure: Autonomous vs Approved
          </h2>
          <div className="space-y-4">
            <div>
              <div className="flex justify-between text-xs font-medium mb-1">
                <span className="text-slate-700">Autonomous AI Payouts (Under $50)</span>
                <span className="text-emerald-700 font-mono font-bold">${aiOwn.total_dollars.toFixed(2)}</span>
              </div>
              <div className="h-3 w-full bg-slate-100 rounded-full overflow-hidden">
                <div
                  className="h-full bg-emerald-500 rounded-full transition-all duration-500"
                  style={{
                    width: `${
                      aiOwn.total_dollars + approved.total_dollars > 0
                        ? (aiOwn.total_dollars / (aiOwn.total_dollars + approved.total_dollars)) * 100
                        : 50
                    }%`,
                  }}
                />
              </div>
            </div>

            <div>
              <div className="flex justify-between text-xs font-medium mb-1">
                <span className="text-slate-700">Human-Approved Payouts (Over $50 / Risk)</span>
                <span className="text-[#635BFF] font-mono font-bold">${approved.total_dollars.toFixed(2)}</span>
              </div>
              <div className="h-3 w-full bg-slate-100 rounded-full overflow-hidden">
                <div
                  className="h-full bg-[#635BFF] rounded-full transition-all duration-500"
                  style={{
                    width: `${
                      aiOwn.total_dollars + approved.total_dollars > 0
                        ? (approved.total_dollars / (aiOwn.total_dollars + approved.total_dollars)) * 100
                        : 50
                    }%`,
                  }}
                />
              </div>
            </div>

            <p className="text-xs text-[#64748B] pt-2 border-t border-[#E2E8F0] leading-relaxed">
              Every automated payout is strictly governed by the <strong>$50 single limit</strong> and <strong>$500 daily safety cap</strong> in policy code.
            </p>
          </div>
        </div>

        {/* Hand-off to Humans Breakdown */}
        <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <h2 className="text-sm font-semibold text-[#111827] uppercase tracking-wider mb-4">
            Hand-offs to Humans ({data.total_handoffs} total)
          </h2>
          <div className="space-y-2.5">
            {data.handoff_reasons?.length === 0 ? (
              <p className="text-xs text-[#64748B] py-4 text-center">No hand-offs recorded yet.</p>
            ) : (
              data.handoff_reasons?.map((h, i) => (
                <div key={i} className="flex items-center justify-between p-2.5 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] text-xs">
                  <span className="text-[#111827] font-medium">{h.reason}</span>
                  <span className="font-mono font-bold text-amber-800 bg-amber-50 px-2.5 py-0.5 rounded-full border border-amber-200">
                    {h.count}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* Breakdown by Use Case Table */}
      <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)] overflow-hidden">
        <h2 className="text-sm font-semibold text-[#111827] uppercase tracking-wider mb-4">
          Breakdown by Use Case
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                <th className="py-3 px-4">Use Case</th>
                <th className="py-3 px-4">Total Volume</th>
                <th className="py-3 px-4">Resolved by AI</th>
                <th className="py-3 px-4">Pending or Human</th>
                <th className="py-3 px-4 text-right">Avg Resolution</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {data.use_case_breakdown?.map((u, i) => (
                <tr key={i} className="hover:bg-[#F8FAFC] transition">
                  <td className="py-3 px-4 font-semibold text-[#111827] capitalize">
                    {u.use_case.replaceAll("_", " ")}
                  </td>
                  <td className="py-3 px-4 font-mono text-[#111827]">{u.total}</td>
                  <td className="py-3 px-4 font-mono text-emerald-700 font-bold">{u.resolved_by_ai}</td>
                  <td className="py-3 px-4 font-mono text-amber-700">{u.pending_or_human}</td>
                  <td className="py-3 px-4 font-mono text-[#64748B] text-right">
                    {u.avg_seconds > 60 ? `${Math.round(u.avg_seconds / 60)}m` : `${u.avg_seconds}s`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Spot-Checked Flagged Wrong Tickets */}
      {flaggedCount > 0 && (
        <div className="bg-white border border-rose-200 rounded-2xl p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="flex items-center gap-2 mb-4">
            <Flag className="h-4 w-4 text-rose-500" />
            <h2 className="text-sm font-semibold text-rose-800 uppercase tracking-wider">
              Spot-Checked Decisions Flagged as Incorrect ({flaggedCount})
            </h2>
          </div>
          <div className="space-y-3">
            {data.flagged_tickets?.map((t) => (
              <div
                key={t.id}
                onClick={() => onSelectTicket(t.id)}
                className="p-3.5 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] flex items-center justify-between hover:border-[#635BFF] cursor-pointer transition"
              >
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-bold text-[#635BFF] text-xs">Ticket #{t.id}</span>
                    <span className="text-xs text-[#111827] font-semibold">{t.customer_email}</span>
                  </div>
                  <p className="text-xs text-rose-600 mt-1">Reason: "{t.flag_reason || "Flagged in review"}"</p>
                </div>
                <div className="flex items-center gap-2 text-xs text-[#64748B]">
                  <span>Inspect</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
        </>
      )}
    </div>
  );
}
