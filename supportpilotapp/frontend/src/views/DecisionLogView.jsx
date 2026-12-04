import React, { useState, useEffect } from "react";
import { FileCheck2, ChevronDown, ChevronUp, CheckCircle, ShieldCheck } from "lucide-react";
import { api } from "../api";
import { LoadingState } from "../components/ui";

export default function DecisionLogView() {
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [openIds, setOpenIds] = useState(new Set([1, 2, 3])); // Open first 3 by default

  useEffect(() => {
    setLoading(true);
    api
      .getDecisionLog()
      .then(setLogs)
      .catch(console.error)
      .finally(() => setLoading(false));
  }, []);

  const toggle = (id) => {
    setOpenIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const expandAll = () => setOpenIds(new Set(logs.map((l) => l.problem_id)));
  const collapseAll = () => setOpenIds(new Set());

  return (
    <div className="p-4 sm:p-6 space-y-5 max-w-5xl mx-auto text-[#111827]">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-[#E2E8F0] pb-5">
        <div>
          <h1 className="text-xl font-bold text-[#111827] tracking-tight flex items-center gap-2.5">
            <span className="h-9 w-9 rounded-xl bg-indigo-50 border border-indigo-200 flex items-center justify-center text-[#635BFF]">
              <FileCheck2 className="h-4.5 w-4.5" />
            </span>
            <span>Architecture Decision Log</span>
          </h1>
          <p className="text-xs text-[#64748B] mt-1">
            Engineering rationale, evaluated trade-offs, and empirical verification records.
          </p>
        </div>

        <div className="flex items-center gap-2 text-xs">
          <button
            type="button"
            onClick={expandAll}
            className="px-3 py-1.5 rounded-xl bg-white border border-[#E2E8F0] text-[#111827] font-semibold hover:bg-slate-50 cursor-pointer"
          >
            Expand All
          </button>
          <button
            type="button"
            onClick={collapseAll}
            className="px-3 py-1.5 rounded-xl bg-white border border-[#E2E8F0] text-[#64748B] font-semibold hover:text-[#111827] hover:bg-slate-50 cursor-pointer"
          >
            Collapse All
          </button>
        </div>
      </div>

      {/* Accordions */}
      <div className="space-y-3.5">
        {loading ? (
          <LoadingState message="Loading architecture decision log — please wait a moment…" />
        ) : (
          logs.map((log) => {
          const isOpen = openIds.has(log.problem_id);

          return (
            <div
              key={log.problem_id}
              className="bg-white border border-[#E2E8F0] rounded-2xl shadow-[0_1px_2px_rgba(15,23,42,0.04)] overflow-hidden transition"
            >
              <button
                type="button"
                onClick={() => toggle(log.problem_id)}
                className="w-full p-5 text-left flex items-center justify-between hover:bg-[#F8FAFC] transition cursor-pointer"
              >
                <div className="flex items-center gap-3.5">
                  <div className="h-8 w-8 rounded-xl bg-indigo-50 border border-indigo-200 text-[#635BFF] flex items-center justify-center font-bold text-xs font-mono shrink-0">
                    #{log.problem_id}
                  </div>
                  <div>
                    <h3 className="text-sm font-semibold text-[#111827] tracking-tight">
                      Problem {log.problem_id}: {log.title}
                    </h3>
                    <p className="text-xs text-emerald-700 font-semibold mt-0.5">
                      Chosen: {log.chosen}
                    </p>
                  </div>
                </div>

                {isOpen ? (
                  <ChevronUp className="h-4 w-4 text-[#64748B]" />
                ) : (
                  <ChevronDown className="h-4 w-4 text-[#64748B]" />
                )}
              </button>

              {isOpen && (
                <div className="px-5 pb-5 pt-3 border-t border-[#E2E8F0] text-xs space-y-4 text-[#111827] leading-relaxed bg-[#F8FAFC]/60">
                  <div>
                    <h4 className="font-semibold text-[#64748B] uppercase text-[11px] tracking-wider mb-1.5">
                      1. Options Considered
                    </h4>
                    <ul className="list-disc list-inside space-y-1 text-[#111827] pl-1">
                      {log.options_considered.map((opt, i) => (
                        <li key={i}>{opt}</li>
                      ))}
                    </ul>
                  </div>

                  <div>
                    <h4 className="font-semibold text-[#635BFF] uppercase text-[11px] tracking-wider mb-1">
                      2. What We Chose and Why
                    </h4>
                    <p className="p-3 bg-white rounded-xl border border-[#E2E8F0] text-[#111827]">
                      {log.why}
                    </p>
                  </div>

                  <div>
                    <h4 className="font-semibold text-emerald-700 uppercase text-[11px] tracking-wider mb-1">
                      3. Evidence that it Works (Test / Metric)
                    </h4>
                    <p className="font-mono text-emerald-800 p-2.5 bg-emerald-50 rounded-xl border border-emerald-200">
                      {log.evidence}
                    </p>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-1">
                    <div className="p-3 bg-white rounded-xl border border-[#E2E8F0]">
                      <h4 className="font-semibold text-amber-700 uppercase text-[11px] tracking-wider mb-1">
                        4. What We Gave Up (Trade-off)
                      </h4>
                      <p className="text-[#64748B]">{log.what_we_gave_up}</p>
                    </div>

                    <div className="p-3 bg-white rounded-xl border border-[#E2E8F0]">
                      <h4 className="font-semibold text-[#635BFF] uppercase text-[11px] tracking-wider mb-1">
                        5. What Would Make Us Change Our Mind
                      </h4>
                      <p className="text-[#64748B]">{log.what_would_change_mind}</p>
                    </div>
                  </div>
                </div>
              )}
            </div>
          );
          })
        )}
      </div>
    </div>
  );
}
