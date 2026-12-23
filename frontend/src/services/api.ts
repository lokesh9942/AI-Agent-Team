import type {
  ConversationDetailResponse,
  ConversationListResponse,
  ConversationMessage,
  ConversationMessagesResponse,
  ConversationSummary,
  DeleteConversationResponse,
  DeleteHistoryResponse,
  HealthResponse,
  MessageRole,
  PlanRequestPayload,
  PlanResponse,
  ResearchHistoryItem,
  ResearchHistoryListResponse,
  ResearchRequestPayload,
  ResearchResponse,
  WorkflowRequestPayload,
  WorkflowResponse,
  WorkflowStreamEvent,
} from "../types/api";

const RAW_BASE_URL =
  ((import.meta as { env?: Record<string, string | undefined> }).env?.VITE_API_BASE_URL?.trim() ||
    "http://127.0.0.1:8000");
export const API_BASE_URL = RAW_BASE_URL.replace(/\/+$/, "");

export class ApiClientError extends Error {
  readonly statusCode: number | null;

  constructor(message: string, statusCode: number | null = null) {
    super(message);
    this.name = "ApiClientError";
    this.statusCode = statusCode;
  }
}

export interface RequestOptions {
  signal?: AbortSignal;
}

function isAbortError(err: unknown): boolean {
  return (
    typeof err === "object" &&
    err !== null &&
    "name" in err &&
    (err as { name?: unknown }).name === "AbortError"
  );
}

export function extractErrorMessage(payload: unknown, statusCode: number): string {
  if (payload && typeof payload === "object" && "detail" in payload) {
    const detail = (payload as { detail: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) {
      return detail.trim();
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0];
      if (first && typeof first === "object" && "msg" in first) {
        const msg = String((first as { msg: unknown }).msg);
        if ("loc" in first && Array.isArray((first as { loc: unknown }).loc)) {
          const locParts = (first as { loc: unknown[] }).loc
            .filter((part) => part !== "body" && part !== "query" && part !== "path")
            .map(String);
          if (locParts.length > 0) {
            return `${locParts.join(".")}: ${msg}`;
          }
        }
        return msg;
      }
    }
  }
  return `Backend request failed with HTTP ${statusCode}.`;
}

function shouldFallbackFromStreamError(statusCode: number, parsedBody: unknown): boolean {
  if (statusCode === 405) {
    return true;
  }
  if (statusCode !== 404) {
    return false;
  }
  if (parsedBody === null) {
    return true;
  }
  if (typeof parsedBody === "object" && "detail" in parsedBody) {
    const detail = (parsedBody as { detail: unknown }).detail;
    return typeof detail === "string" && detail.trim().toLowerCase() === "not found";
  }
  return false;
}

async function parseJsonSafe(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text.trim()) {
    return null;
  }
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return null;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
    });
  } catch (err) {
    if (isAbortError(err)) {
      throw err;
    }
    throw new ApiClientError(
      `Unable to reach the FastAPI backend at ${API_BASE_URL}. Confirm Uvicorn is running.`
    );
  }

  const parsedBody = await parseJsonSafe(response);

  if (!response.ok) {
    throw new ApiClientError(extractErrorMessage(parsedBody, response.status), response.status);
  }

  if (parsedBody === null) {
    throw new ApiClientError("Backend returned an empty or non-JSON response.", response.status);
  }

  return parsedBody as T;
}

export function checkHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health", { method: "GET" });
}

export function runResearch(
  payload: ResearchRequestPayload,
  options?: RequestOptions
): Promise<ResearchResponse> {
  return requestJson<ResearchResponse>("/research", {
    method: "POST",
    body: JSON.stringify(payload),
    signal: options?.signal,
  });
}

export function runPlan(
  payload: PlanRequestPayload,
  options?: RequestOptions
): Promise<PlanResponse> {
  return requestJson<PlanResponse>("/plan", {
    method: "POST",
    body: JSON.stringify(payload),
    signal: options?.signal,
  });
}

export function runWorkflow(
  payload: WorkflowRequestPayload,
  options?: RequestOptions
): Promise<WorkflowResponse> {
  return requestJson<WorkflowResponse>("/workflow", {
    method: "POST",
    body: JSON.stringify(payload),
    signal: options?.signal,
  });
}

export function parseSseDataBlock(block: string): WorkflowStreamEvent | null {
  const cleaned = block.trim();
  if (!cleaned) return null;
  const dataLines = cleaned
    .split(/\r?\n/)
    .filter((line) => line.startsWith("data:"))
    .map((line) => (line.startsWith("data: ") ? line.slice(6) : line.slice(5)));
  if (dataLines.length === 0) return null;

  const rawPayload = dataLines.join("\n").trim();
  if (!rawPayload) return null;

  let parsed: unknown;
  try {
    parsed = JSON.parse(rawPayload) as unknown;
  } catch {
    throw new ApiClientError("Received malformed JSON data from the workflow event stream.");
  }

  if (
    !parsed ||
    typeof parsed !== "object" ||
    !("type" in parsed) ||
    typeof (parsed as { type: unknown }).type !== "string"
  ) {
    throw new ApiClientError("Received an unexpected event format from the workflow stream.");
  }

  return parsed as WorkflowStreamEvent;
}

export async function runWorkflowStream(
  payload: WorkflowRequestPayload,
  onEvent?: (event: WorkflowStreamEvent) => void,
  options?: RequestOptions
): Promise<WorkflowResponse> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/workflow/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify(payload),
      signal: options?.signal,
    });
  } catch (err) {
    if (isAbortError(err)) {
      throw err;
    }
    throw new ApiClientError(
      `Unable to reach the FastAPI backend at ${API_BASE_URL}. Confirm Uvicorn is running.`
    );
  }

  if (!response.ok) {
    const parsed = await parseJsonSafe(response);
    // Only fall back when the server lacks /workflow/stream (405 or route Not Found),
    // never when /workflow/stream rejected a valid request with a domain 404 (e.g. missing conversation).
    if (shouldFallbackFromStreamError(response.status, parsed)) {
      return runWorkflow(payload, options);
    }
    throw new ApiClientError(extractErrorMessage(parsed, response.status), response.status);
  }

  if (!response.body) {
    return runWorkflow(payload, options);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finalResult: WorkflowResponse | null = null;
  let streamCompletedNormally = false;

  const processBlock = (rawBlock: string) => {
    const parsed = parseSseDataBlock(rawBlock);
    if (!parsed) return;
    if (parsed.type === "error") {
      const statusCode = typeof parsed.status_code === "number" ? parsed.status_code : null;
      const detail =
        typeof parsed.detail === "string" && parsed.detail.trim()
          ? parsed.detail
          : "Workflow stream reported an error.";
      throw new ApiClientError(detail, statusCode);
    }
    onEvent?.(parsed);
    if (parsed.type === "result") {
      finalResult = parsed.payload;
    }
  };

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        streamCompletedNormally = true;
        break;
      }
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() ?? "";
      for (const part of parts) {
        processBlock(part);
      }
    }

    buffer += decoder.decode();
    if (buffer.trim()) {
      processBlock(buffer);
    }
  } finally {
    if (!streamCompletedNormally) {
      await reader.cancel().catch(() => {});
    }
    try {
      reader.releaseLock();
    } catch {
      // Ignore if already released by stream cancellation.
    }
  }

  if (!finalResult) {
    throw new ApiClientError(
      "Workflow stream closed before returning final results from the backend."
    );
  }

  return finalResult;
}

export function listHistory(limit = 30, offset = 0): Promise<ResearchHistoryListResponse> {
  return requestJson<ResearchHistoryListResponse>(`/history?limit=${limit}&offset=${offset}`, {
    method: "GET",
  });
}

export function getHistoryItem(researchId: string): Promise<ResearchHistoryItem> {
  return requestJson<ResearchHistoryItem>(`/history/${encodeURIComponent(researchId)}`, {
    method: "GET",
  });
}

export function deleteHistoryItem(researchId: string): Promise<DeleteHistoryResponse> {
  return requestJson<DeleteHistoryResponse>(`/history/${encodeURIComponent(researchId)}`, {
    method: "DELETE",
  });
}

export function listConversations(limit = 30, offset = 0): Promise<ConversationListResponse> {
  return requestJson<ConversationListResponse>(`/conversations?limit=${limit}&offset=${offset}`, {
    method: "GET",
  });
}

export function createConversation(title: string): Promise<ConversationSummary> {
  return requestJson<ConversationSummary>("/conversations", {
    method: "POST",
    body: JSON.stringify({ title }),
  });
}

export function getConversationDetail(conversationId: string): Promise<ConversationDetailResponse> {
  return requestJson<ConversationDetailResponse>(
    `/conversations/${encodeURIComponent(conversationId)}`,
    { method: "GET" }
  );
}

export function getConversationMessages(
  conversationId: string
): Promise<ConversationMessagesResponse> {
  return requestJson<ConversationMessagesResponse>(
    `/conversations/${encodeURIComponent(conversationId)}/messages`,
    { method: "GET" }
  );
}

export function addConversationMessage(
  conversationId: string,
  role: MessageRole,
  content: string,
  researchId: string | null = null,
  workflow: WorkflowResponse | null = null
): Promise<ConversationMessage> {
  return requestJson<ConversationMessage>(
    `/conversations/${encodeURIComponent(conversationId)}/messages`,
    {
      method: "POST",
      body: JSON.stringify({
        role,
        content,
        research_id: researchId,
        ...(workflow ? { workflow } : {}),
      }),
    }
  );
}

export function deleteConversation(conversationId: string): Promise<DeleteConversationResponse> {
  return requestJson<DeleteConversationResponse>(
    `/conversations/${encodeURIComponent(conversationId)}`,
    { method: "DELETE" }
  );
}
