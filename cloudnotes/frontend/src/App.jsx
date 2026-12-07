import { useEffect, useState, useRef, useCallback } from "react";
import { supabase } from "./supabase";
import AppHeader from "./components/AppHeader";
import AuthModal from "./components/AuthModal";
import ChatWidget from "./components/ChatWidget";
import {
  AppFooter,
  FaqSection,
  HeroSection,
  PricingSection,
  ProductsSection,
} from "./components/LandingSections";
import NotesWorkspace from "./components/NotesWorkspace";
import {
  AccountModal,
  AiGeneratorModal,
  LegalModal,
  ProPromptModal,
} from "./components/WorkspaceModals";
import { initCloudNotesScrollReveal } from "./utils/scrollReveal";
import { useIdleLogout } from "./hooks/useIdleLogout";
import { fetchSubscriptionWithRetry } from "./utils/subscriptionStatus";

const API = import.meta.env.VITE_API_URL;

async function fetchWithTimeout(url, options = {}, timeoutMs = 60000) {
  const controller = new AbortController();
  const id = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: options.signal || controller.signal });
  } finally {
    clearTimeout(id);
  }
}

function readCheckoutNotice() {
  const p = new URLSearchParams(window.location.search);
  const c = p.get("checkout");
  if (c === "success") return { tone: "ok", text: "Checkout complete! Your CloudNotes Pro subscription is now active." };
  if (c === "cancelled") return { tone: "warn", text: "Checkout cancelled. You were not charged." };
  if (p.get("billing") === "update") return { tone: "warn", text: "Payment update required: Please verify or update your billing card below." };
  return null;
}

export default function App() {
  const [session, setSession] = useState(null);
  const [authChecking, setAuthChecking] = useState(true);
  useIdleLogout(!!session, () => supabase.auth.signOut());
  const [recovery, setRecovery] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(readCheckoutNotice);

  // Auth Dialog state (Navbar triggered)
  const [authOpen, setAuthOpen] = useState(
    () => typeof window !== "undefined" && new URLSearchParams(window.location.search).get("billing") === "update"
  );
  const [authMode, setAuthMode] = useState("login"); // "login" | "signup"
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [legalModal, setLegalModal] = useState(null); // "privacy" | "terms" | null

  // Account modal state
  const [accountOpen, setAccountOpen] = useState(false);
  const [subLoading, setSubLoading] = useState(false);
  const [subWakingUp, setSubWakingUp] = useState(false);
  const [subError, setSubError] = useState(null);
  const subRequestRef = useRef(0);
  const [subscription, setSubscription] = useState({
    subscribed: false,
    plan: "Free Tier",
    price: "$0 / month",
    cancel_at_period_end: false,
  });

  // Interactive product demo state
  const [selectedProduct, setSelectedProduct] = useState("editor");
  const [activeFaq, setActiveFaq] = useState(null);

  // Real Notes State
  const [notes, setNotes] = useState([]);
  const [selectedNoteId, setSelectedNoteId] = useState(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [planInfo, setPlanInfo] = useState({ pro: false, limit: 10, count: 0 });
  const [saveStatus, setSaveStatus] = useState("idle"); // "idle" | "saving" | "saved" | "error"
  const [notesLoading, setNotesLoading] = useState(false);
  const [creatingNote, setCreatingNote] = useState(false);
  const [deletingNoteId, setDeletingNoteId] = useState(null);
  const [exporting, setExporting] = useState(false);
  const [proPrompt, setProPrompt] = useState(null);

  // Active note editor fields
  const [editTitle, setEditTitle] = useState("");
  const [editBody, setEditBody] = useState("");
  const [previewMode, setPreviewMode] = useState(true);
  const [editPinned, setEditPinned] = useState(false);
  const [editTags, setEditTags] = useState([]);
  const [tagInput, setTagInput] = useState("");

  // AI Copilot state
  const [aiModalOpen, setAiModalOpen] = useState(false);
  const [aiPrompt, setAiPrompt] = useState("");
  const [aiStyle, setAiStyle] = useState("notes"); // "notes" | "summary" | "action_items" | "study_guide"
  const [aiGenerating, setAiGenerating] = useState(false);
  const [aiError, setAiError] = useState(null);

  // In-Editor AI Assist state
  const [aiAssistOpen, setAiAssistOpen] = useState(false);
  const [aiAssisting, setAiAssisting] = useState(false);

  // Guest demo state
  const [guestTitle, setGuestTitle] = useState("⚡ Welcome to CloudNotes");
  const [guestBody, setGuestBody] = useState(
    "Start typing immediately. Sign in to autosave your notes to the cloud, organize with tags, and sync across all devices."
  );

  const notesRef = useRef(notes);
  const selectedNoteIdRef = useRef(selectedNoteId);
  const wasLoggedOutRef = useRef(false);

  useEffect(() => {
    notesRef.current = notes;
  }, [notes]);

  useEffect(() => {
    selectedNoteIdRef.current = selectedNoteId;
  }, [selectedNoteId]);

  useEffect(() => {
    return initCloudNotesScrollReveal();
  }, []);

  useEffect(() => {
    const markFreshChatOnLogin = () => {
      for (const k of Object.keys(localStorage)) {
        if (k.startsWith("cloudnotes_active_ticket_")) {
          localStorage.removeItem(k);
        }
      }
      localStorage.setItem("cloudnotes_fresh_chat_on_login", "1");
    };

    supabase.auth.getSession().then(({ data }) => {
      if (!data.session) {
        wasLoggedOutRef.current = true;
        markFreshChatOnLogin();
      }
      setSession(data.session);
      setAuthChecking(false);
    });
    const { data } = supabase.auth.onAuthStateChange((event, s) => {
      if (event === "SIGNED_OUT") {
        wasLoggedOutRef.current = true;
        localStorage.removeItem("last_activity_at");
        markFreshChatOnLogin();
      } else if (event === "INITIAL_SESSION" && !s) {
        wasLoggedOutRef.current = true;
        markFreshChatOnLogin();
      } else if (event === "SIGNED_IN" && wasLoggedOutRef.current) {
        wasLoggedOutRef.current = false;
        markFreshChatOnLogin();
      } else if (s) {
        wasLoggedOutRef.current = false;
      }
      setSession(s);
      if (!s) {
        setNotes([]);
        setSelectedNoteId(null);
        setPlanInfo({ pro: false, limit: 10, count: 0 });
      }
      if (event === "PASSWORD_RECOVERY") {
        setRecovery(true);
        setAuthOpen(true);
      }
    });

    return () => data.subscription.unsubscribe();
  }, []);

  // Fetch real subscription status from backend with cold-start retries
  const refreshSubscription = useCallback(async (activeSession, forceRefresh = false) => {
    const reqId = ++subRequestRef.current;
    if (!activeSession) {
      setSubLoading(false);
      setSubWakingUp(false);
      setSubError(null);
      setSubscription({
        subscribed: false,
        plan: "Free Tier",
        price: "$0 / month",
        cancel_at_period_end: false,
      });
      return;
    }
    setSubLoading(true);
    setSubWakingUp(false);
    setSubError(null);

    const statusUrl = forceRefresh ? `${API}/status?refresh=true` : `${API}/status`;
    const result = await fetchSubscriptionWithRetry({
      fetcher: () =>
        fetchWithTimeout(statusUrl, {
          headers: { Authorization: `Bearer ${activeSession.access_token}` },
        }),
      onWakingUp: () => {
        if (subRequestRef.current === reqId) {
          setSubWakingUp(true);
        }
      },
      isCancelled: () => subRequestRef.current !== reqId,
    });

    if (subRequestRef.current !== reqId || result.cancelled) return;

    if (result.unauthorized) {
      await supabase.auth.signOut().catch(() => {});
      setSubLoading(false);
      return;
    }

    if (result.ok && result.data) {
      setSubscription(result.data);
      setSubWakingUp(false);
      setSubError(null);
    } else {
      setSubWakingUp(Boolean(result.wakingUp));
      setSubError(result.message || "Server is waking up, please wait");
      setSubscription((prev) =>
        prev.subscribed
          ? prev
          : {
              subscribed: false,
              plan: "Free Tier",
              price: "$0 / month",
              cancel_at_period_end: false,
            }
      );
    }
    setSubLoading(false);
  }, []);

  useEffect(() => {
    const checkoutParam = new URLSearchParams(window.location.search).get("checkout");
    let active = true;
    Promise.resolve().then(() => {
      if (active) {
        refreshSubscription(session, checkoutParam === "success");
      }
    });
    return () => {
      active = false;
    };
  }, [session, refreshSubscription]);

  const cancelEndDate =
    subscription.cancel_at_period_end && subscription.current_period_end
      ? new Date(subscription.current_period_end * 1000).toLocaleDateString("en-GB", {
          day: "numeric",
          month: "short",
          year: "numeric",
          timeZone: "UTC",
        })
      : null;

  const planBadgeText = subscription.cancel_at_period_end
    ? cancelEndDate
      ? `Pro · Cancels ${cancelEndDate}`
      : "Pro · Cancelling"
    : subscription.plan;

  // Fetch user notes
  useEffect(() => {
    if (!session) return;
    const qParam = searchQuery.trim() ? `?q=${encodeURIComponent(searchQuery.trim())}` : "";
    const timer = setTimeout(() => {
      setNotesLoading(true);
      fetchWithTimeout(`${API}/notes${qParam}`, {
        headers: { Authorization: `Bearer ${session.access_token}` },
      })
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (data) {
            setNotes(data.notes || []);
            if (data.plan) setPlanInfo(data.plan);
            if (data.notes?.length > 0) {
              const currentSelectedId = selectedNoteIdRef.current;
              if (!currentSelectedId || !data.notes.some((n) => n.id === currentSelectedId)) {
                const first = data.notes[0];
                setSelectedNoteId(first.id);
                setEditTitle(first.title);
                setEditBody(first.body);
                setEditPinned(first.pinned);
                setEditTags(first.tags || []);
                setSaveStatus("saved");
              }
            } else {
              setSelectedNoteId(null);
              setEditTitle("");
              setEditBody("");
              setEditPinned(false);
              setEditTags([]);
              setSaveStatus("idle");
            }
          }
        })
        .catch(() => {})
        .finally(() => setNotesLoading(false));
    }, 200);

    return () => clearTimeout(timer);
  }, [searchQuery, session]);

  function selectNote(note) {
    setSelectedNoteId(note.id);
    setEditTitle(note.title);
    setEditBody(note.body);
    setEditPinned(note.pinned);
    setEditTags(note.tags || []);
    setSaveStatus("saved");
  }

  // Autosave with 800ms debounce
  useEffect(() => {
    if (!session || !selectedNoteId) return;

    const currentNote = notesRef.current.find((n) => n.id === selectedNoteId);
    if (!currentNote) return;

    if (currentNote.title === editTitle && currentNote.body === editBody) {
      return;
    }

    setSaveStatus("saving");
    const timer = setTimeout(async () => {
      try {
        const res = await fetch(`${API}/notes/${selectedNoteId}`, {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${session.access_token}`,
          },
          body: JSON.stringify({
            title: editTitle,
            body: editBody,
          }),
        });
        if (res.ok) {
          const updated = await res.json();
          setNotes((prev) => prev.map((n) => (n.id === updated.id ? updated : n)));
          setSaveStatus("saved");
        } else {
          const err = await res.json().catch(() => ({}));
          setSaveStatus("error");
          if (res.status === 403 && err.detail?.code === "pro_required") {
            setProPrompt({
              title: "Pro Feature Required",
              message: err.detail.message || "This feature requires CloudNotes Pro.",
            });
          }
        }
      } catch {
        setSaveStatus("error");
      }
    }, 800);

    return () => clearTimeout(timer);
  }, [editTitle, editBody, selectedNoteId, session]);

  async function handleCreateNote() {
    if (!session) {
      setAuthMode("signup");
      setAuthOpen(true);
      return;
    }
    if (creatingNote) return;
    setCreatingNote(true);
    setSaveStatus("saving");
    try {
      const res = await fetchWithTimeout(`${API}/notes`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${session.access_token}`,
        },
        body: JSON.stringify({ title: "Untitled Note", body: "" }),
      });
      const data = await res.json();
      if (res.ok) {
        setNotes((prev) => [data, ...prev]);
        setSelectedNoteId(data.id);
        setEditTitle(data.title);
        setEditBody(data.body);
        setEditPinned(false);
        setEditTags([]);
        setSaveStatus("saved");
        setPlanInfo((prev) => ({ ...prev, count: prev.count + 1 }));
      } else if (res.status === 403) {
        setSaveStatus("idle");
        if (data.detail?.code === "limit_reached") {
          setProPrompt({
            title: "Free Limit Reached (10 Notes)",
            message:
              data.detail.message ||
              "Free tier allows up to 10 notes. Upgrade to CloudNotes Pro for unlimited notes, tags, pinning, and exports.",
          });
        }
      } else {
        setSaveStatus("error");
      }
    } catch {
      setSaveStatus("error");
    } finally {
      setCreatingNote(false);
    }
  }

  async function handleDeleteNote(noteId, e) {
    if (e) e.stopPropagation();
    if (!session || deletingNoteId) return;
    if (!window.confirm("Are you sure you want to delete this note?")) return;
    setDeletingNoteId(noteId);
    try {
      const res = await fetchWithTimeout(`${API}/notes/${noteId}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${session.access_token}` },
      });
      if (res.ok) {
        const remaining = notes.filter((n) => n.id !== noteId);
        setNotes(remaining);
        setPlanInfo((prev) => ({ ...prev, count: Math.max(0, prev.count - 1) }));
        if (selectedNoteId === noteId) {
          if (remaining.length > 0) {
            selectNote(remaining[0]);
          } else {
            setSelectedNoteId(null);
            setEditTitle("");
            setEditBody("");
            setEditPinned(false);
            setEditTags([]);
            setSaveStatus("idle");
          }
        }
      } else {
        setNotice({ tone: "warn", text: "Could not delete the note." });
      }
    } catch {
      setNotice({ tone: "warn", text: "Something went wrong. Please try again." });
    } finally {
      setDeletingNoteId(null);
    }
  }

  async function handleTogglePin() {
    if (!session || !selectedNoteId) return;
    if (!planInfo.pro) {
      setProPrompt({
        title: "Pinning is a Pro Feature",
        message: "Pinning important notes to the top is exclusive to CloudNotes Pro. Upgrade to unlock!",
      });
      return;
    }
    const newPinned = !editPinned;
    setEditPinned(newPinned);
    try {
      const res = await fetch(`${API}/notes/${selectedNoteId}`, {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${session.access_token}`,
        },
        body: JSON.stringify({ pinned: newPinned }),
      });
      if (res.ok) {
        const updated = await res.json();
        setNotes((prev) =>
          prev
            .map((n) => (n.id === updated.id ? updated : n))
            .sort((a, b) => (b.pinned === a.pinned ? 0 : b.pinned ? 1 : -1))
        );
      } else {
        const data = await res.json();
        setEditPinned(!newPinned);
        if (res.status === 403 && data.detail?.code === "pro_required") {
          setProPrompt({
            title: "Pro Feature Required",
            message: data.detail.message || "Pinning is a Pro feature.",
          });
        }
      }
    } catch {
      setEditPinned(!newPinned);
    }
  }

  async function handleAddTag(tagText) {
    const clean = tagText.trim().toLowerCase().slice(0, 30);
    if (!clean || editTags.includes(clean)) return;
    if (!planInfo.pro) {
      setProPrompt({
        title: "Tags are a Pro Feature",
        message: "Organizing your notes with custom tags is exclusive to CloudNotes Pro. Upgrade to unlock!",
      });
      return;
    }
    const updatedTags = [...editTags, clean];
    setEditTags(updatedTags);
    setTagInput("");
    try {
      const res = await fetch(`${API}/notes/${selectedNoteId}`, {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${session.access_token}`,
        },
        body: JSON.stringify({ tags: updatedTags }),
      });
      if (res.ok) {
        const updated = await res.json();
        setNotes((prev) => prev.map((n) => (n.id === updated.id ? updated : n)));
      } else {
        const data = await res.json();
        setEditTags(editTags);
        if (res.status === 403 && data.detail?.code === "pro_required") {
          setProPrompt({
            title: "Pro Feature Required",
            message: data.detail.message || "Tags are a Pro feature.",
          });
        }
      }
    } catch {
      setEditTags(editTags);
    }
  }

  async function handleRemoveTag(tagToRemove) {
    if (!planInfo.pro) {
      setProPrompt({
        title: "Tags are a Pro Feature",
        message: "Tags require CloudNotes Pro.",
      });
      return;
    }
    const updatedTags = editTags.filter((t) => t !== tagToRemove);
    setEditTags(updatedTags);
    try {
      const res = await fetch(`${API}/notes/${selectedNoteId}`, {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${session.access_token}`,
        },
        body: JSON.stringify({ tags: updatedTags }),
      });
      if (res.ok) {
        const updated = await res.json();
        setNotes((prev) => prev.map((n) => (n.id === updated.id ? updated : n)));
      }
    } catch {
      setNotice({ tone: "warn", text: "Something went wrong. Please try again." });
    }
  }

  async function handleExport() {
    if (!session || !selectedNoteId || exporting) return;
    if (!planInfo.pro) {
      setProPrompt({
        title: "Markdown Export is a Pro Feature",
        message: "Exporting raw Markdown files is exclusive to CloudNotes Pro. Upgrade to unlock 1-click exports!",
      });
      return;
    }
    setExporting(true);
    try {
      const res = await fetchWithTimeout(`${API}/notes/${selectedNoteId}/export`, {
        headers: { Authorization: `Bearer ${session.access_token}` },
      });
      if (res.ok) {
        const text = await res.text();
        const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `${editTitle || "note"}.md`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      } else {
        const data = await res.json();
        if (res.status === 403 && data.detail?.code === "pro_required") {
          setProPrompt({
            title: "Pro Feature Required",
            message: data.detail.message || "Export is a Pro feature.",
          });
        }
      }
    } catch {
      setNotice({ tone: "warn", text: "Something went wrong. Please try again." });
    } finally {
      setExporting(false);
    }
  }

  async function handleGenerateNoteWithAI() {
    if (!session) {
      setAuthMode("signup");
      setAuthOpen(true);
      return;
    }
    if (!aiPrompt.trim()) return;

    setAiGenerating(true);
    setAiError(null);

    try {
      const res = await fetchWithTimeout(`${API}/notes/ai-generate`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${session.access_token}`,
        },
        body: JSON.stringify({
          prompt: aiPrompt.trim(),
          style: aiStyle,
          auto_save: true,
        }),
      });

      const data = await res.json();
      if (res.ok) {
        setNotes((prev) => [data, ...prev]);
        selectNote(data);
        setPlanInfo((prev) => ({ ...prev, count: prev.count + 1 }));
        setAiModalOpen(false);
        setAiPrompt("");
      } else if (res.status === 403 && data.detail?.code === "limit_reached") {
        setAiModalOpen(false);
        setProPrompt({
          title: "Free Plan Limit Reached (10 Notes)",
          message:
            data.detail.message ||
            "Free tier allows up to 10 notes. Upgrade to CloudNotes Pro for unlimited AI-generated notes.",
        });
      } else {
        setAiError(data.detail || "Failed to generate note with AI. Please try again.");
      }
    } catch {
      setAiError("Could not connect to AI Copilot. Please check your network.");
    } finally {
      setAiGenerating(false);
    }
  }

  async function handleAIAssist(action) {
    if (!session || !selectedNoteId) return;
    if (!editBody.trim()) {
      alert("Please write or paste some content in the note first!");
      return;
    }

    setAiAssisting(true);
    setAiAssistOpen(false);
    setSaveStatus("saving");

    try {
      const res = await fetchWithTimeout(`${API}/notes/ai-assist`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${session.access_token}`,
        },
        body: JSON.stringify({
          content: editBody,
          action: action,
        }),
      });

      const data = await res.json();
      if (res.ok && data.result) {
        let newBody = editBody;
        if (action === "summarize") {
          newBody = `> **⚡ AI Executive Summary**\n${data.result}\n\n---\n\n${editBody}`;
        } else if (action === "action_items") {
          newBody = `${editBody}\n\n---\n\n### ✅ Action Items Checklist\n${data.result}`;
        } else {
          newBody = data.result;
        }

        setEditBody(newBody);

        const saveRes = await fetch(`${API}/notes/${selectedNoteId}`, {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${session.access_token}`,
          },
          body: JSON.stringify({ body: newBody }),
        });
        if (saveRes.ok) {
          const updated = await saveRes.json();
          setNotes((prev) => prev.map((n) => (n.id === updated.id ? updated : n)));
          setSaveStatus("saved");
        } else {
          setSaveStatus("error");
        }
      } else {
        setSaveStatus("error");
      }
    } catch {
      setSaveStatus("error");
    } finally {
      setAiAssisting(false);
    }
  }

  async function subscribe() {
    if (subscription.subscribed) {
      setAccountOpen(true);
      return;
    }
    if (!session) {
      setAuthMode("signup");
      setAuthOpen(true);
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const res = await fetchWithTimeout(`${API}/checkout`, {
        method: "POST",
        headers: { Authorization: `Bearer ${session.access_token}` },
      });
      const data = await res.json();
      if (res.ok) {
        window.location.assign(data.url);
        return;
      }
      setNotice({ tone: "warn", text: data.detail || "Could not initiate checkout. Please try again." });
    } catch {
      setNotice({ tone: "warn", text: "Could not reach billing server. Please try again in a moment." });
    }
    setBusy(false);
  }

  function openAuthModal(mode) {
    setAuthMode(mode);
    setAuthOpen(true);
  }

  const toneClass =
    notice?.tone === "ok"
      ? "border-emerald-200 bg-emerald-50 text-emerald-900"
      : "border-indigo-200 bg-indigo-50 text-[#0F172A]";

  const currentBody = session ? editBody : guestBody;
  const wordCount = currentBody.trim().split(/\s+/).filter(Boolean).length;
  const charCount = currentBody.length;

  return (
    <div className="min-h-screen bg-paper text-ink flex flex-col font-sans selection:bg-accent/20 overflow-x-hidden">
      <AppHeader
        notice={notice}
        toneClass={toneClass}
        onDismissNotice={() => setNotice(null)}
        mobileMenuOpen={mobileMenuOpen}
        setMobileMenuOpen={setMobileMenuOpen}
        authChecking={authChecking}
        session={session}
        subLoading={subLoading}
        planBadgeText={planBadgeText}
        onOpenAccount={() => setAccountOpen(true)}
        onSignOut={() => supabase.auth.signOut()}
        onOpenAuth={openAuthModal}
      />

      <main className="mx-auto w-full max-w-6xl px-4 sm:px-6 py-8 sm:py-12 pb-24 flex-1 space-y-16 sm:space-y-24 min-w-0">
        <HeroSection
          session={session}
          subscription={subscription}
          busy={busy}
          onSubscribe={subscribe}
          subLoading={subLoading}
          subWakingUp={subWakingUp}
          subError={subError}
          onRetrySubscription={() => refreshSubscription(session)}
          planBadgeText={planBadgeText}
          notesLoading={notesLoading}
          planInfo={planInfo}
          creatingNote={creatingNote}
          onCreateNote={handleCreateNote}
          onOpenSignup={() => openAuthModal("signup")}
        />

        <ProductsSection
          selectedProduct={selectedProduct}
          setSelectedProduct={setSelectedProduct}
          onSubscribe={subscribe}
        />

        <NotesWorkspace
          session={session}
          planInfo={planInfo}
          busy={busy}
          onSubscribe={subscribe}
          onOpenSignup={() => openAuthModal("signup")}
          searchQuery={searchQuery}
          setSearchQuery={setSearchQuery}
          creatingNote={creatingNote}
          onCreateNote={handleCreateNote}
          onOpenAiModal={() => setAiModalOpen(true)}
          notesLoading={notesLoading}
          notes={notes}
          selectedNoteId={selectedNoteId}
          onSelectNote={selectNote}
          deletingNoteId={deletingNoteId}
          onDeleteNote={handleDeleteNote}
          guestTitle={guestTitle}
          setGuestTitle={setGuestTitle}
          guestBody={guestBody}
          setGuestBody={setGuestBody}
          editTitle={editTitle}
          setEditTitle={setEditTitle}
          editBody={editBody}
          setEditBody={setEditBody}
          saveStatus={saveStatus}
          editPinned={editPinned}
          onTogglePin={handleTogglePin}
          aiAssistOpen={aiAssistOpen}
          setAiAssistOpen={setAiAssistOpen}
          aiAssisting={aiAssisting}
          onAiAssist={handleAIAssist}
          exporting={exporting}
          onExport={handleExport}
          editTags={editTags}
          onRemoveTag={handleRemoveTag}
          tagInput={tagInput}
          setTagInput={setTagInput}
          onAddTag={handleAddTag}
          previewMode={previewMode}
          setPreviewMode={setPreviewMode}
          wordCount={wordCount}
          charCount={charCount}
        />

        <PricingSection
          session={session}
          subscription={subscription}
          busy={busy}
          onSubscribe={subscribe}
          onOpenSignup={() => openAuthModal("signup")}
        />

        <FaqSection activeFaq={activeFaq} setActiveFaq={setActiveFaq} />
      </main>

      <AppFooter onOpenLegal={setLegalModal} />

      <LegalModal legalModal={legalModal} onClose={() => setLegalModal(null)} />

      {authOpen && (
        <AuthModal
          key={`${authMode}-${recovery}`}
          isOpen={authOpen}
          onClose={() => setAuthOpen(false)}
          initialMode={authMode}
          recovery={recovery}
          onRecovered={() => setRecovery(false)}
        />
      )}

      <AccountModal
        open={accountOpen}
        session={session}
        subscription={subscription}
        cancelEndDate={cancelEndDate}
        subLoading={subLoading}
        subWakingUp={subWakingUp}
        subError={subError}
        onRetrySubscription={() => refreshSubscription(session)}
        busy={busy}
        onUpgrade={() => {
          setAccountOpen(false);
          subscribe();
        }}
        onClose={() => setAccountOpen(false)}
      />

      <ProPromptModal
        proPrompt={proPrompt}
        busy={busy}
        onUpgrade={() => {
          setProPrompt(null);
          subscribe();
        }}
        onClose={() => setProPrompt(null)}
      />

      <AiGeneratorModal
        open={aiModalOpen}
        aiPrompt={aiPrompt}
        setAiPrompt={setAiPrompt}
        aiStyle={aiStyle}
        setAiStyle={setAiStyle}
        aiGenerating={aiGenerating}
        aiError={aiError}
        onGenerate={handleGenerateNoteWithAI}
        onClose={() => setAiModalOpen(false)}
      />

      <ChatWidget
        key={session?.user?.id || "guest"}
        session={session}
        onBillingChange={() => refreshSubscription(session, true)}
      />
    </div>
  );
}
