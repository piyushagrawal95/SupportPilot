import React, { useState } from "react";
import { Eye, EyeOff, Lock } from "lucide-react";

export default function PasswordInput({
  dark = false,
  showLock = true,
  leftIcon: LeftIcon = Lock,
  className = "",
  style,
  ...props
}) {
  const [visible, setVisible] = useState(false);

  return (
    <div className="relative">
      {showLock && LeftIcon && (
        <LeftIcon
          className={`pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 ${
            dark ? "text-slate-400" : "text-[#64748B]"
          }`}
        />
      )}
      <input
        {...props}
        type={visible ? "text" : "password"}
        className={className}
        style={{
          ...style,
          paddingLeft: showLock && LeftIcon ? "2.35rem" : style?.paddingLeft,
          paddingRight: "2.5rem",
        }}
      />
      <button
        type="button"
        onClick={() => setVisible((v) => !v)}
        aria-label={visible ? "Hide password" : "Show password"}
        title={visible ? "Hide password" : "Show password"}
        className={`absolute right-2.5 top-1/2 -translate-y-1/2 p-1 rounded-md transition ${
          dark ? "text-slate-400 hover:text-slate-200" : "text-[#64748B] hover:text-[#111827]"
        }`}
      >
        {visible ? <Eye className="h-4 w-4" /> : <EyeOff className="h-4 w-4" />}
      </button>
    </div>
  );
}
