import React, { useState } from "react";
import { createPortal } from "react-dom";
import { Mail, ArrowRight, Shield, User, KeyRound, Lock } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { api } from "../api";
import PasswordChecklist from "../components/PasswordChecklist";
import PasswordInput from "../components/PasswordInput";
import { checkPasswordRules } from "../utils/passwordRules";
import { Spinner, LoadingState } from "../components/ui";

export default function LoginView() {
  const { login, registerStaff } = useAuth();
  const initialInvite =
    typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("invite") || "" : "";
  const [mode, setMode] = useState(initialInvite ? "signup" : "signin");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [inviteToken, setInviteToken] = useState(initialInvite);
  const [busy, setBusy] = useState(false);
  const [wakingSlow, setWakingSlow] = useState(false);
  const [error, setError] = useState(null);
  const [forgotOpen, setForgotOpen] = useState(false);
  const [forgotEmail, setForgotEmail] = useState("");
  const [forgotBusy, setForgotBusy] = useState(false);
  const [forgotMsg, setForgotMsg] = useState(null);

  const cloudnotesUrl = import.meta.env.VITE_CLOUDNOTES_URL || "https://cloudnotesai.vercel.app/";

  const handleSubmit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setWakingSlow(false);
    setError(null);
    const slowTimer = setTimeout(() => setWakingSlow(true), 4000);
    try {
      if (mode === "signup") {
        if (!inviteToken.trim()) {
          throw new Error("An administrator-issued invitation token is required to register a staff account.");
        }
        if (!name.trim() || name.trim().length < 2) {
          throw new Error("Please enter your full name (at least 2 characters).");
        }
        if (!checkPasswordRules(password).isValid) {
          throw new Error(
            "Password must be at least 8 characters and include at least 1 uppercase letter and 1 special character."
          );
        }
        if (password !== confirmPassword) {
          throw new Error("Passwords do not match.");
        }
        await registerStaff(name.trim(), email.trim(), password, inviteToken.trim());
      } else {
        await login(email, password);
      }
    } catch (err) {
      setError(err.message || "Authentication failed. Please check your credentials.");
    } finally {
      clearTimeout(slowTimer);
      setWakingSlow(false);
      setBusy(false);
    }
  };

  const handleForgotSubmit = async (e) => {
    e.preventDefault();
    if (forgotBusy) return;
    setForgotBusy(true);
    try {
      await api.forgotPassword(forgotEmail);
      setForgotMsg("If this email is registered, a password reset link has been dispatched.");
    } catch (err) {
      setForgotMsg(err.message || "Could not request password reset.");
    } finally {
      setForgotBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-[#111827] flex flex-col justify-center items-center p-6">
      <div className="w-full max-w-md">
        {/* Brand Header */}
        <div className="text-center mb-6">
          <div className="inline-flex items-center justify-center h-11 w-11 rounded-2xl bg-[#635BFF] shadow-md shadow-[#635BFF]/25 mb-3">
            <span className="text-xl font-bold text-white">S</span>
          </div>
          <h1 className="text-2xl font-bold text-[#111827] tracking-tight">SupportPilot</h1>
          <p className="text-xs text-[#64748B] mt-1">Staff & AI Operations Control Center</p>
        </div>

        {/* Auth Card */}
        <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-sm">
          <div className="flex bg-[#F8FAFC] p-1 rounded-xl border border-[#E2E8F0] mb-5 text-xs font-semibold">
            <button
              type="button"
              onClick={() => {
                setMode("signin");
                setPassword("");
                setConfirmPassword("");
                setError(null);
              }}
              className={`flex-1 py-2 rounded-lg transition text-center ${
                mode === "signin"
                  ? "bg-white text-[#635BFF] shadow-xs border border-[#E2E8F0]"
                  : "text-[#64748B] hover:text-[#111827]"
              }`}
            >
              Staff Sign In
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("signup");
                setPassword("");
                setConfirmPassword("");
                setError(null);
              }}
              className={`flex-1 py-2 rounded-lg transition text-center flex items-center justify-center gap-1.5 ${
                mode === "signup"
                  ? "bg-white text-[#635BFF] shadow-xs border border-[#E2E8F0]"
                  : "text-[#64748B] hover:text-[#111827]"
              }`}
            >
              <Shield className="h-3.5 w-3.5" />
              <span>Staff Sign Up</span>
            </button>
          </div>

          <div className="mb-4">
            <h2 className="text-base font-semibold text-[#111827]">
              {mode === "signup" ? "Accept staff invitation" : "Sign in to your account"}
            </h2>
            <p className="text-xs text-[#64748B] mt-0.5">
              {mode === "signup"
                ? "Invite-only: Enter your admin-issued invitation token and matching work email."
                : "Enter your registered staff email and password."}
            </p>
          </div>

          {error && (
            <div className="mb-4 p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs font-medium">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            {mode === "signup" && (
              <div>
                <label className="block text-xs font-medium text-[#111827] mb-1.5">Invitation Token</label>
                <div className="relative">
                  <Shield className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[#64748B]" />
                  <input
                    type="text"
                    required
                    disabled={busy}
                    value={inviteToken}
                    onChange={(e) => setInviteToken(e.target.value)}
                    placeholder="Paste invitation token from your administrator"
                    className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl pl-9 pr-3.5 py-2.5 text-sm text-[#111827] placeholder-[#94A3B8] focus:outline-none focus:border-[#635BFF] focus:bg-white transition disabled:opacity-60 font-mono"
                  />
                </div>
              </div>
            )}
            {mode === "signup" && (
              <div>
                <label className="block text-xs font-medium text-[#111827] mb-1.5">Full Name</label>
                <div className="relative">
                  <User className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[#64748B]" />
                  <input
                    type="text"
                    required
                    disabled={busy}
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="e.g. Priya Sharma"
                    className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl pl-9 pr-3.5 py-2.5 text-sm text-[#111827] placeholder-[#94A3B8] focus:outline-none focus:border-[#635BFF] focus:bg-white transition disabled:opacity-60"
                  />
                </div>
              </div>
            )}

            <div>
              <label className="block text-xs font-medium text-[#111827] mb-1.5">
                {mode === "signup" ? "Work Email address" : "Email address"}
              </label>
              <div className="relative">
                <Mail className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[#64748B]" />
                <input
                  type="email"
                  required
                  disabled={busy}
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="name@company.com"
                  className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl pl-9 pr-3.5 py-2.5 text-sm text-[#111827] placeholder-[#94A3B8] focus:outline-none focus:border-[#635BFF] focus:bg-white transition disabled:opacity-60"
                />
              </div>
            </div>

            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label className="block text-xs font-medium text-[#111827]">Password</label>
                {mode === "signin" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setForgotOpen(true)}
                    className="text-xs text-[#635BFF] hover:text-[#5248F5] font-medium hover:underline disabled:opacity-50"
                  >
                    Forgot password?
                  </button>
                )}
              </div>
              <PasswordInput
                required
                disabled={busy}
                leftIcon={Lock}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl py-2.5 text-sm text-[#111827] placeholder-[#94A3B8] focus:outline-none focus:border-[#635BFF] focus:bg-white transition disabled:opacity-60"
              />
              {mode === "signup" && <PasswordChecklist password={password} />}
            </div>

            {mode === "signup" && (
              <div>
                <label className="block text-xs font-medium text-[#111827] mb-1.5">Confirm Password</label>
                <PasswordInput
                  required
                  disabled={busy}
                  leftIcon={KeyRound}
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl py-2.5 text-sm text-[#111827] placeholder-[#94A3B8] focus:outline-none focus:border-[#635BFF] focus:bg-white transition disabled:opacity-60"
                />
              </div>
            )}

            {busy && (
              <LoadingState
                inline
                message={
                  wakingSlow
                    ? "Waking up SupportPilot server — please wait a moment…"
                    : mode === "signup"
                    ? "Creating your account — please wait a moment…"
                    : "Signing you in — please wait a moment…"
                }
              />
            )}

            <button
              type="submit"
              disabled={busy}
              className="w-full py-2.5 px-4 rounded-xl bg-[#635BFF] hover:bg-[#5248F5] font-semibold text-white text-sm transition shadow-sm shadow-[#635BFF]/20 disabled:opacity-70 flex items-center justify-center gap-2 cursor-pointer"
            >
              {busy ? (
                <>
                  <Spinner size="sm" className="text-white" />
                  <span>Please wait a moment…</span>
                </>
              ) : (
                <>
                  <span>{mode === "signup" ? "Create Agent Account" : "Sign In"}</span>
                  <ArrowRight className="h-4 w-4" />
                </>
              )}
            </button>
          </form>
        </div>

        <div className="text-center mt-5">
          <p className="text-xs text-[#64748B]">
            Looking for CloudNotes customer app?{" "}
            <a
              href={cloudnotesUrl}
              target="_blank"
              rel="noreferrer"
              className="text-[#635BFF] hover:text-[#5248F5] underline font-medium"
            >
              Open CloudNotes
            </a>
          </p>
        </div>
      </div>

      {forgotOpen &&
        createPortal(
          <div className="fixed inset-0 z-[9999] bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
            <div className="bg-white border border-[#E2E8F0] rounded-2xl max-w-sm w-full p-6 shadow-xl">
              <h3 className="text-base font-semibold text-[#111827] mb-1">Reset Password</h3>
              <p className="text-xs text-[#64748B] mb-4">
                Enter your email address and we'll send you password recovery instructions.
              </p>
              {forgotMsg ? (
                <div className="p-3 bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs rounded-xl mb-4">
                  {forgotMsg}
                </div>
              ) : (
                <form onSubmit={handleForgotSubmit} className="space-y-4">
                  <div className="relative">
                    <Mail className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[#64748B]" />
                    <input
                      type="email"
                      required
                      value={forgotEmail}
                      onChange={(e) => setForgotEmail(e.target.value)}
                      placeholder="name@company.com"
                      className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl pl-9 pr-3 py-2 text-sm text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
                    />
                  </div>
                  <div className="flex gap-2 justify-end">
                    <button
                      type="button"
                      disabled={forgotBusy}
                      onClick={() => {
                        setForgotOpen(false);
                        setForgotMsg(null);
                      }}
                      className="px-3 py-2 text-xs text-[#64748B] hover:text-[#111827] disabled:opacity-50"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={forgotBusy}
                      className="px-4 py-2 bg-[#635BFF] hover:bg-[#5248F5] rounded-xl text-xs font-semibold text-white shadow-sm disabled:opacity-70 inline-flex items-center gap-1.5 cursor-pointer"
                    >
                      {forgotBusy ? (
                        <>
                          <Spinner size="xs" className="text-white" />
                          <span>Please wait…</span>
                        </>
                      ) : (
                        "Send Reset Link"
                      )}
                    </button>
                  </div>
                </form>
              )}
              {forgotMsg && (
                <button
                  onClick={() => {
                    setForgotOpen(false);
                    setForgotMsg(null);
                  }}
                  className="w-full py-2 bg-slate-100 hover:bg-slate-200 rounded-xl text-xs text-[#111827] font-semibold mt-2"
                >
                  Close
                </button>
              )}
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}
