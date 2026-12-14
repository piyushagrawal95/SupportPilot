import { useState, useRef } from "react";
import { Turnstile } from "@marsidev/react-turnstile";
import { supabase } from "../supabase";
import PasswordChecklist from "./PasswordChecklist";
import { checkPasswordRules, PASSWORD_POLICY_MESSAGE } from "../utils/passwordRules";
import { Spinner, LoadingNotice } from "./Spinner";

const TURNSTILE_SITE_KEY = import.meta.env.VITE_TURNSTILE_SITE_KEY || "";

export default function AuthModal({ isOpen, onClose, initialMode = "login", recovery, onRecovered }) {
  const [mode, setMode] = useState(initialMode); // "login" | "signup" | "forgot"
  const [fullName, setFullName]=useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [captchaToken, setCaptchaToken] = useState(null);
  const [captchaStatus, setCaptchaStatus] = useState("loading"); // "loading" | "ready" | "expired" | "error"
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const [googleBusy, setGoogleBusy] = useState(false);
  const turnstileRef = useRef(null);

  const enforceStrongPassword = recovery || mode === "signup";
  const passwordValid = checkPasswordRules(password).isValid;

  const resetCaptcha = () => {
    setCaptchaToken(null);
    setCaptchaStatus("loading");
    turnstileRef.current?.reset?.();
  };

  if (!isOpen) return null;

  const markFreshChatOnLogin = () => {
    for (const k of Object.keys(localStorage)) {
      if (k.startsWith("cloudnotes_active_ticket_")) {
        localStorage.removeItem(k);
      }
    }
    localStorage.setItem("cloudnotes_fresh_chat_on_login", "1");
  };

  async function signInWithGoogle() {
    setBusy(true);
    setGoogleBusy(true);
    setMsg(null);
    markFreshChatOnLogin();
    const { error } = await supabase.auth.signInWithOAuth({
      provider: "google",
      options: {
        redirectTo: window.location.origin,
        queryParams: { prompt: "select_account" },
      },
    });
    if (error) {
      setMsg({ ok: false, text: error.message });
      setBusy(false);
      setGoogleBusy(false);
    }
    // On success the browser redirects to Google, so no further code runs here.
  }

  async function submit(e) {
    e.preventDefault();
    if (busy) return;
    const normalizedEmail = email.trim().toLowerCase();
    if (!recovery && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(normalizedEmail)) {
      setMsg({ ok: false, text: "Please enter a valid email address." });
      return;
    }
    if (enforceStrongPassword && !passwordValid) {
      setMsg({
        ok: false,
        text: PASSWORD_POLICY_MESSAGE,
      });
      return;
    }
    if(mode==="signup" && !recovery && fullName.trim().length<2){
      setMsg({ok:false, text:"Please enter your full name"});
      return;
    }
    if (TURNSTILE_SITE_KEY && !recovery && !captchaToken) {
      setMsg({
        ok: false,
        text: "Please complete the CAPTCHA verification first.",
      });
      return;
    }
    setBusy(true);
    setMsg(null);
    let error;

    if (recovery) {
      ({ error } = await supabase.auth.updateUser({ password }));
      if (!error) {
        setMsg({ ok: true, text: "Password updated successfully! You can now sign in." });
        onRecovered();
        setTimeout(() => onClose(), 1500);
      }
    } else if (mode === "signup") {
      ({ error } = await supabase.auth.signUp({
        email: normalizedEmail,
        password,
        options: {
          data:{full_name:fullName.trim()},
          ...(captchaToken?{captchaToken}:{})
        },
      }));
      if (!error) {
        setMsg({ ok: true, text: "If you are new, a new confirmation link has been sent to your email.If you already have an account, please sign in." });
      }
    } else if (mode === "forgot") {
      ({ error } = await supabase.auth.resetPasswordForEmail(normalizedEmail, {
        redirectTo: window.location.origin,
        ...(captchaToken ? { captchaToken } : {}),
      }));
      if (!error) {
        setMsg({ ok: true, text: "If that email has an account, password recovery instructions are on the way." });
      }
    } else {
      markFreshChatOnLogin();
      ({ error } = await supabase.auth.signInWithPassword({
        email: normalizedEmail,
        password,
        options: captchaToken ? { captchaToken } : undefined,
      }));
      if (!error) {
        onClose();
      }
    }

    if (error) {
      setMsg({ ok: false, text: error.message });
    }
    if (!recovery) {
      resetCaptcha();
    }
    setBusy(false);
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="CloudNotes Authentication"
      className="fixed inset-0 z-50 overflow-y-auto overscroll-contain bg-slate-950/55 backdrop-blur-xs"
    >
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="relative my-auto w-full max-w-md bg-white border border-[#E2E8F0] rounded-2xl p-6 sm:p-8 shadow-2xl space-y-5 text-[#0F172A]">
        {/* Close Button */}
        <button
          type="button"
          onClick={onClose}
          className="absolute top-4 right-4 text-[#64748B] hover:text-[#0F172A] p-1.5 rounded-xl hover:bg-[#F8FAFC] transition cursor-pointer"
          aria-label="Close dialog"
        >
          <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
          </svg>
        </button>

        {/* Brand & Title */}
        <div className="text-center space-y-1.5 pt-1">
          <div className="inline-flex h-11 w-11 rounded-2xl bg-[#635BFF] text-white items-center justify-center font-bold text-lg shadow-sm mb-1">
            <svg className="w-5 h-5" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" d="M3.75 6.75h16.5M3.75 12h16.5m-16.5 5.25H12" />
            </svg>
          </div>
          <h2 className="text-xl font-bold tracking-tight text-[#0F172A]">
            {recovery
              ? "Set New Password"
              : mode === "signup"
              ? "Create your CloudNotes account"
              : mode === "forgot"
              ? "Reset Password"
              : "Sign in to CloudNotes"}
          </h2>
          <p className="text-xs text-[#64748B]">
            {recovery
              ? "Enter your new account password below"
              : mode === "signup"
              ? "Start organizing Markdown notes, AI workflows, and tags"
              : mode === "forgot"
              ? "Enter your email to receive recovery instructions"
              : "Welcome back — pick up your workspace right where you left off"}
          </p>
        </div>

        {/* Tab Switcher */}
        {!recovery && mode !== "forgot" && (
          <div className="flex rounded-xl bg-[#F8FAFC] p-1 border border-[#E2E8F0] text-xs font-semibold">
            <button
              type="button"
              onClick={() => {
                setMode("login");
                setMsg(null);
                resetCaptcha();
              }}
              className={`flex-1 py-2 rounded-lg transition cursor-pointer ${
                mode === "login" ? "bg-white text-[#0F172A] shadow-xs" : "text-[#64748B] hover:text-[#0F172A]"
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("signup");
                setMsg(null);
                resetCaptcha();
              }}
              className={`flex-1 py-2 rounded-lg transition cursor-pointer ${
                mode === "signup" ? "bg-white text-[#0F172A] shadow-xs" : "text-[#64748B] hover:text-[#0F172A]"
              }`}
            >
              Create Account
            </button>
          </div>
        )}

        {/* Feedback message */}
        {msg && (
          <div
            className={`p-3 rounded-xl text-xs font-medium border ${
              msg.ok ? "bg-emerald-50 text-emerald-900 border-emerald-200" : "bg-rose-50 text-rose-900 border-rose-200"
            }`}
          >
            {msg.text}
          </div>
        )}

        {/* Continue with Google */}
        {!recovery && mode !== "forgot" && (
          <>
            <button
              type="button"
              onClick={signInWithGoogle}
              disabled={busy}
              className="w-full flex items-center justify-center gap-2.5 rounded-xl border border-[#E2E8F0] bg-white py-2.5 px-4 text-xs font-semibold text-[#0F172A] hover:bg-[#F8FAFC] transition disabled:opacity-60 cursor-pointer"
            >
              {googleBusy ? (
                <>
                  <Spinner size="sm" className="text-[#635BFF]" />
                  <span>Please wait a moment…</span>
                </>
              ) : (
                <>
                  <svg className="w-4 h-4" viewBox="0 0 48 48" aria-hidden="true">
                    <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
                    <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
                    <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
                    <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
                  </svg>
                  <span>Continue with Google</span>
                </>
              )}
            </button>

            <div className="flex items-center gap-3 text-[11px] text-[#64748B]">
              <span className="h-px flex-1 bg-[#E2E8F0]" />
              <span>or continue with email</span>
              <span className="h-px flex-1 bg-[#E2E8F0]" />
            </div>
          </>
        )}

        {/* Form */}
        <form onSubmit={submit} className="space-y-4">
          {!recovery && mode === "signup" && (
            <div>
              <label className="block text-xs font-semibold text-[#0F172A] mb-1.5">Full Name</label>
              <input
                type="text"
                required
                minLength={2}
                maxLength={80}
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                autoComplete="name"
                placeholder="Your full name"
                className="w-full rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5 text-sm text-[#0F172A] focus:outline-none focus:border-[#635BFF] focus:bg-white transition"
              />
            </div>
          )}

          {!recovery && (
            <div>
              <label className="block text-xs font-semibold text-[#0F172A] mb-1.5">Email address</label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                autoComplete="email"
                placeholder="name@example.com"
                className="w-full rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5 text-sm text-[#0F172A] focus:outline-none focus:border-[#635BFF] focus:bg-white transition"
              />
            </div>
          )}

          {mode !== "forgot" && (
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label className="block text-xs font-semibold text-[#0F172A]">
                  {recovery ? "New password" : "Password"}
                </label>
                {mode === "login" && (
                  <button
                    type="button"
                    onClick={() => {
                      setMode("forgot");
                      setMsg(null);
                      resetCaptcha();
                    }}
                    className="text-xs text-[#635BFF] hover:underline font-medium cursor-pointer"
                  >
                    Forgot password?
                  </button>
                )}
              </div>
              <div className="relative">
                <svg
                  className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 w-4.5 h-4.5 text-[#64748B]"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  viewBox="0 0 24 24"
                  aria-hidden="true"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M16.5 10.5V6.75a4.5 4.5 0 10-9 0v3.75m-.75 11.25h10.5a2.25 2.25 0 002.25-2.25v-6.75a2.25 2.25 0 00-2.25-2.25H6.75a2.25 2.25 0 00-2.25 2.25v6.75a2.25 2.25 0 002.25 2.25z"
                  />
                </svg>
                <input
                  type={showPassword ? "text" : "password"}
                  required
                  minLength={enforceStrongPassword ? 8 : 6}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete={mode === "signup" || recovery ? "new-password" : "current-password"}
                  placeholder="••••••••"
                  className="w-full rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] pl-10 pr-10 py-2.5 text-sm text-[#0F172A] focus:outline-none focus:border-[#635BFF] focus:bg-white transition"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((s) => !s)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 p-1 text-[#64748B] hover:text-[#0F172A] transition cursor-pointer"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  title={showPassword ? "Hide password" : "Show password"}
                >
                  {showPassword ? (
                    <svg className="w-4.5 h-4.5" fill="none" stroke="currentColor" strokeWidth="1.8" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M2.036 12.322a1.012 1.012 0 010-.639C3.423 7.51 7.36 4.5 12 4.5c4.638 0 8.573 3.007 9.963 7.178.07.207.07.431 0 .639C20.577 16.49 16.64 19.5 12 19.5c-4.638 0-8.573-3.007-9.963-7.178z" />
                      <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                    </svg>
                  ) : (
                    <svg className="w-4.5 h-4.5" fill="none" stroke="currentColor" strokeWidth="1.8" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M3.98 8.223A10.477 10.477 0 001.934 12C3.226 16.338 7.244 19.5 12 19.5c.993 0 1.953-.138 2.863-.395M6.228 6.228A10.45 10.45 0 0112 4.5c4.756 0 8.773 3.162 10.065 7.498a10.523 10.523 0 01-4.293 5.774M6.228 6.228L3 3m3.228 3.228l3.65 3.65m7.894 7.894L21 21m-3.228-3.228l-3.65-3.65m0 0a3 3 0 10-4.243-4.243m4.242 4.242L9.88 9.88" />
                    </svg>
                  )}
                </button>
              </div>
              {enforceStrongPassword && <PasswordChecklist password={password} />}
            </div>
          )}

          {TURNSTILE_SITE_KEY && !recovery && (
            <div className="space-y-2 pt-1">
              <div className="flex justify-center">
                <Turnstile
                  ref={turnstileRef}
                  siteKey={TURNSTILE_SITE_KEY}
                  onSuccess={(token) => {
                    setCaptchaToken(token);
                    setCaptchaStatus("ready");
                    setMsg((prev) => (prev && !prev.ok && prev.text.includes("CAPTCHA") ? null : prev));
                  }}
                  onExpire={() => {
                    setCaptchaToken(null);
                    setCaptchaStatus("expired");
                    setMsg({
                      ok: false,
                      text: "Security verification expired. Please complete the CAPTCHA again.",
                    });
                  }}
                  onError={() => {
                    setCaptchaToken(null);
                    setCaptchaStatus("error");
                    setMsg({
                      ok: false,
                      text: "CAPTCHA could not load. Please verify Cloudflare Turnstile allowed hostnames include this domain.",
                    });
                  }}
                  options={{ theme: "light" }}
                />
              </div>
              {(captchaStatus === "error" || captchaStatus === "expired") && (
                <div className="flex justify-center">
                  <button
                    type="button"
                    onClick={() => {
                      setMsg(null);
                      resetCaptcha();
                    }}
                    className="text-xs font-semibold text-[#635BFF] hover:underline cursor-pointer"
                  >
                    Retry security verification
                  </button>
                </div>
              )}
            </div>
          )}

          {busy && (
            <LoadingNotice
              inline
              message={
                googleBusy
                  ? "Redirecting to Google — please wait a moment…"
                  : recovery
                  ? "Saving new password — please wait a moment…"
                  : mode === "signup"
                  ? "Creating your account — please wait a moment…"
                  : mode === "forgot"
                  ? "Sending recovery email — please wait a moment…"
                  : "Signing you in — please wait a moment…"
              }
            />
          )}

          <button
            type="submit"
            disabled={busy || (Boolean(TURNSTILE_SITE_KEY) && !recovery && !captchaToken)}
            className="w-full rounded-xl bg-[#635BFF] hover:bg-[#5248F5] py-2.5 px-4 font-semibold text-white text-sm transition disabled:opacity-60 shadow-sm cursor-pointer flex items-center justify-center gap-2"
          >
            {busy ? (
              <>
                <Spinner size="sm" className="text-white" />
                <span>Please wait a moment…</span>
              </>
            ) : recovery ? (
              "Save Password"
            ) : mode === "signup" ? (
              "Create Free Account"
            ) : mode === "forgot" ? (
              "Send Recovery Link"
            ) : (
              "Sign In"
            )}
          </button>
        </form>

        {/* Footer Navigation */}
        {!recovery && mode === "forgot" && (
          <div className="text-center pt-2">
            <button
              type="button"
              onClick={() => {
                setMode("login");
                setMsg(null);
                resetCaptcha();
              }}
              className="text-xs text-[#64748B] hover:text-[#0F172A] font-medium underline cursor-pointer"
            >
              Back to Sign In
            </button>
          </div>
        )}
        </div>
      </div>
    </div>
  );
}