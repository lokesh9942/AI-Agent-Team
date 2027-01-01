import { AuthSessionError, acquireSessionToken } from "../utils/authState.ts";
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
  RedisHealthResponse,
  ResearchHistoryItem,
  ResearchHistoryListResponse,
  ResearchRequestPayload,
  ResearchResponse,
  WorkflowRequestPayload,
  WorkflowResponse,
  WorkflowStreamEvent,
} from "../types/api";

declare const __ALLOW_LOCAL_API_FALLBACK__: boolean | undefined;

export interface ApiConfigResolution {
  baseUrl: string;
  configError: string | null;
}

function isLocalHostname(hostname: string): boolean {
  const lower = hostname.trim().toLowerCase();
  return (
    lower === "localhost" ||
    lower === "0.0.0.0" ||
    lower === "::1" ||
    lower === "[::1]" ||
    lower.startsWith("127.")
  );
}

/**
 * Resolve the API base URL cleanly while guaranteeing production builds never fall back to localhost.
 */
export function resolveApiConfig(env?: {
  VITE_API_BASE_URL?: string;
  PROD?: boolean;
}): ApiConfigResolution {
  const raw = (env?.VITE_API_BASE_URL ?? "").trim();
  const isProd = Boolean(env?.PROD);

  if (isProd) {
    if (!raw) {
      return {
        baseUrl: "",
        configError:
          "VITE_API_BASE_URL is not configured for production. Set it to your deployed backend URL (https://...) in Vercel Environment Variables and redeploy.",
      };
    }

    let parsed: URL;
    try {
      parsed = new URL(raw);
    } catch {
      return {
        baseUrl: "",
        configError: "VITE_API_BASE_URL must be a valid https:// or http:// URL in production.",
      };
    }

    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return {
        baseUrl: "",
        configError: "VITE_API_BASE_URL must use http:// or https:// in production.",
      };
    }

    if (isLocalHostname(parsed.hostname)) {
      return {
        baseUrl: "",
        configError: "VITE_API_BASE_URL cannot point to localhost or 127.0.0.1 in production.",
      };
    }

    return {
      baseUrl: raw.replace(/\/+$/, ""),
      configError: null,
    };
  }

  const allowLocalFallback =
    typeof __ALLOW_LOCAL_API_FALLBACK__ === "undefined" || __ALLOW_LOCAL_API_FALLBACK__;
  if (allowLocalFallback) {
    return {
      baseUrl: (raw || "http://127.0.0.1:8000").replace(/\/+$/, ""),
      configError: null,
    };
  }

  return {
    baseUrl: raw.replace(/\/+$/, ""),
    configError: raw
      ? null
      : "VITE_API_BASE_URL is not configured for production.",
  };
}

const RUNTIME_API_CONFIG = resolveApiConfig(
  (import.meta as { env?: { VITE_API_BASE_URL?: string; PROD?: boolean } }).env
);
export const API_BASE_URL = RUNTIME_API_CONFIG.baseUrl;
export const API_CONFIG_ERROR = RUNTIME_API_CONFIG.configError;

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
  token?: string | null;
  requireAuth?: boolean;
}

export type ApiTokenProvider = () => Promise<string | null>;

let registeredTokenProvider: ApiTokenProvider | null = null;

export function setApiTokenProvider(provider: ApiTokenProvider | null): void {
  registeredTokenProvider = provider;
}

export function isUnauthorizedError(err: unknown): boolean {
  return err instanceof ApiClientError && err.statusCode === 401;
}

async function resolveAuthHeaders(options?: RequestOptions): Promise<Record<string, string>> {
  if (options?.requireAuth === false) {
    return {};
  }

  if (typeof options?.token === "string" && options.token.trim()) {
    return { Authorization: `Bearer ${options.token.trim()}` };
  }

  if (!registeredTokenProvider) {
    throw new ApiClientError("Authentication required. Please sign in to continue.", 401);
  }

  try {
    const token = await acquireSessionToken(registeredTokenProvider);
    return { Authorization: `Bearer ${token}` };
  } catch (err) {
    if (err instanceof AuthSessionError) {
      throw new ApiClientError(err.message, err.statusCode);
    }
    throw new ApiClientError("Unable to verify authentication session. Please sign in again.", 401);
  }
}

function formatHttpErrorMessage(response: Response, parsedBody: unknown): string {
  const baseMessage = extractErrorMessage(parsedBody, response.status);
  if (response.status === 429) {
    const retryAfter = response.headers.get("Retry-After")?.trim();
    if (retryAfter && !baseMessage.toLowerCase().includes("retry")) {
      return `${baseMessage} Retry after ${retryAfter}s.`;
    }
  }
  return baseMessage;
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

async function requestJson<T>(
  path: string,
  init?: RequestInit,
  options?: RequestOptions
): Promise<T> {
  if (API_CONFIG_ERROR) {
    throw new ApiClientError(API_CONFIG_ERROR);
  }
  const authHeaders = await resolveAuthHeaders(options);
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...authHeaders,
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
    throw new ApiClientError(formatHttpErrorMessage(response, parsedBody), response.status);
  }

  if (parsedBody === null) {
    throw new ApiClientError("Backend returned an empty or non-JSON response.", response.status);
  }

  return parsedBody as T;
}

export function checkHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health", { method: "GET" }, { requireAuth: false });
}

const REDIS_UNAVAILABLE_MESSAGES = new Set([
  "Redis service is not configured.",
  "Redis service is unavailable.",
]);

export function isRedisHealthReachable(
  payload: unknown
): payload is RedisHealthResponse {
  return (
    typeof payload === "object" &&
    payload !== null &&
    (payload as { status?: unknown }).status === "ok" &&
    (payload as { redis?: unknown }).redis === "reachable"
  );
}

export function classifyRedisHealthError(err: unknown): {
  state: "unavailable" | "error";
  detail: string;
} {
  if (err instanceof ApiClientError) {
    if (
      err.statusCode === 503 &&
      REDIS_UNAVAILABLE_MESSAGES.has(err.message.trim())
    ) {
      return { state: "unavailable", detail: err.message };
    }
    if (isUnauthorizedError(err)) {
      return {
        state: "error",
        detail: "Authentication required or session expired. Please sign in again.",
      };
    }
    return { state: "error", detail: err.message };
  }
  return { state: "error", detail: "Unable to check Redis connectivity." };
}

export function checkRedisHealth(
  options?: RequestOptions
): Promise<RedisHealthResponse> {
  return requestJson<RedisHealthResponse>(
    "/health/redis",
    { method: "GET", signal: options?.signal },
    { ...options, requireAuth: true }
  );
}

export function runResearch(
  payload: ResearchRequestPayload,
  options?: RequestOptions
): Promise<ResearchResponse> {
  return requestJson<ResearchResponse>(
    "/research",
    {
      method: "POST",
      body: JSON.stringify(payload),
      signal: options?.signal,
    },
    options
  );
}

export function runPlan(
  payload: PlanRequestPayload,
  options?: RequestOptions
): Promise<PlanResponse> {
  return requestJson<PlanResponse>(
    "/plan",
    {
      method: "POST",
      body: JSON.stringify(payload),
      signal: options?.signal,
    },
    options
  );
}

export function runWorkflow(
  payload: WorkflowRequestPayload,
  options?: RequestOptions
): Promise<WorkflowResponse> {
  return requestJson<WorkflowResponse>(
    "/workflow",
    {
      method: "POST",
      body: JSON.stringify(payload),
      signal: options?.signal,
    },
    options
  );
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
  if (API_CONFIG_ERROR) {
    throw new ApiClientError(API_CONFIG_ERROR);
  }
  const authHeaders = await resolveAuthHeaders(options);
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/workflow/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...authHeaders,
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
    throw new ApiClientError(formatHttpErrorMessage(response, parsed), response.status);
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

export function listHistory(
  limit = 30,
  offset = 0,
  options?: RequestOptions
): Promise<ResearchHistoryListResponse> {
  return requestJson<ResearchHistoryListResponse>(
    `/history?limit=${limit}&offset=${offset}`,
    { method: "GET", signal: options?.signal },
    options
  );
}

export function getHistoryItem(
  researchId: string,
  options?: RequestOptions
): Promise<ResearchHistoryItem> {
  return requestJson<ResearchHistoryItem>(
    `/history/${encodeURIComponent(researchId)}`,
    { method: "GET", signal: options?.signal },
    options
  );
}

export function deleteHistoryItem(
  researchId: string,
  options?: RequestOptions
): Promise<DeleteHistoryResponse> {
  return requestJson<DeleteHistoryResponse>(
    `/history/${encodeURIComponent(researchId)}`,
    { method: "DELETE", signal: options?.signal },
    options
  );
}

export function listConversations(
  limit = 30,
  offset = 0,
  options?: RequestOptions
): Promise<ConversationListResponse> {
  return requestJson<ConversationListResponse>(
    `/conversations?limit=${limit}&offset=${offset}`,
    { method: "GET", signal: options?.signal },
    options
  );
}

export function createConversation(
  title: string,
  options?: RequestOptions
): Promise<ConversationSummary> {
  return requestJson<ConversationSummary>(
    "/conversations",
    {
      method: "POST",
      body: JSON.stringify({ title }),
      signal: options?.signal,
    },
    options
  );
}

export function getConversationDetail(
  conversationId: string,
  options?: RequestOptions
): Promise<ConversationDetailResponse> {
  return requestJson<ConversationDetailResponse>(
    `/conversations/${encodeURIComponent(conversationId)}`,
    { method: "GET", signal: options?.signal },
    options
  );
}

export function getConversationMessages(
  conversationId: string,
  options?: RequestOptions
): Promise<ConversationMessagesResponse> {
  return requestJson<ConversationMessagesResponse>(
    `/conversations/${encodeURIComponent(conversationId)}/messages`,
    { method: "GET", signal: options?.signal },
    options
  );
}

export function addConversationMessage(
  conversationId: string,
  role: MessageRole,
  content: string,
  researchId: string | null = null,
  workflow: WorkflowResponse | null = null,
  options?: RequestOptions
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
      signal: options?.signal,
    },
    options
  );
}

export function deleteConversation(
  conversationId: string,
  options?: RequestOptions
): Promise<DeleteConversationResponse> {
  return requestJson<DeleteConversationResponse>(
    `/conversations/${encodeURIComponent(conversationId)}`,
    { method: "DELETE", signal: options?.signal },
    options
  );
}
