import React, { useState } from "react";
import {
  Inbox,
  CheckCircle2,
  Clock,
  Headphones,
  DollarSign,
  Power,
  AlertTriangle,
  ArrowRight,
  Sparkles,
  Gauge,
  ShieldAlert,
  TrendingUp,
} from "lucide-react";
import { api } from "../api";
import { useAuth } from "../context/AuthContext";
import { Card, StatusBadge, Skeleton, LoadingState } from "../components/ui";

function DonutChart({ segments, centerLabel, centerValue }) {
  const total = segments.reduce((sum, s) => sum + (s.value || 0), 0);
  const radius = 42;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;

  return (
    <div className="relative h-32 w-32 shrink-0 flex items-center justify-center">
      <svg viewBox="0 0 110 110" className="h-32 w-32 -rotate-90">
        <circle
          cx="55"
          cy="55"
          r={radius}
          fill="none"
          stroke="#F1F5F9"
          strokeWidth="12"
        />
        {total > 0 &&
          segments.map((seg) => {
            if (!seg.value) return null;
            const dash = (seg.value / total) * circumference;
            const el = (
              <circle
                key={seg.label}
                cx="55"
                cy="55"
                r={radius}
                fill="none"
                stroke={seg.color}
                strokeWidth="12"
                strokeDasharray={`${dash} ${circumference - dash}`}
                strokeDashoffset={-offset}
                strokeLinecap="butt"
              />
            );
            offset += dash;
            return el;
          })}
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center text-center pointer-events-none">
        <span className="text-lg font-bold text-[#111827] font-mono leading-none">{centerValue}</span>
        <span className="text-[10px] text-[#64748B] mt-1 font-medium">{centerLabel}</span>
      </div>
    </div>
  );
}

export default function OverviewView({
  overview,
  performance,
  overviewRange = "today",
  onChangeOverviewRange,
  onRefreshOverview,
  onNavigate,
  onSelectTicket,
}) {
  const { isAdmin } = useAuth();
  const [togglingAi, setTogglingAi] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  if (!overview) {
    return (
      <div className="p-6 max-w-7xl mx-auto space-y-6">
        <LoadingState
          inline
          message="Loading operations dashboard — please wait a moment…"
        />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {Array.from({ length: 6 }).map((_, i) => (
            <Card key={i} className="p-5 space-y-3">
              <Skeleton className="h-3 w-28" />
              <Skeleton className="h-8 w-20" />
              <Skeleton className="h-3 w-36" />
            </Card>
          ))}
        </div>
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          <Card className="p-6 h-56" />
          <Card className="p-6 h-56" />
        </div>
      </div>
    );
  }

  const dailyRefunded = overview.refunded_today_dollars || 0;
  const dailyCap = overview.daily_cap_dollars || 500;
  const capPercent = dailyCap > 0 ? Math.min(Math.round((dailyRefunded / dailyCap) * 100), 100) : 0;

  const handleEmergencyToggle = async () => {
    if (!isAdmin || togglingAi) return;
    const next = !overview.ai_enabled;
    const msg = next
      ? "Re-enable autonomous AI processing?"
      : "Activate Emergency Off Switch? All new actions will route to human review.";
    if (!window.confirm(msg)) return;
    setTogglingAi(true);
    try {
      await api.updateSettings({ ai_enabled: next });
      await onRefreshOverview?.();
    } catch (err) {
      alert(err.message || "Could not update AI switch");
    } finally {
      setTogglingAi(false);
    }
  };

  // Real data for charts
  const aiOwn = performance?.ai_own_actions || { count: 0, total_dollars: 0 };
  const approved = performance?.approved_actions || { count: 0, total_dollars: 0 };
  const rejected = performance?.rejected_actions || { count: 0 };
  const totalHandoffs = performance?.total_handoffs || 0;
  const useCases = performance?.use_case_breakdown || [];

  const statusSegments = [
    { label: "AI Resolved (All-time)", value: overview.resolved_by_ai_total || 0, color: "#10B981" },
    { label: "Waiting Approval", value: overview.waiting_for_approval || 0, color: "#F59E0B" },
    { label: "Waiting Agent", value: overview.waiting_for_agent || 0, color: "#EF4444" },
    { label: "Needs Human", value: overview.needs_human || 0, color: "#635BFF" },
    { label: "Waiting Customer", value: overview.waiting_for_customer || 0, color: "#0EA5E9" },
    { label: "Open (Active)", value: overview.open_raw || 0, color: "#8B5CF6" },
    { label: "Closed", value: overview.closed_tickets || 0, color: "#94A3B8" },
  ];
  const totalStatusCount = statusSegments.reduce((s, x) => s + x.value, 0);

  const rangeLabel =
    overviewRange === "7d"
      ? "Last 7 Days"
      : overviewRange === "30d"
      ? "Last 30 Days"
      : overviewRange === "all"
      ? "All Time"
      : "Today";
  const ticketsMetric = overviewRange === "today" ? overview.tickets_today ?? 0 : overview.tickets_in_range ?? 0;
  const aiResolvedMetric =
    overviewRange === "today" ? overview.resolved_by_ai_today ?? 0 : overview.resolved_by_ai_in_range ?? 0;
  const refundsMetric =
    overviewRange === "today" ? dailyRefunded : overview.refunded_in_range_dollars ?? dailyRefunded;

  const actionSegments = [
    { label: "AI Independent", value: aiOwn.count || 0, color: "#10B981" },
    { label: "Human Approved", value: approved.count || 0, color: "#635BFF" },
    { label: "Rejected", value: rejected.count || 0, color: "#EF4444" },
    { label: "Human Handoffs", value: totalHandoffs || 0, color: "#F59E0B" },
  ];
  const totalActionCount = actionSegments.reduce((s, x) => s + x.value, 0);

  const kpis = [
    {
      title: `Tickets (${rangeLabel})`,
      value: ticketsMetric,
      sub: `${overview.open_tickets ?? 0} currently open (${overview.total_tickets ?? totalStatusCount} total)`,
      icon: Inbox,
      iconBg: "bg-indigo-50 text-[#635BFF] border-indigo-200",
      actionLabel: "View ticket directory",
      onClick: () => onNavigate("tickets"),
    },
    {
      title: `AI Resolved (${rangeLabel})`,
      value: aiResolvedMetric,
      sub: `${overview.resolved_by_ai_total ?? 0} resolved all-time`,
      icon: Sparkles,
      iconBg: "bg-emerald-50 text-emerald-700 border-emerald-200",
      valueColor: "text-emerald-700",
      actionLabel: "View AI performance",
      onClick: () => onNavigate("performance"),
    },
    {
      title: "Waiting for Approval",
      value: overview.waiting_for_approval ?? 0,
      sub: "Queued for finance sign-off",
      icon: Clock,
      iconBg: "bg-amber-50 text-amber-700 border-amber-200",
      valueColor: (overview.waiting_for_approval || 0) > 0 ? "text-amber-700" : "text-[#111827]",
      actionLabel: "Open approval queue",
      onClick: () => onNavigate("approvals"),
    },
    {
      title: "Live Chats Waiting",
      value: overview.waiting_for_agent ?? 0,
      sub: `${overview.available_agents?.length || 0} agents online now`,
      icon: Headphones,
      iconBg:
        (overview.waiting_for_agent || 0) > 0
          ? "bg-rose-50 text-rose-700 border-rose-200"
          : "bg-slate-100 text-[#64748B] border-[#E2E8F0]",
      valueColor: (overview.waiting_for_agent || 0) > 0 ? "text-rose-600" : "text-[#111827]",
      actionLabel: "Open live console",
      onClick: () => onNavigate("live"),
    },
    {
      title: `Auto Refunds (${rangeLabel})`,
      value: `$${refundsMetric.toFixed(2)}`,
      sub: `Today: $${dailyRefunded.toFixed(2)} · Limit $${overview.auto_refund_limit_dollars ?? 50}`,
      icon: DollarSign,
      iconBg: "bg-sky-50 text-sky-700 border-sky-200",
      actionLabel: "Inspect activity log",
      onClick: () => onNavigate("activity"),
    },
    {
      title: "Daily Refund Cap Usage",
      value: `${capPercent}%`,
      sub: `$${dailyRefunded.toFixed(2)} of $${dailyCap.toFixed(2)} daily cap`,
      icon: Gauge,
      iconBg:
        capPercent > 85
          ? "bg-rose-50 text-rose-700 border-rose-200"
          : "bg-indigo-50 text-[#635BFF] border-indigo-200",
      valueColor: capPercent > 85 ? "text-rose-600" : "text-[#111827]",
      actionLabel: isAdmin ? "Adjust safety limits" : "Inspect activity log",
      onClick: () => onNavigate(isAdmin ? "settings" : "activity"),
    },
  ];

  return (
    <div className="p-4 sm:p-6 space-y-6 max-w-7xl mx-auto text-[#111827]">
      {/* Live AI Status + Date Filter Strip (QA-008) */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-white border border-[#E2E8F0] rounded-2xl px-4 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div className="flex items-center gap-2.5 flex-wrap text-xs">
          <span
            className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full font-semibold border ${
              overview.ai_enabled
                ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                : "bg-rose-50 text-rose-700 border-rose-200"
            }`}
          >
            <span className={`h-2 w-2 rounded-full ${overview.ai_enabled ? "bg-emerald-500" : "bg-rose-500"}`} />
            <span>AI Status: {overview.ai_enabled ? "ON" : "OFF"}</span>
          </span>
          <span
            className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full font-semibold border ${
              overview.watching_mode
                ? "bg-amber-50 text-amber-800 border-amber-200"
                : "bg-indigo-50 text-[#635BFF] border-indigo-200"
            }`}
          >
            <span>Watching Mode: {overview.watching_mode ? "ON (Suggest Only)" : "OFF (Auto)"}</span>
          </span>
          {overview.auto_refunds_paused && (
            <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full font-semibold bg-rose-50 text-rose-700 border border-rose-200">
              Auto-Refunds Paused
            </span>
          )}
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <div className="inline-flex bg-[#F8FAFC] p-1 rounded-xl border border-[#E2E8F0] text-xs font-semibold">
            {[
              { id: "today", label: "Today" },
              { id: "7d", label: "7D" },
              { id: "30d", label: "30D" },
              { id: "all", label: "All" },
            ].map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => onChangeOverviewRange?.(opt.id)}
                className={`px-2.5 py-1 rounded-lg transition cursor-pointer ${
                  overviewRange === opt.id
                    ? "bg-white text-[#635BFF] shadow-xs"
                    : "text-[#64748B] hover:text-[#111827]"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            disabled={refreshing}
            onClick={async () => {
              setRefreshing(true);
              try {
                await onRefreshOverview?.();
              } finally {
                setRefreshing(false);
              }
            }}
            className="px-3 py-1.5 rounded-xl bg-white hover:bg-slate-50 border border-[#E2E8F0] text-xs font-semibold text-[#111827] cursor-pointer disabled:opacity-60"
          >
            {refreshing ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      </div>

      {/* Emergency Banner */}
      {(!overview.ai_enabled || overview.auto_refunds_paused) && (
        <div className="p-4 rounded-2xl bg-rose-50 border border-rose-200 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start sm:items-center gap-3">
            <AlertTriangle className="h-5 w-5 text-rose-600 shrink-0 mt-0.5 sm:mt-0" />
            <div>
              <p className="text-sm font-semibold text-rose-900">
                {!overview.ai_enabled
                  ? "Emergency Off Switch Active: AI autonomous actions are paused."
                  : "Daily Refund Safety Cap Reached: Auto-refunds are paused until admin reset."}
              </p>
              <p className="text-xs text-rose-700">
                {!overview.ai_enabled
                  ? "AI replies and automated actions are paused — incoming chats route directly to human support."
                  : "Incoming requests requiring money movement are safely routed to human review."}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => onNavigate("settings")}
            className="px-3.5 py-2 rounded-xl bg-white border border-rose-200 hover:bg-rose-100 text-rose-800 text-xs font-semibold transition shrink-0"
          >
            Review Governance
          </button>
        </div>
      )}

      {/* 6 KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {kpis.map((k) => {
          const Icon = k.icon;
          return (
            <Card key={k.title} onClick={k.onClick} className="p-5 flex flex-col justify-between">
              <div className="flex items-center justify-between gap-3">
                <span className="text-xs font-semibold text-[#64748B]">{k.title}</span>
                <div className={`p-2 rounded-xl border ${k.iconBg}`}>
                  <Icon className="h-4 w-4" />
                </div>
              </div>
              <div className="mt-3">
                <div className={`text-2xl sm:text-3xl font-bold font-mono tracking-tight ${k.valueColor || "text-[#111827]"}`}>
                  {k.value}
                </div>
                <p className="text-xs text-[#64748B] mt-1">{k.sub}</p>
              </div>
              <div className="mt-4 pt-3 border-t border-[#E2E8F0] flex items-center justify-between text-xs font-semibold text-[#635BFF]">
                <span>{k.actionLabel}</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </div>
            </Card>
          );
        })}
      </div>

      {/* Charts & AI Emergency Control Row */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        {/* Chart 1: Ticket Status Distribution */}
        <Card className="p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-4">
              <div>
                <h2 className="text-sm font-semibold text-[#111827]">Ticket Status Distribution</h2>
                <p className="text-xs text-[#64748B]">Live breakdown across queue & AI</p>
              </div>
              <TrendingUp className="h-4 w-4 text-[#635BFF]" />
            </div>

            <div className="flex items-center gap-5">
              <DonutChart
                segments={statusSegments}
                centerValue={totalStatusCount}
                centerLabel="tracked"
              />
              <div className="flex-1 space-y-2 text-xs">
                {statusSegments.map((s) => (
                  <div key={s.label} className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="h-2.5 w-2.5 rounded-full shrink-0" style={{ backgroundColor: s.color }} />
                      <span className="text-[#64748B] truncate">{s.label}</span>
                    </div>
                    <span className="font-mono font-semibold text-[#111827]">{s.value}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </Card>

        {/* Chart 2: Human vs AI Actions & Refund Stats */}
        <Card className="p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-4">
              <div>
                <h2 className="text-sm font-semibold text-[#111827]">Human vs AI Actions</h2>
                <p className="text-xs text-[#64748B]">Autonomous vs supervised decisions</p>
              </div>
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            </div>

            <div className="flex items-center gap-5">
              <DonutChart
                segments={actionSegments}
                centerValue={totalActionCount}
                centerLabel="actions"
              />
              <div className="flex-1 space-y-2 text-xs">
                {actionSegments.map((s) => (
                  <div key={s.label} className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="h-2.5 w-2.5 rounded-full shrink-0" style={{ backgroundColor: s.color }} />
                      <span className="text-[#64748B] truncate">{s.label}</span>
                    </div>
                    <span className="font-mono font-semibold text-[#111827]">{s.value}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="mt-4 pt-3 border-t border-[#E2E8F0] flex items-center justify-between text-xs">
            <span className="text-[#64748B]">Auto vs Approved Payouts</span>
            <span className="font-mono font-semibold text-[#111827]">
              ${(aiOwn.total_dollars || 0).toFixed(2)} / ${(approved.total_dollars || 0).toFixed(2)}
            </span>
          </div>
        </Card>

        {/* AI Control & Safety Card */}
        <Card className="p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-3">
              <div>
                <h2 className="text-sm font-semibold text-[#111827]">AI System & Emergency Switch</h2>
                <p className="text-xs text-[#64748B]">Real-time autonomous safety status</p>
              </div>
              <ShieldAlert className={`h-4 w-4 ${overview.ai_enabled ? "text-emerald-600" : "text-rose-600"}`} />
            </div>

            <div className="space-y-2.5 text-xs">
              <div className="flex items-center justify-between p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
                <span className="font-medium text-[#111827]">AI Engine Status</span>
                <span
                  className={`px-2.5 py-0.5 rounded-full font-semibold border ${
                    overview.ai_enabled
                      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                      : "bg-rose-50 text-rose-700 border-rose-200"
                  }`}
                >
                  {overview.ai_enabled ? "ON (Active)" : "OFF (Paused)"}
                </span>
              </div>

              <div className="flex items-center justify-between p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
                <span className="font-medium text-[#111827]">Watching Mode</span>
                <span
                  className={`px-2.5 py-0.5 rounded-full font-semibold border ${
                    overview.watching_mode
                      ? "bg-amber-50 text-amber-800 border-amber-200"
                      : "bg-slate-100 text-[#64748B] border-[#E2E8F0]"
                  }`}
                >
                  {overview.watching_mode ? "Suggest Only" : "Auto-Execute"}
                </span>
              </div>

              {/* Daily cap bar */}
              <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-[#111827]">Daily Refund Cap</span>
                  <span className="font-mono font-semibold text-[#111827]">
                    ${dailyRefunded.toFixed(2)} / ${dailyCap.toFixed(2)}
                  </span>
                </div>
                <div className="h-2 w-full bg-slate-200 rounded-full overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ${
                      capPercent > 90 ? "bg-rose-500" : capPercent > 65 ? "bg-amber-500" : "bg-[#635BFF]"
                    }`}
                    style={{ width: `${Math.max(capPercent, 2)}%` }}
                  />
                </div>
              </div>
            </div>
          </div>

          <div className="mt-4 flex gap-2">
            {isAdmin && (
              <>
                <button
                  type="button"
                  onClick={handleEmergencyToggle}
                  disabled={togglingAi}
                  className={`flex-1 py-2 px-3 rounded-xl text-xs font-semibold border transition flex items-center justify-center gap-1.5 cursor-pointer ${
                    overview.ai_enabled
                      ? "bg-rose-50 hover:bg-rose-100 text-rose-700 border-rose-200"
                      : "bg-emerald-600 hover:bg-emerald-700 text-white border-transparent"
                  }`}
                >
                  <Power className="h-3.5 w-3.5" />
                  <span>{overview.ai_enabled ? "Emergency Off" : "Resume AI"}</span>
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate("settings")}
                  className="flex-1 py-2 px-3 rounded-xl bg-white hover:bg-slate-50 text-[#111827] border border-[#E2E8F0] text-xs font-semibold transition cursor-pointer"
                >
                  Settings
                </button>
              </>
            )}
          </div>
        </Card>
      </div>

      {/* Use Case Resolution Breakdown Chart + Recent Tickets + Roster */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <Card className="lg:col-span-2 p-5">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="text-sm font-semibold text-[#111827]">Recent Tickets</h2>
              <p className="text-xs text-[#64748B]">Latest customer chats and Stripe webhook events</p>
            </div>
            <button
              type="button"
              onClick={() => onNavigate("tickets")}
              className="text-xs text-[#635BFF] hover:text-[#5248F5] font-semibold inline-flex items-center gap-1"
            >
              <span>View all</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>

          <div className="divide-y divide-[#E2E8F0]">
            {overview.recent_tickets?.length === 0 ? (
              <p className="text-xs text-[#64748B] py-8 text-center">No recent tickets logged yet.</p>
            ) : (
              overview.recent_tickets?.map((t) => (
                <div
                  key={t.id}
                  onClick={() => onSelectTicket(t.id)}
                  className="py-3 px-2 flex items-center justify-between gap-3 hover:bg-[#F8FAFC] rounded-xl cursor-pointer transition"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <span className="text-xs font-mono font-semibold text-[#635BFF] shrink-0">#{t.id}</span>
                    <div className="min-w-0">
                      <p className="text-xs font-semibold text-[#111827] truncate">
                        {t.customer_email || t.customer_ref || "Customer"}
                      </p>
                      <p className="text-[11px] text-[#64748B] capitalize">
                        {t.use_case ? t.use_case.replaceAll("_", " ") : t.source}
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-3 shrink-0">
                    <StatusBadge status={t.status} />
                    <span className="text-[11px] font-mono text-[#64748B] hidden sm:inline">
                      {new Date(t.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                    </span>
                  </div>
                </div>
              ))
            )}
          </div>
        </Card>

        {/* AI Resolution by Use Case + Available Agents */}
        <div className="space-y-5">
          <Card className="p-5">
            <h2 className="text-sm font-semibold text-[#111827] mb-1">Use-Case Resolution</h2>
            <p className="text-xs text-[#64748B] mb-3">AI-resolved vs total tickets by category</p>
            {useCases.length === 0 ? (
              <p className="text-xs text-[#64748B] py-4 text-center">No use-case data yet.</p>
            ) : (
              <div className="space-y-3">
                {useCases.slice(0, 5).map((u) => {
                  const pct = u.total > 0 ? Math.round((u.resolved_by_ai / u.total) * 100) : 0;
                  return (
                    <div key={u.use_case} className="space-y-1 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-medium text-[#111827] capitalize">
                          {(u.use_case || "unknown").replaceAll("_", " ")}
                        </span>
                        <span className="font-mono text-[11px] text-[#64748B]">
                          {u.resolved_by_ai}/{u.total} ({pct}%)
                        </span>
                      </div>
                      <div className="h-1.5 w-full bg-slate-100 rounded-full overflow-hidden">
                        <div className="h-full bg-[#635BFF] rounded-full" style={{ width: `${pct}%` }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          <Card className="p-5">
            <div className="flex items-center justify-between mb-3">
              <h2 className="text-sm font-semibold text-[#111827]">Live Support Roster</h2>
              {isAdmin && (
                <button
                  type="button"
                  onClick={() => onNavigate("users")}
                  className="text-xs text-[#635BFF] hover:text-[#5248F5] font-semibold cursor-pointer"
                >
                  Manage
                </button>
              )}
            </div>
            <div className="space-y-2">
              {overview.available_agents?.length === 0 ? (
                <p className="text-xs text-[#64748B] py-3 text-center">
                  No agents currently Available.
                </p>
              ) : (
                overview.available_agents?.map((a) => (
                  <div
                    key={a.id}
                    className="p-2.5 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] flex items-center justify-between"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <div className="h-7 w-7 rounded-lg bg-indigo-50 text-[#635BFF] border border-indigo-200 flex items-center justify-center font-semibold text-xs shrink-0">
                        {a.name?.[0] || "A"}
                      </div>
                      <div className="min-w-0">
                        <p className="text-xs font-semibold text-[#111827] truncate">{a.name}</p>
                        <p className="text-[10px] text-[#64748B] capitalize">{a.role}</p>
                      </div>
                    </div>
                    <span className="inline-flex items-center gap-1 text-[10px] text-emerald-700 font-semibold bg-emerald-50 px-2 py-0.5 rounded-full border border-emerald-200">
                      <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                      Online
                    </span>
                  </div>
                ))
              )}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
