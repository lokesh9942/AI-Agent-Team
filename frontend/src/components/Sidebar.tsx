import { useState, type FormEvent } from "react";
import {
  Bot,
  FileText,
  History,
  LayoutDashboard,
  Loader2,
  MessageSquare,
  MessageSquarePlus,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  RefreshCw,
  Trash2,
  X,
} from "lucide-react";
import type { ConversationSummary, ResearchHistoryItem } from "../types/api";

interface SidebarProps {
  activeView: "dashboard" | "workspace";
  onSelectDashboard: () => void;
  isCollapsed: boolean;
  isMobileOpen: boolean;
  onToggleCollapse: () => void;
  onCloseMobile: () => void;
  onNewResearch: () => void;
  conversations: ConversationSummary[];
  historyItems: ResearchHistoryItem[];
  activeConversationId: string | null;
  activeHistoryId: string | null;
  isLoadingSidebar: boolean;
  sidebarError: string | null;
  onSelectConversation: (conversationId: string) => void;
  onDeleteConversation: (conversationId: string) => Promise<void>;
  onSelectHistoryItem: (researchId: string) => void;
  onDeleteHistoryItem: (researchId: string) => Promise<void>;
  onCreateConversation: (title: string) => Promise<void>;
  onRefreshSidebar: () => void;
  hasMoreConversations?: boolean;
  hasMoreHistory?: boolean;
  isLoadingMore?: boolean;
  onLoadMoreConversations?: () => void;
  onLoadMoreHistory?: () => void;
}

type SidebarTab = "conversations" | "reports";

function formatShortDate(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function Sidebar({
  activeView,
  onSelectDashboard,
  isCollapsed,
  isMobileOpen,
  onToggleCollapse,
  onCloseMobile,
  onNewResearch,
  conversations,
  historyItems,
  activeConversationId,
  activeHistoryId,
  isLoadingSidebar,
  sidebarError,
  onSelectConversation,
  onDeleteConversation,
  onSelectHistoryItem,
  onDeleteHistoryItem,
  onCreateConversation,
  onRefreshSidebar,
  hasMoreConversations = false,
  hasMoreHistory = false,
  isLoadingMore = false,
  onLoadMoreConversations,
  onLoadMoreHistory,
}: SidebarProps) {
  const [activeTab, setActiveTab] = useState<SidebarTab>("conversations");
  const [isCreatingConv, setIsCreatingConv] = useState(false);
  const [newConvTitle, setNewConvTitle] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);
  const [isSubmittingConv, setIsSubmittingConv] = useState(false);
  const [deletingIds, setDeletingIds] = useState<Record<string, boolean>>({});

  const handleDeleteConvClick = async (conversationId: string) => {
    if (deletingIds[conversationId]) return;
    setDeletingIds((prev) => ({ ...prev, [conversationId]: true }));
    try {
      await onDeleteConversation(conversationId);
    } finally {
      setDeletingIds((prev) => {
        const next = { ...prev };
        delete next[conversationId];
        return next;
      });
    }
  };

  const handleDeleteHistoryClick = async (researchId: string) => {
    if (deletingIds[researchId]) return;
    setDeletingIds((prev) => ({ ...prev, [researchId]: true }));
    try {
      await onDeleteHistoryItem(researchId);
    } finally {
      setDeletingIds((prev) => {
        const next = { ...prev };
        delete next[researchId];
        return next;
      });
    }
  };

  const handleCreateSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleaned = newConvTitle.trim();
    if (!cleaned) {
      setCreateError("Please enter a conversation title.");
      return;
    }
    setCreateError(null);
    setIsSubmittingConv(true);
    try {
      await onCreateConversation(cleaned);
      setNewConvTitle("");
      setIsCreatingConv(false);
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "Failed to create conversation.");
    } finally {
      setIsSubmittingConv(false);
    }
  };

  return (
    <>
      {isMobileOpen && (
        <div
          className="fixed inset-0 z-30 bg-slate-950/75 backdrop-blur-xs lg:hidden"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}

      <aside
        aria-label="Sidebar navigation"
        className={`fixed inset-y-0 left-0 z-40 flex flex-col border-r border-slate-800/80 bg-slate-900/95 backdrop-blur-md transition-all duration-200 ease-out lg:static lg:translate-x-0 ${
          isMobileOpen ? "translate-x-0" : "-translate-x-full"
        } ${isCollapsed ? "lg:w-20" : "w-80"}`}
      >
        {/* Brand Header & Collapse Control */}
        <div
          className={`flex shrink-0 items-center border-b border-slate-800/80 ${
            isCollapsed
              ? "h-16 justify-between px-3.5 lg:h-auto lg:flex-col lg:justify-center lg:gap-2.5 lg:px-2 lg:py-3"
              : "h-16 justify-between px-3.5"
          }`}
        >
          <div className="flex items-center gap-2.5 overflow-hidden">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-md shadow-indigo-950/60">
              <Bot className="h-5 w-5" />
            </div>
            <div className={`min-w-0 transition-opacity ${isCollapsed ? "lg:hidden" : ""}`}>
              <h1 className="truncate text-sm font-semibold tracking-tight text-slate-100">
                AI Agent Team
              </h1>
              <p className="truncate text-[11px] text-slate-400">Smart Research Assistant</p>
            </div>
          </div>

          <button
            type="button"
            onClick={onToggleCollapse}
            title={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-label={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            className="hidden h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-800 hover:text-slate-100 lg:inline-flex"
          >
            {isCollapsed ? (
              <PanelLeftOpen className="h-4 w-4" />
            ) : (
              <PanelLeftClose className="h-4 w-4" />
            )}
          </button>

          <button
            type="button"
            onClick={onCloseMobile}
            aria-label="Close sidebar"
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-800 hover:text-slate-100 lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Primary Action Buttons */}
        <div className="shrink-0 space-y-2 p-3">
          <button
            type="button"
            onClick={() => {
              onSelectDashboard();
              onCloseMobile();
            }}
            title="Dashboard"
            className={`flex w-full items-center justify-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-medium transition ${
              activeView === "dashboard"
                ? "border-indigo-500/40 bg-indigo-500/15 text-indigo-200"
                : "border-slate-800 bg-slate-900/70 text-slate-300 hover:border-slate-700 hover:bg-slate-800/80 hover:text-slate-100"
            } ${isCollapsed ? "lg:px-0" : ""}`}
          >
            <LayoutDashboard className="h-4 w-4 shrink-0" />
            <span className={isCollapsed ? "lg:hidden" : ""}>Dashboard</span>
          </button>

          <button
            type="button"
            onClick={() => {
              onNewResearch();
              onCloseMobile();
            }}
            title="New Research"
            className={`flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-3.5 py-2.5 text-sm font-medium text-white shadow-sm shadow-indigo-950/50 transition hover:bg-indigo-500 active:scale-[0.99] ${
              isCollapsed ? "lg:px-0" : ""
            }`}
          >
            <Plus className="h-4 w-4 shrink-0" />
            <span className={isCollapsed ? "lg:hidden" : ""}>New Research</span>
          </button>

          {!isCollapsed && (
            <button
              type="button"
              onClick={() => {
                setActiveTab("conversations");
                setIsCreatingConv((prev) => !prev);
                setCreateError(null);
              }}
              className="flex w-full items-center justify-center gap-2 rounded-xl border border-slate-800 bg-slate-900/70 px-3 py-2 text-xs font-medium text-slate-300 transition hover:border-slate-700 hover:bg-slate-800/80 hover:text-slate-100"
            >
              <MessageSquarePlus className="h-3.5 w-3.5" />
              <span>New Conversation</span>
            </button>
          )}

          {isCreatingConv && !isCollapsed && (
            <form
              onSubmit={handleCreateSubmit}
              className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/80 p-2.5 animate-fade-slide-up"
            >
              <input
                type="text"
                value={newConvTitle}
                onChange={(e) => {
                  setNewConvTitle(e.target.value);
                  if (createError) setCreateError(null);
                }}
                placeholder="Conversation title..."
                maxLength={255}
                autoFocus
                className="w-full rounded-lg border border-slate-700/80 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
              />
              {createError && <p className="text-[11px] text-rose-400">{createError}</p>}
              <div className="flex items-center justify-end gap-1.5">
                <button
                  type="button"
                  onClick={() => {
                    setIsCreatingConv(false);
                    setCreateError(null);
                  }}
                  className="rounded-lg px-2 py-1 text-[11px] text-slate-400 hover:bg-slate-800 hover:text-slate-200"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmittingConv}
                  className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
                >
                  {isSubmittingConv && <Loader2 className="h-3 w-3 animate-spin" />}
                  Create
                </button>
              </div>
            </form>
          )}
        </div>

        {/* Collapsed Quick Icons */}
        {isCollapsed && (
          <div className="hidden flex-1 flex-col items-center gap-3 pt-2 lg:flex">
            <button
              type="button"
              onClick={() => {
                setActiveTab("conversations");
                onToggleCollapse();
              }}
              title={`Previous conversations (${conversations.length})`}
              className="flex h-10 w-10 items-center justify-center rounded-xl text-slate-400 transition hover:bg-slate-800 hover:text-slate-100"
            >
              <MessageSquare className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => {
                setActiveTab("reports");
                onToggleCollapse();
              }}
              title={`Saved reports (${historyItems.length})`}
              className="flex h-10 w-10 items-center justify-center rounded-xl text-slate-400 transition hover:bg-slate-800 hover:text-slate-100"
            >
              <History className="h-4 w-4" />
            </button>
          </div>
        )}

        {/* Expanded History Tabs & Lists */}
        <div className={`flex min-h-0 flex-1 flex-col ${isCollapsed ? "lg:hidden" : ""}`}>
          <div className="flex items-center justify-between border-y border-slate-800/80 px-3 py-2">
            <div className="flex rounded-lg bg-slate-950/80 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setActiveTab("conversations")}
                className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition ${
                  activeTab === "conversations"
                    ? "bg-slate-800 text-slate-100 shadow-xs"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <MessageSquare className="h-3.5 w-3.5" />
                <span>Chats ({conversations.length})</span>
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("reports")}
                className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition ${
                  activeTab === "reports"
                    ? "bg-slate-800 text-slate-100 shadow-xs"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <FileText className="h-3.5 w-3.5" />
                <span>Reports ({historyItems.length})</span>
              </button>
            </div>

            <button
              type="button"
              onClick={onRefreshSidebar}
              title="Refresh history"
              aria-label="Refresh history"
              className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-slate-200"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isLoadingSidebar ? "animate-spin" : ""}`} />
            </button>
          </div>

          <div className="flex-1 overflow-y-auto px-2.5 py-2.5">
            {sidebarError && (
              <div className="mb-2.5 rounded-xl border border-rose-500/30 bg-rose-950/30 p-2.5 text-xs text-rose-200">
                <p>{sidebarError}</p>
                <button
                  type="button"
                  onClick={onRefreshSidebar}
                  className="mt-1.5 text-[11px] font-medium text-rose-300 underline hover:text-rose-100"
                >
                  Retry loading
                </button>
              </div>
            )}

            {isLoadingSidebar && conversations.length === 0 && historyItems.length === 0 ? (
              <div className="space-y-2 px-1">
                {[1, 2, 3].map((slot) => (
                  <div
                    key={slot}
                    className="h-12 animate-pulse rounded-xl border border-slate-800/60 bg-slate-800/40"
                  />
                ))}
              </div>
            ) : activeTab === "conversations" ? (
              conversations.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-800 px-3 py-6 text-center">
                  <MessageSquare className="mx-auto mb-2 h-5 w-5 text-slate-600" />
                  <p className="text-xs font-medium text-slate-400">No conversations yet</p>
                  <p className="mt-1 text-[11px] text-slate-500">
                    Ask a research question or create a new conversation above.
                  </p>
                </div>
              ) : (
                <ul className="space-y-1.5">
                  {conversations.map((conv) => {
                    const isActive = conv.id === activeConversationId;
                    return (
                      <li key={conv.id}>
                        <div
                          className={`group flex items-center justify-between gap-2 rounded-xl border px-2.5 py-2 transition ${
                            isActive
                              ? "border-indigo-500/40 bg-indigo-500/15 text-slate-100"
                              : "border-transparent bg-transparent text-slate-300 hover:border-slate-800 hover:bg-slate-800/50"
                          }`}
                        >
                          <button
                            type="button"
                            onClick={() => {
                              onSelectConversation(conv.id);
                              onCloseMobile();
                            }}
                            className="min-w-0 flex-1 text-left"
                          >
                            <p className="truncate text-xs font-medium text-slate-100">
                              {conv.title}
                            </p>
                            <p className="mt-0.5 flex items-center gap-2 text-[11px] text-slate-400">
                              <span>
                                {conv.message_count} {conv.message_count === 1 ? "msg" : "msgs"}
                              </span>
                              <span>·</span>
                              <span>{formatShortDate(conv.updated_at)}</span>
                            </p>
                          </button>

                          <button
                            type="button"
                            disabled={Boolean(deletingIds[conv.id])}
                            onClick={(e) => {
                              e.stopPropagation();
                              void handleDeleteConvClick(conv.id);
                            }}
                            title="Delete conversation"
                            aria-label={`Delete conversation ${conv.title}`}
                            className="rounded-lg p-1 text-slate-500 opacity-70 transition hover:bg-rose-500/15 hover:text-rose-300 group-hover:opacity-100 disabled:cursor-not-allowed disabled:opacity-50"
                          >
                            {deletingIds[conv.id] ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin text-rose-300" />
                            ) : (
                              <Trash2 className="h-3.5 w-3.5" />
                            )}
                          </button>
                        </div>
                      </li>
                    );
                  })}
                  {hasMoreConversations && onLoadMoreConversations && (
                    <li className="pt-1">
                      <button
                        type="button"
                        onClick={onLoadMoreConversations}
                        disabled={isLoadingMore}
                        className="flex w-full items-center justify-center gap-1.5 rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-1.5 text-xs font-medium text-slate-400 transition hover:border-slate-700 hover:text-slate-200 disabled:opacity-60"
                      >
                        {isLoadingMore && <Loader2 className="h-3 w-3 animate-spin" />}
                        <span>{isLoadingMore ? "Loading..." : "Load older chats"}</span>
                      </button>
                    </li>
                  )}
                </ul>
              )
            ) : historyItems.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-800 px-3 py-6 text-center">
                <FileText className="mx-auto mb-2 h-5 w-5 text-slate-600" />
                <p className="text-xs font-medium text-slate-400">No saved reports yet</p>
                <p className="mt-1 text-[11px] text-slate-500">
                  Generated reports save here automatically when persisted by the backend.
                </p>
              </div>
            ) : (
              <ul className="space-y-1.5">
                {historyItems.map((item) => {
                  const isActive = item.id === activeHistoryId && !activeConversationId;
                  return (
                    <li key={item.id}>
                      <div
                        className={`group flex items-center justify-between gap-2 rounded-xl border px-2.5 py-2 transition ${
                          isActive
                            ? "border-indigo-500/40 bg-indigo-500/15 text-slate-100"
                            : "border-transparent bg-transparent text-slate-300 hover:border-slate-800 hover:bg-slate-800/50"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => {
                            onSelectHistoryItem(item.id);
                            onCloseMobile();
                          }}
                          className="min-w-0 flex-1 text-left"
                        >
                          <p className="truncate text-xs font-medium text-slate-100">{item.title}</p>
                          <p className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-400">
                            <span
                              className={
                                item.web_search_used ? "text-emerald-400" : "text-slate-400"
                              }
                            >
                              {item.web_search_used ? "Web + AI" : "Gemini"}
                            </span>
                            <span>·</span>
                            <span>{formatShortDate(item.created_at)}</span>
                          </p>
                        </button>

                        <button
                          type="button"
                          disabled={Boolean(deletingIds[item.id])}
                          onClick={(e) => {
                            e.stopPropagation();
                            void handleDeleteHistoryClick(item.id);
                          }}
                          title="Delete saved report"
                          aria-label={`Delete report ${item.title}`}
                          className="rounded-lg p-1 text-slate-500 opacity-70 transition hover:bg-rose-500/15 hover:text-rose-300 group-hover:opacity-100 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          {deletingIds[item.id] ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin text-rose-300" />
                          ) : (
                            <Trash2 className="h-3.5 w-3.5" />
                          )}
                        </button>
                      </div>
                    </li>
                  );
                })}
                {hasMoreHistory && onLoadMoreHistory && (
                  <li className="pt-1">
                    <button
                      type="button"
                      onClick={onLoadMoreHistory}
                      disabled={isLoadingMore}
                      className="flex w-full items-center justify-center gap-1.5 rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-1.5 text-xs font-medium text-slate-400 transition hover:border-slate-700 hover:text-slate-200 disabled:opacity-60"
                    >
                      {isLoadingMore && <Loader2 className="h-3 w-3 animate-spin" />}
                      <span>{isLoadingMore ? "Loading..." : "Load older reports"}</span>
                    </button>
                  </li>
                )}
              </ul>
            )}
          </div>
        </div>
      </aside>
    </>
  );
}
