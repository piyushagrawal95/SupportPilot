import { useState, useEffect, useRef } from "react";

const API = import.meta.env.VITE_API_URL;

const GREETING = { from: "bot", text: "Hi, I can help with billing questions. What do you need?" };

// Backend ke ticket status -> customer ko dikhne wala label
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
    buf = parts.pop();                       // aakhri adhura hissa agle round ke liye
    for (const part of parts) {
      const line = part.split("\n").find((l) => l.startsWith("data: "));
      if (!line) continue;
      try { onEvent(JSON.parse(line.slice(6))); } catch { /* kharab event ignore */ }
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
  const endRef = useRef(null);
  const sendingRef = useRef(false);
  const restoredForUserRef = useRef(null);
  const onBillingChangeRef = useRef(onBillingChange);

  useEffect(() => {
    onBillingChangeRef.current = onBillingChange;
  }, [onBillingChange]);

  const storageKey = session?.user?.id ? `cloudnotes_active_ticket_${session.user.id}` : null;

  const persistTicketId = (tid) => {
    setTicketId(tid);
    if (!storageKey) return;
    if (tid) {
      localStorage.setItem(storageKey, String(tid));
      localStorage.removeItem("cloudnotes_fresh_chat_on_login");
    } else {
      localStorage.removeItem(storageKey);
    }
  };

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [messages, open]);

  // Reset unread count when chat is opened
  useEffect(() => {
    if (open) {
      setUnreadCount(0);
    }
  }, [open]);

  // Logout ho jaye to chat saaf; login / refresh par active ticket & history restore karo
  // (jab tak user ne sign-out karke dubara sign-in na kiya ho)
  useEffect(() => {
    if (!session) {
      restoredForUserRef.current = null;
      setOpen(false);
      setTicketId(null);
      setMessages([GREETING]);
      setLastMsgId(0);
      setUnreadCount(0);
      return;
    }

    const uid = session.user?.id;
    if (!uid || restoredForUserRef.current === uid) return;
    restoredForUserRef.current = uid;

    if (localStorage.getItem("cloudnotes_fresh_chat_on_login") === "1") {
      localStorage.removeItem(`cloudnotes_active_ticket_${uid}`);
      setTicketId(null);
      setMessages([GREETING]);
      setLastMsgId(0);
      setUnreadCount(0);
      return;
    }

    let cancelled = false;
    async function restoreConversation() {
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
    }

    restoreConversation();
    return () => {
      cancelled = true;
    };
  }, [session]);

  // Polling for live human agent / approval / system updates
  useEffect(() => {
    if (!ticketId || !session) return;

    let isMounted = true;
    const pollAgentMessages = async () => {
      try {
        if (sendingRef.current) return;
        const res = await fetch(`${API}/chat/poll?ticket_id=${ticketId}&after_id=${lastMsgId}`, {
          headers: { Authorization: `Bearer ${session.access_token}` },
        });
        if (!res.ok) return;
        const data = await res.json();
        if (sendingRef.current) return;
        if (!isMounted || !data.messages || data.messages.length === 0) return;

        let maxId = lastMsgId;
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

        if (maxId > lastMsgId) {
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

            if (!open && toAppend.some((x) => x.from !== "you")) {
              setUnreadCount((c) => c + toAppend.filter((x) => x.from !== "you").length);
            }

            return toAppend.length > 0 ? [...updated, ...toAppend] : updated;
          });
          if (data.status === "resolved_by_ai") {
            onBillingChangeRef.current?.();
          }
        }
      } catch {
        // Silently ignore poll errors
      }
    };

    const interval = setInterval(pollAgentMessages, 2500);
    return () => {
      isMounted = false;
      clearInterval(interval);
    };
  }, [ticketId, session, open, lastMsgId]);


  async function send(e, overrideText) {
    if (e && e.preventDefault) e.preventDefault();
    const t = (overrideText || text).trim();
    // State late update hota hai, isliye double-click / double-Enter ko ref se rokte hain
    if (!t || sendingRef.current || !session) return;
    sendingRef.current = true;

    setText("");
    setSending(true);

    // Is jawab ki bubble ki apni id. Do streams ek saath chalein to bhi
    // sirf apni hi bubble badlengi (pehle "aakhri message" badalta tha -> text mix hota tha)
    const localId = crypto.randomUUID();
    const patchBot = (fn) =>
      setMessages((m) => m.map((x) => (x.localId === localId ? { ...fn(x), localId } : x)));

    // user ka message + bot ka khali "likh raha hai" message
    setMessages((m) => [
      ...m,
      { from: "you", text: t },
      { from: "bot", text: "", pending: true, note: "Sending…", localId },
    ]);

    try {
      const res = await fetch(`${API}/chat/message`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${session.access_token}` },
        body: JSON.stringify({ message: t, ticket_id: ticketId, request_id: localId }),
      });

      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        const msg = res.status === 401
          ? "Your session expired. Please log in again."
          : data.detail || "Something went wrong. Please try again.";
        patchBot(() => ({ from: "bot", text: msg }));
      } else {
        await readStream(res, (ev) => {
          if (ev.type === "ticket") persistTicketId(ev.ticket_id);
          else if (ev.type === "status") patchBot((msg) => ({ ...msg, note: ev.text }));
          else if (ev.type === "token") patchBot((msg) => ({ ...msg, note: null, text: msg.text + ev.text }));
          else if (ev.type === "done") {
            setMessages((m) =>
              m.flatMap((x) => {
                if (x.localId !== localId) return [x];
                if (!x.text) {
                  // AI chup hai kyunki live agent chat sambhal raha hai.
                  // Khali bubble ki jagah sach batao: message agent tak pahunch gaya.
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
            }
          }
        });
        // Stream bina "done" ke khatam hua (network gaya): jhooth nahi, sach bolo
        patchBot((msg) =>
          msg.pending
            ? { ...msg, pending: false, note: null,
                text: msg.text || "I couldn't finish answering. Your message is saved, please try again in a moment." }
            : msg);
      }
    } catch {
      patchBot(() => ({ from: "bot", text: "Could not reach support. Check your connection and try again." }));
    }
    sendingRef.current = false;
    setSending(false);
  }

  const samplePrompts = [
    "I think I was charged twice this month",
    "I want to cancel my subscription",
    "Can I get a refund for my payment?",
    "I want to speak to a person",
  ];

  return (
    <div className="fixed bottom-5 right-5 z-50">
      {open && (
        <div
          role="dialog"
          aria-label="Support chat"
          className="mb-3 flex h-[34rem] w-[min(25rem,calc(100vw-2rem))] flex-col overflow-hidden rounded-2xl border border-[#E2E8F0] bg-white shadow-2xl transition-all text-[#0F172A]"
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
                {session ? "AI assistant & live billing specialists" : "Sign in to chat about your account"}
              </p>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              {ticketId && (
                <button
                  type="button"
                  onClick={() => {
                    persistTicketId(null);
                    localStorage.setItem("cloudnotes_fresh_chat_on_login", "1");
                    setMessages([GREETING]);
                    setLastMsgId(0);
                  }}
                  title="Start a new support conversation"
                  className="text-[11px] px-2.5 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-white font-medium transition cursor-pointer"
                >
                  + New Chat
                </button>
              )}
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="text-slate-300 hover:text-white text-sm p-1.5 rounded-lg hover:bg-white/10 transition cursor-pointer"
                aria-label="Close"
              >
                <svg className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                </svg>
              </button>
            </div>
          </div>

          {/* Conversation Body */}
          <div className="flex-1 space-y-3 overflow-y-auto px-4 py-4 bg-[#F8FAFC]" aria-live="polite">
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
            <div ref={endRef} />
          </div>

          {/* Quick Prompt Suggestions */}
          {messages.length <= 2 && session && (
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
              placeholder={session ? "Ask about billing, plans, or refunds…" : "Sign in to chat with support"}
              maxLength={2000}
              className="min-w-0 flex-1 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2 text-xs text-[#0F172A] placeholder-[#64748B] focus:outline-none focus:border-[#635BFF] focus:bg-white disabled:opacity-60 transition"
            />
            <button
              type="submit"
              disabled={!session || sending || !text.trim()}
              className="rounded-xl bg-[#635BFF] px-4 py-2 text-xs font-semibold text-white hover:bg-[#5248F5] disabled:opacity-50 transition shadow-xs cursor-pointer"
            >
              {sending ? "Sending…" : "Send"}
            </button>
          </form>
        </div>
      )}

      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="ml-auto relative flex items-center gap-2.5 rounded-full bg-[#635BFF] hover:bg-[#5248F5] px-5 py-3 text-xs font-semibold text-white shadow-lg shadow-[#635BFF]/25 transition-all hover:scale-[1.03] active:scale-[0.98] cursor-pointer"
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