import { useCallback, useEffect, useState } from "react";
import { Layers, LayoutDashboard, Menu, Server } from "lucide-react";
import { ChatThread, type ThreadTurn } from "./components/ChatThread";
import { DashboardView } from "./components/DashboardView";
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
  runPlan,
  runResearch,
  runWorkflowStream,
} from "./services/api";
import type {
  ConversationMessage,
  ConversationSummary,
  ExecutionMode,
  HealthResponse,
  PlanResponse,
  ResearchHistoryItem,
  WebSearchToggle,
  WorkflowTypeOption,
} from "./types/api";
import {
  applyWorkflowStreamEvent,
  completeResearchProgressState,
  computeDashboardStats,
  createIdleProgressState,
  createResearchRunningState,
  createWorkflowRunningState,
  failResearchProgressState,
  fromPlanResponse,
  fromWorkflowResponse,
  type ProgressTrackerState,
} from "./utils/workflowProgress";

type WorkspaceView = "dashboard" | "workspace";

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
  const [activeView, setActiveView] = useState<WorkspaceView>("dashboard");
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false);

  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const [healthInfo, setHealthInfo] = useState<HealthResponse | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [conversationsTotal, setConversationsTotal] = useState<number | null>(null);
  const [historyItems, setHistoryItems] = useState<ResearchHistoryItem[]>([]);
  const [historyTotal, setHistoryTotal] = useState<number | null>(null);
  const [isLoadingSidebar, setIsLoadingSidebar] = useState(true);
  const [sidebarError, setSidebarError] = useState<string | null>(null);

  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [activeConversationTitle, setActiveConversationTitle] = useState<string | null>(null);
  const [activeMessages, setActiveMessages] = useState<ConversationMessage[] | null>(null);
  const [linkedReportsById, setLinkedReportsById] = useState<Record<string, ResearchHistoryItem>>({});

  const [selectedHistoryReport, setSelectedHistoryReport] = useState<ResearchHistoryItem | null>(null);
  const [sessionTurns, setSessionTurns] = useState<ThreadTurn[]>([]);
  const [planPreview, setPlanPreview] = useState<PlanResponse | null>(null);
  const [progressTracker, setProgressTracker] = useState<ProgressTrackerState>(
    createIdleProgressState
  );

  const [questionInput, setQuestionInput] = useState("");
  const [executionMode, setExecutionMode] = useState<ExecutionMode>("research");
  const [workflowType, setWorkflowType] = useState<WorkflowTypeOption | null>(null);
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
      setHealthInfo(healthResult);
      setConversations(convResult.items);
      setConversationsTotal(convResult.total);
      setHistoryItems(histResult.items);
      setHistoryTotal(histResult.total);
    } catch (err) {
      setBackendOnline(false);
      setHealthInfo(null);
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
    setActiveView("workspace");
    setActiveConversationId(null);
    setActiveConversationTitle(null);
    setActiveMessages(null);
    setSelectedHistoryReport(null);
    setSessionTurns([]);
    setPlanPreview(null);
    setProgressTracker(createIdleProgressState());
    setRequestError(null);
  };

  const handleSelectConversation = async (conversationId: string) => {
    setActiveView("workspace");
    setIsLoadingThread(true);
    setRequestError(null);
    setSelectedHistoryReport(null);
    setPlanPreview(null);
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
    setActiveView("workspace");
    setIsLoadingThread(true);
    setRequestError(null);
    setActiveConversationId(null);
    setActiveConversationTitle(null);
    setActiveMessages(null);
    setPlanPreview(null);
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
    setConversationsTotal((prev) => (prev !== null ? prev + 1 : 1));
    setActiveView("workspace");
    setActiveConversationId(created.id);
    setActiveConversationTitle(created.title);
    setActiveMessages([]);
    setSelectedHistoryReport(null);
    setPlanPreview(null);
    setSessionTurns([]);
    setRequestError(null);
  };

  const handleDeleteConversation = async (conversationId: string) => {
    try {
      await deleteConversation(conversationId);
      setConversations((prev) => prev.filter((item) => item.id !== conversationId));
      setConversationsTotal((prev) => (prev !== null ? Math.max(0, prev - 1) : null));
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
      setHistoryTotal((prev) => (prev !== null ? Math.max(0, prev - 1) : null));
      if (selectedHistoryReport?.id === researchId) {
        setSelectedHistoryReport(null);
      }
    } catch (err) {
      setRequestError(err instanceof Error ? err.message : "Failed to delete saved report.");
    }
  };

  const handlePreviewPlan = async (question: string) => {
    setActiveView("workspace");
    setIsSubmitting(true);
    setRequestError(null);
    setSelectedHistoryReport(null);
    try {
      const plan = await runPlan({
        question,
        workflow_type: workflowType,
      });
      setPlanPreview(plan);
      setProgressTracker(fromPlanResponse(plan));
    } catch (err) {
      const message = err instanceof Error ? err.message : "Failed to plan agent workflow.";
      setRequestError(message);
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleSubmitQuestion = async (question: string) => {
    setActiveView("workspace");
    setIsSubmitting(true);
    setRequestError(null);
    setSelectedHistoryReport(null);
    setPlanPreview(null);

    const searchFlag = webSearchParam(webSearch);
    const currentConvId = activeConversationId;

    if (executionMode === "research") {
      setProgressTracker(createResearchRunningState(question));
      try {
        const response = await runResearch({
          question,
          use_web_search: searchFlag,
          save_to_history: true,
          conversation_id: currentConvId,
        });

        setProgressTracker((prev) => completeResearchProgressState(prev, response));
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

        await loadSidebarData();
      } catch (err) {
        const message = err instanceof Error ? err.message : "Backend request failed.";
        setProgressTracker((prev) => failResearchProgressState(prev, message));
        setRequestError(message);
      } finally {
        setIsSubmitting(false);
      }
      return;
    }

    // Team Workflow Mode (real-time SSE updates via POST /workflow/stream with /workflow fallback)
    setProgressTracker(createWorkflowRunningState(question, workflowType));
    try {
      const wf = await runWorkflowStream(
        {
          question,
          workflow_type: workflowType,
          use_web_search: searchFlag,
          save_to_history: true,
          conversation_id: currentConvId,
        },
        (event) => {
          setProgressTracker((prev) => applyWorkflowStreamEvent(prev, event));
        }
      );

      setProgressTracker(fromWorkflowResponse(wf));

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

      if (wf.execution_status === "partial_failure" && wf.error) {
        setRequestError(wf.error);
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

      await loadSidebarData();
    } catch (err) {
      const message = err instanceof Error ? err.message : "Backend workflow request failed.";
      setRequestError(message);
      setProgressTracker((prev) => ({
        ...prev,
        executionStatus: "failed",
        error: message,
      }));
    } finally {
      setIsSubmitting(false);
    }
  };

  const dashboardStats = computeDashboardStats({
    backendOnline,
    health: healthInfo,
    conversationsTotal,
    historyTotal,
    historyItems,
  });

  const headerTitle =
    activeView === "dashboard"
      ? "Overview Dashboard"
      : activeConversationTitle
        ? activeConversationTitle
        : selectedHistoryReport
          ? selectedHistoryReport.title
          : "Research Studio";

  return (
    <div className="flex h-screen w-full overflow-hidden bg-slate-950 text-slate-100">
      <Sidebar
        activeView={activeView}
        onSelectDashboard={() => setActiveView("dashboard")}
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
        <header className="flex h-16 shrink-0 items-center justify-between gap-3 border-b border-slate-800/80 bg-slate-950/90 px-4 backdrop-blur-md sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={() => setIsMobileSidebarOpen(true)}
              aria-label="Open sidebar navigation"
              className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-slate-800 bg-slate-900 text-slate-300 hover:bg-slate-800 lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>

            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-slate-100">{headerTitle}</p>
              <p className="truncate text-xs text-slate-400">
                Multi-Agent Research &amp; Study Assistant
              </p>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {/* Primary Navigation Toggle */}
            <nav
              aria-label="Workspace view"
              className="inline-flex rounded-xl border border-slate-800 bg-slate-900/80 p-0.5 text-xs"
            >
              <button
                type="button"
                onClick={() => setActiveView("dashboard")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 font-medium transition ${
                  activeView === "dashboard"
                    ? "bg-indigo-600 text-white"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <LayoutDashboard className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Dashboard</span>
              </button>
              <button
                type="button"
                onClick={() => setActiveView("workspace")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 font-medium transition ${
                  activeView === "workspace"
                    ? "bg-indigo-600 text-white"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Layers className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Research Studio</span>
              </button>
            </nav>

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
              <span className="hidden text-slate-300 md:inline">
                {backendOnline === true
                  ? "Backend Online"
                  : backendOnline === false
                    ? "Backend Offline"
                    : "Checking..."}
              </span>
            </div>
          </div>
        </header>

        {/* Scrollable Content View */}
        <main className="flex-1 overflow-y-auto">
          {activeView === "dashboard" ? (
            <DashboardView
              stats={dashboardStats}
              tracker={progressTracker}
              conversations={conversations}
              historyItems={historyItems}
              isLoadingData={isLoadingSidebar}
              selectedMode={executionMode}
              selectedWorkflowType={workflowType}
              onRefreshDashboard={() => void loadSidebarData()}
              onSelectMode={(nextMode, nextWorkflowType) => {
                setExecutionMode(nextMode);
                setWorkflowType(nextWorkflowType);
              }}
              onSelectConversation={(id) => void handleSelectConversation(id)}
              onSelectHistoryItem={(id) => void handleSelectHistoryItem(id)}
              onSelectStarterPrompt={(prompt) => setQuestionInput(prompt)}
              onOpenStudio={() => setActiveView("workspace")}
            />
          ) : (
            <ChatThread
              activeConversationTitle={activeConversationTitle}
              activeMessages={activeMessages}
              sessionTurns={sessionTurns}
              selectedHistoryReport={selectedHistoryReport}
              linkedReportsById={linkedReportsById}
              progressTracker={progressTracker}
              planPreview={planPreview}
              isLoadingThread={isLoadingThread}
              isSubmitting={isSubmitting}
              activeMode={executionMode}
              errorMessage={requestError}
              onDismissError={() => setRequestError(null)}
              onSelectStarterPrompt={(prompt) => setQuestionInput(prompt)}
            />
          )}
        </main>

        {/* Bottom Composer */}
        <PromptInput
          value={questionInput}
          onChange={setQuestionInput}
          mode={executionMode}
          onModeChange={setExecutionMode}
          workflowType={workflowType}
          onWorkflowTypeChange={setWorkflowType}
          webSearch={webSearch}
          onWebSearchChange={setWebSearch}
          isSubmitting={isSubmitting}
          onSubmit={(q) => void handleSubmitQuestion(q)}
          onPreviewPlan={(q) => void handlePreviewPlan(q)}
        />
      </div>
    </div>
  );
}

export default App;
