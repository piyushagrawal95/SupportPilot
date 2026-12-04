import { useEffect, useState } from "react";

export function Spinner({ size = "sm", className = "" }) {
  const sizes = {
    xs: "h-3 w-3 border-[1.5px]",
    sm: "h-4 w-4 border-2",
    md: "h-5 w-5 border-2",
    lg: "h-7 w-7 border-[2.5px]",
  };
  return (
    <span
      role="status"
      aria-label="Loading"
      className={`inline-block rounded-full border-current border-t-transparent animate-spin shrink-0 ${
        sizes[size] || sizes.sm
      } ${className}`}
    />
  );
}

export function LoadingNotice({
  message = "Please wait a moment…",
  submessage = null,
  inline = false,
  className = "",
}) {
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), 4000);
    return () => clearTimeout(timer);
  }, []);

  const hint =
    submessage ||
    (slow ? "Server is waking up from sleep — thank you for your patience." : null);

  if (inline) {
    return (
      <div
        role="status"
        aria-live="polite"
        className={`flex items-center gap-2.5 rounded-xl border border-indigo-200 bg-indigo-50/75 px-3.5 py-2.5 text-xs text-[#0F172A] ${className}`}
      >
        <Spinner size="sm" className="text-[#635BFF]" />
        <div className="min-w-0">
          <p className="font-semibold">{message}</p>
          {hint && <p className="text-[11px] text-[#64748B] mt-0.5">{hint}</p>}
        </div>
      </div>
    );
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className={`py-8 px-4 flex flex-col items-center justify-center text-center gap-2 ${className}`}
    >
      <div className="flex items-center gap-2.5 text-[#0F172A]">
        <Spinner size="sm" className="text-[#635BFF]" />
        <span className="text-xs font-semibold">{message}</span>
      </div>
      {hint && <p className="text-[11px] text-[#64748B] max-w-xs leading-relaxed">{hint}</p>}
    </div>
  );
}
