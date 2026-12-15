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
  AiAssistPreviewModal,
  AiGeneratorModal,
  DeviceLimitModal,
  LegalModal,
  ProPromptModal,
  VersionHistoryModal,
} from "./components/WorkspaceModals";
import { initCloudNotesScrollReveal } from "./utils/scrollReveal";
import { useIdleLogout } from "./hooks/useIdleLogout";
import { fetchSubscriptionWithRetry } from "./utils/subscriptionStatus";
import { formatApiError } from "./utils/apiError";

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

function getOrCreateDeviceInfo() {
  try {
    let id = localStorage.getItem("cloudnotes_device_id");
    if (!id) {
      id = typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `dev-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
      localStorage.setItem("cloudnotes_device_id", id);
    }
    const ua = typeof navigator !== "undefined" ? navigator.userAgent || "" : "";
    const platform = /iPhone|iPad|Android/i.test(ua)
      ? "Mobile"
      : /Mac/i.test(ua)
      ? "macOS"
      : /Windows/i.test(ua)
      ? "Windows"
      : /Linux/i.test(ua)
      ? "Linux"
      : "Web";
    const browser = /Edg\//i.test(ua)
      ? "Edge"
      : /Chrome\//i.test(ua)
      ? "Chrome"
      : /Firefox\//i.test(ua)
      ? "Firefox"
      : /Safari\//i.test(ua)
      ? "Safari"
      : "Browser";
    return { deviceId: id, deviceName: `${browser} on ${platform}` };
  } catch {
    return { deviceId: "browser-session", deviceName: "Web Browser" };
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
  const [aiAssistPreview, setAiAssistPreview] = useState(null); // { noteId, action, originalBody, proposedBody }

  // Version history state
  const [versionModalOpen, setVersionModalOpen] = useState(false);
  const [versions, setVersions] = useState([]);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [restoringVersionId, setRestoringVersionId] = useState(null);

  // Device registration & limits state
  const [deviceInfo] = useState(getOrCreateDeviceInfo);
  const [devices, setDevices] = useState([]);
  const [deviceLimit, setDeviceLimit] = useState(2);
  const [devicesLoading, setDevicesLoading] = useState(false);
  const [deviceLimitError, setDeviceLimitError] = useState(null);
  const [deviceBusy, setDeviceBusy] = useState(false);

  // Guest demo state
  const [guestTitle, setGuestTitle] = useState("⚡ Welcome to CloudNotes");
  const [guestBody, setGuestBody] = useState(
    "Start typing immediately. Sign in to autosave your notes to the cloud, organize with tags, and sync across all devices."
  );

  const notesRef = useRef(notes);
  const selectedNoteIdRef = useRef(selectedNoteId);
  const sessionRef = useRef(session);
  const draftRef = useRef({ noteId: null, title: "", body: "" });
  const autosaveTimerRef = useRef(null);
  const saveSeqRef = useRef({});
  const wasLoggedOutRef = useRef(false);

  useEffect(() => {
    notesRef.current = notes;
  }, [notes]);

  useEffect(() => {
    selectedNoteIdRef.current = selectedNoteId;
  }, [selectedNoteId]);

  useEffect(() => {
    sessionRef.current = session;
  }, [session]);

  useEffect(() => {
    draftRef.current = { noteId: selectedNoteId, title: editTitle, body: editBody };
  }, [selectedNoteId, editTitle, editBody]);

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
        setDevices([]);
        setDeviceLimitError(null);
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
    const params = new URLSearchParams(window.location.search);
    const checkoutParam = params.get("checkout");
    if (checkoutParam) {
      const cleanUrl = new URL(window.location.href);
      cleanUrl.searchParams.delete("checkout");
      window.history.replaceState({}, "", cleanUrl.toString());
    }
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

  useEffect(() => {
    const handlePageShow = (event) => {
      if (event.persisted) {
        setBusy(false);
      }
    };
    window.addEventListener("pageshow", handlePageShow);
    return () => window.removeEventListener("pageshow", handlePageShow);
  }, []);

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

  // Fetch user notes with cold-start retry
  useEffect(() => {
    if (!session) return;
    let cancelled = false;
    const qParam = searchQuery.trim() ? `?q=${encodeURIComponent(searchQuery.trim())}` : "";
    const timer = setTimeout(async () => {
      setNotesLoading(true);
      try {
        const result = await fetchSubscriptionWithRetry({
          fetcher: () =>
            fetchWithTimeout(`${API}/notes${qParam}`, {
              headers: { Authorization: `Bearer ${session.access_token}` },
            }),
          delaysMs: [2000, 4000, 8000],
          isCancelled: () => cancelled,
        });
        if (!cancelled && result.ok && result.data) {
          const data = result.data;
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
      } catch {
        // ignore transient error
      } finally {
        if (!cancelled) setNotesLoading(false);
      }
    }, 200);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [searchQuery, session]);

  const fetchDevices = useCallback(async () => {
    const active = sessionRef.current;
    if (!active) return;
    setDevicesLoading(true);
    try {
      const res = await fetchWithTimeout(`${API}/devices`, {
        headers: { Authorization: `Bearer ${active.access_token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setDevices(data.devices || []);
        setDeviceLimit(data.limit ?? null);
      }
    } catch {
      // ignore
    } finally {
      setDevicesLoading(false);
    }
  }, []);

  const registerCurrentDevice = useCallback(async (activeSession) => {
    if (!activeSession) return;
    try {
      const res = await fetchWithTimeout(`${API}/devices/register`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${activeSession.access_token}`,
        },
        body: JSON.stringify({
          device_id: deviceInfo.deviceId,
          device_name: deviceInfo.deviceName,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        setDevices(data.devices || []);
        setDeviceLimit(data.limit ?? null);
        setDeviceLimitError(null);
      } else if (res.status === 403 && data.detail?.code === "device_limit_reached") {
        setDeviceLimitError(data.detail);
        setDevices(data.detail.devices || []);
        setDeviceLimit(data.detail.limit ?? 2);
      }
    } catch {
      // non-blocking
    }
  }, [deviceInfo]);

  useEffect(() => {
    if (!session) return;
    let active = true;
    Promise.resolve().then(() => {
      if (active) {
        registerCurrentDevice(session);
      }
    });
    return () => {
      active = false;
    };
  }, [session, registerCurrentDevice]);

  const saveNoteDraft = useCallback(async (noteId, title, body, { keepalive = false } = {}) => {
    const activeSession = sessionRef.current;
    if (!activeSession || !noteId) return false;
    const seq = (saveSeqRef.current[noteId] || 0) + 1;
    saveSeqRef.current[noteId] = seq;
    if (selectedNoteIdRef.current === noteId) {
      setSaveStatus("saving");
    }
    try {
      const res = await fetch(`${API}/notes/${noteId}`, {
        method: "PUT",
        keepalive,
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${activeSession.access_token}`,
        },
        body: JSON.stringify({ title, body }),
      });
      if (seq !== saveSeqRef.current[noteId]) return false;
      if (res.ok) {
        const updated = await res.json();
        setNotes((prev) => prev.map((n) => (n.id === updated.id ? updated : n)));
        if (selectedNoteIdRef.current === noteId) {
          setSaveStatus("saved");
        }
        return true;
      }
      const err = await res.json().catch(() => ({}));
      if (selectedNoteIdRef.current === noteId) {
        setSaveStatus("error");
      }
      if (res.status === 403 && err.detail?.code === "pro_required") {
        setProPrompt({
          title: "Pro Feature Required",
          message: formatApiError(err, "This feature requires CloudNotes Pro."),
        });
      }
      return false;
    } catch {
      if (seq === saveSeqRef.current[noteId] && selectedNoteIdRef.current === noteId) {
        setSaveStatus("error");
      }
      return false;
    }
  }, []);

  const flushPendingSave = useCallback((options = {}) => {
    if (autosaveTimerRef.current) {
      clearTimeout(autosaveTimerRef.current);
      autosaveTimerRef.current = null;
    }
    const { noteId, title, body } = draftRef.current;
    if (!noteId || !sessionRef.current) return;
    const currentNote = notesRef.current.find((n) => n.id === noteId);
    if (!currentNote) return;
    if (currentNote.title === title && currentNote.body === body) return;
    saveNoteDraft(noteId, title, body, options);
  }, [saveNoteDraft]);

  function selectNote(note) {
    if (!note || note.id === selectedNoteIdRef.current) return;
    flushPendingSave();
    draftRef.current = { noteId: note.id, title: note.title, body: note.body };
    setSelectedNoteId(note.id);
    setEditTitle(note.title);
    setEditBody(note.body);
    setEditPinned(note.pinned);
    setEditTags(note.tags || []);
    setSaveStatus("saved");
  }

  // Autosave with 800ms debounce, plus reliable flush on tab hide / unload
  useEffect(() => {
    if (!session || !selectedNoteId) return;

    const currentNote = notesRef.current.find((n) => n.id === selectedNoteId);
    if (!currentNote) return;

    if (currentNote.title === editTitle && currentNote.body === editBody) {
      return;
    }

    setSaveStatus("saving");
    const timer = setTimeout(() => {
      autosaveTimerRef.current = null;
      saveNoteDraft(selectedNoteId, editTitle, editBody);
    }, 800);
    autosaveTimerRef.current = timer;

    return () => {
      clearTimeout(timer);
      if (autosaveTimerRef.current === timer) {
        autosaveTimerRef.current = null;
      }
    };
  }, [editTitle, editBody, selectedNoteId, session, saveNoteDraft]);

  useEffect(() => {
    const onUnloadFlush = () => flushPendingSave({ keepalive: true });
    const onVisibilityFlush = () => {
      if (document.visibilityState === "hidden") {
        flushPendingSave({ keepalive: true });
      }
    };
    window.addEventListener("pagehide", onUnloadFlush);
    window.addEventListener("beforeunload", onUnloadFlush);
    document.addEventListener("visibilitychange", onVisibilityFlush);
    return () => {
      window.removeEventListener("pagehide", onUnloadFlush);
      window.removeEventListener("beforeunload", onUnloadFlush);
      document.removeEventListener("visibilitychange", onVisibilityFlush);
    };
  }, [flushPendingSave]);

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
    const prevTags = editTags;
    const updatedTags = [...prevTags, clean];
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
        const data = await res.json().catch(() => ({}));
        setEditTags(prevTags);
        if (res.status === 403 && data.detail?.code === "pro_required") {
          setProPrompt({
            title: "Pro Feature Required",
            message: formatApiError(data, "Tags are a Pro feature."),
          });
        }
      }
    } catch {
      setEditTags(prevTags);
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
    const prevTags = editTags;
    const updatedTags = prevTags.filter((t) => t !== tagToRemove);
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
      } else {
        const data = await res.json().catch(() => ({}));
        setEditTags(prevTags);
        if (res.status === 403 && data.detail?.code === "pro_required") {
          setProPrompt({
            title: "Pro Feature Required",
            message: formatApiError(data, "Tags are a Pro feature."),
          });
        } else {
          setNotice({ tone: "warn", text: formatApiError(data, "Could not update tags. Please try again.") });
        }
      }
    } catch {
      setEditTags(prevTags);
      setNotice({ tone: "warn", text: "Something went wrong. Please try again." });
    }
  }

  async function handleExport(format = "md") {
    if (!session || !selectedNoteId || exporting) return;
    if (!planInfo.pro) {
      setProPrompt({
        title: "Document Export is a Pro Feature",
        message: "Exporting notes to Markdown, HTML, JSON, or PDF is exclusive to CloudNotes Pro. Upgrade to unlock!",
      });
      return;
    }
    if (format === "pdf") {
      try {
        const res = await fetchWithTimeout(`${API}/notes/${selectedNoteId}/export?format=html`, {
          headers: { Authorization: `Bearer ${session.access_token}` },
        });
        if (!res.ok) {
          const data = await res.json().catch(() => ({}));
          if (res.status === 403 && data.detail?.code === "pro_required") {
            setProPrompt({ title: "Pro Feature Required", message: data.detail.message || "Export requires Pro." });
          } else {
            setNotice({ tone: "warn", text: formatApiError(data, "Could not prepare PDF export.") });
          }
          return;
        }
        const htmlDoc = await res.text();
        const win = window.open("", "_blank", "noopener,noreferrer");
        if (win) {
          win.document.open();
          win.document.write(htmlDoc);
          win.document.close();
          win.focus();
          setTimeout(() => win.print(), 250);
        } else {
          setNotice({ tone: "warn", text: "Please allow pop-ups to print/save PDF." });
        }
      } catch {
        setNotice({ tone: "warn", text: "Could not export PDF right now." });
      }
      return;
    }
    setExporting(true);
    try {
      const res = await fetchWithTimeout(`${API}/notes/${selectedNoteId}/export?format=${encodeURIComponent(format)}`, {
        headers: { Authorization: `Bearer ${session.access_token}` },
      });
      if (res.ok) {
        const text = await res.text();
        const mimeMap = {
          md: "text/markdown;charset=utf-8",
          html: "text/html;charset=utf-8",
          json: "application/json;charset=utf-8",
        };
        const blob = new Blob([text], { type: mimeMap[format] || "text/plain;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        const safeName = (editTitle || "note").replace(/[\\/:*?"<>|]/g, "_");
        a.download = `${safeName}.${format}`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      } else {
        const data = await res.json().catch(() => ({}));
        if (res.status === 403 && data.detail?.code === "pro_required") {
          setProPrompt({
            title: "Pro Feature Required",
            message: data.detail.message || "Export is a Pro feature.",
          });
        } else {
          setNotice({ tone: "warn", text: formatApiError(data, "Could not export note.") });
        }
      }
    } catch {
      setNotice({ tone: "warn", text: "Something went wrong. Please try again." });
    } finally {
      setExporting(false);
    }
  }

  async function handleOpenHistory() {
    if (!session || !selectedNoteId) return;
    setVersionModalOpen(true);
    setVersionsLoading(true);
    try {
      const res = await fetchWithTimeout(`${API}/notes/${selectedNoteId}/versions`, {
        headers: { Authorization: `Bearer ${session.access_token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setVersions(data.versions || []);
      } else {
        setVersions([]);
      }
    } catch {
      setVersions([]);
    } finally {
      setVersionsLoading(false);
    }
  }

  async function handleRestoreVersion(versionId) {
    if (!session || !selectedNoteId || restoringVersionId) return;
    setRestoringVersionId(versionId);
    try {
      const res = await fetchWithTimeout(`${API}/notes/${selectedNoteId}/versions/${versionId}/restore`, {
        method: "POST",
        headers: { Authorization: `Bearer ${session.access_token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        setNotes((prev) => prev.map((n) => (n.id === data.id ? data : n)));
        setEditTitle(data.title);
        setEditBody(data.body);
        draftRef.current = { noteId: data.id, title: data.title, body: data.body };
        setSaveStatus("saved");
        setVersionModalOpen(false);
        setNotice({ tone: "ok", text: "Restored selected note version." });
      } else {
        setNotice({ tone: "warn", text: formatApiError(data, "Could not restore version.") });
      }
    } catch {
      setNotice({ tone: "warn", text: "Could not restore version. Please try again." });
    } finally {
      setRestoringVersionId(null);
    }
  }

  async function handleRevokeDevice(targetDeviceId) {
    if (!session) return false;
    setDeviceBusy(true);
    try {
      const res = await fetchWithTimeout(`${API}/devices/${encodeURIComponent(targetDeviceId)}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${session.access_token}` },
      });
      if (res.ok) {
        await fetchDevices();
        return true;
      }
    } catch {
      // ignore
    } finally {
      setDeviceBusy(false);
    }
    return false;
  }

  async function handleUpdateProfileName(name) {
    const { error } = await supabase.auth.updateUser({ data: { full_name: name } });
    if (error) return { ok: false, text: error.message };
    return { ok: true, text: "Display name updated." };
  }

  async function handleUpdatePassword(password) {
    const { error } = await supabase.auth.updateUser({ password });
    if (error) return { ok: false, text: error.message };
    return { ok: true, text: "Password updated successfully." };
  }

  async function handleRequestAccountDeletion() {
    if (!session) return { ok: false, text: "Please sign in first." };
    try {
      const res = await fetchWithTimeout(`${API}/chat/confirm-action`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${session.access_token}`,
        },
        body: JSON.stringify({ action: "request_account_deletion" }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        return { ok: false, text: formatApiError(data, "Could not submit account deletion request.") };
      }
      return {
        ok: true,
        text: `Request submitted (Ticket #${data.ticket_id}). Our human support team will review and confirm via email.`,
      };
    } catch {
      return { ok: false, text: "Could not reach support server right now. Please try again." };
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
      } else if (res.status === 429) {
        setAiError(formatApiError(data, "AI Copilot rate limit reached. Please wait a moment and try again."));
      } else {
        setAiError(formatApiError(data, "Failed to generate note with AI. Please try again."));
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
      setNotice({ tone: "warn", text: "Please write or paste some content in the note first!" });
      return;
    }

    const targetNoteId = selectedNoteId;
    const targetTitle = editTitle;
    const originalBody = editBody;
    setAiAssisting(true);
    setAiAssistOpen(false);

    try {
      const res = await fetchWithTimeout(`${API}/notes/ai-assist`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${session.access_token}`,
        },
        body: JSON.stringify({
          content: originalBody,
          action: action,
        }),
      });

      const data = await res.json().catch(() => ({}));
      if (res.ok && data.result) {
        let proposedBody = originalBody;
        if (action === "summarize") {
          proposedBody = `> **⚡ AI Executive Summary**\n${data.result}\n\n---\n\n${originalBody}`;
        } else if (action === "action_items") {
          proposedBody = `${originalBody}\n\n---\n\n### ✅ Action Items Checklist\n${data.result}`;
        } else {
          proposedBody = data.result;
        }
        setAiAssistPreview({
          noteId: targetNoteId,
          title: targetTitle,
          action,
          originalBody,
          proposedBody,
        });
      } else if (res.status === 429) {
        setNotice({
          tone: "warn",
          text: formatApiError(data, "AI Copilot rate limit reached. Please wait a moment before trying again."),
        });
      } else {
        setNotice({
          tone: "warn",
          text: formatApiError(data, "AI Assist could not complete safely. Your note was kept unchanged."),
        });
      }
    } catch {
      setNotice({
        tone: "warn",
        text: "Could not reach AI Assist right now. Your note was kept unchanged.",
      });
    } finally {
      setAiAssisting(false);
    }
  }

  async function confirmAiAssistPreview() {
    if (!aiAssistPreview) return;
    const { noteId, title, originalBody, proposedBody } = aiAssistPreview;
    setAiAssistPreview(null);
    if (selectedNoteIdRef.current === noteId) {
      setEditBody(proposedBody);
      draftRef.current = { noteId, title, body: proposedBody };
    }
    await saveNoteDraft(noteId, title, proposedBody);
    setNotice({
      tone: "ok",
      text: "AI changes applied to your note.",
      actionLabel: "Undo",
      onAction: async () => {
        if (selectedNoteIdRef.current === noteId) {
          setEditBody(originalBody);
          draftRef.current = { noteId, title, body: originalBody };
        }
        await saveNoteDraft(noteId, title, originalBody);
        setNotice({ tone: "info", text: "Restored your original note before AI Assist." });
      },
    });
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
      setNotice({ tone: "warn", text: formatApiError(data, "Could not initiate checkout. Please try again.") });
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
    <div className="min-h-screen bg-paper text-ink flex flex-col font-sans selection:bg-accent/20 overflow-x-clip">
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
        onOpenAccount={() => {
          setAccountOpen(true);
          fetchDevices();
        }}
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
          onOpenLogin={() => openAuthModal("login")}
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
          onOpenHistory={handleOpenHistory}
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
        key={accountOpen ? session?.user?.id || "account-open" : "account-closed"}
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
        devices={devices}
        deviceLimit={deviceLimit}
        currentDeviceId={deviceInfo.deviceId}
        devicesLoading={devicesLoading}
        onRefreshDevices={fetchDevices}
        onRevokeDevice={handleRevokeDevice}
        onUpdateProfileName={handleUpdateProfileName}
        onUpdatePassword={handleUpdatePassword}
        onRequestAccountDeletion={handleRequestAccountDeletion}
      />

      <VersionHistoryModal
        open={versionModalOpen}
        noteTitle={editTitle}
        versions={versions}
        loading={versionsLoading}
        restoringId={restoringVersionId}
        onRestore={handleRestoreVersion}
        onClose={() => setVersionModalOpen(false)}
      />

      <DeviceLimitModal
        deviceLimitError={deviceLimitError}
        busy={deviceBusy}
        onRevokeAndRetry={async (oldId) => {
          const ok = await handleRevokeDevice(oldId);
          if (ok && session) {
            await registerCurrentDevice(session);
          }
        }}
        onUpgrade={() => {
          setDeviceLimitError(null);
          subscribe();
        }}
        onClose={() => setDeviceLimitError(null)}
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

      <AiAssistPreviewModal
        preview={aiAssistPreview}
        onConfirm={confirmAiAssistPreview}
        onCancel={() => setAiAssistPreview(null)}
      />

      <ChatWidget
        key={session?.user?.id || "guest"}
        session={session}
        onBillingChange={() => refreshSubscription(session, true)}
      />
    </div>
  );
}
