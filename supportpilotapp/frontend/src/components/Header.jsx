import React, { useState, useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import {
  Volume2,
  VolumeX,
  Radio,
  Power,
  Eye,
  AlertCircle,
  Bell,
  User,
  Shield,
  UserCheck,
  Headphones,
  ChevronDown,
  ChevronRight,
  LogOut,
  ArrowUpRight,
  Sparkles,
  Ticket,
  Menu,
  Search,
  KeyRound,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { api } from "../api";
import PasswordInput from "./PasswordInput";

export default function Header({
  title,
  breadcrumb = "SupportPilot",
  overview,
  soundEnabled,
  setSoundEnabled,
  liveQueueCount = 0,
  unreadTicketsCount = 0,
  pendingApprovalsCount = 0,
  onNavigate,
  onOpenMobileNav,
}) {
  const { user, logout, logoutAll, refreshUser, updateAvailability } = useAuth();
  const [updatingAvail, setUpdatingAvail] = useState(false);

  const [profileOpen, setProfileOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [upgradeModalOpen, setUpgradeModalOpen] = useState(false);
  const [securityModalOpen, setSecurityModalOpen] = useState(false);
  const [mfaSetup, setMfaSetup] = useState(null);
  const [mfaCode, setMfaCode] = useState("");
  const [mfaPassword, setMfaPassword] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState(null);
  const [secBusy, setSecBusy] = useState(false);
  const [secErr, setSecErr] = useState(null);
  const [targetRole, setTargetRole] = useState("approver");
  const [upgradeReason, setUpgradeReason] = useState("");
  const [submittingUpgrade, setSubmittingUpgrade] = useState(false);
  const [upgradeSuccess, setUpgradeSuccess] = useState(null);

  const menuRef = useRef(null);
  const notifRef = useRef(null);
  const closeTimeoutRef = useRef(null);

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) {
        setProfileOpen(false);
      }
      if (notifRef.current && !notifRef.current.contains(e.target)) {
        setNotifOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const handleMouseEnter = () => {
    if (closeTimeoutRef.current) clearTimeout(closeTimeoutRef.current);
    setProfileOpen(true);
  };

  const handleMouseLeave = () => {
    closeTimeoutRef.current = setTimeout(() => {
      setProfileOpen(false);
    }, 180);
  };

  const toggleAvailability = async () => {
    if (updatingAvail || !user) return;
    setUpdatingAvail(true);
    const next = user.availability === "available" ? "away" : "available";
    try {
      await updateAvailability(next);
    } finally {
      setUpdatingAvail(false);
    }
  };

  const handleUpgradeSubmit = async (e) => {
    e.preventDefault();
    setSubmittingUpgrade(true);
    setUpgradeSuccess(null);
    try {
      await api.requestRoleUpgrade(targetRole, upgradeReason);
      setUpgradeSuccess("Upgrade request sent to Administrator!");
      setTimeout(() => {
        setUpgradeModalOpen(false);
        setUpgradeSuccess(null);
        setUpgradeReason("");
      }, 1600);
    } catch (err) {
      alert(err.message || "Failed to submit upgrade request");
    } finally {
      setSubmittingUpgrade(false);
    }
  };

  const isAvailable = user?.availability === "available";
  const totalAlerts = liveQueueCount + unreadTicketsCount + pendingApprovalsCount;

  const roleColors = {
    admin: "bg-indigo-50 text-[#635BFF] border-indigo-200",
    agent: "bg-sky-50 text-sky-700 border-sky-200",
    approver: "bg-emerald-50 text-emerald-700 border-emerald-200",
    viewer: "bg-slate-100 text-slate-700 border-slate-200",
  };

  const roleIcons = {
    admin: Shield,
    agent: Headphones,
    approver: UserCheck,
    viewer: Eye,
  };

  const UserRoleIcon = user?.role ? roleIcons[user.role] || User : User;

  return (
    <header className="h-16 border-b border-[#E2E8F0] bg-white px-4 lg:px-6 flex items-center justify-between z-20 shrink-0">
      {/* Left: Mobile Menu + Breadcrumb & Page Title */}
      <div className="flex items-center gap-3 min-w-0">
        <button
          type="button"
          onClick={onOpenMobileNav}
          aria-label="Open navigation menu"
          className="lg:hidden p-2 rounded-xl border border-[#E2E8F0] text-[#64748B] hover:text-[#111827] hover:bg-slate-50 transition"
        >
          <Menu className="h-4 w-4" />
        </button>

        <div className="min-w-0">
          <div className="hidden sm:flex items-center gap-1 text-[11px] text-[#64748B] font-medium">
            <span>{breadcrumb}</span>
            <ChevronRight className="h-3 w-3" />
            <span className="text-[#111827] truncate">{title}</span>
          </div>
          <h1 className="text-base sm:text-lg font-semibold text-[#111827] tracking-tight truncate">
            {title}
          </h1>
        </div>

        {overview && (
          <div className="hidden xl:flex items-center gap-2 text-xs ml-2">
            {overview.ai_enabled ? (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 font-medium">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                AI Online
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-rose-50 border border-rose-200 text-rose-700 font-medium">
                <Power className="h-3 w-3" />
                AI Paused
              </span>
            )}

            {overview.watching_mode && (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-amber-50 border border-amber-200 text-amber-800 font-medium">
                <Eye className="h-3 w-3" />
                Watching Mode
              </span>
            )}

            {overview.auto_refunds_paused && (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-rose-50 border border-rose-200 text-rose-800 font-medium">
                <AlertCircle className="h-3 w-3" />
                Daily Cap Reached
              </span>
            )}

            <span className="text-[#635BFF] font-mono text-[11px] px-2.5 py-0.5 rounded-full bg-indigo-50 border border-indigo-200 font-medium">
              Stripe Test Mode
            </span>
          </div>
        )}
      </div>

      {/* Right: Quick Search, Alerts, Sound, Availability, Profile */}
      <div className="flex items-center gap-2 sm:gap-2.5">
        <button
          type="button"
          onClick={() => onNavigate?.("tickets")}
          title="Search tickets"
          className="hidden md:inline-flex items-center gap-2 px-3 py-1.5 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] hover:bg-slate-100 text-xs text-[#64748B] hover:text-[#111827] transition"
        >
          <Search className="h-3.5 w-3.5" />
          <span>Find ticket…</span>
        </button>

        {liveQueueCount > 0 && (
          <button
            type="button"
            onClick={() => onNavigate?.("live")}
            className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-xs font-semibold hover:bg-amber-100 transition"
          >
            <Radio className="h-3.5 w-3.5 text-amber-600 animate-pulse" />
            <span>{liveQueueCount} waiting</span>
          </button>
        )}

        {/* Notifications popover */}
        <div ref={notifRef} className="relative">
          <button
            type="button"
            onClick={() => setNotifOpen((o) => !o)}
            aria-label="Notifications"
            className="relative p-2 rounded-xl border border-[#E2E8F0] bg-white text-[#64748B] hover:text-[#111827] hover:bg-slate-50 transition"
          >
            <Bell className="h-4 w-4" />
            {totalAlerts > 0 && (
              <span className="absolute -top-1 -right-1 h-4 min-w-4 px-1 rounded-full bg-[#635BFF] text-white text-[10px] font-bold flex items-center justify-center">
                {totalAlerts}
              </span>
            )}
          </button>
          {notifOpen && (
            <div className="absolute right-0 top-full mt-2 w-72 bg-white border border-[#E2E8F0] rounded-2xl shadow-lg p-3 z-50 space-y-2 text-xs">
              <div className="flex items-center justify-between pb-2 border-b border-[#E2E8F0]">
                <span className="font-semibold text-[#111827]">Action Center</span>
                <span className="text-[11px] text-[#64748B]">{totalAlerts} active</span>
              </div>
              <button
                type="button"
                onClick={() => {
                  setNotifOpen(false);
                  onNavigate?.("approvals");
                }}
                className="w-full flex items-center justify-between p-2 rounded-xl hover:bg-slate-50 text-left transition"
              >
                <span className="text-[#111827] font-medium">Pending approvals</span>
                <span className="font-mono font-semibold text-amber-700 bg-amber-50 px-2 py-0.5 rounded-md border border-amber-200">
                  {pendingApprovalsCount}
                </span>
              </button>
              <button
                type="button"
                onClick={() => {
                  setNotifOpen(false);
                  onNavigate?.("live");
                }}
                className="w-full flex items-center justify-between p-2 rounded-xl hover:bg-slate-50 text-left transition"
              >
                <span className="text-[#111827] font-medium">Live handoffs waiting</span>
                <span className="font-mono font-semibold text-rose-700 bg-rose-50 px-2 py-0.5 rounded-md border border-rose-200">
                  {liveQueueCount}
                </span>
              </button>
              <button
                type="button"
                onClick={() => {
                  setNotifOpen(false);
                  onNavigate?.("tickets");
                }}
                className="w-full flex items-center justify-between p-2 rounded-xl hover:bg-slate-50 text-left transition"
              >
                <span className="text-[#111827] font-medium">New tickets</span>
                <span className="font-mono font-semibold text-[#635BFF] bg-indigo-50 px-2 py-0.5 rounded-md border border-indigo-200">
                  {unreadTicketsCount}
                </span>
              </button>
            </div>
          )}
        </div>

        {/* Sound toggle */}
        <button
          type="button"
          onClick={() => setSoundEnabled(!soundEnabled)}
          title={soundEnabled ? "Mute alert chimes" : "Enable alert chimes"}
          className={`p-2 rounded-xl border transition ${
            soundEnabled
              ? "bg-white border-[#E2E8F0] text-[#635BFF] hover:bg-indigo-50"
              : "bg-slate-100 border-[#E2E8F0] text-[#64748B]"
          }`}
        >
          {soundEnabled ? <Volume2 className="h-4 w-4" /> : <VolumeX className="h-4 w-4" />}
        </button>

        {/* Availability Toggle */}
        <button
          type="button"
          onClick={toggleAvailability}
          disabled={updatingAvail}
          className={`hidden sm:inline-flex items-center gap-2 px-3 py-1.5 rounded-xl text-xs font-semibold border transition ${
            isAvailable
              ? "bg-emerald-50 border-emerald-200 text-emerald-700 hover:bg-emerald-100"
              : "bg-slate-50 border-[#E2E8F0] text-[#64748B] hover:bg-slate-100"
          }`}
        >
          <span className={`h-2 w-2 rounded-full ${isAvailable ? "bg-emerald-500" : "bg-slate-400"}`} />
          <span className="capitalize">{user?.availability || "away"}</span>
        </button>

        {/* Profile Menu */}
        <div
          ref={menuRef}
          onMouseEnter={handleMouseEnter}
          onMouseLeave={handleMouseLeave}
          className="relative pl-2 border-l border-[#E2E8F0]"
        >
          <button
            type="button"
            onClick={() => setProfileOpen(!profileOpen)}
            className="flex items-center gap-2 p-1 pr-2 rounded-xl hover:bg-slate-50 border border-transparent hover:border-[#E2E8F0] transition select-none"
          >
            <div className="h-8 w-8 rounded-lg bg-[#635BFF] flex items-center justify-center text-white font-semibold text-xs">
              {user?.name ? user.name[0].toUpperCase() : "U"}
            </div>
            <div className="text-left hidden md:block">
              <div className="text-xs font-semibold text-[#111827] truncate max-w-[120px]">
                {user?.name || user?.email}
              </div>
              <div className="text-[10px] text-[#64748B] font-mono uppercase font-semibold">
                {user?.role}
              </div>
            </div>
            <ChevronDown
              className={`h-3.5 w-3.5 text-[#64748B] transition-transform duration-150 ${
                profileOpen ? "rotate-180" : ""
              }`}
            />
          </button>

          {profileOpen && (
            <div className="absolute right-0 top-full mt-1.5 w-72 bg-white border border-[#E2E8F0] rounded-2xl shadow-xl p-2.5 z-50 text-[#111827] before:absolute before:-top-2 before:left-0 before:right-0 before:h-2 before:content-['']">
              <div className="p-3 bg-[#F8FAFC] rounded-xl border border-[#E2E8F0] mb-2">
                <div className="font-semibold text-xs text-[#111827] truncate">{user?.name}</div>
                <div className="text-[11px] text-[#64748B] font-mono truncate">{user?.email}</div>
                <div className="mt-2 flex items-center justify-between">
                  <span
                    className={`text-[10px] px-2 py-0.5 rounded-md font-semibold uppercase border tracking-wider inline-flex items-center gap-1 ${
                      roleColors[user?.role] || roleColors.viewer
                    }`}
                  >
                    <UserRoleIcon className="h-3 w-3" />
                    <span>{user?.role}</span>
                  </span>
                  <span className="text-[10px] text-[#64748B] font-mono">ID #{user?.id}</span>
                </div>
              </div>

              <div className="space-y-1">
                {user?.role !== "admin" && (
                  <button
                    type="button"
                    onClick={() => {
                      setProfileOpen(false);
                      setUpgradeModalOpen(true);
                    }}
                    className="w-full flex items-center justify-between p-2.5 rounded-xl text-xs font-semibold text-amber-900 bg-amber-50 hover:bg-amber-100 border border-amber-200 transition text-left"
                  >
                    <div className="flex items-center gap-2">
                      <Sparkles className="h-4 w-4 text-amber-600" />
                      <div>
                        <div>Request Role Upgrade</div>
                        <div className="text-[10px] text-amber-700 font-normal">Become Approver or Admin</div>
                      </div>
                    </div>
                    <ArrowUpRight className="h-3.5 w-3.5 text-amber-700" />
                  </button>
                )}

                <button
                  type="button"
                  onClick={toggleAvailability}
                  className="w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs font-medium text-[#111827] hover:bg-slate-50 transition"
                >
                  <div className="flex items-center gap-2">
                    <span className={`h-2 w-2 rounded-full ${isAvailable ? "bg-emerald-500" : "bg-slate-400"}`} />
                    <span>Set {isAvailable ? "Away" : "Available"}</span>
                  </div>
                  <span className="text-[10px] uppercase font-mono text-[#64748B]">{user?.availability}</span>
                </button>

                <button
                  type="button"
                  onClick={() => {
                    setProfileOpen(false);
                    setSecErr(null);
                    setMfaSetup(null);
                    setRecoveryCodes(null);
                    setMfaCode("");
                    setMfaPassword("");
                    setSecurityModalOpen(true);
                  }}
                  className="w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs font-medium text-[#111827] hover:bg-slate-50 transition"
                >
                  <div className="flex items-center gap-2">
                    <KeyRound className="h-3.5 w-3.5 text-[#635BFF]" />
                    <span>Security & MFA</span>
                  </div>
                  <span
                    className={`text-[10px] font-mono px-1.5 py-0.5 rounded-full border ${
                      user?.mfa_enabled
                        ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                        : "bg-slate-100 text-[#64748B] border-[#E2E8F0]"
                    }`}
                  >
                    {user?.mfa_enabled ? "MFA ON" : "OFF"}
                  </span>
                </button>

                <div className="my-1 border-t border-[#E2E8F0]" />

                <button
                  type="button"
                  onClick={() => {
                    setProfileOpen(false);
                    logout();
                  }}
                  className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-semibold text-rose-600 hover:bg-rose-50 transition"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  <span>Sign Out</span>
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {upgradeModalOpen &&
        typeof document !== "undefined" &&
        createPortal(
          <div className="fixed inset-0 z-[9999] bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
            <div className="bg-white border border-[#E2E8F0] rounded-2xl max-w-md w-full p-6 shadow-xl text-[#111827]">
              <h3 className="text-base font-semibold text-[#111827] mb-1">Request Role Upgrade</h3>
              <p className="text-xs text-[#64748B] mb-4">
                Submit a role upgrade request to Administrator to become an Approver or Admin.
              </p>

              {upgradeSuccess ? (
                <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs font-semibold text-center">
                  {upgradeSuccess}
                </div>
              ) : (
                <form onSubmit={handleUpgradeSubmit} className="space-y-4 text-xs">
                  <div>
                    <label className="block text-[#111827] font-semibold mb-1.5">Requested Role</label>
                    <select
                      value={targetRole}
                      onChange={(e) => setTargetRole(e.target.value)}
                      className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3 py-2.5 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white font-medium"
                    >
                      <option value="approver">Approver (Approve refunds & cancellations)</option>
                      <option value="admin">Administrator (Full control & team management)</option>
                      <option value="viewer">Viewer (Compliance audit)</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-[#111827] font-semibold mb-1.5">Reason / Note</label>
                    <textarea
                      rows={3}
                      value={upgradeReason}
                      onChange={(e) => setUpgradeReason(e.target.value)}
                      placeholder="e.g. Taking over weekend refund approval duties."
                      className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3 py-2 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
                    />
                  </div>

                  <div className="flex justify-end gap-2 pt-2">
                    <button
                      type="button"
                      onClick={() => setUpgradeModalOpen(false)}
                      className="px-3.5 py-2 rounded-xl text-[#64748B] hover:text-[#111827] hover:bg-slate-100 font-medium"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={submittingUpgrade}
                      className="px-4 py-2 bg-[#635BFF] hover:bg-[#5248F5] rounded-xl font-semibold text-white shadow-sm disabled:opacity-50"
                    >
                      {submittingUpgrade ? "Submitting…" : "Send Request"}
                    </button>
                  </div>
                </form>
              )}
            </div>
          </div>,
          document.body
        )}

      {securityModalOpen &&
        typeof document !== "undefined" &&
        createPortal(
          <div className="fixed inset-0 z-[9999] bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
            <div className="bg-white border border-[#E2E8F0] rounded-2xl max-w-md w-full p-6 shadow-xl text-[#111827] space-y-4">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h3 className="text-base font-semibold text-[#111827]">Account Security & Staff MFA</h3>
                  <p className="text-xs text-[#64748B] mt-0.5">
                    Protect your SupportPilot account with an authenticator app (TOTP) or sign out all active devices.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setSecurityModalOpen(false)}
                  className="text-xs text-[#64748B] hover:text-[#111827] p-1 rounded-lg hover:bg-slate-100"
                >
                  ✕
                </button>
              </div>

              {secErr && (
                <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs">{secErr}</div>
              )}

              {recoveryCodes ? (
                <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 space-y-2 text-xs">
                  <p className="font-semibold text-emerald-800">MFA Enabled! Save these one-time recovery codes:</p>
                  <div className="grid grid-cols-2 gap-1.5 font-mono text-[11px] bg-white p-2.5 rounded-lg border border-emerald-200">
                    {recoveryCodes.map((c) => (
                      <span key={c}>{c}</span>
                    ))}
                  </div>
                </div>
              ) : user?.mfa_enabled ? (
                <form
                  onSubmit={async (e) => {
                    e.preventDefault();
                    setSecBusy(true);
                    setSecErr(null);
                    try {
                      await api.disableMfa(mfaPassword, mfaCode.trim());
                      await refreshUser();
                      setMfaPassword("");
                      setMfaCode("");
                    } catch (err) {
                      setSecErr(err.message);
                    } finally {
                      setSecBusy(false);
                    }
                  }}
                  className="p-4 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] space-y-3 text-xs"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-[#111827]">Authenticator MFA</span>
                    <span className="px-2 py-0.5 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 font-semibold text-[10px]">
                      ENABLED
                    </span>
                  </div>
                  <PasswordInput
                    required
                    value={mfaPassword}
                    onChange={(e) => setMfaPassword(e.target.value)}
                    placeholder="Current password"
                    className="w-full bg-white border border-[#E2E8F0] rounded-xl py-2 text-xs text-[#111827]"
                  />
                  <input
                    type="text"
                    required
                    value={mfaCode}
                    onChange={(e) => setMfaCode(e.target.value)}
                    placeholder="6-digit authenticator code"
                    className="w-full bg-white border border-[#E2E8F0] rounded-xl px-3 py-2 text-xs font-mono text-[#111827]"
                  />
                  <button
                    type="submit"
                    disabled={secBusy}
                    className="w-full py-2 rounded-xl bg-rose-50 hover:bg-rose-100 border border-rose-200 text-rose-700 font-semibold"
                  >
                    {secBusy ? "Disabling…" : "Disable MFA"}
                  </button>
                </form>
              ) : !mfaSetup ? (
                <div className="p-4 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] flex items-center justify-between gap-3 text-xs">
                  <div>
                    <p className="font-semibold text-[#111827]">Authenticator App (TOTP)</p>
                    <p className="text-[#64748B] text-[11px] mt-0.5">Recommended for Admins, Approvers & Agents</p>
                  </div>
                  <button
                    type="button"
                    disabled={secBusy}
                    onClick={async () => {
                      setSecBusy(true);
                      setSecErr(null);
                      try {
                        const data = await api.setupMfa();
                        setMfaSetup(data);
                      } catch (err) {
                        setSecErr(err.message);
                      } finally {
                        setSecBusy(false);
                      }
                    }}
                    className="px-3.5 py-2 rounded-xl bg-[#635BFF] hover:bg-[#5248F5] text-white font-semibold shrink-0 cursor-pointer"
                  >
                    {secBusy ? "Preparing…" : "Set Up MFA"}
                  </button>
                </div>
              ) : (
                <form
                  onSubmit={async (e) => {
                    e.preventDefault();
                    setSecBusy(true);
                    setSecErr(null);
                    try {
                      const res = await api.enableMfa(mfaSetup.setup_token, mfaCode.trim());
                      setRecoveryCodes(res.recovery_codes || []);
                      setMfaSetup(null);
                      setMfaCode("");
                      await refreshUser();
                    } catch (err) {
                      setSecErr(err.message);
                    } finally {
                      setSecBusy(false);
                    }
                  }}
                  className="p-4 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] space-y-3 text-xs"
                >
                  <p className="font-semibold text-[#111827]">1. Add this key in Google Authenticator / Authy:</p>
                  <div className="p-2.5 rounded-lg bg-white border border-[#E2E8F0] font-mono text-xs select-all break-all text-[#635BFF] font-bold">
                    {mfaSetup.secret}
                  </div>
                  <p className="text-[11px] text-[#64748B]">2. Enter the 6-digit verification code shown in your app:</p>
                  <input
                    type="text"
                    required
                    value={mfaCode}
                    onChange={(e) => setMfaCode(e.target.value)}
                    placeholder="123456"
                    className="w-full bg-white border border-[#E2E8F0] rounded-xl px-3 py-2 text-xs font-mono text-[#111827]"
                  />
                  <button
                    type="submit"
                    disabled={secBusy}
                    className="w-full py-2 rounded-xl bg-[#635BFF] hover:bg-[#5248F5] text-white font-semibold"
                  >
                    {secBusy ? "Verifying…" : "Verify & Enable MFA"}
                  </button>
                </form>
              )}

              <div className="pt-2 border-t border-[#E2E8F0] flex items-center justify-between gap-2 text-xs">
                <button
                  type="button"
                  onClick={() => {
                    setSecurityModalOpen(false);
                    logoutAll();
                  }}
                  className="px-3.5 py-2 rounded-xl bg-rose-50 hover:bg-rose-100 border border-rose-200 text-rose-700 font-semibold cursor-pointer"
                >
                  Sign Out All Devices
                </button>
                <button
                  type="button"
                  onClick={() => setSecurityModalOpen(false)}
                  className="px-3.5 py-2 rounded-xl border border-[#E2E8F0] bg-white hover:bg-slate-50 font-semibold text-[#111827] cursor-pointer"
                >
                  Done
                </button>
              </div>
            </div>
          </div>,
          document.body
        )}
    </header>
  );
}
