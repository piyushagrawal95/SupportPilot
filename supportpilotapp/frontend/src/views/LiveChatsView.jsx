import React, { useState, useEffect, useRef } from "react";
import {
  Headphones,
  Radio,
  Clock,
  User,
  Send,
  CheckCircle,
  AlertCircle,
  XCircle,
  MessageSquare,
  Sparkles,
  Volume2,
} from "lucide-react";
import { api } from "../api";
import { useAuth } from "../context/AuthContext";
import { Spinner, LoadingState } from "../components/ui";

function formatWaitDuration(totalSeconds) {
  const sec = Math.max(0, Number(totalSeconds) || 0);
  if (sec < 60) return `${sec}s`;
  const mins = Math.floor(sec / 60);
  if (mins < 60) return `${mins}m ${sec % 60}s`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ${mins % 60}m`;
  const days = Math.floor(hours / 24);
  return `${days}d ${hours % 24}h`;
}

export default function LiveChatsView({
  liveQueue = [],
  myChats: parentMyChats,
  unreadChatIds = [],
  requestedChatId = null,
  onClearRequestedChat,
  onActiveChatChange,
  onMarkChatRead,
  onRefreshLive,
  onAcceptHandoff,
  onSelectTicket,
}) {
  const { user } = useAuth();
  const canSeeAllActive = user?.role === "admin" || user?.role === "viewer";
  const [activeChatTicket, setActiveChatTicket] = useState(null);
  const [localMyChats, setLocalMyChats] = useState([]);
  const [allActiveChats, setAllActiveChats] = useState([]);
  const myChats = parentMyChats !== undefined ? parentMyChats : localMyChats;
  const [messages, setMessages] = useState([]);
  const [messagesLoading, setMessagesLoading] = useState(false);
  const [replyText, setReplyText] = useState("");
  const [sending, setSending] = useState(false);
  const [acceptingId, setAcceptingId] = useState(null);
  const [closingBusy, setClosingBusy] = useState(false);
  const [releasingBusy, setReleasingBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState(null);
  const messagesEndRef = useRef(null);

  // Restore this agent's open live chats after refresh or tab switch
  const loadMyChats = async () => {
    if (parentMyChats !== undefined && onRefreshLive) {
      await onRefreshLive();
      return [];
    }
    try {
      const chats = await api.getMyLiveChats();
      setLocalMyChats(chats || []);
      return chats || [];
    } catch (err) {
      console.error(err); // ignore 403 for viewer/approver roles
      return [];
    }
  };

  useEffect(() => {
    if (!canSeeAllActive) return;
    let isMounted = true;
    const loadAllActive = async () => {
      try {
        const rows = await api.getAllActiveLiveChats();
        if (isMounted) setAllActiveChats(rows || []);
      } catch (err) {
        console.error(err);
      }
    };
    loadAllActive();
    const interval = setInterval(loadAllActive, 4000);
    return () => {
      isMounted = false;
      clearInterval(interval);
    };
  }, [canSeeAllActive]);

  useEffect(() => {
    if (parentMyChats !== undefined) return;
    let isMounted = true;
    (async () => {
      const chats = await loadMyChats();
      if (isMounted && chats.length > 0) {
        setActiveChatTicket((current) => current || chats[0]);
      }
    })();
    return () => {
      isMounted = false;
    };
  }, []);

  // Sync activeChatTicket when parent myChats updates or requestedChatId is selected
  useEffect(() => {
    if (requestedChatId && myChats.length > 0) {
      const target = myChats.find((c) => c.id === requestedChatId);
      if (target) {
        setActiveChatTicket((current) => {
          if (current?.id !== target.id) setMessages([]);
          return target;
        });
        onMarkChatRead?.(target.id);
        onClearRequestedChat?.();
        return;
      }
    }
    if (!activeChatTicket && myChats.length > 0) {
      setActiveChatTicket(myChats[0]);
    } else if (activeChatTicket) {
      const refreshed = myChats.find((c) => c.id === activeChatTicket.id);
      if (refreshed && refreshed.updated_at !== activeChatTicket.updated_at) {
        setActiveChatTicket(refreshed);
      }
    }
  }, [myChats, requestedChatId]);

  useEffect(() => {
    onActiveChatChange?.(activeChatTicket?.id ?? null);
    if (activeChatTicket?.id) {
      onMarkChatRead?.(activeChatTicket.id);
    }
    return () => {
      onActiveChatChange?.(null);
    };
  }, [activeChatTicket?.id]);

  // Poll messages for active chat
  useEffect(() => {
    if (!activeChatTicket) return;

    let isMounted = true;
    setMessagesLoading(true);
    const fetchMessages = async () => {
      try {
        const res = await api.getLiveMessages(activeChatTicket.id);
        if (isMounted) {
          setMessages(res.messages || []);
        }
      } catch (err) {
        console.error(err);
      } finally {
        if (isMounted) setMessagesLoading(false);
      }
    };

    fetchMessages();
    const interval = setInterval(fetchMessages, 2500);
    return () => {
      isMounted = false;
      clearInterval(interval);
    };
  }, [activeChatTicket]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const handleAccept = async (ticket) => {
    setAcceptingId(ticket.id);
    setErrorMsg(null);
    try {
      await api.acceptLiveChat(ticket.id);
      setActiveChatTicket(ticket);
      loadMyChats();
    } catch (err) {
      setErrorMsg(err.message || "Failed to accept chat.");
    } finally {
      setAcceptingId(null);
    }
  };

  const handleSendMessage = async (e) => {
    e.preventDefault();
    if (!replyText.trim() || sending || !activeChatTicket) return;
    setSending(true);
    try {
      await api.sendLiveMessage(activeChatTicket.id, replyText.trim());
      setReplyText("");
      const res = await api.getLiveMessages(activeChatTicket.id);
      setMessages(res.messages || []);
    } catch (err) {
      alert(err.message);
    } finally {
      setSending(false);
    }
  };

  const handleCloseChat = async () => {
    if (!activeChatTicket || closingBusy) return;
    setClosingBusy(true);
    try {
      await api.updateTicketStatus(activeChatTicket.id, "closed");
      setActiveChatTicket(null);
      setMessages([]);
      const rest = await loadMyChats();
      if (parentMyChats === undefined) {
        setActiveChatTicket(rest[0] || null);
      }
    } catch (err) {
      alert(err.message);
    } finally {
      setClosingBusy(false);
    }
  };

  const handleReleaseChat = async () => {
    if (!activeChatTicket || releasingBusy) return;
    setReleasingBusy(true);
    try {
      await api.releaseLiveChat(activeChatTicket.id);
      setActiveChatTicket(null);
      setMessages([]);
      const rest = await loadMyChats();
      if (parentMyChats === undefined) {
        setActiveChatTicket(rest[0] || null);
      }
    } catch (err) {
      alert(err.message);
    } finally {
      setReleasingBusy(false);
    }
  };

  const isAvailable = user?.availability === "available";

  return (
    <div className="p-4 sm:p-6 space-y-5 max-w-[1440px] mx-auto h-[calc(100vh-4.5rem)] flex flex-col text-[#111827]">
      {/* Top Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-[#111827] tracking-tight flex items-center gap-2.5">
            <span className="h-9 w-9 rounded-xl bg-indigo-50 border border-indigo-200 flex items-center justify-center text-[#635BFF]">
              <Headphones className="h-4.5 w-4.5" />
            </span>
            <span>Live Chat Operations</span>
          </h1>
          <p className="text-xs text-[#64748B] mt-1">
            Real-time customer escalations when AI hands off complex, urgent, or dispute conversations.
          </p>
        </div>

        {!isAvailable && (
          <div className="p-2.5 px-4 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-xs flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0 text-amber-600" />
            <span>
              You are marked <strong>Away</strong>. Switch status to <strong>Available</strong> in the header to accept new chats.
            </span>
          </div>
        )}
      </div>

      {errorMsg && (
        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-800 flex items-center justify-between">
          <span>{errorMsg}</span>
          <button
            type="button"
            onClick={() => setErrorMsg(null)}
            className="text-rose-600 hover:text-rose-800 font-semibold px-2 cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Main Split Console */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 flex-1 min-h-0">
        {/* Left Column (4 cols): Incoming Handoffs */}
        <div className="lg:col-span-4 bg-white border border-[#E2E8F0] rounded-2xl flex flex-col shadow-[0_1px_2px_rgba(15,23,42,0.04)] overflow-hidden">
          <div className="px-4 py-3.5 border-b border-[#E2E8F0] bg-[#F8FAFC] flex items-center justify-between">
            <div className="flex items-center gap-2">
              <span className={`h-2 w-2 rounded-full ${liveQueue.length > 0 ? "bg-rose-500 animate-pulse" : "bg-emerald-500"}`} />
              <h2 className="text-xs font-semibold text-[#111827] uppercase tracking-wider">
                Incoming Queue ({liveQueue.length})
              </h2>
            </div>
            <span className="text-[11px] font-mono text-[#64748B]">Live sync</span>
          </div>

          <div className="flex-1 overflow-y-auto p-3.5 space-y-3">
            {liveQueue.length === 0 ? (
              <div className="h-full flex flex-col items-center justify-center text-center p-6 space-y-2">
                <div className="h-11 w-11 rounded-2xl bg-[#F8FAFC] border border-[#E2E8F0] flex items-center justify-center text-emerald-600">
                  <CheckCircle className="h-5 w-5" />
                </div>
                <p className="text-sm font-semibold text-[#111827]">Queue is clear</p>
                <p className="text-xs text-[#64748B] max-w-xs leading-relaxed">
                  No customers are waiting for a live agent right now. AI handoffs appear here automatically.
                </p>
              </div>
            ) : (
              liveQueue.map((ticket) => (
                <div
                  key={ticket.id}
                  className="p-3.5 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] hover:border-[#635BFF]/50 transition space-y-2.5"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-mono font-semibold text-[#635BFF]">
                      Ticket #{ticket.id}
                    </span>
                    <span className="text-[11px] font-mono text-amber-700 bg-amber-50 border border-amber-200 px-2 py-0.5 rounded-full inline-flex items-center gap-1">
                      <Clock className="h-3 w-3" />
                      {ticket.seconds_waiting || 0}s waiting
                    </span>
                  </div>

                  <div>
                    <p className="text-xs font-semibold text-[#111827] truncate">
                      {ticket.customer_email || "Customer"}
                    </p>
                    <p className="text-[11px] text-rose-700 font-medium mt-0.5">
                      Reason: {ticket.handoff_reason || "Escalated by AI"}
                    </p>
                    {ticket.customer_query && (
                      <p className="text-xs text-[#64748B] italic mt-2 bg-white p-2.5 rounded-lg border border-[#E2E8F0] line-clamp-3">
                        "{ticket.customer_query}"
                      </p>
                    )}
                  </div>

                  <div className="flex items-center gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => handleAccept(ticket)}
                      disabled={acceptingId === ticket.id}
                      className="flex-1 py-1.5 bg-[#635BFF] hover:bg-[#5248F5] text-white rounded-xl text-xs font-semibold transition cursor-pointer disabled:opacity-60 inline-flex items-center justify-center gap-1.5"
                    >
                      {acceptingId === ticket.id && <Spinner size="xs" className="text-white" />}
                      <span>{acceptingId === ticket.id ? "Please wait…" : "Accept Live Chat"}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => onSelectTicket(ticket.id)}
                      className="px-3 py-1.5 bg-white hover:bg-slate-50 text-[#111827] rounded-xl text-xs font-semibold transition border border-[#E2E8F0] cursor-pointer"
                    >
                      Details
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Right Column (8 cols): Active Live Chat Console */}
        <div className="lg:col-span-8 bg-white border border-[#E2E8F0] rounded-2xl flex flex-col shadow-[0_1px_2px_rgba(15,23,42,0.04)] overflow-hidden">
          {activeChatTicket ? (
            <>
              {myChats.length > 1 && (
                <div className="flex gap-1.5 px-4 pt-2.5 overflow-x-auto border-b border-[#E2E8F0] bg-[#F8FAFC]">
                  {myChats.map((c) => {
                    const hasUnread = unreadChatIds.includes(c.id) && c.id !== activeChatTicket.id;
                    return (
                      <button
                        type="button"
                        key={c.id}
                        onClick={() => {
                          setMessages([]);
                          setActiveChatTicket(c);
                          onMarkChatRead?.(c.id);
                        }}
                        className={`px-3 py-1.5 rounded-t-xl text-xs font-mono whitespace-nowrap border border-b-0 flex items-center gap-1.5 cursor-pointer ${
                          c.id === activeChatTicket.id
                            ? "bg-white text-[#635BFF] border-[#E2E8F0] font-semibold"
                            : "bg-slate-100 text-[#64748B] border-transparent hover:text-[#111827]"
                        }`}
                      >
                        {hasUnread && <span className="h-2 w-2 rounded-full bg-emerald-500 shrink-0" />}
                        <span>#{c.id} {c.customer_email || "Customer"}</span>
                      </button>
                    );
                  })}
                </div>
              )}

              {/* Active Chat Header */}
              <div className="px-5 py-3.5 border-b border-[#E2E8F0] bg-[#F8FAFC] flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="h-2 w-2 rounded-full bg-emerald-500" />
                    <h2 className="text-sm font-semibold text-[#111827] truncate">
                      {activeChatTicket.customer_email || `Customer #${activeChatTicket.id}`}
                    </h2>
                  </div>
                  <p className="text-[11px] text-[#64748B] font-mono mt-0.5">
                    Ticket #{activeChatTicket.id} · Assigned to {activeChatTicket.agent_name || user?.name || "Agent"}
                  </p>
                </div>

                <div className="flex items-center gap-2 flex-wrap">
                  <button
                    type="button"
                    onClick={() => onSelectTicket(activeChatTicket.id)}
                    className="px-3 py-1.5 rounded-xl bg-white border border-[#E2E8F0] hover:bg-slate-50 text-[#111827] text-xs font-semibold cursor-pointer"
                  >
                    View Ticket
                  </button>
                  <button
                    type="button"
                    disabled={releasingBusy || closingBusy}
                    onClick={handleReleaseChat}
                    className="px-3 py-1.5 rounded-xl bg-amber-50 border border-amber-200 hover:bg-amber-100 text-amber-800 text-xs font-semibold cursor-pointer disabled:opacity-60 inline-flex items-center gap-1.5"
                  >
                    {releasingBusy && <Spinner size="xs" className="text-amber-700" />}
                    <span>{releasingBusy ? "Releasing…" : "Release"}</span>
                  </button>
                  <button
                    type="button"
                    disabled={closingBusy || releasingBusy}
                    onClick={handleCloseChat}
                    className="px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer disabled:opacity-60 inline-flex items-center gap-1.5"
                  >
                    {closingBusy && <Spinner size="xs" className="text-white" />}
                    <span>{closingBusy ? "Closing…" : "Resolve & Close"}</span>
                  </button>
                </div>
              </div>

              {/* Messages Body */}
              <div className="flex-1 p-5 overflow-y-auto space-y-3.5 bg-white">
                {messagesLoading && messages.length === 0 ? (
                  <LoadingState message="Loading conversation — please wait a moment…" />
                ) : (
                  messages.map((m) => {
                  const isCustomer = m.sender === "customer";
                  const isSystem = m.sender === "system";

                  if (isSystem) {
                    return (
                      <div key={m.id} className="text-center my-2">
                        <span className="text-[11px] font-mono px-3 py-1 rounded-full bg-[#F8FAFC] border border-[#E2E8F0] text-[#64748B]">
                          {m.content}
                        </span>
                      </div>
                    );
                  }

                  return (
                    <div
                      key={m.id}
                      className={`flex flex-col ${isCustomer ? "items-start" : "items-end"}`}
                    >
                      <span className="text-[11px] text-[#64748B] font-medium mb-1 px-1">
                        {isCustomer
                          ? "Customer"
                          : m.sender === "ai"
                          ? "SupportPilot AI"
                          : m.sender_name || activeChatTicket.agent_name || "Agent"}
                        {m.created_at && (
                          <span className="font-mono text-[10px] ml-1.5">
                            {new Date(m.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                          </span>
                        )}
                      </span>
                      <div
                        className={`max-w-[80%] rounded-2xl px-4 py-2.5 text-xs leading-relaxed whitespace-pre-wrap ${
                          isCustomer
                            ? "bg-[#F8FAFC] border border-[#E2E8F0] text-[#111827]"
                            : m.sender === "ai"
                            ? "bg-emerald-50 border border-emerald-200 text-emerald-950"
                            : "bg-[#635BFF] text-white shadow-xs"
                        }`}
                      >
                        {m.content}
                      </div>
                    </div>
                    );
                  })
                )}
                <div ref={messagesEndRef} />
              </div>

              {/* Live Chat Composer */}
              <div className="p-3.5 border-t border-[#E2E8F0] bg-[#F8FAFC]">
                <div className="flex items-center gap-1.5 mb-2.5 overflow-x-auto pb-0.5 text-[11px]">
                  <button
                    type="button"
                    onClick={() => setReplyText("Hello! I'm reviewing your billing and subscription details right now.")}
                    className="px-2.5 py-1 rounded-lg bg-white border border-[#E2E8F0] hover:border-[#635BFF] text-[#111827] font-medium whitespace-nowrap cursor-pointer transition"
                  >
                    Greeting
                  </button>
                  <button
                    type="button"
                    onClick={() => setReplyText("I have confirmed your billing record and am processing the update now.")}
                    className="px-2.5 py-1 rounded-lg bg-white border border-[#E2E8F0] hover:border-[#635BFF] text-[#111827] font-medium whitespace-nowrap cursor-pointer transition"
                  >
                    Confirm Update
                  </button>
                  <button
                    type="button"
                    onClick={() => setReplyText("Is there anything else I can assist you with today?")}
                    className="px-2.5 py-1 rounded-lg bg-white border border-[#E2E8F0] hover:border-[#635BFF] text-[#111827] font-medium whitespace-nowrap cursor-pointer transition"
                  >
                    Anything Else
                  </button>
                </div>

                <form onSubmit={handleSendMessage} className="flex gap-2">
                  <input
                    type="text"
                    value={replyText}
                    onChange={(e) => setReplyText(e.target.value)}
                    placeholder="Type message directly to customer in CloudNotes…"
                    className="flex-1 bg-white border border-[#E2E8F0] rounded-xl px-3.5 py-2 text-xs text-[#111827] placeholder-[#64748B] focus:outline-none focus:border-[#635BFF]"
                  />
                  <button
                    type="submit"
                    disabled={!replyText.trim() || sending}
                    className="px-4 py-2 bg-[#635BFF] hover:bg-[#5248F5] text-white rounded-xl text-xs font-semibold transition disabled:opacity-50 flex items-center gap-1.5 cursor-pointer"
                  >
                    {sending ? <Spinner size="xs" className="text-white" /> : <Send className="h-3.5 w-3.5" />}
                    <span>{sending ? "Please wait…" : "Send"}</span>
                  </button>
                </form>
              </div>
            </>
          ) : (
            <div className="h-full flex flex-col items-center justify-center p-8 text-center space-y-2">
              <div className="h-12 w-12 rounded-2xl bg-[#F8FAFC] border border-[#E2E8F0] flex items-center justify-center text-[#64748B]">
                <MessageSquare className="h-5 w-5" />
              </div>
              <p className="text-sm font-semibold text-[#111827]">No active conversation selected</p>
              <p className="text-xs text-[#64748B] max-w-sm leading-relaxed">
                Accept a waiting ticket from the incoming handoff queue on the left to chat with the customer in real time.
              </p>
            </div>
          )}
        </div>
      </div>

      {canSeeAllActive && (
        <div className="bg-white border border-[#E2E8F0] rounded-2xl shadow-[0_1px_2px_rgba(15,23,42,0.04)] overflow-hidden">
          <div className="px-4 py-3 border-b border-[#E2E8F0] bg-[#F8FAFC] flex items-center justify-between">
            <h2 className="text-xs font-semibold text-[#111827] uppercase tracking-wider">
              All Active Chats ({allActiveChats.length})
            </h2>
            <span className="text-[11px] font-mono text-[#64748B]">Admin / Audit Visibility</span>
          </div>
          {allActiveChats.length === 0 ? (
            <p className="p-4 text-xs text-[#64748B]">No active live chats right now.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-[#F8FAFC] text-[#64748B] border-b border-[#E2E8F0]">
                  <tr>
                    <th className="px-4 py-2 font-semibold">Ticket</th>
                    <th className="px-4 py-2 font-semibold">Customer</th>
                    <th className="px-4 py-2 font-semibold">Status</th>
                    <th className="px-4 py-2 font-semibold">Assigned Agent</th>
                    <th className="px-4 py-2 font-semibold">Time Waiting</th>
                    <th className="px-4 py-2 font-semibold text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0]">
                  {allActiveChats.map((c) => (
                    <tr key={c.id} className="hover:bg-[#F8FAFC]">
                      <td className="px-4 py-2.5 font-mono font-semibold text-[#635BFF]">#{c.id}</td>
                      <td className="px-4 py-2.5 text-[#111827]">{c.customer_email || "Customer"}</td>
                      <td className="px-4 py-2.5 font-mono text-[#64748B] capitalize">{(c.status || "").replaceAll("_", " ")}</td>
                      <td className="px-4 py-2.5 font-semibold text-[#111827]">{c.agent_name || "Unassigned"}</td>
                      <td className="px-4 py-2.5 font-mono text-[#64748B]">{formatWaitDuration(c.seconds_waiting)}</td>
                      <td className="px-4 py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => onSelectTicket(c.id)}
                          className="px-2.5 py-1 rounded-lg bg-white border border-[#E2E8F0] hover:border-[#635BFF] text-[#111827] font-semibold cursor-pointer"
                        >
                          View Ticket
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
