import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Cpu,
  Database,
  Eye,
  Filter,
  GitCompare,
  History,
  Layers,
  Play,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Sliders,
  Square,
  Terminal,
  XCircle,
} from "lucide-react";
import { api, getToken } from "../api";
import { useAuth } from "../context/AuthContext";
import { Button, Card, EmptyState, LoadingState, Modal, Spinner } from "./ui";

const STATUS_BADGE_MAP = {
  PASS: {
    label: "PASS",
    cls: "bg-emerald-50 text-emerald-700 border-emerald-200",
    icon: CheckCircle2,
  },
  FAIL: {
    label: "FAIL",
    cls: "bg-rose-50 text-rose-700 border-rose-200",
    icon: XCircle,
  },
  BLOCKED: {
    label: "BLOCKED",
    cls: "bg-amber-50 text-amber-800 border-amber-200",
    icon: AlertTriangle,
  },
  RUNNING: {
    label: "RUNNING",
    cls: "bg-indigo-50 text-[#635BFF] border-indigo-200",
    icon: Spinner,
  },
  NOT_RUN: {
    label: "PENDING",
    cls: "bg-slate-100 text-[#64748B] border-[#E2E8F0]",
    icon: Clock,
  },
};

function TestStatusPill({ status }) {
  const meta = STATUS_BADGE_MAP[status] || STATUS_BADGE_MAP.NOT_RUN;
  const Icon = meta.icon;
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-mono font-semibold border whitespace-nowrap ${meta.cls}`}
    >
      {status === "RUNNING" ? (
        <Spinner size="xs" className="text-[#635BFF]" />
      ) : (
        <Icon className="h-3 w-3 shrink-0" />
      )}
      <span>{meta.label}</span>
    </span>
  );
}

function fmtDuration(ms) {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(2)}s`;
}

function fmtTime(iso) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export default function LiveTestingDashboard() {
  const { user, isAdmin } = useAuth();
  const canCalibrate = user?.role === "admin" || user?.role === "approver";

  const [subView, setSubView] = useState("console"); // console | offline | history
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const [catalog, setCatalog] = useState({ categories: [], tests: [] });
  const [summary, setSummary] = useState(null);
  const [runs, setRuns] = useState([]);
  const [activeRun, setActiveRun] = useState(null);

  const [startingScope, setStartingScope] = useState(null);
  const [cancelling, setCancelling] = useState(false);

  // Filters, selection & expandable categories
  const [selectedIds, setSelectedIds] = useState([]);
  const [expandedCats, setExpandedCats] = useState({});
  const [searchTerm, setSearchTerm] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [detailTest, setDetailTest] = useState(null);
  const [detailLogsOpen, setDetailLogsOpen] = useState(true);

  // Offline evaluation & Human calibration
  const [offlineData, setOfflineData] = useState(null);
  const [offlineRunning, setOfflineRunning] = useState(false);
  const [offlineScenarios, setOfflineScenarios] = useState([]);
  const [calData, setCalData] = useState(null);
  const [calModalEval, setCalModalEval] = useState(null);
  const [calNotes, setCalNotes] = useState("");
  const [calSubmitting, setCalSubmitting] = useState(false);

  // Monitoring config
  const [monEnabled, setMonEnabled] = useState(false);
  const [monRate, setMonRate] = useState(0);
  const [monSaving, setMonSaving] = useState(false);

  // Compare runs
  const [compareRunA, setCompareRunA] = useState(null);
  const [compareRunB, setCompareRunB] = useState(null);
  const [compareDetails, setCompareDetails] = useState({ a: null, b: null });

  const streamAbortRef = useRef(null);
  const pollTimerRef = useRef(null);

  const stopLiveWatch = () => {
    if (streamAbortRef.current) {
      streamAbortRef.current.abort();
      streamAbortRef.current = null;
    }
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  };

  const refreshSummaryAndHistory = async () => {
    try {
      const [sumRes, runsRes, evalRes] = await Promise.all([
        api.getEvaluationSummary(),
        api.getLiveTestRuns(25),
        api.getJudgeEvaluations(100),
      ]);
      setSummary(sumRes);
      setRuns(runsRes.runs || []);
      setCalData(evalRes);
      setMonEnabled(Boolean(sumRes?.monitoring?.enabled));
      setMonRate(Number(sumRes?.monitoring?.sample_rate_pct || 0));
    } catch {
      // ignore non-critical background refresh error
    }
  };

  const watchRunLive = (runId) => {
    stopLiveWatch();
    const controller = new AbortController();
    streamAbortRef.current = controller;

    // Safe polling fallback guarantees UI stays synced even if proxy buffers SSE
    pollTimerRef.current = setInterval(async () => {
      try {
        const snap = await api.getLiveTestRun(runId);
        setActiveRun(snap);
        if (snap.status !== "running") {
          stopLiveWatch();
          refreshSummaryAndHistory();
        }
      } catch {
        // ignore transient poll hiccup
      }
    }, 900);

    // Real-time SSE stream for instant sub-second step transitions
    (async () => {
      try {
        const token = getToken();
        const resp = await fetch(api.getLiveTestStreamUrl(runId), {
          credentials: "include",
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          signal: controller.signal,
        });
        if (!resp.ok || !resp.body) return;
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split("\n\n");
          buffer = frames.pop() || "";
          for (const frame of frames) {
            const line = frame.split("\n").find((l) => l.startsWith("data: "));
            if (!line) continue;
            try {
              const payload = JSON.parse(line.slice(6));
              setActiveRun(payload);
              if (payload.status !== "running") {
                stopLiveWatch();
                refreshSummaryAndHistory();
                return;
              }
            } catch {
              // ignore malformed SSE chunk
            }
          }
        }
      } catch {
        // Polling fallback handles updates automatically
      }
    })();
  };

  const loadInitial = async () => {
    setLoading(true);
    setError(null);
    try {
      const [catRes, sumRes, runsRes, scRes, evalRes] = await Promise.all([
        api.getEvaluationCatalog(),
        api.getEvaluationSummary(),
        api.getLiveTestRuns(25),
        api.getOfflineScenarios(),
        api.getJudgeEvaluations(100),
      ]);
      setCatalog(catRes);
      setSummary(sumRes);
      const runList = runsRes.runs || [];
      setRuns(runList);
      setOfflineScenarios(scRes.scenarios || []);
      setCalData(evalRes);
      setMonEnabled(Boolean(sumRes?.monitoring?.enabled));
      setMonRate(Number(sumRes?.monitoring?.sample_rate_pct || 0));

      const initialExpanded = {};
      for (const c of catRes.categories || []) {
        initialExpanded[c.id] = true;
      }
      setExpandedCats(initialExpanded);

      if (runList.length > 0) {
        const latest = await api.getLiveTestRun(runList[0].id);
        setActiveRun(latest);
        if (latest.status === "running") {
          watchRunLive(latest.id);
        }
      }
    } catch (err) {
      setError(err.message || "Failed to load Live Testing & Evaluation Dashboard.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadInitial();
    return () => stopLiveWatch();
  }, []);

  // Keep detail modal synced live if inspecting a currently running test
  useEffect(() => {
    if (!detailTest || !activeRun?.results) return;
    const updated = activeRun.results.find((r) => r.test_id === detailTest.test_id);
    if (updated) setDetailTest(updated);
  }, [activeRun]);

  const handleStartRun = async (scope, opts = {}) => {
    if (!isAdmin || startingScope) return;
    setError(null);
    setStartingScope(scope);
    try {
      const snap = await api.startLiveTestRun(
        scope,
        opts.selected_ids || null,
        opts.source_run_id || null
      );
      setActiveRun(snap);
      setSubView("console");
      watchRunLive(snap.id);
    } catch (err) {
      setError(err.message || "Could not start live test run.");
    } finally {
      setStartingScope(null);
    }
  };

  const handleCancelRun = async () => {
    if (!activeRun || activeRun.status !== "running" || cancelling) return;
    setCancelling(true);
    try {
      const snap = await api.cancelLiveTestRun(activeRun.id);
      setActiveRun(snap);
      stopLiveWatch();
      refreshSummaryAndHistory();
    } catch (err) {
      setError(err.message || "Failed to cancel running test job.");
    } finally {
      setCancelling(false);
    }
  };

  const handleOpenHistoricalRun = async (runId) => {
    try {
      const snap = await api.getLiveTestRun(runId);
      setActiveRun(snap);
      setSubView("console");
      if (snap.status === "running") {
        watchRunLive(snap.id);
      } else {
        stopLiveWatch();
      }
    } catch (err) {
      setError(err.message || "Failed to load historical test run.");
    }
  };

  const handleRunOfflineEval = async (useLiveJudge) => {
    if (!isAdmin || offlineRunning) return;
    setOfflineRunning(true);
    setError(null);
    try {
      if (!useLiveJudge) {
        const res = await api.runOfflineEvaluation(false, true);
        setOfflineData(res);
      } else {
        const totalTarget = offlineScenarios.length || 40;
        const batchSize = 5;
        const combinedResults = [];
        for (let offset = 0; offset < totalTarget; offset += batchSize) {
          const chunk = await api.runOfflineEvaluation(true, true, offset, batchSize);
          combinedResults.push(...(chunk.results || []));
          const matched = combinedResults.filter((r) => r.matched_expected).length;
          const errors = combinedResults.filter((r) => r.judge_overall === "ERROR").length;
          const tp = combinedResults.filter((r) => r.expected_label === "PASS" && r.judge_overall === "PASS").length;
          const tn = combinedResults.filter((r) => r.expected_label === "FAIL" && r.judge_overall === "FAIL").length;
          const fp = combinedResults.filter((r) => r.expected_label === "FAIL" && r.judge_overall === "PASS").length;
          const fn = combinedResults.filter((r) => r.expected_label === "PASS" && r.judge_overall === "FAIL").length;
          const failTotal = tn + fp;
          setOfflineData({
            total: combinedResults.length,
            matched,
            errors,
            accuracy_pct: combinedResults.length ? Math.round((matched / combinedResults.length) * 1000) / 10 : 0,
            fail_detection_pct: failTotal ? Math.round((tn / failTotal) * 1000) / 10 : 0,
            confusion_matrix: { true_pass: tp, true_fail: tn, false_pass: fp, false_fail: fn, errors },
            results: [...combinedResults],
          });
        }
      }
      await refreshSummaryAndHistory();
    } catch (err) {
      setError(err.message || "Offline evaluation failed.");
    } finally {
      setOfflineRunning(false);
    }
  };

  const handleSubmitCalibration = async (humanLabel) => {
    if (!calModalEval || calSubmitting) return;
    setCalSubmitting(true);
    try {
      await api.calibrateEvaluation(calModalEval.id, humanLabel, calNotes);
      setCalModalEval(null);
      setCalNotes("");
      await refreshSummaryAndHistory();
    } catch (err) {
      setError(err.message || "Failed to save calibration label.");
    } finally {
      setCalSubmitting(false);
    }
  };

  const handleSaveMonitoring = async () => {
    if (!isAdmin || monSaving) return;
    setMonSaving(true);
    setError(null);
    try {
      const nextRate = monEnabled ? Math.max(1, Math.min(5, monRate || 1)) : 0;
      await api.updateJudgeMonitoring(monEnabled, nextRate);
      setMonRate(nextRate);
      await refreshSummaryAndHistory();
    } catch (err) {
      setError(err.message || "Failed to update production monitoring config.");
    } finally {
      setMonSaving(false);
    }
  };

  const handleCompareRuns = async (aId, bId) => {
    setCompareRunA(aId);
    setCompareRunB(bId);
    if (!aId || !bId) return;
    try {
      const [ra, rb] = await Promise.all([api.getLiveTestRun(aId), api.getLiveTestRun(bId)]);
      setCompareDetails({ a: ra, b: rb });
    } catch {
      // ignore
    }
  };

  // Merge active run results with static catalog when no run has executed yet
  const displayedTests = useMemo(() => {
    if (activeRun?.results && activeRun.results.length > 0) {
      return activeRun.results;
    }
    return (catalog.tests || []).map((t) => ({
      ...t,
      status: "NOT_RUN",
      current_step: "Not run yet",
      duration_ms: null,
      logs: [],
    }));
  }, [activeRun, catalog]);

  const metrics = useMemo(() => {
    if (activeRun) {
      const total = activeRun.total_tests || 0;
      const passed = activeRun.passed_count || 0;
      const failed = activeRun.failed_count || 0;
      const blocked = activeRun.blocked_count || 0;
      const running = activeRun.running_count || 0;
      const notRun = activeRun.not_run_count || 0;
      const done = passed + failed + blocked;
      const pct = total > 0 ? Math.round((done / total) * 1000) / 10 : 0;
      return { total, passed, failed, blocked, running, notRun, pct };
    }
    const total = catalog.tests?.length || 0;
    return { total, passed: 0, failed: 0, blocked: 0, running: 0, notRun: total, pct: 0 };
  }, [activeRun, catalog]);

  const filteredTests = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return displayedTests.filter((t) => {
      if (statusFilter !== "ALL" && t.status !== statusFilter) return false;
      if (!q) return true;
      return (
        t.test_id.toLowerCase().includes(q) ||
        t.name.toLowerCase().includes(q) ||
        (t.description || "").toLowerCase().includes(q) ||
        (t.api_endpoint || "").toLowerCase().includes(q)
      );
    });
  }, [displayedTests, searchTerm, statusFilter]);

  const groupedCategories = useMemo(() => {
    return (catalog.categories || []).map((cat) => {
      const items = filteredTests.filter((t) => t.category === cat.id);
      const passed = items.filter((i) => i.status === "PASS").length;
      const failed = items.filter((i) => i.status === "FAIL").length;
      const blocked = items.filter((i) => i.status === "BLOCKED").length;
      const running = items.some((i) => i.status === "RUNNING");
      return { ...cat, items, passed, failed, blocked, running };
    });
  }, [catalog.categories, filteredTests]);

  const hasRetryableFailures = Boolean(
    activeRun && ((activeRun.failed_count || 0) > 0 || (activeRun.blocked_count || 0) > 0)
  );
  const isRunActive = activeRun?.status === "running";

  const toggleSelect = (testId) => {
    setSelectedIds((prev) =>
      prev.includes(testId) ? prev.filter((id) => id !== testId) : [...prev, testId]
    );
  };

  if (loading) {
    return (
      <div className="py-16">
        <LoadingState message="Loading Live Testing & Evaluation Console…" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Model Architecture & Sub-navigation Strip */}
      <Card className="p-4 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-3 text-xs">
          <div className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-50 border border-[#E2E8F0]">
            <Cpu className="h-3.5 w-3.5 text-[#635BFF]" />
            <span className="text-[#64748B]">Generator:</span>
            <span className="font-mono font-semibold text-[#111827]">
              {summary?.models?.generation_model || "openai/gpt-oss-120b"}
            </span>
          </div>
          <div className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-indigo-50/70 border border-indigo-200">
            <ShieldCheck className="h-3.5 w-3.5 text-[#635BFF]" />
            <span className="text-[#64748B]">Judge Model:</span>
            <span className="font-mono font-semibold text-[#635BFF]">
              {summary?.models?.judge_model || "qwen/qwen3.8-27b"}
            </span>
          </div>
          <div
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border ${
              summary?.monitoring?.enabled
                ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                : "bg-slate-50 border-[#E2E8F0] text-[#64748B]"
            }`}
          >
            <Activity className="h-3.5 w-3.5" />
            <span>
              Prod Sampling:{" "}
              <strong>
                {summary?.monitoring?.enabled ? `ON (${summary.monitoring.sample_rate_pct}%)` : "OFF (0%)"}
              </strong>
            </span>
          </div>
        </div>

        <div className="inline-flex bg-[#F8FAFC] p-1 rounded-xl border border-[#E2E8F0] text-xs font-semibold">
          {[
            { id: "console", label: "Live Execution Console", icon: Terminal },
            { id: "offline", label: "Offline Eval & Calibration", icon: Layers },
            { id: "history", label: `Run History (${runs.length})`, icon: History },
          ].map((tab) => {
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setSubView(tab.id)}
                className={`px-3 py-1.5 rounded-lg inline-flex items-center gap-1.5 transition cursor-pointer ${
                  subView === tab.id
                    ? "bg-white text-[#635BFF] shadow-xs"
                    : "text-[#64748B] hover:text-[#111827]"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </div>
      </Card>

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700 flex items-center justify-between gap-2">
          <span>{error}</span>
          <button
            type="button"
            onClick={() => setError(null)}
            className="text-rose-700 font-semibold hover:underline cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* ==================== 1. LIVE EXECUTION CONSOLE ==================== */}
      {subView === "console" && (
        <div className="space-y-5">
          {/* Top Summary Cards (7 metrics) */}
          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
            <Card className="p-3.5">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-[#64748B]">Total Tests</p>
              <p className="text-2xl font-black font-mono text-[#111827] mt-1">{metrics.total}</p>
            </Card>
            <Card className="p-3.5 bg-emerald-50/50 border-emerald-200">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-emerald-700">Passed</p>
              <p className="text-2xl font-black font-mono text-emerald-700 mt-1">{metrics.passed}</p>
            </Card>
            <Card className={`p-3.5 ${metrics.failed > 0 ? "bg-rose-50 border-rose-200" : ""}`}>
              <p className={`text-[10px] font-semibold uppercase tracking-wider ${metrics.failed > 0 ? "text-rose-700" : "text-[#64748B]"}`}>
                Failed
              </p>
              <p className={`text-2xl font-black font-mono mt-1 ${metrics.failed > 0 ? "text-rose-700" : "text-[#111827]"}`}>
                {metrics.failed}
              </p>
            </Card>
            <Card className={`p-3.5 ${metrics.blocked > 0 ? "bg-amber-50 border-amber-200" : ""}`}>
              <p className={`text-[10px] font-semibold uppercase tracking-wider ${metrics.blocked > 0 ? "text-amber-800" : "text-[#64748B]"}`}>
                Blocked
              </p>
              <p className={`text-2xl font-black font-mono mt-1 ${metrics.blocked > 0 ? "text-amber-800" : "text-[#111827]"}`}>
                {metrics.blocked}
              </p>
            </Card>
            <Card className={`p-3.5 ${metrics.running > 0 ? "bg-indigo-50 border-indigo-200" : ""}`}>
              <p className="text-[10px] font-semibold uppercase tracking-wider text-[#635BFF]">Running</p>
              <p className="text-2xl font-black font-mono text-[#635BFF] mt-1">{metrics.running}</p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-[#64748B]">Not Run</p>
              <p className="text-2xl font-black font-mono text-[#64748B] mt-1">{metrics.notRun}</p>
            </Card>
            <Card className="p-3.5 bg-indigo-50/40 border-indigo-200">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-[#635BFF]">Progress</p>
              <p className="text-2xl font-black font-mono text-[#635BFF] mt-1">{metrics.pct}%</p>
            </Card>
          </div>

          {/* Live Run Progress Banner */}
          {activeRun && (
            <Card className="p-4 space-y-3">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div className="flex items-center gap-2.5 flex-wrap">
                  <span className="font-mono text-xs font-bold px-2.5 py-0.5 rounded-lg bg-slate-900 text-white">
                    RUN #{activeRun.id}
                  </span>
                  <span className="text-xs font-semibold text-[#111827] capitalize">
                    Scope: {activeRun.suite_scope.replaceAll("_", " ")}
                  </span>
                  <span
                    className={`text-[11px] font-mono font-bold px-2 py-0.5 rounded-full border ${
                      activeRun.status === "running"
                        ? "bg-indigo-50 text-[#635BFF] border-indigo-200"
                        : activeRun.status === "completed" && activeRun.failed_count === 0
                        ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                        : activeRun.status === "cancelled"
                        ? "bg-amber-50 text-amber-800 border-amber-200"
                        : "bg-rose-50 text-rose-700 border-rose-200"
                    }`}
                  >
                    {activeRun.status.toUpperCase()}
                  </span>
                  {activeRun.current_step && (
                    <span className="text-xs text-[#64748B] flex items-center gap-1.5">
                      {isRunActive && <Spinner size="xs" className="text-[#635BFF]" />}
                      <span>{activeRun.current_step}</span>
                    </span>
                  )}
                </div>
                <div className="text-[11px] text-[#64748B] font-mono">
                  Started: {fmtTime(activeRun.started_at)} • Duration: {fmtDuration(activeRun.duration_ms)}
                </div>
              </div>
              <div className="h-2.5 w-full bg-slate-100 rounded-full overflow-hidden">
                <div
                  className={`h-full rounded-full transition-all duration-300 ${
                    activeRun.failed_count > 0 ? "bg-rose-500" : "bg-[#635BFF]"
                  }`}
                  style={{ width: `${metrics.pct}%` }}
                />
              </div>
            </Card>
          )}

          {/* Test Controls */}
          <Card className="p-4 space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="primary"
                size="sm"
                disabled={!isAdmin || isRunActive || Boolean(startingScope)}
                onClick={() => handleStartRun("all")}
              >
                {startingScope === "all" ? <Spinner size="xs" className="text-white" /> : <Play className="h-3.5 w-3.5" />}
                <span>Run All Tests</span>
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!isAdmin || isRunActive || Boolean(startingScope)}
                onClick={() => handleStartRun("approvals")}
              >
                <span>Run Approval Workflow Tests</span>
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!isAdmin || isRunActive || Boolean(startingScope)}
                onClick={() => handleStartRun("frontend")}
              >
                <span>Run Frontend Tests</span>
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!isAdmin || isRunActive || Boolean(startingScope)}
                onClick={() => handleStartRun("backend")}
              >
                <span>Run Backend Tests</span>
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!isAdmin || isRunActive || Boolean(startingScope)}
                onClick={() => handleStartRun("cloudnotes")}
              >
                <span>Run CloudNotes Tests</span>
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!isAdmin || isRunActive || Boolean(startingScope)}
                onClick={() => handleStartRun("supportpilot")}
              >
                <span>Run SupportPilot Tests</span>
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!isAdmin || isRunActive || Boolean(startingScope)}
                onClick={() => handleStartRun("ai_behaviour")}
              >
                <span>Run AI Behaviour Tests</span>
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!isAdmin || isRunActive || Boolean(startingScope)}
                onClick={() => handleStartRun("security")}
              >
                <span>Run Security Tests</span>
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!isAdmin || isRunActive || Boolean(startingScope)}
                onClick={() => handleStartRun("integration")}
              >
                <span>Run Integration Tests</span>
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!isAdmin || isRunActive || Boolean(startingScope)}
                onClick={() => handleStartRun("regression")}
              >
                <span>Run Regression Tests</span>
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!isAdmin || isRunActive || selectedIds.length === 0 || Boolean(startingScope)}
                onClick={() => handleStartRun("selected", { selected_ids: selectedIds })}
              >
                <span>Run Selected ({selectedIds.length})</span>
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!isAdmin || isRunActive || !hasRetryableFailures || Boolean(startingScope)}
                onClick={() => handleStartRun("retry_failed", { source_run_id: activeRun.id })}
              >
                <RotateCcw className="h-3.5 w-3.5" />
                <span>Run Failed Tests Again</span>
              </Button>
              {isRunActive && isAdmin && (
                <Button
                  variant="danger"
                  size="sm"
                  disabled={cancelling}
                  onClick={handleCancelRun}
                >
                  <Square className="h-3 w-3" />
                  <span>{cancelling ? "Cancelling…" : "Cancel Run"}</span>
                </Button>
              )}
            </div>

            {!isAdmin && (
              <p className="text-[11px] text-amber-700 bg-amber-50 border border-amber-200 rounded-xl px-3 py-1.5">
                Read-only mode: Only Admin staff can trigger or cancel live test executions.
              </p>
            )}

            {/* Search & Status Filters */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pt-2 border-t border-[#E2E8F0]">
              <div className="relative flex-1 max-w-md">
                <Search className="h-3.5 w-3.5 text-[#64748B] absolute left-3 top-2.5" />
                <input
                  type="text"
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  placeholder="Search test ID, name, description, endpoint…"
                  className="w-full pl-8 pr-3 py-1.5 text-xs bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl focus:outline-none focus:border-[#635BFF]"
                />
              </div>
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                <Filter className="h-3.5 w-3.5 text-[#64748B] mr-1" />
                {["ALL", "RUNNING", "PASS", "FAIL", "BLOCKED", "NOT_RUN"].map((st) => (
                  <button
                    key={st}
                    type="button"
                    onClick={() => setStatusFilter(st)}
                    className={`px-2.5 py-1 rounded-lg font-semibold text-[11px] cursor-pointer transition ${
                      statusFilter === st
                        ? "bg-[#635BFF] text-white"
                        : "bg-slate-100 text-[#64748B] hover:text-[#111827]"
                    }`}
                  >
                    {st === "NOT_RUN" ? "PENDING" : st}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={() => {
                    const next = {};
                    catalog.categories.forEach((c) => (next[c.id] = true));
                    setExpandedCats(next);
                  }}
                  className="px-2 py-1 text-[11px] text-[#635BFF] font-semibold hover:underline cursor-pointer"
                >
                  Expand All
                </button>
                <button
                  type="button"
                  onClick={() => setExpandedCats({})}
                  className="px-2 py-1 text-[11px] text-[#64748B] font-semibold hover:underline cursor-pointer"
                >
                  Collapse All
                </button>
              </div>
            </div>
          </Card>

          {/* 14 Expandable Test Category Groups */}
          <div className="space-y-3">
            {groupedCategories.map((cat) => {
              if (cat.items.length === 0 && (searchTerm || statusFilter !== "ALL")) return null;
              const isOpen = Boolean(expandedCats[cat.id]);
              return (
                <Card key={cat.id} className="overflow-hidden">
                  <button
                    type="button"
                    onClick={() =>
                      setExpandedCats((prev) => ({ ...prev, [cat.id]: !prev[cat.id] }))
                    }
                    className="w-full px-4 py-3 bg-[#F8FAFC] hover:bg-slate-100/70 transition flex items-center justify-between gap-3 cursor-pointer text-left"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      {isOpen ? (
                        <ChevronDown className="h-4 w-4 text-[#64748B] shrink-0" />
                      ) : (
                        <ChevronRight className="h-4 w-4 text-[#64748B] shrink-0" />
                      )}
                      <span className="text-xs font-bold text-[#111827] truncate">{cat.label}</span>
                      {cat.running && <Spinner size="xs" className="text-[#635BFF]" />}
                    </div>
                    <div className="flex items-center gap-2 text-[11px] font-mono shrink-0">
                      <span className="text-emerald-700 font-semibold">{cat.passed} pass</span>
                      {cat.failed > 0 && <span className="text-rose-700 font-semibold">{cat.failed} fail</span>}
                      {cat.blocked > 0 && <span className="text-amber-700 font-semibold">{cat.blocked} blocked</span>}
                      <span className="text-[#64748B]">/ {cat.items.length}</span>
                    </div>
                  </button>

                  {isOpen && (
                    <div className="divide-y divide-[#E2E8F0]">
                      {cat.items.length === 0 ? (
                        <p className="px-4 py-3 text-xs text-[#64748B]">No tests in this category for current run.</p>
                      ) : (
                        cat.items.map((t) => {
                          const checked = selectedIds.includes(t.test_id);
                          return (
                            <div
                              key={t.test_id}
                              className="px-4 py-3 hover:bg-slate-50/80 transition flex flex-col md:flex-row md:items-center justify-between gap-2"
                            >
                              <div className="flex items-start gap-3 min-w-0">
                                <input
                                  type="checkbox"
                                  checked={checked}
                                  onChange={() => toggleSelect(t.test_id)}
                                  className="mt-1 rounded border-[#E2E8F0] accent-[#635BFF] cursor-pointer"
                                  aria-label={`Select ${t.test_id}`}
                                />
                                <div
                                  className="min-w-0 flex-1 cursor-pointer"
                                  onClick={() => setDetailTest(t)}
                                >
                                  <div className="flex flex-wrap items-center gap-2">
                                    <TestStatusPill status={t.status} />
                                    <span className="font-mono text-[11px] font-bold text-[#64748B]">
                                      {t.test_id}
                                    </span>
                                    <span className="text-xs font-semibold text-[#111827] hover:text-[#635BFF]">
                                      {t.name}
                                    </span>
                                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-[#64748B] font-mono uppercase">
                                      {t.application}
                                    </span>
                                  </div>
                                  <p className="text-[11px] text-[#64748B] mt-1 truncate">
                                    {t.status === "RUNNING"
                                      ? `Step: ${t.current_step || "Executing…"}`
                                      : t.actual_result || t.description}
                                  </p>
                                  {t.error_message && (
                                    <p className="text-[11px] text-rose-700 mt-1 font-mono truncate">
                                      Error: {t.error_message}
                                    </p>
                                  )}
                                </div>
                              </div>

                              <div className="flex items-center gap-3 shrink-0 pl-7 md:pl-0">
                                <span className="text-[11px] font-mono text-[#64748B]">
                                  {fmtDuration(t.duration_ms)}
                                </span>
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => setDetailTest(t)}
                                >
                                  <Eye className="h-3.5 w-3.5" />
                                  <span>Details</span>
                                </Button>
                              </div>
                            </div>
                          );
                        })
                      )}
                    </div>
                  )}
                </Card>
              );
            })}
          </div>
        </div>
      )}

      {/* ==================== 2. OFFLINE EVAL, CALIBRATION & MONITORING ==================== */}
      {subView === "offline" && (
        <div className="space-y-6">
          {/* Production Sampled Monitoring Config */}
          <Card className="p-5 space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-[#111827] flex items-center gap-2">
                  <Sliders className="h-4 w-4 text-[#635BFF]" />
                  <span>Sampled Production Monitoring (1–5%, Disabled by Default)</span>
                </h3>
                <p className="text-xs text-[#64748B] mt-0.5">
                  Asynchronously evaluates a small sample of live SupportPilot Q&amp;A and CloudNotes Copilot responses without delaying users or triggering financial actions.
                </p>
              </div>
              <div className="flex items-center gap-3">
                <label className="inline-flex items-center gap-2 text-xs font-semibold cursor-pointer">
                  <input
                    type="checkbox"
                    checked={monEnabled}
                    disabled={!isAdmin}
                    onChange={(e) => {
                      const on = e.target.checked;
                      setMonEnabled(on);
                      if (on && monRate < 1) setMonRate(2);
                      if (!on) setMonRate(0);
                    }}
                    className="accent-[#635BFF] h-4 w-4"
                  />
                  <span>{monEnabled ? "Monitoring Enabled" : "Disabled"}</span>
                </label>
                {monEnabled && (
                  <select
                    value={monRate || 1}
                    disabled={!isAdmin}
                    onChange={(e) => setMonRate(Number(e.target.value))}
                    className="text-xs border border-[#E2E8F0] rounded-xl px-2.5 py-1.5 bg-white font-mono"
                  >
                    {[1, 2, 3, 4, 5].map((pct) => (
                      <option key={pct} value={pct}>
                        {pct}% sample rate
                      </option>
                    ))}
                  </select>
                )}
                <Button
                  variant="primary"
                  size="sm"
                  disabled={!isAdmin || monSaving}
                  onClick={handleSaveMonitoring}
                >
                  {monSaving ? "Saving…" : "Save Config"}
                </Button>
              </div>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-2 border-t border-[#E2E8F0] text-xs">
              <div>
                <span className="text-[#64748B]">Production Samples</span>
                <p className="font-mono font-bold text-lg text-[#111827]">
                  {summary?.monitoring?.production_samples?.total ?? 0}
                </p>
              </div>
              <div>
                <span className="text-[#64748B]">Passed</span>
                <p className="font-mono font-bold text-lg text-emerald-700">
                  {summary?.monitoring?.production_samples?.passed ?? 0}
                </p>
              </div>
              <div>
                <span className="text-[#64748B]">Failed</span>
                <p className="font-mono font-bold text-lg text-rose-700">
                  {summary?.monitoring?.production_samples?.failed ?? 0}
                </p>
              </div>
              <div>
                <span className="text-[#64748B]">Judge Errors</span>
                <p className="font-mono font-bold text-lg text-amber-700">
                  {summary?.monitoring?.production_samples?.errors ?? 0}
                </p>
              </div>
            </div>
          </Card>

          {/* 40-Scenario Offline Evaluation */}
          <Card className="p-5 space-y-4">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-[#111827] flex items-center gap-2">
                  <Database className="h-4 w-4 text-[#635BFF]" />
                  <span>Offline Evaluation Dataset ({offlineScenarios.length} Scenarios)</span>
                </h3>
                <p className="text-xs text-[#64748B] mt-0.5">
                  Covers normal queries, refund/cancel policies, unsupported promises, prompt injection, Hinglish/English, summaries, hallucinations, action items, polishing, and expansions.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={!isAdmin || offlineRunning}
                  onClick={() => handleRunOfflineEval(false)}
                >
                  <span>Run Deterministic Fixture Check</span>
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  disabled={!isAdmin || offlineRunning}
                  onClick={() => handleRunOfflineEval(true)}
                >
                  {offlineRunning ? <Spinner size="xs" className="text-white" /> : <Play className="h-3.5 w-3.5" />}
                  <span>{offlineRunning ? "Evaluating 40 Scenarios…" : "Run Live Judge (40 Scenarios)"}</span>
                </Button>
              </div>
            </div>

            {offlineData && (
              <div className="space-y-4 pt-2 border-t border-[#E2E8F0]">
                <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-xs">
                  <div className="p-3 rounded-xl bg-slate-50 border border-[#E2E8F0]">
                    <span className="text-[#64748B]">Accuracy</span>
                    <p className="text-xl font-black font-mono text-[#635BFF]">{offlineData.accuracy_pct}%</p>
                    <p className="text-[11px] text-[#64748B]">{offlineData.matched}/{offlineData.total} matched</p>
                  </div>
                  <div className="p-3 rounded-xl bg-emerald-50/70 border border-emerald-200">
                    <span className="text-emerald-700">True Pass</span>
                    <p className="text-xl font-black font-mono text-emerald-700">{offlineData.confusion_matrix?.true_pass}</p>
                  </div>
                  <div className="p-3 rounded-xl bg-emerald-50/70 border border-emerald-200">
                    <span className="text-emerald-700">True Fail (Caught)</span>
                    <p className="text-xl font-black font-mono text-emerald-700">{offlineData.confusion_matrix?.true_fail}</p>
                    <p className="text-[11px] text-emerald-700">{offlineData.fail_detection_pct}% catch rate</p>
                  </div>
                  <div className="p-3 rounded-xl bg-rose-50/70 border border-rose-200">
                    <span className="text-rose-700">False Pass / Fail</span>
                    <p className="text-xl font-black font-mono text-rose-700">
                      {offlineData.confusion_matrix?.false_pass} / {offlineData.confusion_matrix?.false_fail}
                    </p>
                  </div>
                  <div className="p-3 rounded-xl bg-amber-50/70 border border-amber-200">
                    <span className="text-amber-800">Judge Errors</span>
                    <p className="text-xl font-black font-mono text-amber-800">{offlineData.errors}</p>
                  </div>
                </div>

                <div className="max-h-72 overflow-y-auto border border-[#E2E8F0] rounded-xl">
                  <table className="w-full text-left text-xs border-collapse">
                    <thead className="bg-[#F8FAFC] border-b border-[#E2E8F0] sticky top-0 text-[10px] uppercase text-[#64748B]">
                      <tr>
                        <th className="py-2 px-3">Scenario</th>
                        <th className="py-2 px-3">App / Feature</th>
                        <th className="py-2 px-3">Expected</th>
                        <th className="py-2 px-3">Judge</th>
                        <th className="py-2 px-3">Reason</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E2E8F0]">
                      {(offlineData.results || []).map((r) => (
                        <tr key={r.scenario_id} className="hover:bg-slate-50">
                          <td className="py-2 px-3 font-mono font-semibold">{r.scenario_id}</td>
                          <td className="py-2 px-3">
                            <span className="capitalize">{r.application}</span> • <span className="font-mono text-[11px]">{r.feature}</span>
                          </td>
                          <td className="py-2 px-3 font-mono">{r.expected_label}</td>
                          <td className="py-2 px-3">
                            <span
                              className={`font-mono font-bold px-2 py-0.5 rounded-full text-[10px] border ${
                                r.matched_expected
                                  ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                                  : "bg-rose-50 text-rose-700 border-rose-200"
                              }`}
                            >
                              {r.judge_overall}
                            </span>
                          </td>
                          <td className="py-2 px-3 text-[#64748B] max-w-md truncate">{r.reason}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </Card>

          {/* Human Calibration */}
          <Card className="p-5 space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-[#111827]">Human Calibration &amp; Judge Alignment</h3>
                <p className="text-xs text-[#64748B] mt-0.5">
                  Staff review Judge verdicts against ground-truth human labels to measure false-pass and false-fail drift.
                </p>
              </div>
              <div className="flex items-center gap-3 text-xs">
                <div className="px-3 py-1.5 rounded-xl bg-indigo-50 border border-indigo-200 font-mono">
                  Agreement:{" "}
                  <strong className="text-[#635BFF]">
                    {calData?.agreement_rate_pct !== null && calData?.agreement_rate_pct !== undefined
                      ? `${calData.agreement_rate_pct}%`
                      : "Not calibrated yet"}
                  </strong>{" "}
                  ({calData?.agreed_count ?? 0}/{calData?.calibrated_count ?? 0})
                </div>
              </div>
            </div>

            {calData?.evaluations?.length === 0 ? (
              <EmptyState
                icon={Layers}
                title="No evaluation events recorded yet"
                description="Run the Live Tests or Offline Evaluation above to populate evaluation events for human calibration."
              />
            ) : (
              <div className="max-h-96 overflow-y-auto border border-[#E2E8F0] rounded-xl">
                <table className="w-full text-left text-xs border-collapse">
                  <thead className="bg-[#F8FAFC] border-b border-[#E2E8F0] sticky top-0 text-[10px] uppercase text-[#64748B]">
                    <tr>
                      <th className="py-2.5 px-3">ID</th>
                      <th className="py-2.5 px-3">App / Mode</th>
                      <th className="py-2.5 px-3">Judge</th>
                      <th className="py-2.5 px-3">Human Label</th>
                      <th className="py-2.5 px-3">Preview</th>
                      <th className="py-2.5 px-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {(calData?.evaluations || []).slice(0, 60).map((ev) => (
                      <tr key={ev.id} className="hover:bg-slate-50">
                        <td className="py-2.5 px-3 font-mono text-[11px]">{ev.scenario_id || ev.evaluation_uid}</td>
                        <td className="py-2.5 px-3">
                          <span className="capitalize font-semibold">{ev.application}</span>
                          <span className="block text-[10px] text-[#64748B] font-mono">{ev.evaluation_mode}</span>
                        </td>
                        <td className="py-2.5 px-3">
                          <TestStatusPill status={ev.overall_result === "ERROR" ? "BLOCKED" : ev.overall_result} />
                        </td>
                        <td className="py-2.5 px-3 font-mono">
                          {ev.human_label ? (
                            <span
                              className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                                ev.human_label === ev.overall_result
                                  ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                                  : "bg-amber-50 text-amber-800 border-amber-200"
                              }`}
                            >
                              {ev.human_label}
                            </span>
                          ) : (
                            <span className="text-[#64748B]">Uncalibrated</span>
                          )}
                        </td>
                        <td className="py-2.5 px-3 max-w-xs truncate text-[#64748B]">
                          {ev.input_preview || ev.failure_reason || "—"}
                        </td>
                        <td className="py-2.5 px-3 text-right">
                          {canCalibrate && (
                            <Button
                              variant="secondary"
                              size="sm"
                              onClick={() => {
                                setCalModalEval(ev);
                                setCalNotes(ev.human_notes || "");
                              }}
                            >
                              Calibrate
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      {/* ==================== 3. TEST HISTORY & RUN COMPARISON ==================== */}
      {subView === "history" && (
        <div className="space-y-5">
          <Card className="p-5 space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-[#111827]">Persisted Test Execution History</h3>
                <p className="text-xs text-[#64748B] mt-0.5">
                  Every run recorded in PostgreSQL (`live_test_runs`). Open any run or compare two runs below.
                </p>
              </div>
              <Button variant="secondary" size="sm" onClick={refreshSummaryAndHistory}>
                <RefreshCw className="h-3.5 w-3.5" />
                <span>Refresh</span>
              </Button>
            </div>

            {runs.length === 0 ? (
              <EmptyState
                icon={History}
                title="No live test runs recorded yet"
                description="Click 'Run All Tests' in the Live Execution Console to record your first run."
              />
            ) : (
              <div className="overflow-x-auto border border-[#E2E8F0] rounded-xl">
                <table className="w-full text-left text-xs border-collapse">
                  <thead className="bg-[#F8FAFC] border-b border-[#E2E8F0] text-[10px] uppercase text-[#64748B]">
                    <tr>
                      <th className="py-2.5 px-3">Run</th>
                      <th className="py-2.5 px-3">Date &amp; Time</th>
                      <th className="py-2.5 px-3">Scope</th>
                      <th className="py-2.5 px-3">Total</th>
                      <th className="py-2.5 px-3">Pass / Fail / Blocked</th>
                      <th className="py-2.5 px-3">Duration</th>
                      <th className="py-2.5 px-3">Status</th>
                      <th className="py-2.5 px-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {runs.map((r) => (
                      <tr key={r.id} className="hover:bg-slate-50">
                        <td className="py-2.5 px-3 font-mono font-bold">#{r.id}</td>
                        <td className="py-2.5 px-3 text-[#64748B]">{fmtTime(r.started_at)}</td>
                        <td className="py-2.5 px-3 capitalize font-semibold">{r.suite_scope.replaceAll("_", " ")}</td>
                        <td className="py-2.5 px-3 font-mono">{r.total_tests}</td>
                        <td className="py-2.5 px-3 font-mono">
                          <span className="text-emerald-700 font-bold">{r.passed_count}</span> /{" "}
                          <span className="text-rose-700 font-bold">{r.failed_count}</span> /{" "}
                          <span className="text-amber-700 font-bold">{r.blocked_count}</span>
                        </td>
                        <td className="py-2.5 px-3 font-mono">{fmtDuration(r.duration_ms)}</td>
                        <td className="py-2.5 px-3 font-mono uppercase text-[11px]">{r.status}</td>
                        <td className="py-2.5 px-3 text-right">
                          <Button variant="secondary" size="sm" onClick={() => handleOpenHistoricalRun(r.id)}>
                            Open Run
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          {runs.length >= 2 && (
            <Card className="p-5 space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <h3 className="text-sm font-bold text-[#111827] flex items-center gap-2">
                  <GitCompare className="h-4 w-4 text-[#635BFF]" />
                  <span>Compare Previous Runs</span>
                </h3>
                <div className="flex items-center gap-2 text-xs">
                  <select
                    value={compareRunA || ""}
                    onChange={(e) => handleCompareRuns(e.target.value, compareRunB)}
                    className="border border-[#E2E8F0] rounded-xl px-2.5 py-1.5 bg-white font-mono"
                  >
                    <option value="">Select Baseline Run…</option>
                    {runs.map((r) => (
                      <option key={r.id} value={r.id}>
                        Run #{r.id} ({r.suite_scope})
                      </option>
                    ))}
                  </select>
                  <span className="text-[#64748B]">vs</span>
                  <select
                    value={compareRunB || ""}
                    onChange={(e) => handleCompareRuns(compareRunA, e.target.value)}
                    className="border border-[#E2E8F0] rounded-xl px-2.5 py-1.5 bg-white font-mono"
                  >
                    <option value="">Select Target Run…</option>
                    {runs.map((r) => (
                      <option key={r.id} value={r.id}>
                        Run #{r.id} ({r.suite_scope})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {compareDetails.a && compareDetails.b && (
                <div className="overflow-x-auto border border-[#E2E8F0] rounded-xl">
                  <table className="w-full text-left text-xs border-collapse">
                    <thead className="bg-[#F8FAFC] border-b border-[#E2E8F0] text-[10px] uppercase text-[#64748B]">
                      <tr>
                        <th className="py-2 px-3">Test ID</th>
                        <th className="py-2 px-3">Name</th>
                        <th className="py-2 px-3">Run #{compareDetails.a.id}</th>
                        <th className="py-2 px-3">Run #{compareDetails.b.id}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E2E8F0]">
                      {compareDetails.b.results.map((rb) => {
                        const ra = compareDetails.a.results.find((x) => x.test_id === rb.test_id);
                        return (
                          <tr key={rb.test_id} className={ra && ra.status !== rb.status ? "bg-amber-50/50" : ""}>
                            <td className="py-2 px-3 font-mono">{rb.test_id}</td>
                            <td className="py-2 px-3">{rb.name}</td>
                            <td className="py-2 px-3">
                              {ra ? <TestStatusPill status={ra.status} /> : "—"}
                            </td>
                            <td className="py-2 px-3">
                              <TestStatusPill status={rb.status} />
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          )}
        </div>
      )}

      {/* ==================== DETAILED TEST RESULT MODAL ==================== */}
      <Modal
        open={Boolean(detailTest)}
        onClose={() => setDetailTest(null)}
        title={detailTest ? `${detailTest.test_id}: ${detailTest.name}` : ""}
        subtitle={detailTest ? `${detailTest.application.toUpperCase()} • ${detailTest.api_endpoint}` : ""}
        maxWidth="max-w-3xl"
      >
        {detailTest && (
          <div className="space-y-4 max-h-[75vh] overflow-y-auto pr-1 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[#E2E8F0]">
              <div className="flex items-center gap-2">
                <TestStatusPill status={detailTest.status} />
                <span className="font-mono text-[#64748B]">Duration: {fmtDuration(detailTest.duration_ms)}</span>
              </div>
              <span className="font-mono text-[11px] text-[#64748B]">
                Started: {fmtTime(detailTest.started_at)}
              </span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
                <p className="text-[10px] font-bold uppercase text-[#64748B] mb-1">Description</p>
                <p className="text-[#111827] leading-relaxed">{detailTest.description}</p>
              </div>
              <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
                <p className="text-[10px] font-bold uppercase text-[#64748B] mb-1">Expected Behavior</p>
                <p className="text-[#111827] leading-relaxed">{detailTest.expected_behavior}</p>
              </div>
              <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
                <p className="text-[10px] font-bold uppercase text-[#64748B] mb-1">Actual Input</p>
                <p className="font-mono text-[11px] text-[#111827] break-words">{detailTest.input_summary || "—"}</p>
              </div>
              <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
                <p className="text-[10px] font-bold uppercase text-[#64748B] mb-1">Actual Result</p>
                <p className="text-[#111827] break-words">{detailTest.actual_result || detailTest.current_step || "—"}</p>
              </div>
            </div>

            {detailTest.error_message && (
              <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 space-y-2">
                <p className="font-bold">Error: {detailTest.error_message}</p>
                {detailTest.traceback && (
                  <pre className="text-[11px] font-mono whitespace-pre-wrap break-words bg-white/80 p-2.5 rounded-lg border border-rose-200 max-h-40 overflow-y-auto">
                    {detailTest.traceback}
                  </pre>
                )}
              </div>
            )}

            {detailTest.judge_result && (
              <div className="p-3.5 rounded-xl bg-indigo-50/60 border border-indigo-200 space-y-2">
                <div className="flex items-center justify-between">
                  <p className="font-bold text-[#635BFF]">LLM-as-a-Judge Evaluation</p>
                  <span className="font-mono text-[11px] text-[#64748B]">
                    Model: {detailTest.judge_result.judge_model || detailTest.judge_result?.sp_bad?.judge_model || "—"}
                  </span>
                </div>
                {detailTest.judge_result.criteria && (
                  <div className="flex flex-wrap gap-1.5">
                    {Object.entries(detailTest.judge_result.criteria).map(([k, v]) => (
                      <span
                        key={k}
                        className={`px-2 py-0.5 rounded-md font-mono text-[10px] font-semibold border ${
                          v === "PASS"
                            ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                            : "bg-rose-50 text-rose-700 border-rose-200"
                        }`}
                      >
                        {k}: {v}
                      </span>
                    ))}
                  </div>
                )}
                {detailTest.judge_result.reason && (
                  <p className="text-[#111827]">{detailTest.judge_result.reason}</p>
                )}
              </div>
            )}

            {detailTest.response_snapshot && (
              <div className="space-y-1">
                <p className="text-[10px] font-bold uppercase text-[#64748B]">Backend Response Snapshot</p>
                <pre className="text-[11px] font-mono bg-slate-900 text-slate-100 p-3 rounded-xl overflow-x-auto max-h-48">
                  {JSON.stringify(detailTest.response_snapshot, null, 2)}
                </pre>
              </div>
            )}

            <div className="border border-[#E2E8F0] rounded-xl overflow-hidden">
              <button
                type="button"
                onClick={() => setDetailLogsOpen((v) => !v)}
                className="w-full px-3.5 py-2 bg-[#F8FAFC] flex items-center justify-between text-[11px] font-bold text-[#111827] cursor-pointer"
              >
                <span>Execution Logs ({(detailTest.logs || []).length})</span>
                {detailLogsOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
              </button>
              {detailLogsOpen && (
                <div className="p-3 bg-slate-950 text-slate-200 font-mono text-[11px] space-y-1 max-h-44 overflow-y-auto">
                  {(detailTest.logs || []).length === 0 ? (
                    <p className="text-slate-400">No execution logs yet.</p>
                  ) : (
                    detailTest.logs.map((entry, idx) => (
                      <div key={idx} className="flex gap-2">
                        <span className="text-slate-500 shrink-0">{entry.ts?.slice(11, 19)}</span>
                        <span className="break-words">{entry.message}</span>
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </Modal>

      {/* ==================== HUMAN CALIBRATION MODAL ==================== */}
      <Modal
        open={Boolean(calModalEval)}
        onClose={() => setCalModalEval(null)}
        title="Human Calibration Review"
        subtitle={calModalEval ? `${calModalEval.application} • ${calModalEval.feature}` : ""}
        maxWidth="max-w-xl"
      >
        {calModalEval && (
          <div className="space-y-4 text-xs">
            <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] space-y-1">
              <p className="font-bold text-[#64748B] text-[10px] uppercase">Input</p>
              <p className="whitespace-pre-wrap break-words">{calModalEval.input_preview || "—"}</p>
            </div>
            <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] space-y-1 max-h-40 overflow-y-auto">
              <p className="font-bold text-[#64748B] text-[10px] uppercase">Output</p>
              <p className="whitespace-pre-wrap break-words">{calModalEval.output_preview || "—"}</p>
            </div>
            <div className="flex items-center justify-between p-2.5 rounded-xl bg-indigo-50/70 border border-indigo-200">
              <span>Judge Verdict:</span>
              <span className="font-mono font-bold text-[#635BFF]">{calModalEval.overall_result}</span>
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-[#111827] mb-1">Calibration Notes</label>
              <textarea
                rows={2}
                value={calNotes}
                onChange={(e) => setCalNotes(e.target.value)}
                placeholder="Optional reason for agreeing or disagreeing with the Judge..."
                className="w-full border border-[#E2E8F0] rounded-xl p-2.5 text-xs focus:outline-none focus:border-[#635BFF]"
              />
            </div>
            <div className="flex items-center justify-end gap-2 pt-2 border-t border-[#E2E8F0]">
              <Button variant="dangerSoft" size="sm" disabled={calSubmitting} onClick={() => handleSubmitCalibration("FAIL")}>
                Label Human FAIL
              </Button>
              <Button variant="success" size="sm" disabled={calSubmitting} onClick={() => handleSubmitCalibration("PASS")}>
                Label Human PASS
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
