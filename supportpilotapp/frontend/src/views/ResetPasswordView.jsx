import React, { useState } from "react";
import { KeyRound, CheckCircle2, AlertCircle, ArrowRight, Loader2 } from "lucide-react";
import { api } from "../api";
import PasswordChecklist from "../components/PasswordChecklist";
import PasswordInput from "../components/PasswordInput";
import { checkPasswordRules, PASSWORD_POLICY_MESSAGE } from "../utils/passwordRules";

export default function ResetPasswordView({ token }) {
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!checkPasswordRules(password).isValid) {
      setError(PASSWORD_POLICY_MESSAGE);
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setError(null);
    setLoading(true);

    try {
      await api.resetPassword(token, password);
      setSuccess(true);
    } catch (err) {
      setError(err.message || "Failed to reset password. The token may be invalid or expired.");
    } finally {
      setLoading(false);
    }
  };

  if (success) {
    return (
      <div className="min-h-screen bg-[#F8FAFC] flex flex-col items-center justify-center p-4">
        <div className="max-w-md w-full bg-white border border-[#E2E8F0] rounded-2xl p-6 text-center shadow-sm">
          <CheckCircle2 className="h-12 w-12 text-emerald-600 mx-auto mb-3" />
          <h2 className="text-lg font-semibold text-[#111827] mb-2">Password Reset Complete</h2>
          <p className="text-xs text-[#64748B] mb-6">
            Your SupportPilot staff password has been updated securely. You can now log in with your new credentials.
          </p>
          <a
            href="/"
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#635BFF] hover:bg-[#5248F5] text-white text-xs font-semibold shadow-sm transition"
          >
            Sign In to Staff Console <ArrowRight className="h-4 w-4" />
          </a>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#F8FAFC] flex flex-col items-center justify-center p-4">
      <div className="max-w-md w-full bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-sm">
        <div className="flex items-center gap-2.5 mb-5 pb-4 border-b border-[#E2E8F0]">
          <div className="h-9 w-9 rounded-xl bg-indigo-50 border border-indigo-200 flex items-center justify-center text-[#635BFF]">
            <KeyRound className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-base font-semibold text-[#111827]">Reset Staff Password</h1>
            <p className="text-xs text-[#64748B]">Enter a secure new password for your account</p>
          </div>
        </div>

        {error && (
          <div className="mb-4 p-3 rounded-xl bg-rose-50 border border-rose-200 flex items-center gap-2 text-rose-700 text-xs">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-[#111827] mb-1">New Password</label>
            <PasswordInput
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••••••"
              className="w-full text-xs bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl py-2.5 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white transition"
            />
            <PasswordChecklist password={password} />
          </div>

          <div>
            <label className="block text-xs font-medium text-[#111827] mb-1">Confirm New Password</label>
            <PasswordInput
              required
              minLength={8}
              leftIcon={KeyRound}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="••••••••••••"
              className="w-full text-xs bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl py-2.5 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white transition"
            />
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full py-2.5 rounded-xl bg-[#635BFF] hover:bg-[#5248F5] disabled:opacity-60 text-white text-xs font-semibold shadow-sm transition flex items-center justify-center gap-2"
          >
            {loading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>Please wait a moment…</span>
              </>
            ) : (
              "Save New Password"
            )}
          </button>
        </form>
      </div>
    </div>
  );
}