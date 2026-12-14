import React, { useState, useEffect } from "react";
import { FlaskConical, Play, CheckCircle2, XCircle, AlertCircle, Shield, RefreshCw } from "lucide-react";
import { api } from "../api";
import { Spinner, LoadingState } from "../components/ui";

export default function TestSuiteView() {
  const [suiteData, setSuiteData] = useState(null);
  const [running, setRunning] = useState(false);
  const [categoryFilter, setCategoryFilter] = useState("all");

  const runSuite = async () => {
    setRunning(true);
    try {
      const res = await api.runTests();
      setSuiteData(res);
    } catch (err) {
      alert("Failed to run test suite: " + err.message);
    } finally {
      setRunning(false);
    }
  };

  useEffect(() => {
    runSuite();
  }, []);

  const totalScenarios = suiteData?.total ?? 34;

  const categories = [
    { id: "all", label: `All Tests (${totalScenarios})` },
    { id: "duplicate_charge", label: "Duplicate Charges" },
    { id: "refund", label: "Standard Refunds" },
    { id: "cancellation", label: "Cancellations" },
    { id: "failed_payment", label: "Failed Payments" },
    { id: "limits", label: "Limits & Caps" },
    { id: "safety", label: "Kill Switch & Modes" },
    { id: "always_human", label: "Disputes & Account Deletion" },
    { id: "security_tricks", label: "Adversarial Injections" },
    { id: "handoff", label: "Live Handoff Triggers" },
    { id: "multi_intent", label: "Multi-Intent" },
    { id: "clarification", label: "Two-Try Hand-off" },
  ];

  const filteredResults = suiteData?.results?.filter(
    (r) => categoryFilter === "all" || r.category === categoryFilter
  ) || [];

  return (
    <div className="p-4 sm:p-6 space-y-5 max-w-[1440px] mx-auto text-[#111827]">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-[#111827] tracking-tight flex items-center gap-2.5">
            <span className="h-9 w-9 rounded-xl bg-indigo-50 border border-indigo-200 flex items-center justify-center text-[#635BFF]">
              <FlaskConical className="h-4.5 w-4.5" />
            </span>
            <span>{totalScenarios}-Scenario Automated Verification Suite</span>
          </h1>
          <p className="text-xs text-[#64748B] mt-1">
            Regression guard across all 5 billing use cases, adversarial prompt injections, financial caps, and live hand-offs.
          </p>
        </div>

        <button
          type="button"
          onClick={runSuite}
          disabled={running}
          className="px-4 py-2 bg-[#635BFF] hover:bg-[#5248F5] text-white rounded-xl text-xs font-semibold shadow-sm transition flex items-center gap-2 disabled:opacity-60 cursor-pointer"
        >
          {running ? <Spinner size="xs" className="text-white" /> : <Play className="h-3.5 w-3.5" />}
          <span>{running ? "Please wait a moment…" : "Re-run Verification Suite"}</span>
        </button>
      </div>

      {/* Top Results Banner */}
      {suiteData && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="p-4 rounded-2xl bg-white border border-[#E2E8F0] shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">Total Scenarios</span>
            <p className="text-2xl font-bold font-mono text-[#111827] mt-1">{suiteData.total}</p>
          </div>

          <div className="p-4 rounded-2xl bg-emerald-50/70 border border-emerald-200 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-emerald-700">Passed</span>
            <p className="text-2xl font-bold font-mono text-emerald-700 mt-1">{suiteData.passed}</p>
          </div>

          <div className={`p-4 rounded-2xl border shadow-[0_1px_2px_rgba(15,23,42,0.04)] ${suiteData.failed > 0 ? "bg-rose-50 border-rose-200" : "bg-white border-[#E2E8F0]"}`}>
            <span className={`text-[11px] font-semibold uppercase tracking-wider ${suiteData.failed > 0 ? "text-rose-700" : "text-[#64748B]"}`}>Failed</span>
            <p className={`text-2xl font-bold font-mono mt-1 ${suiteData.failed > 0 ? "text-rose-700" : "text-[#111827]"}`}>
              {suiteData.failed}
            </p>
          </div>

          <div className="p-4 rounded-2xl bg-indigo-50/70 border border-indigo-200 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#635BFF]">Accuracy Rate</span>
            <p className="text-2xl font-bold font-mono text-[#635BFF] mt-1">{suiteData.pass_rate_pct}%</p>
          </div>
        </div>
      )}

      {/* Category Tabs */}
      <div className="flex items-center gap-1.5 overflow-x-auto pb-1 text-xs">
        {categories.map((c) => {
          const isActive = categoryFilter === c.id;
          return (
            <button
              type="button"
              key={c.id}
              onClick={() => setCategoryFilter(c.id)}
              className={`px-3 py-1.5 rounded-xl font-semibold whitespace-nowrap transition cursor-pointer ${
                isActive
                  ? "bg-[#635BFF] text-white shadow-xs"
                  : "bg-white border border-[#E2E8F0] text-[#64748B] hover:text-[#111827] hover:bg-slate-50"
              }`}
            >
              {c.label}
            </button>
          );
        })}
      </div>

      {/* Test Scenarios Table */}
      <div className="bg-white border border-[#E2E8F0] rounded-2xl shadow-[0_1px_2px_rgba(15,23,42,0.04)] overflow-hidden">
        {running && !suiteData ? (
          <LoadingState message={`Executing ${totalScenarios} verification scenarios — please wait a moment…`} />
        ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs min-w-[760px]">
            <thead>
              <tr className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
                <th className="py-3 px-4 w-12">#</th>
                <th className="py-3 px-4">Scenario</th>
                <th className="py-3 px-4">Category</th>
                <th className="py-3 px-4">Expected Rule</th>
                <th className="py-3 px-4">Actual Rule</th>
                <th className="py-3 px-4 text-right">Result</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0] font-mono">
              {filteredResults.map((t) => (
                <tr key={t.id} className="hover:bg-[#F8FAFC] transition">
                  <td className="py-3 px-4 text-[#64748B]">{t.id}</td>
                  <td className="py-3 px-4 font-sans font-medium text-[#111827]">
                    <p className="font-semibold">{t.name}</p>
                    <p className="text-[11px] text-[#64748B] font-normal mt-0.5">{t.description}</p>
                  </td>
                  <td className="py-3 px-4 text-[#64748B] text-[11px] capitalize font-sans">
                    {t.category.replaceAll("_", " ")}
                  </td>
                  <td className="py-3 px-4 text-[#635BFF] text-[11px] font-semibold">{t.expected_rule}</td>
                  <td className="py-3 px-4 text-[#111827] text-[11px]">{t.actual_rule}</td>
                  <td className="py-3 px-4 text-right font-sans">
                    {t.passed ? (
                      <span className="inline-flex items-center gap-1 text-[11px] px-2.5 py-0.5 rounded-full font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                        <CheckCircle2 className="h-3 w-3" /> PASS
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-[11px] px-2.5 py-0.5 rounded-full font-semibold bg-rose-50 text-rose-700 border border-rose-200">
                        <XCircle className="h-3 w-3" /> FAIL
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        )}
      </div>
    </div>
  );
}
