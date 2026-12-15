import { useState } from "react";
import MarkdownView from "./MarkdownView";
import { Spinner, LoadingNotice } from "./Spinner";

export default function NotesWorkspace({
  session,
  planInfo,
  busy,
  onSubscribe,
  onOpenLogin,
  onOpenSignup,
  searchQuery,
  setSearchQuery,
  creatingNote,
  onCreateNote,
  onOpenAiModal,
  notesLoading,
  notes,
  selectedNoteId,
  onSelectNote,
  deletingNoteId,
  onDeleteNote,
  guestTitle,
  setGuestTitle,
  guestBody,
  setGuestBody,
  editTitle,
  setEditTitle,
  editBody,
  setEditBody,
  saveStatus,
  editPinned,
  onTogglePin,
  aiAssistOpen,
  setAiAssistOpen,
  aiAssisting,
  onAiAssist,
  exporting,
  onExport,
  onOpenHistory,
  editTags,
  onRemoveTag,
  tagInput,
  setTagInput,
  onAddTag,
  previewMode,
  setPreviewMode,
  wordCount,
  charCount,
}) {
  const [exportOpen, setExportOpen] = useState(false);
  const [guestPreview, setGuestPreview] = useState(false);
  const openLogin = onOpenLogin || onOpenSignup;
  return (
    <section id="demo" className="rounded-3xl border border-line bg-white p-6 md:p-8 shadow-sm space-y-6 scroll-mt-24">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-line pb-4">
        <div>
          <div className="inline-flex items-center gap-2 text-xs font-bold text-accent uppercase tracking-wider mb-1">
            <span>CloudNotes Workspace</span>
          </div>
          <h2 className="font-display text-2xl font-bold text-ink">Your Live Notes & Documents</h2>
          <p className="text-xs text-muted">
            Fast Markdown editor with automatic 800ms debounce cloud autosave, search, tags, and pinning.
          </p>
        </div>

        <div className="flex items-center gap-3">
          {session ? (
            <div className="flex items-center gap-2 bg-paper px-3.5 py-1.5 rounded-xl border border-line text-xs">
              <span className="text-muted">Usage:</span>
              <span className="font-bold text-ink font-mono">
                {planInfo.count} {planInfo.limit ? `/ ${planInfo.limit} notes` : "notes (Unlimited)"}
              </span>
              {!planInfo.pro && (
                <button
                  onClick={onSubscribe}
                  disabled={busy}
                  className="ml-2 px-2.5 py-0.5 rounded-md bg-accent text-white text-[11px] font-bold hover:bg-accent-dark transition shadow-sm"
                >
                  Upgrade
                </button>
              )}
            </div>
          ) : (
            <div className="flex items-center gap-2 bg-amber-50 text-amber-900 border border-amber-200 px-3.5 py-1.5 rounded-xl text-xs font-medium flex-wrap sm:flex-nowrap">
              <span>Guest Mode (Not Saved)</span>
              <button
                type="button"
                onClick={openLogin}
                className="ml-1 font-bold underline hover:opacity-80 whitespace-nowrap cursor-pointer"
              >
                Sign In
              </button>
            </div>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-12 gap-6 items-start">
        {/* Left Column: Notes List & Search Sidebar */}
        <div className="md:col-span-4 bg-paper/60 rounded-2xl border border-line p-4 space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 min-w-[160px]">
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search notes (?q=)…"
                className="w-full bg-white rounded-xl px-3 py-2 text-xs border border-line text-ink placeholder:text-muted focus:outline-none focus:border-accent"
              />
              {searchQuery && (
                <button
                  onClick={() => setSearchQuery("")}
                  className="absolute right-2.5 top-2 text-muted hover:text-ink text-xs"
                >
                  ✕
                </button>
              )}
            </div>
            <button
              type="button"
              disabled={creatingNote}
              onClick={onCreateNote}
              className="px-3 py-2 rounded-xl bg-[#635BFF] text-white text-xs font-semibold hover:bg-[#5248F5] transition flex items-center gap-1.5 shadow-xs shrink-0 cursor-pointer disabled:opacity-70"
              title="Create new blank note"
            >
              {creatingNote ? (
                <>
                  <Spinner size="xs" className="text-white" />
                  <span className="hidden sm:inline">Wait…</span>
                </>
              ) : (
                <>
                  <span>+</span>
                  <span className="hidden sm:inline">New</span>
                </>
              )}
            </button>
            <button
              type="button"
              onClick={() => {
                if (!session) {
                  onOpenSignup();
                } else {
                  onOpenAiModal();
                }
              }}
              className="px-3 py-2 rounded-xl bg-[#0F172A] hover:bg-slate-800 text-white text-xs font-semibold transition flex items-center gap-1.5 shadow-xs shrink-0 cursor-pointer"
              title="Generate structured note with AI"
            >
              <svg className="w-3.5 h-3.5 text-[#38BDF8]" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" d="M9.813 15.904L9 18.75l-.813-2.846a4.5 4.5 0 00-3.09-3.09L2.25 12l2.846-.813a4.5 4.5 0 003.09-3.09L9 5.25l.813 2.846a4.5 4.5 0 003.09 3.09L15.75 12l-2.846.813a4.5 4.5 0 00-3.09 3.09z" />
              </svg>
              <span className="hidden sm:inline">AI Draft</span>
            </button>
          </div>

          <div className="space-y-2 max-h-[480px] overflow-y-auto pr-1">
            {notesLoading ? (
              <LoadingNotice message="Loading your notes — please wait a moment…" />
            ) : !session ? (
              <div className="p-5 rounded-xl border border-dashed border-[#E2E8F0] bg-white text-center space-y-3">
                <p className="text-xs text-[#64748B] leading-relaxed">
                  You are in guest preview mode. Sign in to save and sync your notes across devices.
                </p>
                <button
                  type="button"
                  onClick={openLogin}
                  className="px-4 py-2 rounded-xl bg-[#635BFF] text-white text-xs font-semibold hover:bg-[#5248F5] transition cursor-pointer"
                >
                  Sign In to Save Notes
                </button>
              </div>
            ) : notes.length === 0 ? (
              <div className="py-8 text-center text-xs text-[#64748B] space-y-2">
                <p>{searchQuery ? `No notes matching "${searchQuery}"` : "No notes yet."}</p>
                <button
                  type="button"
                  onClick={onCreateNote}
                  className="text-[#635BFF] font-semibold hover:underline cursor-pointer"
                >
                  Create your first note →
                </button>
              </div>
            ) : (
              notes.map((n) => {
                const isSelected = n.id === selectedNoteId;
                return (
                  <div
                    key={n.id}
                    onClick={() => onSelectNote(n)}
                    className={`p-3 rounded-xl border cursor-pointer transition text-left relative group ${
                      isSelected
                        ? "bg-white border-[#635BFF] shadow-xs ring-1 ring-[#635BFF]/15"
                        : "bg-white/80 border-[#E2E8F0] hover:bg-white hover:border-slate-300"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2 mb-1">
                      <div className="flex items-center gap-1.5 min-w-0">
                        {n.pinned && (
                          <span className="h-1.5 w-1.5 rounded-full bg-[#635BFF] shrink-0" title="Pinned to top" />
                        )}
                        <h4 className="font-semibold text-xs text-[#0F172A] truncate">
                          {n.title || "Untitled Note"}
                        </h4>
                      </div>
                      <button
                        type="button"
                        disabled={deletingNoteId === n.id}
                        onClick={(e) => onDeleteNote(n.id, e)}
                        className={`text-[#64748B] hover:text-rose-600 transition p-1 text-xs shrink-0 cursor-pointer ${
                          deletingNoteId === n.id ? "opacity-100" : "opacity-0 group-hover:opacity-100"
                        }`}
                        title="Delete note"
                      >
                        {deletingNoteId === n.id ? (
                          <Spinner size="xs" className="text-rose-500" />
                        ) : (
                          <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" strokeWidth="1.8" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" d="M14.74 9l-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 01-2.244 2.077H8.084a2.25 2.25 0 01-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 00-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 013.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 00-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 00-7.5 0" />
                          </svg>
                        )}
                      </button>
                    </div>

                    <p className="text-[11px] text-[#64748B] line-clamp-2 leading-relaxed mb-2 font-mono">
                      {n.body || "No content…"}
                    </p>

                    <div className="flex items-center justify-between gap-1 text-[10px] text-[#64748B]">
                      <span>
                        {n.updated_at
                          ? new Date(n.updated_at).toLocaleDateString([], {
                              month: "short",
                              day: "numeric",
                            })
                          : "Just now"}
                      </span>
                      {n.tags && n.tags.length > 0 && (
                        <div className="flex items-center gap-1 overflow-hidden">
                          {n.tags.slice(0, 2).map((t, i) => (
                            <span
                              key={i}
                              className="px-1.5 py-0.2 rounded bg-[#F8FAFC] border border-[#E2E8F0] text-[#64748B] font-mono"
                            >
                              #{t}
                            </span>
                          ))}
                          {n.tags.length > 2 && <span>+{n.tags.length - 2}</span>}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Right Column: Note Editor */}
        <div className="md:col-span-8 bg-[#F8FAFC] rounded-2xl p-6 border border-[#E2E8F0] space-y-4">
          {!session ? (
            <div className="space-y-4">
              <div className="p-3 bg-indigo-50/70 rounded-xl border border-indigo-200 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 sm:gap-3 text-xs">
                <span className="text-[#0F172A] font-medium leading-relaxed">
                  Guest Preview: Test Markdown, KaTeX, and code blocks locally. Sign in to sync notes and billing permanently.
                </span>
                <button
                  type="button"
                  onClick={openLogin}
                  className="px-3 py-1.5 rounded-lg bg-[#635BFF] text-white font-semibold hover:bg-[#5248F5] transition shrink-0 self-start sm:self-auto whitespace-nowrap cursor-pointer"
                >
                  Sign In to Save
                </button>
              </div>

              <input
                type="text"
                value={guestTitle}
                onChange={(e) => setGuestTitle(e.target.value)}
                className="text-base sm:text-xl font-bold tracking-tight text-[#0F172A] bg-transparent focus:outline-none w-full min-w-0"
                placeholder="Guest Note Title…"
              />

              <div className="flex gap-1 text-[11px] font-bold">
                <button
                  type="button"
                  onClick={() => setGuestPreview(false)}
                  className={`px-3 py-1 rounded-lg cursor-pointer ${!guestPreview ? "bg-accent text-white" : "bg-white border border-line text-muted"}`}
                >
                  Edit
                </button>
                <button
                  type="button"
                  onClick={() => setGuestPreview(true)}
                  className={`px-3 py-1 rounded-lg cursor-pointer ${guestPreview ? "bg-accent text-white" : "bg-white border border-line text-muted"}`}
                >
                  Preview
                </button>
              </div>

              {guestPreview ? (
                <div className="w-full bg-white rounded-xl border border-[#E2E8F0] p-4 min-h-[220px]">
                  <MarkdownView>{guestBody}</MarkdownView>
                </div>
              ) : (
                <textarea
                  rows={10}
                  value={guestBody}
                  onChange={(e) => setGuestBody(e.target.value)}
                  className="w-full bg-white rounded-xl border border-[#E2E8F0] p-4 font-sans text-xs leading-relaxed text-[#0F172A] focus:outline-none focus:border-[#635BFF] resize-none"
                  placeholder="Start typing in Markdown, $E = mc^2$, or ```js code blocks…"
                />
              )}

              <div className="flex items-center justify-between text-[11px] text-[#64748B] font-mono">
                <span>{wordCount} words · {charCount} characters</span>
                <span className="text-[#635BFF] font-semibold">Guest Session (Local)</span>
              </div>
            </div>
          ) : selectedNoteId ? (
            <div className="space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-[#E2E8F0] pb-3">
                <input
                  type="text"
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  className="text-base sm:text-xl font-bold tracking-tight text-[#0F172A] bg-transparent focus:outline-none flex-1 min-w-0"
                  placeholder="Note Title…"
                />

                <div className="flex items-center gap-2 shrink-0 flex-wrap">
                  <div className="text-xs font-mono pr-1">
                    {saveStatus === "saving" && (
                      <span className="text-amber-600 font-medium flex items-center gap-1.5">
                        <span className="h-2 w-2 rounded-full bg-amber-500 animate-pulse" />
                        Saving…
                      </span>
                    )}
                    {saveStatus === "saved" && (
                      <span className="text-emerald-700 font-semibold flex items-center gap-1.5">
                        <span className="h-2 w-2 rounded-full bg-emerald-500" />
                        Saved
                      </span>
                    )}
                    {saveStatus === "error" && (
                      <span className="text-rose-600 font-medium flex items-center gap-1.5">
                        <span className="h-2 w-2 rounded-full bg-rose-500" />
                        Error saving
                      </span>
                    )}
                    {saveStatus === "idle" && <span className="text-[#64748B]">Ready</span>}
                  </div>

                  <button
                    type="button"
                    onClick={onTogglePin}
                    className={`px-3 py-1.5 rounded-xl border text-xs font-semibold transition flex items-center gap-1.5 cursor-pointer ${
                      editPinned
                        ? "bg-indigo-50 border-[#635BFF] text-[#635BFF]"
                        : "bg-white border-[#E2E8F0] text-[#64748B] hover:text-[#0F172A]"
                    }`}
                    title={planInfo.pro ? "Toggle Pin" : "Pinning requires Pro"}
                  >
                    <span>{editPinned ? "Pinned" : "Pin"}</span>
                  </button>

                  <div className="relative">
                    <button
                      type="button"
                      onClick={() => setAiAssistOpen(!aiAssistOpen)}
                      disabled={aiAssisting}
                      className="px-3 py-1.5 rounded-xl border border-indigo-200 bg-indigo-50 text-[#635BFF] hover:bg-indigo-100 text-xs font-semibold transition flex items-center gap-1.5 cursor-pointer disabled:opacity-70"
                      title="CloudNotes AI Copilot"
                    >
                      {aiAssisting ? (
                        <Spinner size="xs" className="text-[#635BFF]" />
                      ) : (
                        <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M9.813 15.904L9 18.75l-.813-2.846a4.5 4.5 0 00-3.09-3.09L2.25 12l2.846-.813a4.5 4.5 0 003.09-3.09L9 5.25l.813 2.846a4.5 4.5 0 003.09 3.09L15.75 12l-2.846.813a4.5 4.5 0 00-3.09 3.09z" />
                        </svg>
                      )}
                      <span>{aiAssisting ? "Please wait…" : "AI Copilot"}</span>
                    </button>

                    {aiAssistOpen && (
                      <div className="absolute right-0 mt-1.5 w-52 bg-white rounded-2xl border border-[#E2E8F0] shadow-xl py-1.5 z-30 text-xs">
                        <div className="px-3 py-1.5 text-[10px] uppercase font-semibold tracking-wider text-[#64748B] border-b border-[#E2E8F0]">
                          AI Note Assistant
                        </div>
                        <button
                          type="button"
                          onClick={() => onAiAssist("summarize")}
                          className="w-full text-left px-3.5 py-2 hover:bg-[#F8FAFC] transition flex items-center gap-2 text-[#0F172A] font-medium cursor-pointer"
                        >
                          Generate Summary
                        </button>
                        <button
                          type="button"
                          onClick={() => onAiAssist("polish")}
                          className="w-full text-left px-3.5 py-2 hover:bg-[#F8FAFC] transition flex items-center gap-2 text-[#0F172A] font-medium cursor-pointer"
                        >
                          Polish & Format Markdown
                        </button>
                        <button
                          type="button"
                          onClick={() => onAiAssist("action_items")}
                          className="w-full text-left px-3.5 py-2 hover:bg-[#F8FAFC] transition flex items-center gap-2 text-[#0F172A] font-medium cursor-pointer"
                        >
                          Extract Action Checklist
                        </button>
                        <button
                          type="button"
                          onClick={() => onAiAssist("expand")}
                          className="w-full text-left px-3.5 py-2 hover:bg-[#F8FAFC] transition flex items-center gap-2 text-[#0F172A] font-medium cursor-pointer"
                        >
                          Expand Key Concepts
                        </button>
                      </div>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={onOpenHistory}
                    className="px-3 py-1.5 rounded-xl border border-[#E2E8F0] bg-white hover:bg-[#F8FAFC] text-xs font-semibold text-[#0F172A] transition flex items-center gap-1.5 cursor-pointer"
                    title="View and restore saved versions"
                  >
                    <span>History</span>
                  </button>

                  <div className="relative">
                    <button
                      type="button"
                      disabled={exporting}
                      onClick={() => setExportOpen((v) => !v)}
                      className="px-3 py-1.5 rounded-xl border border-[#E2E8F0] bg-white hover:bg-[#F8FAFC] text-xs font-semibold text-[#0F172A] transition flex items-center gap-1.5 cursor-pointer disabled:opacity-70"
                      title={planInfo.pro ? "Export note" : "Export requires Pro"}
                    >
                      {exporting && <Spinner size="xs" className="text-[#635BFF]" />}
                      <span>{exporting ? "Exporting…" : "Export ▾"}</span>
                    </button>
                    {exportOpen && (
                      <div className="absolute right-0 mt-1.5 w-44 bg-white rounded-2xl border border-[#E2E8F0] shadow-xl py-1.5 z-30 text-xs">
                        {[
                          { fmt: "md", label: "Markdown (.md)" },
                          { fmt: "html", label: "HTML Document (.html)" },
                          { fmt: "json", label: "JSON Archive (.json)" },
                          { fmt: "pdf", label: "Print / Save PDF" },
                        ].map((opt) => (
                          <button
                            key={opt.fmt}
                            type="button"
                            onClick={() => {
                              setExportOpen(false);
                              onExport(opt.fmt);
                            }}
                            className="w-full text-left px-3.5 py-2 hover:bg-[#F8FAFC] transition text-[#0F172A] font-medium cursor-pointer"
                          >
                            {opt.label}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  <button
                    type="button"
                    disabled={deletingNoteId === selectedNoteId}
                    onClick={(e) => onDeleteNote(selectedNoteId, e)}
                    className="p-1.5 rounded-xl border border-[#E2E8F0] bg-white hover:border-rose-300 hover:text-rose-600 text-[#64748B] transition text-xs cursor-pointer disabled:opacity-60"
                    title="Delete note"
                  >
                    {deletingNoteId === selectedNoteId ? (
                      <Spinner size="xs" className="text-rose-500" />
                    ) : (
                      <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" strokeWidth="1.8" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M14.74 9l-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 01-2.244 2.077H8.084a2.25 2.25 0 01-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 00-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 013.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 00-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 00-7.5 0" />
                      </svg>
                    )}
                  </button>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                {editTags.map((t, idx) => (
                  <span
                    key={idx}
                    className="px-2 py-0.5 rounded-md bg-white border border-line text-ink font-mono text-[11px] flex items-center gap-1 shadow-2xs"
                  >
                    #{t}
                    <button
                      onClick={() => onRemoveTag(t)}
                      className="text-muted hover:text-rose-600 ml-0.5 font-bold"
                      title="Remove tag"
                    >
                      ×
                    </button>
                  </span>
                ))}
                <div className="flex items-center gap-1">
                  <input
                    type="text"
                    value={tagInput}
                    onChange={(e) => setTagInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        onAddTag(tagInput);
                      }
                    }}
                    placeholder="+ add tag (Enter)"
                    className="bg-transparent border-b border-line px-1.5 py-0.5 text-[11px] font-mono text-ink placeholder:text-muted focus:outline-none focus:border-accent w-28"
                  />
                  {tagInput && (
                    <button
                      onClick={() => onAddTag(tagInput)}
                      className="text-[11px] text-accent font-bold hover:underline"
                    >
                      Add
                    </button>
                  )}
                </div>
              </div>

              <div className="flex gap-1 text-[11px] font-bold">
                <button
                  onClick={() => setPreviewMode(true)}
                  className={`px-3 py-1 rounded-lg ${previewMode ? "bg-accent text-white" : "bg-paper text-muted"}`}
                >
                  Preview
                </button>
                <button
                  onClick={() => setPreviewMode(false)}
                  className={`px-3 py-1 rounded-lg ${!previewMode ? "bg-accent text-white" : "bg-paper text-muted"}`}
                >
                  Edit
                </button>
              </div>

              {aiAssisting && (
                <LoadingNotice inline message="AI Copilot is writing — please wait a moment…" />
              )}

              {previewMode ? (
                <MarkdownView>{editBody}</MarkdownView>
              ) : (
                <textarea
                  rows={10}
                  value={editBody}
                  onChange={(e) => setEditBody(e.target.value)}
                  className="w-full bg-transparent font-sans text-xs leading-relaxed text-ink focus:outline-none resize-none pt-2"
                  placeholder="Write your note in Markdown here…"
                />
              )}

              <div className="flex items-center justify-between text-[11px] text-muted border-t border-line/60 pt-3 font-mono">
                <span>{wordCount} words • {charCount} characters</span>
                <span className="text-emerald-700 font-semibold">● Cloud Database Synced</span>
              </div>
            </div>
          ) : notesLoading ? (
            <div className="py-16">
              <LoadingNotice message="Loading your workspace — please wait a moment…" />
            </div>
          ) : (
            <div className="py-20 text-center space-y-3">
              <p className="text-muted text-xs">No note selected.</p>
              <button
                disabled={creatingNote}
                onClick={onCreateNote}
                className="px-4 py-2 rounded-xl bg-accent text-white text-xs font-bold hover:bg-accent-dark transition shadow-md shadow-accent/20 inline-flex items-center gap-1.5 disabled:opacity-70"
              >
                {creatingNote && <Spinner size="xs" className="text-white" />}
                <span>{creatingNote ? "Please wait…" : "+ Create New Note"}</span>
              </button>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
