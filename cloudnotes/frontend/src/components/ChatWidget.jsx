import { useState, useEffect, useRef, useCallback } from "react";
import { Spinner, LoadingNotice } from "./Spinner";
import { formatApiError } from "../utils/apiError";
import { fetchChatWithColdStartRetry } from "../utils/chatRetry";

const API = import.meta.env.VITE_API_URL;

const GREETING = {
  from: "bot",
  text: "Hi! Welcome to CloudNotes Support 👋\nI'm here to help you with your account, subscription, and payments. What can I help you with today?",
};

const QUICK_CATEGORIES = [
  { id: "billing", label: "Billing & Payments", prompt: "Tell me about my current billing status and recent payments" },
  { id: "subscription", label: "Subscription Management", prompt: "When will I be charged next? Check my subscription status" },
  { id: "refund", label: "Refund Request", prompt: "I would like to request a refund for my payment" },
  { id: "failed", label: "Failed Payment", prompt: "I need help fixing a failed payment on my account" },
  { id: "account", label: "Account Issues", prompt: "I need help with an issue on my CloudNotes account" },
  { id: "human", label: "Talk to a Human", action: "request_human", prompt: "I want to speak to a human support agent" },
];

// Backend ticket status mapped to customer-facing badge label
const STATUS_LABEL = {
  waiting_for_approval: "Waiting for approval",
  waiting_for_agent: "Connecting you to an agent",
  needs_human: "Passed to our team",
  resolved_by_ai: "Resolved",
};

async function readStream(res, onEvent) {
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const parts = buf.split("\n\n");
    buf = parts.pop();                       // keep trailing incomplete chunk for the next read
    for (const part of parts) {
      const line = part.split("\n").find((l) => l.startsWith("data: "));
      if (!line) continue;
      try { onEvent(JSON.parse(line.slice(6))); } catch { /* ignore malformed SSE event */ }
    }
  }
}

export default function ChatWidget({ session, onBillingChange }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [ticketId, setTicketId] = useState(null);
  const [messages, setMessages] = useState([GREETING]);
  const [lastMsgId, setLastMsgId] = useState(0);
  const [unreadCount, setUnreadCount] = useState(0);
  const [chatContext, setChatContext] = useState(null);
  const [restoring, setRestoring] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [errorRetry, setErrorRetry] = useState(null);
  const endRef = useRef(null);
  const sendingRef = useRef(false);
  const lastMsgIdRef = useRef(0);
  const openRef = useRef(false);
  const restoredForUserRef = useRef(null);
  const onBillingChangeRef = useRef(onBillingChange);

  useEffect(() => {
    lastMsgIdRef.current = lastMsgId;
  }, [lastMsgId]);

  useEffect(() => {
    openRef.current = open;
  }, [open]);

  useEffect(() => {
    onBillingChangeRef.current = onBillingChange;
  }, [onBillingChange]);

  useEffect(() => {
    const onOpenSupport = () => {
      setOpen(true);
      setUnreadCount(0);
    };
    window.addEventListener("cloudnotes_open_support", onOpenSupport);
    return () => window.removeEventListener("cloudnotes_open_support", onOpenSupport);
  }, []);

  const accessToken = session?.access_token || "";
  useEffect(() => {
    if (!accessToken) return;
    fetch(`${API}/chat/wake`, {
      headers: { Authorization: `Bearer ${accessToken}` },
    }).catch(() => {});
  }, [accessToken]);

  const loadContext = useCallback(async () => {
    if (!accessToken) {
      setChatContext(null);
      return;
    }
    try {
      const res = await fetch(`${API}/chat/context`, {
        headers: { Authorization: `Bearer ${accessToken}` },
      });
      if (res.ok) {
        const data = await res.json();
        setChatContext(data);
      }
    } catch {
      // Ignore silent background context refresh errors
    }
  }, [accessToken]);

  useEffect(() => {
    if (!open || !accessToken) return;
    let cancelled = false;
    fetch(`${API}/chat/wake`, {
      headers: { Authorization: `Bearer ${accessToken}` },
    }).catch(() => {});
    (async () => {
      await Promise.resolve();
      if (!cancelled) {
        await loadContext();
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, accessToken, loadContext]);

  const storageKey = session?.user?.id ? `cloudnotes_active_ticket_${session.user.id}` : null;

  const persistTicketId = useCallback((tid) => {
    setTicketId(tid);
    if (!storageKey) return;
    if (tid) {
      localStorage.setItem(storageKey, String(tid));
      localStorage.removeItem("cloudnotes_fresh_chat_on_login");
    } else {
      localStorage.removeItem(storageKey);
    }
  }, [storageKey]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [messages, open]);

  // Restore active ticket and history on login or refresh (key prop handles reset on logout/user switch)
  useEffect(() => {
    if (!session) return;

    const uid = session.user?.id;
    if (!uid || restoredForUserRef.current === uid) return;
    restoredForUserRef.current = uid;

    if (localStorage.getItem("cloudnotes_fresh_chat_on_login") === "1") {
      localStorage.removeItem(`cloudnotes_active_ticket_${uid}`);
      Promise.resolve().then(() => {
        setTicketId(null);
        setMessages([GREETING]);
        setLastMsgId(0);
        setUnreadCount(0);
      });
      return;
    }

    let cancelled = false;
    async function restoreConversation() {
      setRestoring(true);
      try {
        let tid = null;
        const saved = localStorage.getItem(`cloudnotes_active_ticket_${uid}`);
        if (saved && !Number.isNaN(Number(saved))) {
          tid = Number(saved);
        } else {
          try {
            const activeRes = await fetch(`${API}/chat/active`, {
              headers: { Authorization: `Bearer ${session.access_token}` },
            });
            if (activeRes.ok) {
              const activeData = await activeRes.json();
              if (activeData?.ticket_id) {
                tid = activeData.ticket_id;
              }
            }
          } catch {
            // ignore
          }
        }

        if (!tid || cancelled) return;

        try {
          const pollRes = await fetch(`${API}/chat/poll?ticket_id=${tid}&after_id=0`, {
            headers: { Authorization: `Bearer ${session.access_token}` },
          });
          if (!pollRes.ok) {
            if (pollRes.status === 404 || pollRes.status === 403) {
              localStorage.removeItem(`cloudnotes_active_ticket_${uid}`);
            }
            return;
          }
          const data = await pollRes.json();
          if (cancelled) return;

          persistTicketId(tid);
          const loaded = [GREETING];
          let maxId = 0;
          const statusBadge = STATUS_LABEL[data.status];
          const msgs = data.messages || [];
          msgs.forEach((m, idx) => {
            if (m.id > maxId) maxId = m.id;
            const isLast = idx === msgs.length - 1;
            if (m.sender === "customer") {
              loaded.push({ id: m.id, from: "you", text: m.content });
            } else if (m.sender === "agent") {
              loaded.push({
                id: m.id,
                from: "agent",
                agentName: data.agent_name || "Support Team",
                text: m.content,
              });
            } else if (m.sender === "system") {
              loaded.push({ id: m.id, from: "system", text: m.content });
            } else {
              if (!m.content?.trim()) return;   // purane khali AI messages na dikhao
              loaded.push({
                id: m.id,
                from: "bot",
                text: m.content,
                badge: isLast ? statusBadge : undefined,
              });
            }
          });
          setMessages(loaded);
          setLastMsgId(maxId);
        } catch {
          // ignore network restore failure
        }
      } finally {
        if (!cancelled) setRestoring(false);
      }
    }

    restoreConversation();
    return () => {
      cancelled = true;
    };
  }, [session, persistTicketId]);

  // Visibility-aware polling with exponential backoff for live agent / approval / system updates
  useEffect(() => {
    if (!ticketId || !session) return;

    let isMounted = true;
    let timeoutId = null;
    let idleStreak = 0;

    const scheduleNext = (delayMs) => {
      if (!isMounted || document.visibilityState === "hidden") return;
      clearTimeout(timeoutId);
      timeoutId = setTimeout(pollAgentMessages, delayMs);
    };

    const pollAgentMessages = async () => {
      if (!isMounted || document.visibilityState === "hidden") return;
      let nextDelay = 2500;
      try {
        if (sendingRef.current) {
          scheduleNext(2500);
          return;
        }
        const knownLastId = lastMsgIdRef.current;
        const res = await fetch(`${API}/chat/poll?ticket_id=${ticketId}&after_id=${knownLastId}`, {
          headers: { Authorization: `Bearer ${session.access_token}` },
        });
        if (!res.ok) {
          idleStreak = Math.min(idleStreak + 1, 4);
          nextDelay = Math.min(2500 * Math.pow(1.6, idleStreak), 15000);
          scheduleNext(nextDelay);
          return;
        }
        const data = await res.json();
        if (sendingRef.current) {
          scheduleNext(2500);
          return;
        }
        if (!isMounted || !data.messages || data.messages.length === 0) {
          idleStreak = Math.min(idleStreak + 1, 4);
          const base = openRef.current ? 2500 : 4000;
          nextDelay = Math.min(Math.round(base * Math.pow(1.4, idleStreak)), 15000);
          scheduleNext(nextDelay);
          return;
        }

        idleStreak = 0;
        let maxId = knownLastId;
        const newItems = [];

        for (const m of data.messages) {
          if (m.id > maxId) maxId = m.id;
          if (m.sender === "customer") {
            newItems.push({ id: m.id, from: "you", text: m.content });
          } else if (m.sender === "agent") {
            newItems.push({
              id: m.id,
              from: "agent",
              agentName: data.agent_name || "Support Team",
              text: m.content,
            });
          } else if (m.sender === "system" || m.sender === "ai") {
            newItems.push({
              id: m.id,
              from: m.sender === "system" ? "system" : "bot",
              text: m.content,
              badge: m.sender === "ai" ? STATUS_LABEL[data.status] : undefined,
            });
          }
        }

        if (maxId > knownLastId) {
          lastMsgIdRef.current = maxId;
          setLastMsgId(maxId);
        }

        if (newItems.length > 0) {
          setMessages((prev) => {
            const existingIds = new Set(prev.map((p) => p.id).filter(Boolean));
            const updated = [...prev];
            const toAppend = [];

            for (const item of newItems) {
              if (existingIds.has(item.id)) continue;

              const matchIdx = updated.findIndex(
                (p) => !p.id && p.from === item.from && p.text.trim() === item.text.trim()
              );

              if (matchIdx !== -1) {
                updated[matchIdx] = { ...updated[matchIdx], id: item.id };
                existingIds.add(item.id);
              } else {
                toAppend.push(item);
                existingIds.add(item.id);
              }
            }

            if (!openRef.current && toAppend.some((x) => x.from !== "you")) {
              setUnreadCount((c) => c + toAppend.filter((x) => x.from !== "you").length);
            }

            return toAppend.length > 0 ? [...updated, ...toAppend] : updated;
          });
          if (data.status === "resolved_by_ai") {
            onBillingChangeRef.current?.();
          }
        }
      } catch {
        idleStreak = Math.min(idleStreak + 1, 4);
        nextDelay = Math.min(2500 * Math.pow(1.6, idleStreak), 15000);
      }
      scheduleNext(nextDelay);
    };

    const handleVisibility = () => {
      if (document.visibilityState === "visible") {
        idleStreak = 0;
        clearTimeout(timeoutId);
        pollAgentMessages();
      } else {
        clearTimeout(timeoutId);
      }
    };

    document.addEventListener("visibilitychange", handleVisibility);
    if (document.visibilityState !== "hidden") {
      scheduleNext(2500);
    }
    return () => {
      isMounted = false;
      clearTimeout(timeoutId);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [ticketId, session, open]);


  async function send(e, overrideText, retryRequestId = null) {
    if (e && e.preventDefault) e.preventDefault();
    const t = (overrideText || text).trim();
    // State updates asynchronously, so guard against double-click / double-Enter with a ref
    if (!t || sendingRef.current || !session) return;
    sendingRef.current = true;
    setErrorRetry(null);

    if (!overrideText) setText("");
    setSending(true);

    const localId = retryRequestId || crypto.randomUUID();
    const nowIso = new Date().toISOString();
    const patchBot = (fn) =>
      setMessages((m) => m.map((x) => (x.localId === localId ? { ...fn(x), localId } : x)));

    // Append user message and pending bot placeholder bubble
    setMessages((m) => {
      const base = retryRequestId ? m.filter((x) => x.localId !== localId) : m;
      return [
        ...base,
        ...(retryRequestId ? [] : [{ from: "you", text: t, createdAt: nowIso }]),
        { from: "bot", text: "", pending: true, note: "Checking account…", localId, createdAt: nowIso },
      ];
    });

    const slowTimer = setTimeout(() => {
      patchBot((msg) =>
        msg.pending && !msg.text
          ? { ...msg, note: "Waking up server — please wait a moment…" }
          : msg
      );
    }, 4000);

    try {
      const { res, err } = await fetchChatWithColdStartRetry({
        fetcher: () =>
          fetch(`${API}/chat/message`, {
            method: "POST",
            headers: { "Content-Type": "application/json", Authorization: `Bearer ${session.access_token}` },
            body: JSON.stringify({ message: t, ticket_id: ticketId, request_id: localId }),
          }),
        onWakingUp: () => {
          patchBot((msg) =>
            msg.pending && !msg.text
              ? { ...msg, note: "Support server is waking up — retrying automatically…" }
              : msg
          );
        },
      });

      if (err || !res) {
        throw err || new Error("Network failure");
      }

      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        const msg = res.status === 401
          ? "Your session expired. Please log in again."
          : formatApiError(data, "Something went wrong. Please try again.");
        setErrorRetry({ message: t, requestId: localId, error: msg });
        patchBot(() => ({ from: "bot", text: msg, createdAt: new Date().toISOString() }));
      } else {
        await readStream(res, (ev) => {
          if (ev.type === "ticket") persistTicketId(ev.ticket_id);
          else if (ev.type === "status") patchBot((msg) => ({ ...msg, note: ev.text }));
          else if (ev.type === "token") patchBot((msg) => ({ ...msg, note: null, text: msg.text + ev.text }));
          else if (ev.type === "card") patchBot((msg) => ({ ...msg, card: ev.card }));
          else if (ev.type === "done") {
            setMessages((m) =>
              m.flatMap((x) => {
                if (x.localId !== localId) return [x];
                if (!x.text) {
                  // AI stayed silent because a live agent is handling this chat;
                  // confirm honestly that the message was delivered to the agent.
                  return [{ from: "system", text: "Message sent to our agent." }];
                }
                return [{
                  ...x,
                  id: ev.message_id || x.id,
                  pending: false,
                  note: null,
                  badge: STATUS_LABEL[ev.ticket_status],
                }];
              })
            );
            if (ev.message_id) {
              setLastMsgId((prev) => Math.max(prev, ev.message_id));
            }
            if (ev.ticket_status === "resolved_by_ai") {
              onBillingChangeRef.current?.();
              loadContext();
            }
          }
        });
        // Stream ended without a "done" event (connection dropped): report honestly
        patchBot((msg) =>
          msg.pending
            ? { ...msg, pending: false, note: null,
                text: msg.text || "I couldn't finish answering. Your message is saved, please try again in a moment." }
            : msg);
      }
    } catch {
      setErrorRetry({ message: t, requestId: localId, error: "Could not reach support. Check your connection and try again." });
      patchBot(() => ({ from: "bot", text: "Could not reach support. Check your connection and try again.", createdAt: new Date().toISOString() }));
    } finally {
      clearTimeout(slowTimer);
    }
    sendingRef.current = false;
    setSending(false);
  }

  async function handleCardAction(action) {
    if (!session?.access_token || actionBusy) return;
    setActionBusy(true);
    try {
      const { res, err } = await fetchChatWithColdStartRetry({
        fetcher: () =>
          fetch(`${API}/chat/confirm-action`, {
            method: "POST",
            headers: { "Content-Type": "application/json", Authorization: `Bearer ${session.access_token}` },
            body: JSON.stringify({ ticket_id: ticketId, action }),
          }),
      });
      if (err || !res) {
        throw err || new Error("Network failure");
      }
      const data = await res.json();
      if (!res.ok) {
        setMessages((m) => [
          ...m,
          { from: "bot", text: data?.detail || "Action could not be completed right now.", createdAt: new Date().toISOString() },
        ]);
      } else {
        if (data.ticket_id) persistTicketId(data.ticket_id);
        setMessages((m) => [
          ...m,
          {
            from: "bot",
            text: data.reply,
            badge: STATUS_LABEL[data.ticket_status],
            card: data.card || null,
            createdAt: new Date().toISOString(),
          },
        ]);
        onBillingChangeRef.current?.();
        loadContext();
      }
    } catch {
      setMessages((m) => [
        ...m,
        { from: "bot", text: "Connection interrupted while verifying action. Please retry.", createdAt: new Date().toISOString() },
      ]);
    } finally {
      setActionBusy(false);
    }
  }

  const samplePrompts = [
    "I think I was charged twice this month",
    "I want to cancel my subscription",
    "Can I get a refund for my payment?",
    "I want to speak to a person",
  ];

  return (
    <div className="fixed bottom-3 left-3 right-3 sm:left-auto sm:bottom-5 sm:right-5 z-40 flex flex-col items-end pointer-events-none">
      {open && (
        <div
          role="dialog"
          aria-label="Support chat"
          className="pointer-events-auto mb-3 flex h-[min(36rem,calc(100vh-5.5rem))] w-full sm:w-[26rem] max-w-[26rem] flex-col overflow-hidden rounded-2xl border border-[#E2E8F0] bg-white shadow-2xl transition-all text-[#0F172A]"
        >
          {/* Branded Header */}
          <div className="bg-[#0F172A] px-4 py-3.5 text-white flex items-center justify-between gap-2">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 rounded-full bg-[#38BDF8] ring-2 ring-[#38BDF8]/30 shrink-0" />
                <p className="text-sm font-semibold tracking-tight truncate">CloudNotes Support</p>
                {ticketId && (
                  <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-white/10 text-[#38BDF8] border border-white/10">
                    #{ticketId}
                  </span>
                )}
              </div>
              <p className="text-[11px] text-slate-300 mt-0.5 truncate">
                {session ? "AI assistant & live billing specialists" : "Sign in for account-aware support"}
              </p>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              {session && (
                <button
                  type="button"
                  onClick={() => handleCardAction("request_human")}
                  disabled={actionBusy}
                  title="Transfer to a live human specialist"
                  className="text-[11px] px-2 py-1 rounded-lg bg-[#635BFF] hover:bg-[#5248F5] text-white font-medium transition cursor-pointer disabled:opacity-60 inline-flex items-center gap-1"
                >
                  {actionBusy && <Spinner size="xs" className="text-white" />}
                  <span>{actionBusy ? "Wait…" : "Human"}</span>
                </button>
              )}
              {ticketId && (
                <button
                  type="button"
                  onClick={() => {
                    persistTicketId(null);
                    localStorage.setItem("cloudnotes_fresh_chat_on_login", "1");
                    setMessages([GREETING]);
                    setLastMsgId(0);
                    setErrorRetry(null);
                  }}
                  title="Start a new support conversation"
                  className="text-[11px] px-2 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-white font-medium transition cursor-pointer"
                >
                  + New
                </button>
              )}
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="text-slate-300 hover:text-white text-sm p-1 rounded-lg hover:bg-white/10 transition cursor-pointer"
                aria-label="Close"
              >
                <svg className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                </svg>
              </button>
            </div>
          </div>

          {/* Authenticated Account Context Strip */}
          {session && chatContext?.subscription && (
            <div className="px-4 py-2 bg-white border-b border-[#E2E8F0] flex items-center justify-between gap-2 text-[11px]">
              <div className="min-w-0 flex items-center gap-2">
                <span className="font-semibold text-[#0F172A] truncate">
                  {chatContext.subscription.plan}
                </span>
                <span
                  className={`px-2 py-0.5 rounded-full font-semibold text-[10px] border ${
                    chatContext.subscription.past_due
                      ? "bg-rose-50 text-rose-700 border-rose-200"
                      : chatContext.subscription.cancel_at_period_end
                      ? "bg-amber-50 text-amber-800 border-amber-200"
                      : chatContext.subscription.subscribed
                      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                      : "bg-slate-100 text-[#64748B] border-[#E2E8F0]"
                  }`}
                >
                  {chatContext.subscription.past_due
                    ? "Past Due"
                    : chatContext.subscription.cancel_at_period_end
                    ? "Scheduled Cancel"
                    : chatContext.subscription.subscribed
                    ? "Active"
                    : "Free"}
                </span>
              </div>
              {chatContext.subscription.payment_recovery_url ? (
                <a
                  href={chatContext.subscription.payment_recovery_url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-[10px] font-semibold px-2.5 py-1 rounded-lg bg-rose-600 text-white hover:bg-rose-700 transition shrink-0"
                >
                  Update Payment
                </a>
              ) : chatContext.subscription.current_period_end ? (
                <span className="text-[10px] text-[#64748B] font-mono shrink-0">
                  {chatContext.subscription.cancel_at_period_end ? "Ends" : "Renews"}{" "}
                  {new Date(chatContext.subscription.current_period_end * 1000).toLocaleDateString([], {
                    month: "short",
                    day: "numeric",
                  })}
                </span>
              ) : null}
            </div>
          )}

          {/* Conversation Body */}
          <div className="flex-1 space-y-3 overflow-y-auto px-4 py-4 bg-[#F8FAFC]" aria-live="polite">
            {restoring && (
              <LoadingNotice inline message="Restoring your support chat — please wait a moment…" />
            )}
            {messages.map((m, i) => {
              if (m.from === "system") {
                return (
                  <div key={i} className="text-center my-2">
                    <span className="text-[11px] px-3 py-1 rounded-full bg-white border border-[#E2E8F0] text-[#64748B] font-medium inline-block">
                      {m.text}
                    </span>
                  </div>
                );
              }

              const isUser = m.from === "you";
              const isAgent = m.from === "agent";
              const timestamp = m.createdAt
                ? new Date(m.createdAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
                : null;

              return (
                <div key={i} className={`flex flex-col ${isUser ? "items-end" : "items-start"}`}>
                  {!isUser && (
                    <div className="flex items-center gap-1.5 mb-1 ml-1">
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${
                          isAgent ? "bg-emerald-500" : "bg-[#38BDF8]"
                        }`}
                      />
                      <span
                        className={`text-[10px] font-semibold ${
                          isAgent ? "text-emerald-700" : "text-[#64748B]"
                        }`}
                      >
                        {isAgent ? m.agentName || "Live Support Agent" : "CloudNotes Assistant"}
                      </span>
                      {timestamp && <span className="text-[10px] text-[#64748B] font-mono">{timestamp}</span>}
                    </div>
                  )}

                  <div
                    className={`max-w-[85%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed whitespace-pre-wrap ${
                      isUser
                        ? "bg-[#635BFF] text-white shadow-xs rounded-br-sm"
                        : isAgent
                        ? "bg-emerald-50 border border-emerald-200 text-[#0F172A] rounded-bl-sm"
                        : "bg-white text-[#0F172A] border border-[#E2E8F0] shadow-[0_1px_2px_rgba(15,23,42,0.03)] rounded-bl-sm"
                    }`}
                  >
                    {m.text ||
                      (m.pending && (
                        <span className="inline-flex items-center gap-1.5 text-[#64748B]">
                          <span className="flex gap-1">
                            <span className="h-1.5 w-1.5 rounded-full bg-[#635BFF] animate-bounce" />
                            <span className="h-1.5 w-1.5 rounded-full bg-[#635BFF] animate-bounce [animation-delay:150ms]" />
                            <span className="h-1.5 w-1.5 rounded-full bg-[#38BDF8] animate-bounce [animation-delay:300ms]" />
                          </span>
                          <span className="italic">{m.note || "Checking account…"}</span>
                        </span>
                      ))}
                  </div>

                  {/* Interactive Structured Card */}
                  {m.card && (
                    <div className="mt-2 w-full max-w-[92%] rounded-2xl border border-[#E2E8F0] bg-white p-3.5 shadow-xs space-y-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-[#0F172A]">{m.card.title}</span>
                        {m.card.ticket_id && (
                          <span className="text-[10px] font-mono text-[#635BFF] bg-indigo-50 px-2 py-0.5 rounded-full">
                            #{m.card.ticket_id}
                          </span>
                        )}
                      </div>

                      {m.card.kind === "reactivation_confirm" && (
                        <>
                          <div className="text-[11px] text-[#64748B] space-y-1 bg-[#F8FAFC] p-2.5 rounded-xl border border-[#E2E8F0]">
                            <p>Plan: <strong className="text-[#0F172A]">{m.card.plan} ({m.card.price})</strong></p>
                            {m.card.period_end_ts && (
                              <p>
                                Scheduled cancel date:{" "}
                                <strong className="text-amber-700">
                                  {new Date(m.card.period_end_ts * 1000).toLocaleDateString()}
                                </strong>
                              </p>
                            )}
                          </div>
                          <div className="flex gap-2">
                            <button
                              type="button"
                              disabled={actionBusy}
                              onClick={() => handleCardAction("reactivate_subscription")}
                              className="flex-1 py-1.5 px-2.5 rounded-xl bg-[#635BFF] hover:bg-[#5248F5] text-white text-[11px] font-semibold transition cursor-pointer disabled:opacity-60 inline-flex items-center justify-center gap-1.5"
                            >
                              {actionBusy && <Spinner size="xs" className="text-white" />}
                              <span>{actionBusy ? "Please wait…" : "Confirm Keep Active"}</span>
                            </button>
                            <button
                              type="button"
                              disabled={actionBusy}
                              onClick={() => handleCardAction("decline_reactivation")}
                              className="py-1.5 px-2.5 rounded-xl bg-[#F8FAFC] hover:bg-slate-100 border border-[#E2E8F0] text-[#64748B] text-[11px] font-semibold transition cursor-pointer disabled:opacity-50"
                            >
                              Leave Cancelled
                            </button>
                          </div>
                        </>
                      )}

                      {m.card.kind === "subscription_status" && (
                        <div className="text-[11px] text-[#64748B] space-y-1 bg-emerald-50/60 p-2.5 rounded-xl border border-emerald-200">
                          <p>Plan: <strong className="text-[#0F172A]">{m.card.plan} ({m.card.price})</strong></p>
                          <p>
                            Verified Status:{" "}
                            <strong className="text-emerald-700 uppercase font-mono">
                              {m.card.cancel_at_period_end ? "Scheduled to Cancel" : (m.card.stripe_status || "Active")}
                            </strong>
                          </p>
                          {m.card.period_end_ts && (
                            <p>
                              {m.card.cancel_at_period_end ? "Access until:" : "Next billing cycle:"}{" "}
                              <strong className="text-[#0F172A]">
                                {new Date(m.card.period_end_ts * 1000).toLocaleDateString()}
                              </strong>
                            </p>
                          )}
                        </div>
                      )}

                      {m.card.kind === "refund_status" && (
                        <div className="text-[11px] text-[#64748B] bg-emerald-50/60 p-2.5 rounded-xl border border-emerald-200 flex items-center justify-between">
                          <span>Refunded Amount</span>
                          <strong className="text-emerald-700 font-mono">{m.card.amount}</strong>
                        </div>
                      )}

                      {m.card.kind === "handoff_status" && (
                        <p className="text-[11px] text-[#64748B] leading-relaxed">{m.card.detail}</p>
                      )}
                    </div>
                  )}

                  {isUser && timestamp && (
                    <span className="text-[10px] text-[#64748B] font-mono mt-1 mr-1">{timestamp}</span>
                  )}

                  {m.pending && m.text && m.note && (
                    <span className="mt-1 text-[11px] italic text-[#64748B] ml-1">{m.note}</span>
                  )}
                  {m.badge && (
                    <span className="mt-1.5 inline-flex items-center gap-1 rounded-full border border-indigo-200 px-2.5 py-0.5 text-[10px] font-semibold text-[#635BFF] bg-indigo-50">
                      {m.badge}
                    </span>
                  )}
                </div>
              );
            })}

            {/* Smart Welcome Category Chips */}
            {messages.length <= 1 && (
              <div className="pt-1 space-y-2">
                <p className="text-[10px] font-semibold uppercase tracking-wider text-[#64748B] px-1">
                  Quick Support Topics
                </p>
                <div className="grid grid-cols-2 gap-1.5">
                  {QUICK_CATEGORIES.map((cat) => (
                    <button
                      type="button"
                      key={cat.id}
                      onClick={() => {
                        if (!session) return;
                        if (cat.action && ticketId) {
                          handleCardAction(cat.action);
                        } else {
                          send(null, cat.prompt);
                        }
                      }}
                      disabled={!session || sending}
                      className="text-left px-3 py-2 rounded-xl bg-white border border-[#E2E8F0] hover:border-[#635BFF] hover:text-[#635BFF] text-[11px] font-medium text-[#0F172A] transition cursor-pointer disabled:opacity-60"
                    >
                      {cat.label}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div ref={endRef} />
          </div>

          {/* Error & Retry Bar (Reuses exact request_id for idempotency) */}
          {errorRetry && (
            <div className="px-3.5 py-2 bg-rose-50 border-t border-rose-200 flex items-center justify-between gap-2 text-[11px] text-rose-800">
              <span className="truncate">{errorRetry.error}</span>
              <button
                type="button"
                onClick={() => send(null, errorRetry.message, errorRetry.requestId)}
                className="px-2.5 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white font-semibold shrink-0 cursor-pointer"
              >
                Retry
              </button>
            </div>
          )}

          {/* Quick Prompt Suggestions */}
          {messages.length > 1 && messages.length <= 2 && session && (
            <div className="px-3 py-2 border-t border-[#E2E8F0] bg-white flex items-center gap-1.5 overflow-x-auto text-[11px]">
              {samplePrompts.map((p, idx) => (
                <button
                  type="button"
                  key={idx}
                  onClick={() => send(null, p)}
                  className="px-2.5 py-1 bg-[#F8FAFC] border border-[#E2E8F0] rounded-full text-[#64748B] hover:text-[#635BFF] hover:border-[#635BFF] whitespace-nowrap transition cursor-pointer"
                >
                  {p}
                </button>
              ))}
            </div>
          )}

          {/* Input Composer */}
          <form onSubmit={send} className="flex gap-2 border-t border-[#E2E8F0] p-3 bg-white">
            <input
              value={text}
              onChange={(e) => setText(e.target.value)}
              disabled={!session || sending}
              aria-label="Message"
              placeholder={session ? "Ask in English, Hindi, or Hinglish…" : "Sign in to chat with support"}
              maxLength={2000}
              className="min-w-0 flex-1 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2 text-xs text-[#0F172A] placeholder-[#64748B] focus:outline-none focus:border-[#635BFF] focus:bg-white disabled:opacity-60 transition"
            />
            <button
              type="submit"
              disabled={!session || sending || !text.trim()}
              className="rounded-xl bg-[#635BFF] px-4 py-2 text-xs font-semibold text-white hover:bg-[#5248F5] disabled:opacity-50 transition shadow-xs cursor-pointer inline-flex items-center gap-1.5"
            >
              {sending && <Spinner size="xs" className="text-white" />}
              <span>{sending ? "Please wait…" : "Send"}</span>
            </button>
          </form>
        </div>
      )}

      <button
        type="button"
        onClick={() => {
          setOpen((o) => {
            const next = !o;
            if (next) setUnreadCount(0);
            return next;
          });
        }}
        aria-expanded={open}
        className="pointer-events-auto ml-auto relative flex items-center gap-2 rounded-full bg-[#635BFF] hover:bg-[#5248F5] px-3.5 py-2 sm:px-5 sm:py-3 text-xs font-semibold text-white shadow-lg shadow-[#635BFF]/25 transition-all hover:scale-[1.03] active:scale-[0.98] cursor-pointer"
      >
        <span className="h-2.5 w-2.5 rounded-full bg-[#38BDF8] ring-2 ring-white/30" />
        <span>{open ? "Close Support" : "Support Chat"}</span>
        {!open && unreadCount > 0 && (
          <span className="absolute -top-1.5 -right-1.5 bg-rose-500 text-white font-bold text-[10px] h-5 min-w-5 px-1.5 rounded-full flex items-center justify-center border-2 border-[#F8FAFC] shadow">
            {unreadCount}
          </span>
        )}
      </button>
    </div>
  );
}