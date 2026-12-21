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
  ResearchHistoryItem,
  ResearchHistoryListResponse,
  ResearchRequestPayload,
  ResearchResponse,
  WorkflowRequestPayload,
  WorkflowResponse,
} from "../types/api";

const RAW_BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "http://127.0.0.1:8000";
export const API_BASE_URL = RAW_BASE_URL.replace(/\/+$/, "");

export class ApiClientError extends Error {
  readonly statusCode: number | null;

  constructor(message: string, statusCode: number | null = null) {
    super(message);
    this.name = "ApiClientError";
    this.statusCode = statusCode;
  }
}

function extractErrorMessage(payload: unknown, statusCode: number): string {
  if (payload && typeof payload === "object" && "detail" in payload) {
    const detail = (payload as { detail: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) {
      return detail;
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0];
      if (first && typeof first === "object" && "msg" in first) {
        return String((first as { msg: unknown }).msg);
      }
    }
  }
  return `Backend request failed with HTTP ${statusCode}.`;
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
  } catch {
    throw new ApiClientError(
      `Unable to reach the FastAPI backend at ${API_BASE_URL}. Confirm Uvicorn is running.`
    );
  }

  let parsedBody: unknown = null;
  const text = await response.text();
  if (text.trim()) {
    try {
      parsedBody = JSON.parse(text) as unknown;
    } catch {
      parsedBody = null;
    }
  }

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

export function runResearch(payload: ResearchRequestPayload): Promise<ResearchResponse> {
  return requestJson<ResearchResponse>("/research", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function runWorkflow(payload: WorkflowRequestPayload): Promise<WorkflowResponse> {
  return requestJson<WorkflowResponse>("/workflow", {
    method: "POST",
    body: JSON.stringify(payload),
  });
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
  researchId: string | null = null
): Promise<ConversationMessage> {
  return requestJson<ConversationMessage>(
    `/conversations/${encodeURIComponent(conversationId)}/messages`,
    {
      method: "POST",
      body: JSON.stringify({ role, content, research_id: researchId }),
    }
  );
}

export function deleteConversation(conversationId: string): Promise<DeleteConversationResponse> {
  return requestJson<DeleteConversationResponse>(
    `/conversations/${encodeURIComponent(conversationId)}`,
    { method: "DELETE" }
  );
}
