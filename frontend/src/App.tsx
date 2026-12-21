import { useCallback, useEffect, useState } from "react";
import { Menu, Server } from "lucide-react";
import { ChatThread, type ThreadTurn } from "./components/ChatThread";
import { PromptInput } from "./components/PromptInput";
import { Sidebar } from "./components/Sidebar";
import {
  API_BASE_URL,
  addConversationMessage,
  checkHealth,
  createConversation,
  deleteConversation,
  deleteHistoryItem,
  getConversationDetail,
  getHistoryItem,
  listConversations,
  listHistory,
  runResearch,
  runWorkflow,
} from "./services/api";
import type {
  ConversationMessage,
  ConversationSummary,
  ExecutionMode,
  ResearchHistoryItem,
  WebSearchToggle,
} from "./types/api";

function webSearchParam(toggle: WebSearchToggle): boolean | null {
  if (toggle === "on") return true;
  if (toggle === "off") return false;
  return null;
}

function buildConversationTitle(question: string): string {
  const collapsed = question.trim().replace(/\s+/g, " ");
  return collapsed.length > 60 ? `${collapsed.slice(0, 57)}...` : collapsed;
}

export function App() {
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false);

  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [historyItems, setHistoryItems] = useState<ResearchHistoryItem[]>([]);
  const [isLoadingSidebar, setIsLoadingSidebar] = useState(true);
  const [sidebarError, setSidebarError] = useState<string | null>(null);

  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [activeConversationTitle, setActiveConversationTitle] = useState<string | null>(null);
  const [activeMessages, setActiveMessages] = useState<ConversationMessage[] | null>(null);
  const [linkedReportsById, setLinkedReportsById] = useState<Record<string, ResearchHistoryItem>>({});

  const [selectedHistoryReport, setSelectedHistoryReport] = useState<ResearchHistoryItem | null>(null);
  const [sessionTurns, setSessionTurns] = useState<ThreadTurn[]>([]);

  const [questionInput, setQuestionInput] = useState("");
  const [executionMode, setExecutionMode] = useState<ExecutionMode>("research");
  const [webSearch, setWebSearch] = useState<WebSearchToggle>("auto");
  const [isLoadingThread, setIsLoadingThread] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [requestError, setRequestError] = useState<string | null>(null);

  const loadSidebarData = useCallback(async () => {
    setIsLoadingSidebar(true);
    setSidebarError(null);
    try {
      const [healthResult, convResult, histResult] = await Promise.all([
        checkHealth(),
        listConversations(40, 0),
        listHistory(40, 0),
      ]);
      setBackendOnline(healthResult.status === "ok");
      setConversations(convResult.items);
      setHistoryItems(histResult.items);
    } catch (err) {
      setBackendOnline(false);
      setSidebarError(
        err instanceof Error ? err.message : "Unable to load history from backend."
      );
    } finally {
      setIsLoadingSidebar(false);
    }
  }, []);

  useEffect(() => {
    void loadSidebarData();
  }, [loadSidebarData]);

  const handleNewResearch = () => {
    setActiveConversationId(null);
    setActiveConversationTitle(null);
    setActiveMessages(null);
    setSelectedHistoryReport(null);
    setSessionTurns([]);
    setRequestError(null);
  };

  const handleSelectConversation = async (conversationId: string) => {
    setIsLoadingThread(true);
    setRequestError(null);
    setSelectedHistoryReport(null);
    setSessionTurns([]);
    try {
      const detail = await getConversationDetail(conversationId);
      setActiveConversationId(detail.id);
      setActiveConversationTitle(detail.title);
      setActiveMessages(detail.messages);

      const researchIds = Array.from(
        new Set(
          detail.messages
            .map((msg) => msg.research_id)
            .filter((id): id is string => typeof id === "string" && id.length > 0)
        )
      );
      if (researchIds.length > 0) {
        const fetched = await Promise.all(
          researchIds.map(async (id) => {
            try {
              const report = await getHistoryItem(id);
              return [id, report] as const;
            } catch {
              return null;
            }
          })
        );
        const mapped: Record<string, ResearchHistoryItem> = {};
        for (const entry of fetched) {
          if (entry) mapped[entry[0]] = entry[1];
        }
        setLinkedReportsById((prev) => ({ ...prev, ...mapped }));
      }
    } catch (err) {
      setRequestError(err instanceof Error ? err.message : "Failed to load conversation.");
    } finally {
      setIsLoadingThread(false);
    }
  };

  const handleSelectHistoryItem = async (researchId: string) => {
    setIsLoadingThread(true);
    setRequestError(null);
    setActiveConversationId(null);
    setActiveConversationTitle(null);
    setActiveMessages(null);
    setSessionTurns([]);
    try {
      const report = await getHistoryItem(researchId);
      setSelectedHistoryReport(report);
    } catch (err) {
      setRequestError(err instanceof Error ? err.message : "Failed to load saved report.");
    } finally {
      setIsLoadingThread(false);
    }
  };

  const handleCreateNamedConversation = async (title: string) => {
    const created = await createConversation(title);
    setConversations((prev) => [created, ...prev]);
    setActiveConversationId(created.id);
    setActiveConversationTitle(created.title);
    setActiveMessages([]);
    setSelectedHistoryReport(null);
    setSessionTurns([]);
    setRequestError(null);
  };

  const handleDeleteConversation = async (conversationId: string) => {
    try {
      await deleteConversation(conversationId);
      setConversations((prev) => prev.filter((item) => item.id !== conversationId));
      if (activeConversationId === conversationId) {
        handleNewResearch();
      }
    } catch (err) {
      setRequestError(err instanceof Error ? err.message : "Failed to delete conversation.");
    }
  };

  const handleDeleteHistoryItem = async (researchId: string) => {
    try {
      await deleteHistoryItem(researchId);
      setHistoryItems((prev) => prev.filter((item) => item.id !== researchId));
      if (selectedHistoryReport?.id === researchId) {
        setSelectedHistoryReport(null);
      }
    } catch (err) {
      setRequestError(err instanceof Error ? err.message : "Failed to delete saved report.");
    }
  };

  const handleSubmitQuestion = async (question: string) => {
    setIsSubmitting(true);
    setRequestError(null);
    setSelectedHistoryReport(null);

    const searchFlag = webSearchParam(webSearch);
    const currentConvId = activeConversationId;

    try {
      if (executionMode === "research") {
        const response = await runResearch({
          question,
          use_web_search: searchFlag,
          save_to_history: true,
          conversation_id: currentConvId,
        });

        setQuestionInput("");

        if (currentConvId) {
          await handleSelectConversation(currentConvId);
        } else {
          // Create a persistent conversation only after backend generation succeeds.
          let createdConvId: string | null = null;
          try {
            const conv = await createConversation(buildConversationTitle(question));
            await addConversationMessage(conv.id, "user", question, null);
            await addConversationMessage(
              conv.id,
              "assistant",
              `${response.title}\n\n${response.conclusion}`,
              response.research_id
            );
            createdConvId = conv.id;
          } catch {
            // Even if optional conversation creation fails, display the valid research response.
          }

          if (createdConvId) {
            await handleSelectConversation(createdConvId);
          } else {
            setSessionTurns((prev) => [
              ...prev,
              {
                id: `${Date.now()}`,
                userQuestion: question,
                report: response,
              },
            ]);
          }
        }
      } else {
        const wf = await runWorkflow({
          question,
          use_web_search: searchFlag,
          save_to_history: true,
          conversation_id: currentConvId,
        });

        if (wf.execution_status === "failed" && !wf.research_report) {
          setRequestError(
            wf.error || wf.recovery_hint || "Workflow failed before producing a report."
          );
          if (currentConvId) {
            await handleSelectConversation(currentConvId);
          }
          await loadSidebarData();
          return;
        }

        setQuestionInput("");

        if (currentConvId) {
          await handleSelectConversation(currentConvId);
        } else if (wf.research_report) {
          // Keep live workflow card visible for rich stage & study-note details while persisting conv.
          try {
            const conv = await createConversation(buildConversationTitle(question));
            await addConversationMessage(conv.id, "user", question, null);
            await addConversationMessage(
              conv.id,
              "assistant",
              wf.final_output?.markdown ?? wf.research_report.conclusion,
              wf.research_id
            );
            setActiveConversationId(conv.id);
            setActiveConversationTitle(conv.title);
          } catch {
            // Keep UI interactive with the generated response.
          }
          setSessionTurns((prev) => [
            ...prev,
            {
              id: `${Date.now()}`,
              userQuestion: question,
              report: wf.research_report,
              workflow: wf,
            },
          ]);
        } else if (wf.final_output) {
          const fallbackMarkdown = wf.final_output.markdown;
          setSessionTurns((prev) => [
            ...prev,
            {
              id: `${Date.now()}`,
              userQuestion: question,
              report: null,
              assistantText: fallbackMarkdown,
            },
          ]);
        } else if (wf.final_output) {
          setSessionTurns((prev) => [
            ...prev,
            {
              id: `${Date.now()}`,
              userQuestion: question,
              report: null,
              assistantText: wf.final_output?.markdown,
            },
          ]);
        }
      }

      await loadSidebarData();
    } catch (err) {
      setRequestError(err instanceof Error ? err.message : "Backend request failed.");
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="flex h-screen w-full overflow-hidden bg-slate-950 text-slate-100">
      <Sidebar
        isCollapsed={isSidebarCollapsed}
        isMobileOpen={isMobileSidebarOpen}
        onToggleCollapse={() => setIsSidebarCollapsed((prev) => !prev)}
        onCloseMobile={() => setIsMobileSidebarOpen(false)}
        onNewResearch={handleNewResearch}
        conversations={conversations}
        historyItems={historyItems}
        activeConversationId={activeConversationId}
        activeHistoryId={selectedHistoryReport?.id ?? null}
        isLoadingSidebar={isLoadingSidebar}
        sidebarError={sidebarError}
        onSelectConversation={(id) => void handleSelectConversation(id)}
        onDeleteConversation={(id) => void handleDeleteConversation(id)}
        onSelectHistoryItem={(id) => void handleSelectHistoryItem(id)}
        onDeleteHistoryItem={(id) => void handleDeleteHistoryItem(id)}
        onCreateConversation={handleCreateNamedConversation}
        onRefreshSidebar={() => void loadSidebarData()}
      />

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top Bar */}
        <header className="flex h-16 shrink-0 items-center justify-between border-b border-slate-800/80 bg-slate-950/90 px-4 backdrop-blur-md sm:px-6">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setIsMobileSidebarOpen(true)}
              aria-label="Open sidebar navigation"
              className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-slate-800 bg-slate-900 text-slate-300 hover:bg-slate-800 lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>

            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-slate-100">
                {activeConversationTitle
                  ? activeConversationTitle
                  : selectedHistoryReport
                    ? selectedHistoryReport.title
                    : "New Research Workspace"}
              </p>
              <p className="truncate text-xs text-slate-400">
                Multi-Agent Research &amp; Study Assistant
              </p>
            </div>
          </div>

          <div
            title={`Backend API: ${API_BASE_URL}`}
            className="inline-flex shrink-0 items-center gap-2 rounded-full border border-slate-800 bg-slate-900/80 px-3 py-1.5 text-xs"
          >
            <Server className="h-3.5 w-3.5 text-slate-400" />
            <span
              className={`h-2 w-2 rounded-full ${
                backendOnline === true
                  ? "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.7)]"
                  : backendOnline === false
                    ? "bg-rose-400"
                    : "bg-slate-500 animate-pulse"
              }`}
            />
            <span className="hidden text-slate-300 sm:inline">
              {backendOnline === true
                ? "Backend Online"
                : backendOnline === false
                  ? "Backend Offline"
                  : "Checking..."}
            </span>
          </div>
        </header>

        {/* Scrollable Chat / Report Feed */}
        <main className="flex-1 overflow-y-auto">
          <ChatThread
            activeConversationTitle={activeConversationTitle}
            activeMessages={activeMessages}
            sessionTurns={sessionTurns}
            selectedHistoryReport={selectedHistoryReport}
            linkedReportsById={linkedReportsById}
            isLoadingThread={isLoadingThread}
            isSubmitting={isSubmitting}
            activeMode={executionMode}
            errorMessage={requestError}
            onDismissError={() => setRequestError(null)}
            onSelectStarterPrompt={(prompt) => setQuestionInput(prompt)}
          />
        </main>

        {/* Bottom Composer */}
        <PromptInput
          value={questionInput}
          onChange={setQuestionInput}
          mode={executionMode}
          onModeChange={setExecutionMode}
          webSearch={webSearch}
          onWebSearchChange={setWebSearch}
          isSubmitting={isSubmitting}
          onSubmit={(q) => void handleSubmitQuestion(q)}
        />
      </div>
    </div>
  );
}

export default App;
