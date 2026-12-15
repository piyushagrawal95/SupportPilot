import React, { useState, useEffect, useRef } from "react";
import { Ticket, ArrowRight, Bell, MessageSquare, CheckCircle2 } from "lucide-react";
import { useAuth } from "./context/AuthContext";
import Sidebar from "./components/Sidebar";
import Header from "./components/Header";
import LoginView from "./views/LoginView";
import OverviewView from "./views/OverviewView";
import TicketsView from "./views/TicketsView";
import TicketDetailView from "./views/TicketDetailView";
import LiveChatsView from "./views/LiveChatsView";
import ApprovalsView from "./views/ApprovalsView";
import ActivityLogView from "./views/ActivityLogView";
import AIPerformanceView from "./views/AIPerformanceView";
import SettingsView from "./views/SettingsView";
import UsersView from "./views/UsersView";
import TestSuiteView from "./views/TestSuiteView";
import DecisionLogView from "./views/DecisionLogView";
import ApproveTokenView from "./views/ApproveTokenView";
import ResetPasswordView from "./views/ResetPasswordView";
import { api } from "./api";
import { LoadingState } from "./components/ui";
import { initScrollReveal } from "./utils/scrollReveal";

// Web Audio API beep sound for live chat notification
function playHandoffChime() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.type = "sine";
    osc.frequency.setValueAtTime(587.33, ctx.currentTime); // D5
    osc.frequency.setValueAtTime(880, ctx.currentTime + 0.12); // A5
    gain.gain.setValueAtTime(0.3, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.4);
    osc.start();
    osc.stop(ctx.currentTime + 0.4);
  } catch (e) {
    // AudioContext blocked or unsupported
  }
}

// Web Audio API chime for new ticket generation
function playTicketChime() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.type = "triangle";
    osc.frequency.setValueAtTime(523.25, ctx.currentTime); // C5
    osc.frequency.setValueAtTime(659.25, ctx.currentTime + 0.12); // E5
    osc.frequency.setValueAtTime(783.99, ctx.currentTime + 0.24); // G5
    gain.gain.setValueAtTime(0.35, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.55);
    osc.start();
    osc.stop(ctx.currentTime + 0.55);
  } catch (e) {
    // AudioContext blocked or unsupported
  }
}

// Web Audio API chime for incoming message in an ongoing live chat
function playMessageChime() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.type = "sine";
    osc.frequency.setValueAtTime(659.25, ctx.currentTime); // E5
    osc.frequency.setValueAtTime(783.99, ctx.currentTime + 0.09); // G5
    gain.gain.setValueAtTime(0.22, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.28);
    osc.start();
    osc.stop(ctx.currentTime + 0.28);
  } catch (e) {
    // AudioContext blocked or unsupported
  }
}

function triggerBrowserNotification(title, body) {
  try {
    if ("Notification" in window) {
      if (Notification.permission === "granted") {
        new Notification(title, {
          body,
          icon: "/favicon.ico",
        });
      } else if (Notification.permission === "default") {
        Notification.requestPermission();
      }
    }
  } catch (e) {}
}

export default function App() {
  const { user, loading } = useAuth();
  const [activeTab, setActiveTab] = useState("overview");
  const [selectedTicketId, setSelectedTicketId] = useState(null);
  const [overview, setOverview] = useState(null);
  const [liveQueue, setLiveQueue] = useState([]);
  const [myChats, setMyChats] = useState([]);
  const [pendingApprovals, setPendingApprovals] = useState([]);
  const [soundEnabled, setSoundEnabled] = useState(true);
  const [newTicketToast, setNewTicketToast] = useState(null);
  const [newMessageToast, setNewMessageToast] = useState(null);
  const [newApprovalToast, setNewApprovalToast] = useState(null);
  const [unreadTicketsCount, setUnreadTicketsCount] = useState(0);
  const [unreadLiveChatIds, setUnreadLiveChatIds] = useState([]);
  const [requestedLiveChatId, setRequestedLiveChatId] = useState(null);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [performanceData, setPerformanceData] = useState(null);
  const [overviewRange, setOverviewRange] = useState("today");
  const overviewRangeRef = useRef("today");
  const notifiedHandoffIdsRef = useRef(new Set());
  const notifiedApprovalIdsRef = useRef(new Set());
  const prevMaxTicketIdRef = useRef(0);
  const prevMyChatMsgIdRef = useRef({});
  const initializedMyChatsRef = useRef(false);
  const activeTabRef = useRef(activeTab);
  const activeLiveChatIdRef = useRef(null);
  const soundEnabledRef = useRef(soundEnabled);
  const mainScrollRef = useRef(null);

  useEffect(() => {
    activeTabRef.current = activeTab;
  }, [activeTab]);

  useEffect(() => {
    overviewRangeRef.current = overviewRange;
  }, [overviewRange]);

  useEffect(() => {
    soundEnabledRef.current = soundEnabled;
  }, [soundEnabled]);

  useEffect(() => {
    if (!user || !mainScrollRef.current) return;
    return initScrollReveal(mainScrollRef.current);
  }, [user, activeTab]);

  // Auto-dismiss new ticket toast after 8 seconds
  useEffect(() => {
    if (!newTicketToast) return;
    const timer = setTimeout(() => setNewTicketToast(null), 8000);
    return () => clearTimeout(timer);
  }, [newTicketToast]);

  // Auto-dismiss new live-chat message toast after 8 seconds
  useEffect(() => {
    if (!newMessageToast) return;
    const timer = setTimeout(() => setNewMessageToast(null), 8000);
    return () => clearTimeout(timer);
  }, [newMessageToast]);

  // Auto-dismiss new approval toast after 10 seconds
  useEffect(() => {
    if (!newApprovalToast) return;
    const timer = setTimeout(() => setNewApprovalToast(null), 10000);
    return () => clearTimeout(timer);
  }, [newApprovalToast]);

  const markLiveChatRead = (ticketId) => {
    if (!ticketId) return;
    setUnreadLiveChatIds((prev) => prev.filter((id) => id !== ticketId));
  };

  const fetchGlobalTelemetry = async (rangeOverride) => {
    if (!user) return;
    try {
      const canHandleLive = user.role === "agent" || user.role === "admin";
      const rKey = rangeOverride || overviewRangeRef.current || "today";
      const [ov, lq, ap, mc, perf] = await Promise.all([
        api.getOverview(rKey).catch(() => null),
        api.getLiveQueue().catch(() => []),
        api.getApprovals("pending").catch(() => []),
        canHandleLive ? api.getMyLiveChats().catch(() => null) : Promise.resolve(null),
        api.getPerformance().catch(() => null),
      ]);
      if (perf) setPerformanceData(perf);

      if (ov) {
        setOverview(ov);
        const maxTicketId =
          ov.recent_tickets && ov.recent_tickets.length > 0
            ? Math.max(...ov.recent_tickets.map((t) => t.id))
            : 0;

        if (prevMaxTicketIdRef.current === 0) {
          prevMaxTicketIdRef.current = maxTicketId;
        } else if (maxTicketId > prevMaxTicketIdRef.current) {
          const freshTickets = ov.recent_tickets.filter((t) => t.id > prevMaxTicketIdRef.current);
          prevMaxTicketIdRef.current = maxTicketId;

          if (freshTickets.length > 0) {
            const latest = freshTickets[0];
            setUnreadTicketsCount((prev) => prev + freshTickets.length);
            if (soundEnabledRef.current) {
              playTicketChime();
            }
            triggerBrowserNotification(
              `🎫 New Ticket #${latest.id}`,
              `From: ${latest.customer_email || "Customer"} • Type: ${(latest.use_case || latest.source || "ticket").replace("_", " ")}`
            );
            setNewTicketToast({
              id: latest.id,
              customer_email: latest.customer_email,
              use_case: latest.use_case,
              source: latest.source,
            });
          }
        }
      }

      if (lq) {
        // Trigger sound alert & desktop notification only for genuinely new handoff tickets in the queue
        const freshHandoffs = lq.filter((t) => !notifiedHandoffIdsRef.current.has(t.id));
        notifiedHandoffIdsRef.current = new Set(lq.map((t) => t.id));
        if (freshHandoffs.length > 0) {
          if (soundEnabledRef.current) {
            playHandoffChime();
          }
          const latestHandoff = freshHandoffs[0];
          triggerBrowserNotification(
            `💬 Live Chat Handoff Waiting!`,
            `Customer ${latestHandoff?.customer_email || "user"} needs a human support agent.`
          );
        }
        setLiveQueue(lq);
      }

      if (Array.isArray(mc)) {
        setMyChats(mc);
        const activeIds = new Set(mc.map((c) => c.id));
        setUnreadLiveChatIds((prev) => prev.filter((id) => activeIds.has(id)));

        if (!initializedMyChatsRef.current) {
          const seed = {};
          for (const c of mc) {
            seed[c.id] = c.last_customer_msg_id || 0;
          }
          prevMyChatMsgIdRef.current = seed;
          initializedMyChatsRef.current = true;
        } else {
          const nextMap = {};
          for (const c of mc) {
            const latestMsgId = c.last_customer_msg_id || 0;
            const prevMsgId = prevMyChatMsgIdRef.current[c.id];
            nextMap[c.id] = latestMsgId;

            if (prevMsgId !== undefined && latestMsgId > prevMsgId) {
              const isViewingThisChat =
                activeTabRef.current === "live" &&
                activeLiveChatIdRef.current === c.id &&
                (typeof document === "undefined" || !document.hidden);

              if (!isViewingThisChat) {
                setUnreadLiveChatIds((prev) => (prev.includes(c.id) ? prev : [...prev, c.id]));
                if (soundEnabledRef.current) {
                  playMessageChime();
                }
                triggerBrowserNotification(
                  `💬 New message from ${c.customer_email || `Customer #${c.id}`}`,
                  c.customer_query || "Customer sent a new message in your active live chat."
                );
                setNewMessageToast({
                  id: c.id,
                  customer_email: c.customer_email,
                  message: c.customer_query,
                });
              }
            }
          }
          prevMyChatMsgIdRef.current = nextMap;
        }
      }

      if (ap) {
        const canApprove = user.role === "approver" || user.role === "admin";
        if (canApprove) {
          const freshApprovals = ap.filter((a) => !notifiedApprovalIdsRef.current.has(a.id));
          notifiedApprovalIdsRef.current = new Set(ap.map((a) => a.id));
          if (freshApprovals.length > 0) {
            const latestApp = freshApprovals[0];
            if (soundEnabledRef.current) {
              playHandoffChime();
            }
            const amountLabel =
              latestApp.action_type === "cancel_subscription"
                ? "Subscription Cancellation"
                : `$${((latestApp.amount_cents || 0) / 100).toFixed(2)} Refund`;
            triggerBrowserNotification(
              "Approval needed",
              `Ticket #${latestApp.ticket_id} (${amountLabel}) is waiting for your decision.`
            );
            setNewApprovalToast({
              id: latestApp.id,
              ticket_id: latestApp.ticket_id,
              action_type: latestApp.action_type,
              amount_cents: latestApp.amount_cents,
              customer_email: latestApp.customer_email,
              ai_suggestion: latestApp.ai_suggestion,
            });
          }
        }
        setPendingApprovals(ap);
      }
    } catch (err) {
      console.error(err);
    }
  };

  useEffect(() => {
    if (!user) {
      initializedMyChatsRef.current = false;
      prevMyChatMsgIdRef.current = {};
      notifiedHandoffIdsRef.current = new Set();
      notifiedApprovalIdsRef.current = new Set();
      setMyChats([]);
      setUnreadLiveChatIds([]);
      setNewApprovalToast(null);
      return;
    }
    fetchGlobalTelemetry();
    api.heartbeat();
    const interval = setInterval(() => {
      fetchGlobalTelemetry();
      api.heartbeat();
    }, 5000);
    const handleVisibility = () => {
      if (!document.hidden) {
        api.heartbeat();
        fetchGlobalTelemetry();
      }
    };
    document.addEventListener("visibilitychange", handleVisibility);
    window.addEventListener("focus", handleVisibility);
    return () => {
      clearInterval(interval);
      document.removeEventListener("visibilitychange", handleVisibility);
      window.removeEventListener("focus", handleVisibility);
    };
  }, [user]);

  const pathname = window.location.pathname;
  const searchParams = new URLSearchParams(window.location.search);
  const token = searchParams.get("token");

  // Bug 11 fix: Support direct standalone email action links
  if (pathname === "/approve" || (pathname.startsWith("/approve") && token)) {
    return <ApproveTokenView token={token} />;
  }

  if (pathname === "/reset-password" || (pathname.startsWith("/reset-password") && token)) {
    return <ResetPasswordView token={token} />;
  }

  if (loading) {
    return (
      <LoadingState
        fullScreen
        message="Initializing SupportPilot — please wait a moment…"
      />
    );
  }

  if (!user) {
    return <LoginView />;
  }

  const handleSelectTicket = (id) => {
    setSelectedTicketId(id);
    setUnreadTicketsCount(0);
    setActiveTab("ticket_detail");
  };

  const handleBackToTickets = () => {
    setSelectedTicketId(null);
    setUnreadTicketsCount(0);
    setActiveTab("tickets");
  };

  const pageTitles = {
    overview: "Operations Overview",
    tickets: "Ticket Directory",
    ticket_detail: `Ticket #${selectedTicketId}`,
    live: "Live Chat Hand-offs",
    approvals: "Approval Queue",
    users: "Users & Staff Operations",
    activity: "Activity & Action Audit",
    performance: "AI Performance & Trust Metrics",
    settings: "System Policies & Governance",
    tests: "Automated Test Suite",
    decision_log: "Architecture Decision Log",
  };

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-[#111827] flex overflow-hidden relative selection:bg-[#635BFF] selection:text-white">
      {/* Sidebar Navigation */}
      <Sidebar
        activeTab={activeTab === "ticket_detail" ? "tickets" : activeTab}
        setActiveTab={(tab) => {
          setSelectedTicketId(null);
          if (tab === "tickets") setUnreadTicketsCount(0);
          setActiveTab(tab);
        }}
        openTicketsCount={overview?.open_tickets || 0}
        unreadTicketsCount={unreadTicketsCount}
        liveQueueCount={liveQueue.length}
        unreadLiveMessagesCount={unreadLiveChatIds.length}
        pendingApprovalsCount={pendingApprovals.length}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        mobileOpen={mobileNavOpen}
        onCloseMobile={() => setMobileNavOpen(false)}
      />

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col h-screen min-w-0 overflow-hidden">
        <Header
          title={pageTitles[activeTab] || "SupportPilot"}
          breadcrumb={activeTab === "ticket_detail" ? "Tickets" : "SupportPilot"}
          overview={overview}
          soundEnabled={soundEnabled}
          setSoundEnabled={setSoundEnabled}
          liveQueueCount={liveQueue.length}
          unreadTicketsCount={unreadTicketsCount}
          pendingApprovalsCount={pendingApprovals.length}
          onOpenMobileNav={() => setMobileNavOpen(true)}
          onNavigate={(tab) => {
            setSelectedTicketId(null);
            if (tab === "tickets") setUnreadTicketsCount(0);
            setActiveTab(tab);
          }}
        />

        <main ref={mainScrollRef} className="flex-1 overflow-y-auto">
          {activeTab === "overview" && (
            <OverviewView
              overview={overview}
              performance={performanceData}
              overviewRange={overviewRange}
              onChangeOverviewRange={(nextRange) => {
                setOverviewRange(nextRange);
                overviewRangeRef.current = nextRange;
                fetchGlobalTelemetry(nextRange);
              }}
              onRefreshOverview={() => fetchGlobalTelemetry()}
              onNavigate={setActiveTab}
              onSelectTicket={handleSelectTicket}
            />
          )}

          {activeTab === "tickets" && (
            <TicketsView onSelectTicket={handleSelectTicket} />
          )}

          {activeTab === "ticket_detail" && selectedTicketId && (
            <TicketDetailView
              ticketId={selectedTicketId}
              onBack={handleBackToTickets}
              onSelectTicket={handleSelectTicket}
            />
          )}

          {activeTab === "live" && (
            <LiveChatsView
              liveQueue={liveQueue}
              myChats={myChats}
              unreadChatIds={unreadLiveChatIds}
              requestedChatId={requestedLiveChatId}
              onClearRequestedChat={() => setRequestedLiveChatId(null)}
              onActiveChatChange={(id) => {
                activeLiveChatIdRef.current = id;
                if (id) markLiveChatRead(id);
              }}
              onMarkChatRead={markLiveChatRead}
              onRefreshLive={fetchGlobalTelemetry}
              onSelectTicket={handleSelectTicket}
            />
          )}

          {activeTab === "approvals" && (
            <ApprovalsView
              onSelectTicket={handleSelectTicket}
              liveSignature={`${pendingApprovals.length}:${pendingApprovals[0]?.id || 0}`}
            />
          )}

          {activeTab === "users" && <UsersView onSelectTicket={handleSelectTicket} />}

          {activeTab === "activity" && (
            <ActivityLogView onSelectTicket={handleSelectTicket} />
          )}

          {activeTab === "performance" && (
            <AIPerformanceView onSelectTicket={handleSelectTicket} />
          )}

          {activeTab === "settings" && <SettingsView />}

          {activeTab === "tests" && <TestSuiteView />}

          {activeTab === "decision_log" && <DecisionLogView />}
        </main>
      </div>

      {/* Floating Real-time Notification Stack */}
      {(newTicketToast || newMessageToast || newApprovalToast) && (
        <div className="fixed bottom-6 right-6 z-[9999] max-w-sm w-full flex flex-col gap-3 pointer-events-none">
          {newApprovalToast && (
            <div className="pointer-events-auto w-full bg-white border border-amber-300 rounded-2xl p-4 shadow-xl">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-start gap-3 min-w-0">
                  <div className="p-2 rounded-xl bg-amber-50 text-amber-600 mt-0.5 border border-amber-200 shrink-0">
                    <CheckCircle2 className="h-4 w-4" />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-xs text-[#111827]">
                        Approval Needed · Ticket #{newApprovalToast.ticket_id}
                      </span>
                      <span className="h-2 w-2 rounded-full bg-amber-500 animate-pulse shrink-0" />
                    </div>
                    <p className="text-xs text-[#64748B] mt-0.5 truncate">
                      {newApprovalToast.customer_email || "Customer"}
                    </p>
                    <div className="mt-1.5 flex items-center gap-1.5">
                      <span className="text-[10px] font-semibold uppercase px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200">
                        {newApprovalToast.action_type === "cancel_subscription"
                          ? "Subscription Change"
                          : `Refund $${((newApprovalToast.amount_cents || 0) / 100).toFixed(2)}`}
                      </span>
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setNewApprovalToast(null)}
                  className="text-[#64748B] hover:text-[#111827] text-xs p-1 rounded-lg hover:bg-slate-100 shrink-0 cursor-pointer"
                >
                  ✕
                </button>
              </div>
              <div className="mt-3 pt-2.5 border-t border-[#E2E8F0] flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setNewApprovalToast(null)}
                  className="px-3 py-1.5 rounded-xl text-xs font-semibold text-[#64748B] hover:text-[#111827] cursor-pointer"
                >
                  Dismiss
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setSelectedTicketId(null);
                    setActiveTab("approvals");
                    setNewApprovalToast(null);
                  }}
                  className="px-3 py-1.5 rounded-xl bg-amber-500 hover:bg-amber-600 text-white text-xs font-semibold transition flex items-center gap-1 cursor-pointer"
                >
                  <span>Review Approval</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}

          {newMessageToast && (
            <div className="pointer-events-auto w-full bg-white border border-emerald-300 rounded-2xl p-4 shadow-xl">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-start gap-3 min-w-0">
                  <div className="p-2 rounded-xl bg-emerald-50 text-emerald-600 mt-0.5 border border-emerald-200 shrink-0">
                    <MessageSquare className="h-4 w-4" />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-xs text-[#111827]">
                        New Message · Live Chat #{newMessageToast.id}
                      </span>
                      <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse shrink-0" />
                    </div>
                    <p className="text-xs text-[#64748B] mt-0.5 truncate">
                      {newMessageToast.customer_email || "Customer"}
                    </p>
                    {newMessageToast.message && (
                      <p className="text-xs text-[#111827] mt-1.5 line-clamp-2 bg-[#F8FAFC] px-2.5 py-1.5 rounded-lg border border-[#E2E8F0]">
                        "{newMessageToast.message}"
                      </p>
                    )}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setNewMessageToast(null)}
                  className="text-[#64748B] hover:text-[#111827] text-xs p-1 rounded-lg hover:bg-slate-100 shrink-0 cursor-pointer"
                >
                  ✕
                </button>
              </div>
              <div className="mt-3 pt-2.5 border-t border-[#E2E8F0] flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setNewMessageToast(null)}
                  className="px-3 py-1.5 rounded-xl text-xs font-semibold text-[#64748B] hover:text-[#111827] cursor-pointer"
                >
                  Dismiss
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setSelectedTicketId(null);
                    setRequestedLiveChatId(newMessageToast.id);
                    markLiveChatRead(newMessageToast.id);
                    setActiveTab("live");
                    setNewMessageToast(null);
                  }}
                  className="px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold transition flex items-center gap-1 cursor-pointer"
                >
                  <span>Open Chat</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}

          {newTicketToast && (
            <div className="pointer-events-auto w-full bg-white border border-indigo-200 rounded-2xl p-4 shadow-xl">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-start gap-3">
                  <div className="p-2 rounded-xl bg-indigo-50 text-[#635BFF] mt-0.5 border border-indigo-200">
                    <Ticket className="h-4 w-4" />
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-xs text-[#111827]">New Ticket #{newTicketToast.id}</span>
                      <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
                    </div>
                    <p className="text-xs text-[#64748B] mt-0.5 truncate max-w-[200px]">
                      {newTicketToast.customer_email || "Customer"}
                    </p>
                    <div className="mt-1.5 flex items-center gap-1.5">
                      <span className="text-[10px] font-semibold uppercase px-2 py-0.5 rounded-full bg-indigo-50 text-[#635BFF] border border-indigo-200">
                        {(newTicketToast.use_case || newTicketToast.source || "ticket").replaceAll("_", " ")}
                      </span>
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setNewTicketToast(null)}
                  className="text-[#64748B] hover:text-[#111827] text-xs p-1 rounded-lg hover:bg-slate-100 cursor-pointer"
                >
                  ✕
                </button>
              </div>
              <div className="mt-3 pt-2.5 border-t border-[#E2E8F0] flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setNewTicketToast(null)}
                  className="px-3 py-1.5 rounded-xl text-xs font-semibold text-[#64748B] hover:text-[#111827] cursor-pointer"
                >
                  Dismiss
                </button>
                <button
                  type="button"
                  onClick={() => {
                    handleSelectTicket(newTicketToast.id);
                    setNewTicketToast(null);
                  }}
                  className="px-3 py-1.5 rounded-xl bg-[#635BFF] hover:bg-[#5248F5] text-white text-xs font-semibold transition flex items-center gap-1 cursor-pointer"
                >
                  <span>View Ticket</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
