import { useEffect, useRef } from "react";

const KEY = "last_activity_at";
const EVENTS = ["mousemove", "mousedown", "keydown", "scroll", "touchstart", "click"];

export function useIdleLogout(enabled, onLogout, idleMs = 60 * 60 * 1000) {
  const logoutRef = useRef(onLogout);
  logoutRef.current = onLogout;

  useEffect(() => {
    if (!enabled) return;

    let lastWrite = 0;
    const touch = () => {
      const now = Date.now();
      if (now - lastWrite < 5000) return; // har 5 sec me ek hi baar likho
      lastWrite = now;
      localStorage.setItem(KEY, String(now));
    };

    const check = () => {
      const last = Number(localStorage.getItem(KEY));
      if (last && Date.now() - last >= idleMs) {
        localStorage.removeItem(KEY);
        sessionStorage.setItem("idle_logout", "1"); // login page pe message dikhane ke liye
        logoutRef.current();
      }
    };

    check();                                   // page khulte hi: purana session expire to nahi?
    if (!localStorage.getItem(KEY)) touch();   // fresh login

    EVENTS.forEach((e) => window.addEventListener(e, touch, { passive: true }));
    document.addEventListener("visibilitychange", check);
    window.addEventListener("focus", check);
    const timer = setInterval(check, Math.min(30000, idleMs / 2));

    return () => {
      EVENTS.forEach((e) => window.removeEventListener(e, touch));
      document.removeEventListener("visibilitychange", check);
      window.removeEventListener("focus", check);
      clearInterval(timer);
    };
  }, [enabled, idleMs]);
}