import React, { useState, useEffect } from "react";
import { createPortal } from "react-dom";
import {
  Settings,
  Power,
  Eye,
  DollarSign,
  AlertTriangle,
  Users,
  CreditCard,
  Save,
  CheckCircle,
  Plus,
  Shield,
  Headphones,
  UserCheck,
  Trash2,
} from "lucide-react";
import { api } from "../api";
import { useAuth } from "../context/AuthContext";
import PasswordChecklist from "../components/PasswordChecklist";
import PasswordInput from "../components/PasswordInput";
import { checkPasswordRules, PASSWORD_POLICY_MESSAGE } from "../utils/passwordRules";
import { Spinner, LoadingState } from "../components/ui";

export default function SettingsView() {
  const { isAdmin, user } = useAuth();
  const [data, setData] = useState(null);
  const [health, setHealth] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [saveWarning, setSaveWarning] = useState(null);
  const [errorMsg, setErrorMsg] = useState(null);

  // Form states
  const [aiEnabled, setAiEnabled] = useState(true);
  const [watchingMode, setWatchingMode] = useState(false);
  const [autoLimitDollars, setAutoLimitDollars] = useState(50);
  const [dailyCapDollars, setDailyCapDollars] = useState(500);
  const [autoPaused, setAutoPaused] = useState(false);
  const [approverEmails, setApproverEmails] = useState("");
  const [llmProvider, setLlmProvider] = useState("groq");
  const [llmModel, setLlmModel] = useState("");
  const [llmBaseUrl, setLlmBaseUrl] = useState("");
  const [autoMode, setAutoMode] = useState({
    duplicate_charge: true,
    refund: true,
    cancellation: false,
    failed_payment: false,
  });

  // Team Member modal
  const [memberModal, setMemberModal] = useState(false);
  const [addingMember, setAddingMember] = useState(false);
  const [newName, setNewName] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newRole, setNewRole] = useState("agent");
  const [newPassword, setNewPassword] = useState("");

  const fetchSettings = async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [res, healthRes] = await Promise.all([
        api.getSettings(),
        api.getSystemHealth().catch(() => null),
      ]);
      setData(res);
      setHealth(healthRes);
      const s = res.settings;
      setAiEnabled(s.ai_enabled);
      setWatchingMode(s.watching_mode);
      setAutoLimitDollars(Math.round(s.auto_refund_limit_cents / 100));
      setDailyCapDollars(Math.round(s.daily_cap_cents / 100));
      setAutoPaused(s.auto_refunds_paused);
      setApproverEmails((s.approver_emails || []).join(", "));
      setAutoMode(s.auto_mode || {});
      setLlmProvider(s.llm_provider || res.llm?.provider || "groq");
      setLlmModel(s.llm_model || res.llm?.model || "");
      setLlmBaseUrl(s.llm_base_url || res.llm?.base_url || "");
    } catch (err) {
      console.error(err);
      setLoadError(err?.message || "Failed to load system settings.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchSettings();
  }, []);

  const handleSave = async (e) => {
    e.preventDefault();
    if (!isAdmin || saving) return;
    setSaving(true);
    setErrorMsg(null);
    setSaveSuccess(false);

    try {
      if (autoLimitDollars > 50 || dailyCapDollars > 500) {
        throw new Error("Safety policy limits cannot exceed $50 single auto-refund or $500 daily cap.");
      }
      if (autoLimitDollars > dailyCapDollars) {
        throw new Error("Single auto-refund limit cannot exceed the daily safety cap.");
      }
      const emails = approverEmails
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);

      const res = await api.updateSettings({
        ai_enabled: aiEnabled,
        watching_mode: watchingMode,
        auto_refund_limit_cents: autoLimitDollars * 100,
        daily_cap_cents: dailyCapDollars * 100,
        auto_refunds_paused: autoPaused,
        approver_emails: emails,
        auto_mode: autoMode,
        llm_provider: llmProvider,
        llm_model: llmModel.trim() || null,
        llm_base_url: llmBaseUrl.trim() || null,
      });

      setSaveSuccess(true);
      setSaveWarning(res?.warning || null);
      await fetchSettings();
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err) {
      setErrorMsg(err.message || "Failed to save settings.");
    } finally {
      setSaving(false);
    }
  };

  const handleAddMember = async (e) => {
    e.preventDefault();
    if (addingMember) return;
    if (!checkPasswordRules(newPassword).isValid) {
      alert(PASSWORD_POLICY_MESSAGE);
      return;
    }
    setAddingMember(true);
    try {
      await api.addTeamMember({
        name: newName,
        email: newEmail,
        role: newRole,
        password: newPassword,
      });
      setMemberModal(false);
      setNewName("");
      setNewEmail("");
      setNewPassword("");
      await fetchSettings();
    } catch (err) {
      alert(err.message);
    } finally {
      setAddingMember(false);
    }
  };

  const handleDeleteMember = async (id, memberName) => {
    if (!window.confirm(`Are you sure you want to remove ${memberName} from the team?`)) return;
    try {
      await api.deleteTeamMember(id);
      setData((prev) => ({
        ...prev,
        team: prev.team.filter((m) => m.id !== id),
      }));
    } catch (err) {
      alert(err.message || "Failed to delete team member");
    }
  };

  if (!isAdmin) {
    return (
      <div className="p-8 max-w-lg mx-auto text-center space-y-4 pt-20">
        <Shield className="h-12 w-12 text-rose-500 mx-auto" />
        <h2 className="text-lg font-bold text-slate-900">Administrator Access Required</h2>
        <p className="text-xs text-slate-500">
          Only users with the <strong>Admin</strong> role can view and adjust system switches, safety caps, and team access.
        </p>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="p-8 flex items-center justify-center min-h-[50vh]">
        <LoadingState message="Loading system configuration — please wait a moment…" />
      </div>
    );
  }

  if (loadError || !data) {
    return (
      <div className="p-8 max-w-md mx-auto text-center space-y-4 pt-20">
        <AlertTriangle className="h-10 w-10 text-rose-500 mx-auto" />
        <h2 className="text-base font-bold text-slate-900">Unable to load settings</h2>
        <p className="text-xs text-slate-500">{loadError || "Configuration data is currently unavailable."}</p>
        <button
          type="button"
          onClick={fetchSettings}
          className="px-4 py-2 rounded-xl bg-[#635BFF] hover:bg-[#5248F5] text-white text-xs font-semibold cursor-pointer"
        >
          Retry
        </button>
      </div>
    );
  }

  const saved = data.settings || {};
  const savedAuto = saved.auto_mode || {};
  const hasUnsavedChanges =
    aiEnabled !== Boolean(saved.ai_enabled) ||
    watchingMode !== Boolean(saved.watching_mode) ||
    autoLimitDollars !== Math.round((saved.auto_refund_limit_cents || 0) / 100) ||
    dailyCapDollars !== Math.round((saved.daily_cap_cents || 0) / 100) ||
    autoPaused !== Boolean(saved.auto_refunds_paused) ||
    approverEmails.trim() !== (saved.approver_emails || []).join(", ").trim() ||
    llmProvider !== (saved.llm_provider || data.llm?.provider || "groq") ||
    llmModel.trim() !== (saved.llm_model || data.llm?.model || "").trim() ||
    llmBaseUrl.trim() !== (saved.llm_base_url || data.llm?.base_url || "").trim() ||
    ["duplicate_charge", "refund", "cancellation", "failed_payment"].some(
      (k) => Boolean(autoMode?.[k]) !== Boolean(savedAuto?.[k])
    );

  return (
    <div className="p-4 sm:p-6 space-y-6 max-w-5xl mx-auto text-[#111827]">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#E2E8F0] pb-5">
        <div>
          <h1 className="text-xl font-bold text-[#111827] tracking-tight flex items-center gap-2.5">
            <span className="h-9 w-9 rounded-xl bg-indigo-50 border border-indigo-200 flex items-center justify-center text-[#635BFF]">
              <Settings className="h-4.5 w-4.5" />
            </span>
            <span>Governance & Policies</span>
          </h1>
          <p className="text-xs text-[#64748B] mt-1">
            Emergency switches, hard-coded financial caps, automation per category, Stripe connection, and staff roles.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {hasUnsavedChanges && (
            <span className="inline-flex items-center gap-1.5 text-xs text-amber-800 font-semibold bg-amber-50 border border-amber-200 px-3 py-1.5 rounded-xl">
              <AlertTriangle className="h-3.5 w-3.5 text-amber-600" /> Unsaved changes
            </span>
          )}
          {saveSuccess && (
            <span className="inline-flex items-center gap-1.5 text-xs text-emerald-700 font-semibold bg-emerald-50 border border-emerald-200 px-3 py-1.5 rounded-xl">
              <CheckCircle className="h-4 w-4 text-emerald-600" /> Policy Settings Saved
            </span>
          )}
        </div>
      </div>

      {(data.test_suite_stale || saveWarning) && (
        <div className="p-3.5 bg-amber-50 border border-amber-200 rounded-xl text-xs text-amber-900 flex items-center gap-2.5">
          <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0" />
          <span>
            {saveWarning ||
              "Re-run test suite: System prompt or LLM model has changed since the last verified test run. Existing enabled categories remain active, but enabling new auto-mode categories requires re-running the test suite."}
          </span>
        </div>
      )}

      {errorMsg && (
        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-700">
          {errorMsg}
        </div>
      )}

      <form onSubmit={handleSave} className="space-y-6">
        {/* Section 1: Emergency & AI Config */}
        <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)] space-y-5">
          <div>
            <h2 className="text-sm font-semibold text-[#111827] uppercase tracking-wider flex items-center gap-2">
              <Power className="h-4 w-4 text-rose-500" />
              <span>Emergency AI Switch & General Config</span>
            </h2>
            <p className="text-xs text-[#64748B] mt-1">Control autonomous execution vs. human-supervised mode globally.</p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className={`p-4 rounded-xl border transition ${aiEnabled ? "bg-[#F8FAFC] border-[#E2E8F0]" : "bg-rose-50 border-rose-300"}`}>
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-semibold text-[#111827]">Emergency AI Kill Switch</span>
                <button
                  type="button"
                  onClick={() => setAiEnabled(!aiEnabled)}
                  className={`px-3 py-1 rounded-full text-[11px] font-bold font-mono transition cursor-pointer ${
                    aiEnabled ? "bg-emerald-600 hover:bg-emerald-700 text-white" : "bg-rose-600 text-white"
                  }`}
                >
                  {aiEnabled ? "ENABLED" : "AI OFF"}
                </button>
              </div>
              <p className="text-xs text-[#64748B] leading-relaxed">
                When switched OFF, the AI stops replying and immediately routes every incoming chat message to live human agents or the support queue.
              </p>
            </div>

            <div className={`p-4 rounded-xl border transition ${watchingMode ? "bg-amber-50 border-amber-300" : "bg-[#F8FAFC] border-[#E2E8F0]"}`}>
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-semibold text-[#111827]">Watching Mode (Shadow AI)</span>
                <button
                  type="button"
                  onClick={() => setWatchingMode(!watchingMode)}
                  className={`px-3 py-1 rounded-full text-[11px] font-bold font-mono transition cursor-pointer ${
                    watchingMode ? "bg-amber-500 text-slate-950 font-bold" : "bg-slate-200 text-[#64748B] hover:bg-slate-300"
                  }`}
                >
                  {watchingMode ? "WATCHING ON" : "WATCHING OFF"}
                </button>
              </div>
              <p className="text-xs text-[#64748B] leading-relaxed">
                When ON, AI only suggests decisions and requires approver confirmation before touching Stripe.
              </p>
            </div>
          </div>
        </div>

        {/* Section 2: Financial Limits & Daily Cap */}
        <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)] space-y-5">
          <div>
            <h2 className="text-sm font-semibold text-[#111827] uppercase tracking-wider flex items-center gap-2">
              <DollarSign className="h-4 w-4 text-emerald-600" />
              <span>Refund Policies & Daily Safety Caps</span>
            </h2>
            <p className="text-xs text-[#64748B] mt-1">Server-enforced thresholds protecting against runaway or over-limit refunds.</p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
            <div>
              <label className="block text-xs font-medium text-[#111827] mb-1.5">
                Single Auto Refund Limit ($)
              </label>
              <input
                type="number"
                min={0}
                max={50}
                value={autoLimitDollars}
                onChange={(e) => setAutoLimitDollars(Number(e.target.value))}
                className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3.5 py-2 text-xs font-mono font-semibold text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
              />
              <p className="text-[11px] text-[#64748B] mt-1">Default $50 (max $50). Above limit requires human approval.</p>
            </div>

            <div>
              <label className="block text-xs font-medium text-[#111827] mb-1.5">
                Daily Safety Cap ($)
              </label>
              <input
                type="number"
                min={0}
                max={500}
                value={dailyCapDollars}
                onChange={(e) => setDailyCapDollars(Number(e.target.value))}
                className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3.5 py-2 text-xs font-mono font-semibold text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
              />
              <p className="text-[11px] text-[#64748B] mt-1">Default $500 max automated payouts/day (policy ceiling $500).</p>
            </div>

            <div>
              <label className="block text-xs font-medium text-[#111827] mb-1.5">
                Daily Cap Paused State
              </label>
              <div className="flex items-center justify-between p-2 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
                <span className="text-xs text-[#111827] font-mono font-semibold px-1.5">
                  {autoPaused ? "PAUSED" : "ACTIVE"}
                </span>
                <button
                  type="button"
                  onClick={() => setAutoPaused(!autoPaused)}
                  className={`px-3 py-1 rounded-lg text-xs font-semibold cursor-pointer ${
                    autoPaused
                      ? "bg-amber-500 hover:bg-amber-400 text-slate-950"
                      : "bg-slate-200 hover:bg-slate-300 text-[#111827]"
                  }`}
                >
                  {autoPaused ? "Unpause / Reset" : "Force Pause"}
                </button>
              </div>
              <p className="text-[11px] text-[#64748B] mt-1">Auto pauses when daily cap is reached.</p>
            </div>
          </div>
        </div>

        {/* Section 3: Automatic Mode per Case Type */}
        <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)] space-y-4">
          <h2 className="text-sm font-semibold text-[#111827] uppercase tracking-wider flex items-center gap-2">
            <CheckCircle className="h-4 w-4 text-[#635BFF]" />
            <span>Automation Mode by Category</span>
          </h2>
          <p className="text-xs text-[#64748B]">
            Toggle autonomous AI execution individually per billing category:
          </p>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            {[
              { id: "duplicate_charge", label: "Duplicate Charges" },
              { id: "refund", label: "Standard Refunds" },
              { id: "cancellation", label: "Cancellations & Reactivation" },
              { id: "failed_payment", label: "Failed Payments" },
            ].map((c) => {
              const enabled = autoMode[c.id] || false;
              return (
                <div
                  key={c.id}
                  onClick={() => setAutoMode({ ...autoMode, [c.id]: !enabled })}
                  className={`p-3.5 rounded-xl border cursor-pointer select-none transition ${
                    enabled
                      ? "bg-indigo-50/70 border-[#635BFF] text-[#111827]"
                      : "bg-[#F8FAFC] border-[#E2E8F0] text-[#64748B] hover:border-slate-300"
                  }`}
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="text-xs font-semibold">{c.label}</span>
                    <span
                      className={`h-2.5 w-2.5 rounded-full ${
                        enabled ? "bg-[#635BFF]" : "bg-slate-300"
                      }`}
                    />
                  </div>
                  <span className="text-[10px] font-mono uppercase font-semibold">
                    {enabled ? "Auto: ON" : "Auto: OFF (Human)"}
                  </span>
                </div>
              );
            })}
          </div>
        </div>

        {/* Section 3b: Approver Emails & LLM Provider Configuration (QA-009) */}
        <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)] space-y-5">
          <div>
            <h2 className="text-sm font-semibold text-[#111827] uppercase tracking-wider flex items-center gap-2">
              <Shield className="h-4 w-4 text-[#635BFF]" />
              <span>Approver Routing & AI Provider</span>
            </h2>
            <p className="text-xs text-[#64748B] mt-1">
              Configure finance approver notification recipients and switch the LLM provider without code changes. Changing the model/provider requires re-running the verification suite before enabling auto-mode.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            <div className="md:col-span-2">
              <label className="block text-xs font-medium text-[#111827] mb-1.5">
                Approver Emails (comma-separated)
              </label>
              <input
                type="text"
                value={approverEmails}
                onChange={(e) => setApproverEmails(e.target.value)}
                placeholder="kashish@cloudnotes.com, finance@cloudnotes.com"
                className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3.5 py-2 text-xs text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
              />
              <p className="text-[11px] text-[#64748B] mt-1">
                Leave blank to notify all staff users with the Approver role automatically.
              </p>
            </div>

            <div>
              <label className="block text-xs font-medium text-[#111827] mb-1.5">
                LLM Provider
              </label>
              <select
                value={llmProvider}
                onChange={(e) => {
                  const p = e.target.value;
                  setLlmProvider(p);
                  if (p === "groq") {
                    setLlmBaseUrl("https://api.groq.com/openai/v1");
                    setLlmModel("openai/gpt-oss-120b");
                  } else if (p === "openai") {
                    setLlmBaseUrl("https://api.openai.com/v1");
                    setLlmModel("gpt-4o-mini");
                  } else if (p === "openrouter") {
                    setLlmBaseUrl("https://openrouter.ai/api/v1");
                    setLlmModel("openai/gpt-4o-mini");
                  }
                }}
                className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3.5 py-2 text-xs font-semibold text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
              >
                <option value="groq">Groq (OpenAI-Compatible)</option>
                <option value="openai">OpenAI</option>
                <option value="openrouter">OpenRouter</option>
              </select>
            </div>

            <div>
              <label className="block text-xs font-medium text-[#111827] mb-1.5">
                LLM Model ID
              </label>
              <input
                type="text"
                value={llmModel}
                onChange={(e) => setLlmModel(e.target.value)}
                placeholder="openai/gpt-oss-120b"
                className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3.5 py-2 text-xs font-mono text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
              />
            </div>

            <div className="md:col-span-2">
              <label className="block text-xs font-medium text-[#111827] mb-1.5">
                Provider Base URL (HTTPS, keys managed server-side only)
              </label>
              <input
                type="url"
                value={llmBaseUrl}
                onChange={(e) => setLlmBaseUrl(e.target.value)}
                placeholder="https://api.groq.com/openai/v1"
                className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3.5 py-2 text-xs font-mono text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
              />
              {data.llm && (
                <p className="text-[11px] text-[#64748B] mt-1">
                  Server Key Status: <strong>{data.llm.has_api_key ? "Configured" : "Missing"}</strong> · Fallback Provider:{" "}
                  <strong>{data.llm.has_fallback ? "Configured" : "Not Configured"}</strong>
                </p>
              )}
            </div>
          </div>
        </div>

        {/* Save Settings Button */}
        <div className="flex flex-wrap items-center justify-end gap-3">
          {errorMsg && (
            <span className="text-xs text-rose-700 bg-rose-50 border border-rose-200 px-3 py-2 rounded-xl">
              {errorMsg}
            </span>
          )}
          {hasUnsavedChanges && (
            <span className="text-xs text-amber-800 font-medium bg-amber-50 border border-amber-200 px-3 py-1.5 rounded-xl">
              Unsaved changes
            </span>
          )}
          <button
            type="submit"
            disabled={saving}
            className="px-5 py-2.5 bg-[#635BFF] hover:bg-[#5248F5] text-white rounded-xl text-xs font-semibold shadow-sm transition flex items-center gap-2 cursor-pointer disabled:opacity-60"
          >
            {saving ? <Spinner size="xs" className="text-white" /> : <Save className="h-4 w-4" />}
            <span>{saving ? "Please wait a moment…" : "Save Policy Changes"}</span>
          </button>
        </div>
      </form>

      {/* Section 4: Team Members & Roles Management */}
      <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)] space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-[#111827] uppercase tracking-wider flex items-center gap-2">
            <Users className="h-4 w-4 text-[#635BFF]" />
            <span>Team Members & Roles</span>
          </h2>
          <button
            type="button"
            onClick={() => setMemberModal(true)}
            className="px-3 py-1.5 rounded-xl bg-indigo-50 hover:bg-indigo-100 border border-indigo-200 text-[#635BFF] text-xs font-semibold flex items-center gap-1.5 transition cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5" />
            <span>Add Member</span>
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-[#64748B] uppercase text-[10px]">
                <th className="py-2.5 px-3">Name</th>
                <th className="py-2.5 px-3">Email</th>
                <th className="py-2.5 px-3">Role</th>
                <th className="py-2.5 px-3">Availability</th>
                <th className="py-2.5 px-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {data.team?.map((m) => (
                <tr key={m.id} className="hover:bg-[#F8FAFC] transition">
                  <td className="py-2.5 px-3 text-[#111827] font-semibold">{m.name}</td>
                  <td className="py-2.5 px-3 text-[#64748B]">{m.email}</td>
                  <td className="py-2.5 px-3">
                    <span className="capitalize font-semibold text-[#635BFF]">{m.role}</span>
                  </td>
                  <td className="py-2.5 px-3">
                    <span
                      className={`text-[10px] px-2 py-0.5 rounded-full font-semibold uppercase border ${
                        m.availability === "available"
                          ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                          : "bg-slate-100 text-[#64748B] border-[#E2E8F0]"
                      }`}
                    >
                      {m.availability}
                    </span>
                  </td>
                  <td className="py-2.5 px-3 text-right font-sans">
                    {user?.id !== m.id && (
                      <button
                        type="button"
                        onClick={() => handleDeleteMember(m.id, m.name)}
                        className="p-1.5 rounded-lg text-rose-600 hover:text-rose-700 hover:bg-rose-50 transition inline-flex items-center gap-1 text-[11px] cursor-pointer"
                        title="Remove member"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        <span>Remove</span>
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Section 5: Stripe Integration Connection */}
      <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)] space-y-3">
        <h2 className="text-sm font-semibold text-[#111827] uppercase tracking-wider flex items-center gap-2">
          <CreditCard className="h-4 w-4 text-amber-500" />
          <span>Stripe Gateway Connection</span>
        </h2>
        <div className="p-4 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] flex items-center justify-between gap-3 text-xs">
          <div>
            <div className="flex items-center gap-2">
              <span className="h-2 w-2 rounded-full bg-emerald-500" />
              <strong className="text-[#111827]">Stripe Billing Gateway</strong>
            </div>
            <p className="text-[11px] text-[#64748B] mt-1">
              Connected and configured for payment, refund, and subscription operations ({data.stripe?.key_prefix || "sk_test_••••"}).
            </p>
          </div>
          <div className="flex items-center gap-2">
            <span className="px-3 py-1 rounded-full bg-amber-50 border border-amber-200 text-amber-800 font-semibold uppercase text-[10px]">
              {(data.stripe?.mode || "test").toUpperCase()} MODE
            </span>
            <span className="px-3 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 font-semibold uppercase text-[10px]">
              {data.stripe?.status}
            </span>
          </div>
        </div>

        {health && (
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-2 text-xs">
            <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
              <p className="text-[11px] text-[#64748B]">Database Health</p>
              <p className={`font-semibold mt-0.5 ${health.database_ok ? "text-emerald-700" : "text-rose-700"}`}>
                {health.database_ok ? "Connected" : "Degraded"}
              </p>
            </div>
            <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
              <p className="text-[11px] text-[#64748B]">Webhooks Processed</p>
              <p className="font-mono font-bold text-[#111827] mt-0.5">{health.webhooks?.processed ?? 0}</p>
            </div>
            <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
              <p className="text-[11px] text-[#64748B]">Webhook Failures</p>
              <p className={`font-mono font-bold mt-0.5 ${(health.webhooks?.failed || 0) > 0 ? "text-rose-700" : "text-emerald-700"}`}>
                {health.webhooks?.failed ?? 0}
              </p>
            </div>
            <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0]">
              <p className="text-[11px] text-[#64748B]">Open Security Alerts</p>
              <p className={`font-mono font-bold mt-0.5 ${(health.open_security_alerts || 0) > 0 ? "text-amber-700" : "text-emerald-700"}`}>
                {health.open_security_alerts ?? 0}
              </p>
            </div>
          </div>
        )}
      </div>

      {/* Add Member Modal */}
      {memberModal &&
        createPortal(
          <div className="fixed inset-0 z-[9999] bg-slate-950/50 backdrop-blur-[2px] flex items-center justify-center p-4">
            <div className="bg-white border border-[#E2E8F0] rounded-2xl max-w-sm w-full p-6 shadow-2xl text-[#111827]">
              <h3 className="text-base font-bold text-[#111827] mb-4">Add Team Member</h3>
              <form onSubmit={handleAddMember} className="space-y-3 text-xs">
                <div>
                  <label className="block text-[#111827] font-medium mb-1">Full Name</label>
                  <input
                    type="text"
                    required
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    placeholder="e.g. John Doe"
                    className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3 py-2 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
                  />
                </div>

                <div>
                  <label className="block text-[#111827] font-medium mb-1">Email</label>
                  <input
                    type="email"
                    required
                    value={newEmail}
                    onChange={(e) => setNewEmail(e.target.value)}
                    placeholder="name@cloudnotes.com"
                    className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3 py-2 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
                  />
                </div>

                <div>
                  <label className="block text-[#111827] font-medium mb-1">Role</label>
                  <select
                    value={newRole}
                    onChange={(e) => setNewRole(e.target.value)}
                    className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3 py-2 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white capitalize"
                  >
                    <option value="agent">Support Agent (Live Chats)</option>
                    <option value="approver">Approver (Finance & Refunds)</option>
                    <option value="admin">Admin (Manager & Controls)</option>
                    <option value="viewer">Viewer (Auditor Read-only)</option>
                  </select>
                </div>

                <div>
                  <label className="block text-[#111827] font-medium mb-1">Password</label>
                  <PasswordInput
                    required
                    minLength={8}
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="••••••••"
                    className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl py-2 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
                  />
                  <PasswordChecklist password={newPassword} />
                </div>

                <div className="flex gap-2 justify-end pt-3">
                  <button
                    type="button"
                    onClick={() => setMemberModal(false)}
                    className="px-3 py-2 text-[#64748B] hover:text-[#111827] cursor-pointer"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={addingMember}
                    className="px-4 py-2 bg-[#635BFF] hover:bg-[#5248F5] rounded-xl font-semibold text-white cursor-pointer disabled:opacity-60 inline-flex items-center gap-1.5"
                  >
                    {addingMember && <Spinner size="xs" className="text-white" />}
                    <span>{addingMember ? "Please wait…" : "Add Member"}</span>
                  </button>
                </div>
              </form>
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}