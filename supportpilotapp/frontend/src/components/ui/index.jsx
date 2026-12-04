import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";

const STATUS_META = {
  resolved_by_ai: {
    label: "Resolved by AI",
    cls: "bg-emerald-50 text-emerald-700 border-emerald-200",
    dot: "bg-emerald-500",
  },
  approved: {
    label: "Approved",
    cls: "bg-emerald-50 text-emerald-700 border-emerald-200",
    dot: "bg-emerald-500",
  },
  processed: {
    label: "Processed",
    cls: "bg-emerald-50 text-emerald-700 border-emerald-200",
    dot: "bg-emerald-500",
  },
  waiting_for_approval: {
    label: "Waiting approval",
    cls: "bg-amber-50 text-amber-800 border-amber-200",
    dot: "bg-amber-500",
  },
  pending: {
    label: "Pending",
    cls: "bg-amber-50 text-amber-800 border-amber-200",
    dot: "bg-amber-500",
  },
  waiting_for_customer: {
    label: "Waiting customer",
    cls: "bg-indigo-50 text-[#635BFF] border-indigo-200",
    dot: "bg-[#635BFF]",
  },
  waiting_for_agent: {
    label: "Waiting agent",
    cls: "bg-rose-50 text-rose-700 border-rose-200",
    dot: "bg-rose-500",
  },
  rejected: {
    label: "Rejected",
    cls: "bg-rose-50 text-rose-700 border-rose-200",
    dot: "bg-rose-500",
  },
  failed: {
    label: "Failed",
    cls: "bg-rose-50 text-rose-700 border-rose-200",
    dot: "bg-rose-500",
  },
  needs_human: {
    label: "Needs human",
    cls: "bg-indigo-50 text-[#635BFF] border-indigo-200",
    dot: "bg-[#635BFF]",
  },
  open: {
    label: "Open",
    cls: "bg-sky-50 text-sky-700 border-sky-200",
    dot: "bg-sky-500",
  },
  closed: {
    label: "Closed",
    cls: "bg-slate-100 text-[#64748B] border-[#E2E8F0]",
    dot: "bg-slate-400",
  },
  expired: {
    label: "Expired",
    cls: "bg-slate-100 text-[#64748B] border-[#E2E8F0]",
    dot: "bg-slate-400",
  },
};

/** Consistent SaaS status badge using SupportPilot semantic status palette. */
export function StatusBadge({ status, label, className = "", showDot = true }) {
  const key = (status || "open").toLowerCase();
  const meta = STATUS_META[key] || {
    label: label || key.replaceAll("_", " "),
    cls: "bg-slate-100 text-[#64748B] border-[#E2E8F0]",
    dot: "bg-slate-400",
  };
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold border whitespace-nowrap ${meta.cls} ${className}`}
    >
      {showDot && <span className={`h-1.5 w-1.5 rounded-full shrink-0 ${meta.dot}`} />}
      <span className="capitalize">{label || meta.label}</span>
    </span>
  );
}

/** Elevated surface card with 1px Slate-200 border and subtle shadow. */
export function Card({ children, className = "", ...props }) {
  return (
    <div
      className={`bg-white border border-[#E2E8F0] rounded-2xl shadow-[0_1px_2px_rgba(15,23,42,0.04)] ${className}`}
      {...props}
    >
      {children}
    </div>
  );
}

/** Primary / secondary / danger / ghost button helper. */
export function Button({
  children,
  variant = "primary",
  size = "md",
  className = "",
  type = "button",
  ...props
}) {
  const variants = {
    primary:
      "bg-[#635BFF] hover:bg-[#5248F5] text-white border border-transparent shadow-sm",
    secondary:
      "bg-white hover:bg-slate-50 text-[#111827] border border-[#E2E8F0] shadow-xs",
    danger:
      "bg-rose-600 hover:bg-rose-700 text-white border border-transparent shadow-sm",
    dangerSoft:
      "bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200",
    success:
      "bg-emerald-600 hover:bg-emerald-700 text-white border border-transparent shadow-sm",
    ghost:
      "bg-transparent hover:bg-slate-100 text-[#64748B] hover:text-[#111827] border border-transparent",
  };
  const sizes = {
    sm: "px-3 py-1.5 text-xs rounded-xl",
    md: "px-4 py-2 text-xs rounded-xl",
    lg: "px-5 py-2.5 text-sm rounded-xl",
  };
  return (
    <button
      type={type}
      className={`inline-flex items-center justify-center gap-1.5 font-semibold transition cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed ${
        variants[variant] || variants.primary
      } ${sizes[size] || sizes.md} ${className}`}
      {...props}
    >
      {children}
    </button>
  );
}

/** Loading shimmer placeholder. */
export function Skeleton({ className = "h-4 w-full" }) {
  return <div className={`animate-pulse rounded-lg bg-slate-200/75 ${className}`} />;
}

/** Smooth circular spinner for buttons and loading panels. */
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

/** Standardized loading indicator with automatic slow-server reassurance. */
export function LoadingState({
  message = "Please wait a moment…",
  submessage = null,
  fullScreen = false,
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
    (slow ? "Server may be waking up from sleep — thank you for your patience." : null);

  if (inline) {
    return (
      <div
        role="status"
        aria-live="polite"
        className={`flex items-center gap-2.5 rounded-xl border border-indigo-200 bg-indigo-50/70 px-3.5 py-2.5 text-xs text-[#111827] ${className}`}
      >
        <Spinner size="sm" className="text-[#635BFF]" />
        <div className="min-w-0">
          <p className="font-semibold text-[#111827]">{message}</p>
          {hint && <p className="text-[11px] text-[#64748B] mt-0.5">{hint}</p>}
        </div>
      </div>
    );
  }

  const content = (
    <div
      role="status"
      aria-live="polite"
      className={`flex flex-col items-center justify-center text-center gap-2.5 ${className}`}
    >
      <div className="flex items-center gap-2.5 text-[#111827]">
        <Spinner size={fullScreen ? "md" : "sm"} className="text-[#635BFF]" />
        <span className="text-sm font-semibold">{message}</span>
      </div>
      {hint && <p className="text-xs text-[#64748B] max-w-sm leading-relaxed">{hint}</p>}
    </div>
  );

  if (fullScreen) {
    return <div className="min-h-screen bg-[#F8FAFC] flex items-center justify-center p-6">{content}</div>;
  }

  return <div className="py-12 px-4 flex items-center justify-center">{content}</div>;
}

/** Clean empty-state panel with icon, title, description, and optional action. */
export function EmptyState({ icon: Icon, title, description, action = null, className = "" }) {
  return (
    <div className={`py-10 px-4 text-center flex flex-col items-center justify-center ${className}`}>
      {Icon && (
        <div className="h-11 w-11 rounded-2xl bg-[#F8FAFC] border border-[#E2E8F0] flex items-center justify-center text-[#64748B] mb-3">
          <Icon className="h-5 w-5" />
        </div>
      )}
      <p className="text-sm font-semibold text-[#111827]">{title}</p>
      {description && (
        <p className="text-xs text-[#64748B] mt-1 max-w-sm leading-relaxed">{description}</p>
      )}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/** Accessible portaled modal wrapper. */
export function Modal({ open, onClose, title, subtitle, maxWidth = "max-w-md", children }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e) => {
      if (e.key === "Escape") onClose?.();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open || typeof document === "undefined") return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[9999] bg-slate-950/50 backdrop-blur-[2px] flex items-center justify-center p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      <div
        className={`bg-white border border-[#E2E8F0] rounded-2xl ${maxWidth} w-full shadow-2xl overflow-hidden text-[#111827]`}
        role="dialog"
        aria-modal="true"
      >
        {(title || onClose) && (
          <div className="px-5 py-4 border-b border-[#E2E8F0] flex items-start justify-between gap-3">
            <div>
              {title && <h3 className="text-sm font-semibold text-[#111827]">{title}</h3>}
              {subtitle && <p className="text-xs text-[#64748B] mt-0.5">{subtitle}</p>}
            </div>
            {onClose && (
              <button
                type="button"
                onClick={onClose}
                aria-label="Close modal"
                className="p-1.5 rounded-lg text-[#64748B] hover:text-[#111827] hover:bg-slate-100 transition cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
        )}
        <div className="p-5">{children}</div>
      </div>
    </div>,
    document.body
  );
}
