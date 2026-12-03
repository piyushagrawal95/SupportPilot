import React, { useState, useEffect, useMemo } from "react";
import {
  Search,
  RefreshCw,
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  Inbox,
} from "lucide-react";
import { api } from "../api";
import { Card, StatusBadge, EmptyState, Skeleton } from "../components/ui";

export default function TicketsView({ onSelectTicket }) {
  const [tickets, setTickets] = useState([]);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState("all");
  const [useCaseFilter, setUseCaseFilter] = useState("all");
  const [agentFilter, setAgentFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [sortBy, setSortBy] = useState("created_at"); // id | created_at | status
  const [sortDir, setSortDir] = useState("desc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  const fetchTickets = async () => {
    setLoading(true);
    try {
      const params = {};
      if (statusFilter !== "all") params.status = statusFilter;
      if (useCaseFilter !== "all") params.use_case = useCaseFilter;
      if (search.trim()) params.q = search.trim();
      const data = await api.getTickets(params);
      setTickets(data || []);
      setPage(1);
    } catch (err) {
      console.error("Failed to load tickets", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchTickets();
  }, [statusFilter, useCaseFilter]);

  const handleSearchSubmit = (e) => {
    e.preventDefault();
    fetchTickets();
  };

  const toggleSort = (col) => {
    if (sortBy === col) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(col);
      setSortDir("desc");
    }
    setPage(1);
  };

  const agentNames = useMemo(() => {
    const names = new Set();
    tickets.forEach((t) => {
      if (t.agent_name) names.add(t.agent_name);
    });
    return Array.from(names).sort();
  }, [tickets]);

  const sortedTickets = useMemo(() => {
    const filtered = tickets.filter((t) => {
      if (agentFilter === "unassigned") return !t.assigned_agent_id;
      if (agentFilter !== "all") return t.agent_name === agentFilter;
      return true;
    });
    const copy = [...filtered];
    copy.sort((a, b) => {
      let av = a[sortBy];
      let bv = b[sortBy];
      if (sortBy === "created_at") {
        av = new Date(av || 0).getTime();
        bv = new Date(bv || 0).getTime();
      }
      if (av < bv) return sortDir === "asc" ? -1 : 1;
      if (av > bv) return sortDir === "asc" ? 1 : -1;
      return 0;
    });
    return copy;
  }, [tickets, agentFilter, sortBy, sortDir]);

  const totalPages = Math.max(1, Math.ceil(sortedTickets.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const paginatedTickets = sortedTickets.slice((safePage - 1) * pageSize, safePage * pageSize);

  const statusTabs = [
    { id: "all", label: "All" },
    { id: "resolved_by_ai", label: "Resolved by AI" },
    { id: "waiting_for_approval", label: "Waiting Approval" },
    { id: "waiting_for_agent", label: "Waiting Agent" },
    { id: "needs_human", label: "Needs Human" },
    { id: "waiting_for_customer", label: "Waiting Customer" },
    { id: "closed", label: "Closed" },
  ];

  const countsByStatus = tickets.reduce((acc, t) => {
    acc[t.status] = (acc[t.status] || 0) + 1;
    return acc;
  }, {});

  return (
    <div className="p-4 sm:p-6 space-y-5 max-w-7xl mx-auto text-[#111827]">
      {/* Header & Controls */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-lg font-semibold text-[#111827]">Support Tickets</h1>
            <span className="text-xs px-2.5 py-0.5 rounded-full bg-indigo-50 text-[#635BFF] border border-indigo-200 font-semibold font-mono">
              {tickets.length}
            </span>
          </div>
          <p className="text-xs text-[#64748B] mt-0.5">
            Customer chats and Stripe webhook events with full audit evidence.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <form onSubmit={handleSearchSubmit} className="relative w-full sm:w-72">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[#64748B]" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search ticket # or email…"
              className="w-full bg-white border border-[#E2E8F0] rounded-xl pl-9 pr-3.5 py-2 text-xs text-[#111827] placeholder-[#94A3B8] focus:outline-none focus:border-[#635BFF] shadow-2xs"
            />
          </form>

          <select
            value={useCaseFilter}
            onChange={(e) => setUseCaseFilter(e.target.value)}
            aria-label="Filter by use case"
            className="bg-white border border-[#E2E8F0] rounded-xl px-3 py-2 text-xs text-[#111827] focus:outline-none focus:border-[#635BFF] shadow-2xs"
          >
            <option value="all">All Use Cases</option>
            <option value="duplicate_charge">Duplicate Charge</option>
            <option value="refund">Refund Request</option>
            <option value="cancellation">Cancellation / Reactivation</option>
            <option value="failed_payment">Failed Payment</option>
            <option value="dispute">Dispute</option>
          </select>

          <select
            value={agentFilter}
            onChange={(e) => {
              setAgentFilter(e.target.value);
              setPage(1);
            }}
            aria-label="Filter by assigned agent"
            className="bg-white border border-[#E2E8F0] rounded-xl px-3 py-2 text-xs text-[#111827] focus:outline-none focus:border-[#635BFF] shadow-2xs"
          >
            <option value="all">All Assignees</option>
            <option value="unassigned">Unassigned</option>
            {agentNames.map((n) => (
              <option key={n} value={n}>
                Agent: {n}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={fetchTickets}
            title="Refresh tickets"
            className="p-2 rounded-xl border border-[#E2E8F0] bg-white text-[#64748B] hover:text-[#111827] hover:bg-slate-50 shadow-2xs transition"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin text-[#635BFF]" : ""}`} />
          </button>
        </div>
      </div>

      {/* Status Filter Pills */}
      <div className="flex items-center gap-2 overflow-x-auto pb-1">
        {statusTabs.map((tab) => {
          const isActive = statusFilter === tab.id;
          const count = tab.id === "all" ? tickets.length : countsByStatus[tab.id] || 0;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setStatusFilter(tab.id)}
              className={`px-3 py-1.5 rounded-xl text-xs font-medium whitespace-nowrap transition flex items-center gap-1.5 ${
                isActive
                  ? "bg-[#635BFF] text-white font-semibold shadow-xs"
                  : "bg-white border border-[#E2E8F0] text-[#64748B] hover:text-[#111827] hover:bg-slate-50"
              }`}
            >
              <span>{tab.label}</span>
              {count > 0 && (
                <span
                  className={`text-[10px] px-1.5 py-0.5 rounded-full font-semibold ${
                    isActive ? "bg-white/20 text-white" : "bg-slate-100 text-[#111827]"
                  }`}
                >
                  {count}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Table */}
      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse min-w-[720px]">
            <thead>
              <tr className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                <th className="py-3 px-4 w-24">
                  <button
                    type="button"
                    onClick={() => toggleSort("id")}
                    className="inline-flex items-center gap-1 hover:text-[#111827]"
                  >
                    <span>ID</span>
                    <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="py-3 px-4">Customer</th>
                <th className="py-3 px-4">Use Case</th>
                <th className="py-3 px-4">
                  <button
                    type="button"
                    onClick={() => toggleSort("status")}
                    className="inline-flex items-center gap-1 hover:text-[#111827]"
                  >
                    <span>Status</span>
                    <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="py-3 px-4">Last Message</th>
                <th className="py-3 px-4 text-right">
                  <button
                    type="button"
                    onClick={() => toggleSort("created_at")}
                    className="inline-flex items-center gap-1 hover:text-[#111827] ml-auto"
                  >
                    <span>Created</span>
                    <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0] text-xs">
              {loading ? (
                Array.from({ length: 5 }).map((_, i) => (
                  <tr key={i}>
                    <td className="py-3.5 px-4"><Skeleton className="h-4 w-12" /></td>
                    <td className="py-3.5 px-4"><Skeleton className="h-4 w-40" /></td>
                    <td className="py-3.5 px-4"><Skeleton className="h-4 w-24" /></td>
                    <td className="py-3.5 px-4"><Skeleton className="h-5 w-28 rounded-full" /></td>
                    <td className="py-3.5 px-4"><Skeleton className="h-4 w-48" /></td>
                    <td className="py-3.5 px-4"><Skeleton className="h-4 w-24 ml-auto" /></td>
                  </tr>
                ))
              ) : paginatedTickets.length === 0 ? (
                <tr>
                  <td colSpan={6} className="p-6">
                    <EmptyState
                      icon={Inbox}
                      title="No tickets found"
                      description="Try clearing your search query or changing the selected status filter."
                    />
                  </td>
                </tr>
              ) : (
                paginatedTickets.map((t) => (
                  <tr
                    key={t.id}
                    onClick={() => onSelectTicket(t.id)}
                    className="hover:bg-[#F8FAFC] cursor-pointer transition group"
                  >
                    <td className="py-3.5 px-4 font-mono font-semibold text-[#635BFF] group-hover:underline">
                      #{t.id}
                    </td>
                    <td className="py-3.5 px-4">
                      <p className="font-semibold text-[#111827]">{t.customer_email || t.customer_ref || "Customer"}</p>
                      <p className="text-[11px] text-[#64748B] font-mono">
                        {t.source === "stripe_event" ? "Stripe Webhook" : "Chat Widget"}
                      </p>
                    </td>
                    <td className="py-3.5 px-4">
                      <span className="text-[#111827] capitalize font-medium">
                        {t.use_case ? t.use_case.replaceAll("_", " ") : "—"}
                      </span>
                    </td>
                    <td className="py-3.5 px-4">
                      <StatusBadge status={t.status} />
                    </td>
                    <td className="py-3.5 px-4 max-w-xs truncate text-[#64748B]">
                      {t.last_message || <span className="italic">No message text</span>}
                    </td>
                    <td className="py-3.5 px-4 text-right font-mono text-[#64748B] text-[11px] whitespace-nowrap">
                      {new Date(t.created_at).toLocaleString([], {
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
        </div>

        {/* Pagination Bar */}
        {!loading && sortedTickets.length > 0 && (
          <div className="px-4 py-3 border-t border-[#E2E8F0] bg-[#F8FAFC] flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs text-[#64748B]">
            <div className="flex items-center gap-2">
              <span>
                Showing <strong className="text-[#111827]">{(safePage - 1) * pageSize + 1}</strong>–
                <strong className="text-[#111827]">{Math.min(safePage * pageSize, sortedTickets.length)}</strong> of{" "}
                <strong className="text-[#111827]">{sortedTickets.length}</strong>
              </span>
              <select
                value={pageSize}
                onChange={(e) => {
                  setPageSize(Number(e.target.value));
                  setPage(1);
                }}
                aria-label="Rows per page"
                className="bg-white border border-[#E2E8F0] rounded-lg px-2 py-1 text-xs text-[#111827]"
              >
                <option value={10}>10 / page</option>
                <option value={20}>20 / page</option>
                <option value={50}>50 / page</option>
              </select>
            </div>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={safePage <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="p-1.5 rounded-lg border border-[#E2E8F0] bg-white hover:bg-slate-50 disabled:opacity-40 text-[#111827]"
                aria-label="Previous page"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <span className="px-2 font-mono text-xs text-[#111827]">
                {safePage} / {totalPages}
              </span>
              <button
                type="button"
                disabled={safePage >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="p-1.5 rounded-lg border border-[#E2E8F0] bg-white hover:bg-slate-50 disabled:opacity-40 text-[#111827]"
                aria-label="Next page"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
