import React, { useState } from "react";
import { createPortal } from "react-dom";
import { Mail, ArrowRight, Shield, User, KeyRound, Lock } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { api } from "../api";
import PasswordChecklist from "../components/PasswordChecklist";
import PasswordInput from "../components/PasswordInput";
import { checkPasswordRules } from "../utils/passwordRules";

export default function LoginView() {
  const { login, verifyMfaLogin, registerStaff } = useAuth();
  const [mode, setMode] = useState("signin");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [mfaChallenge, setMfaChallenge] = useState(null); // { mfaToken, email }
  const [mfaCode, setMfaCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [forgotOpen, setForgotOpen] = useState(false);
  const [forgotEmail, setForgotEmail] = useState("");
  const [forgotMsg, setForgotMsg] = useState(null);

  const cloudnotesUrl = import.meta.env.VITE_CLOUDNOTES_URL || "http://localhost:5173";

  const handleSubmit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mfaChallenge) {
        await verifyMfaLogin(mfaChallenge.mfaToken, mfaCode.trim());
      } else if (mode === "signup") {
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
        await registerStaff(name.trim(), email.trim(), password);
      } else {
        const res = await login(email, password);
        if (res?.mfaRequired) {
          setMfaChallenge({ mfaToken: res.mfaToken, email });
          setMfaCode("");
        }
      }
    } catch (err) {
      setError(err.message || "Authentication failed. Please check your credentials.");
    } finally {
      setBusy(false);
    }
  };

  const handleForgotSubmit = async (e) => {
    e.preventDefault();
    try {
      await api.forgotPassword(forgotEmail);
      setForgotMsg("If this email is registered, a password reset link has been dispatched.");
    } catch (err) {
      setForgotMsg(err.message || "Could not request password reset.");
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
              {mode === "signup" ? "Create a staff agent account" : "Sign in to your account"}
            </h2>
            <p className="text-xs text-[#64748B] mt-0.5">
              {mode === "signup"
                ? "New accounts start with Agent access. You can request role upgrades after signing in."
                : "Enter your registered staff email and password."}
            </p>
          </div>

          {error && (
            <div className="mb-4 p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs font-medium">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            {mfaChallenge ? (
              <div className="space-y-4">
                <div className="p-3.5 rounded-xl bg-indigo-50/70 border border-indigo-200 text-xs text-[#111827] space-y-1">
                  <div className="font-semibold flex items-center gap-1.5 text-[#635BFF]">
                    <Shield className="h-4 w-4" />
                    <span>Two-Factor Authentication Required</span>
                  </div>
                  <p className="text-[#64748B]">
                    Enter the 6-digit code from your authenticator app or a one-time recovery code for{" "}
                    <strong className="text-[#111827]">{mfaChallenge.email}</strong>.
                  </p>
                </div>

                <div>
                  <label className="block text-xs font-medium text-[#111827] mb-1.5">Authenticator Code</label>
                  <div className="relative">
                    <KeyRound className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[#64748B]" />
                    <input
                      type="text"
                      required
                      autoFocus
                      value={mfaCode}
                      onChange={(e) => setMfaCode(e.target.value)}
                      placeholder="123456 or A1B2-C3D4"
                      className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl pl-9 pr-3.5 py-2.5 text-sm font-mono text-[#111827] placeholder-[#94A3B8] focus:outline-none focus:border-[#635BFF] focus:bg-white transition"
                    />
                  </div>
                </div>

                <div className="flex items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setMfaChallenge(null);
                      setMfaCode("");
                      setError(null);
                    }}
                    className="text-xs text-[#64748B] hover:text-[#111827] font-medium cursor-pointer"
                  >
                    ← Back to login
                  </button>
                  <button
                    type="submit"
                    disabled={busy}
                    className="py-2.5 px-5 rounded-xl bg-[#635BFF] hover:bg-[#5248F5] font-semibold text-white text-sm transition disabled:opacity-50 flex items-center gap-2 cursor-pointer"
                  >
                    <span>{busy ? "Verifying…" : "Verify & Sign In"}</span>
                    <ArrowRight className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ) : (
              <>
                {mode === "signup" && (
                  <div>
                    <label className="block text-xs font-medium text-[#111827] mb-1.5">Full Name</label>
                    <div className="relative">
                      <User className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[#64748B]" />
                      <input
                        type="text"
                        required
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                        placeholder="e.g. Priya Sharma"
                        className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl pl-9 pr-3.5 py-2.5 text-sm text-[#111827] placeholder-[#94A3B8] focus:outline-none focus:border-[#635BFF] focus:bg-white transition"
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
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="name@company.com"
                      className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl pl-9 pr-3.5 py-2.5 text-sm text-[#111827] placeholder-[#94A3B8] focus:outline-none focus:border-[#635BFF] focus:bg-white transition"
                    />
                  </div>
                </div>

                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <label className="block text-xs font-medium text-[#111827]">Password</label>
                    {mode === "signin" && (
                      <button
                        type="button"
                        onClick={() => setForgotOpen(true)}
                        className="text-xs text-[#635BFF] hover:text-[#5248F5] font-medium hover:underline"
                      >
                        Forgot password?
                      </button>
                    )}
                  </div>
                  <PasswordInput
                    required
                    leftIcon={Lock}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••"
                    className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl py-2.5 text-sm text-[#111827] placeholder-[#94A3B8] focus:outline-none focus:border-[#635BFF] focus:bg-white transition"
                  />
                  {mode === "signup" && <PasswordChecklist password={password} />}
                </div>

                {mode === "signup" && (
                  <div>
                    <label className="block text-xs font-medium text-[#111827] mb-1.5">Confirm Password</label>
                    <PasswordInput
                      required
                      leftIcon={KeyRound}
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      placeholder="••••••••"
                      className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl py-2.5 text-sm text-[#111827] placeholder-[#94A3B8] focus:outline-none focus:border-[#635BFF] focus:bg-white transition"
                    />
                  </div>
                )}

                <button
                  type="submit"
                  disabled={busy}
                  className="w-full py-2.5 px-4 rounded-xl bg-[#635BFF] hover:bg-[#5248F5] font-semibold text-white text-sm transition shadow-sm shadow-[#635BFF]/20 disabled:opacity-50 flex items-center justify-center gap-2 cursor-pointer"
                >
                  <span>
                    {busy
                      ? mode === "signup"
                        ? "Creating account…"
                        : "Signing in…"
                      : mode === "signup"
                      ? "Create Agent Account"
                      : "Sign In"}
                  </span>
                  <ArrowRight className="h-4 w-4" />
                </button>
              </>
            )}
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
                      placeholder="name@cloudnotes.com"
                      className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl pl-9 pr-3 py-2 text-sm text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
                    />
                  </div>
                  <div className="flex gap-2 justify-end">
                    <button
                      type="button"
                      onClick={() => {
                        setForgotOpen(false);
                        setForgotMsg(null);
                      }}
                      className="px-3 py-2 text-xs text-[#64748B] hover:text-[#111827]"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      className="px-4 py-2 bg-[#635BFF] hover:bg-[#5248F5] rounded-xl text-xs font-semibold text-white shadow-sm"
                    >
                      Send Reset Link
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
