import assert from "node:assert/strict";
import test from "node:test";
import type { WorkflowResponse, WorkflowStreamEvent } from "../src/types/api.ts";
import {
  API_BASE_URL,
  ApiClientError,
  addConversationMessage,
  checkHealth,
  checkRedisHealth,
  classifyRedisHealthError,
  extractErrorMessage,
  isRedisHealthReachable,
  isUnauthorizedError,
  listConversations,
  parseSseDataBlock,
  resolveApiConfig,
  runPlan,
  runResearch,
  runWorkflowStream,
  setApiTokenProvider,
} from "../src/services/api.ts";

function buildWorkflowResult(overrides?: Partial<WorkflowResponse>): WorkflowResponse {
  return {
    question: "How does SQLite WAL mode work?",
    execution_status: "completed",
    workflow_type: "research_only",
    task_type: "fact_lookup",
    selected_agents: ["research"],
    stages: [
      {
        stage: "team_manager",
        agent_name: "Team Manager Agent",
        status: "completed",
        selected: true,
        attempts: 1,
        detail: "Routed to Research Agent.",
      },
      {
        stage: "research",
        agent_name: "Research Agent",
        status: "completed",
        selected: true,
        attempts: 1,
        detail: "Generated report.",
      },
    ],
    progress: {
      total_selected_agents: 2,
      completed_agents: 2,
      failed_agents: 0,
      skipped_agents: 0,
      not_selected_agents: 2,
      percent_complete: 100,
      current_stage: "final_output",
      events: ["[100%] research: Generated report."],
    },
    research_report: null,
    study_notes: null,
    review_report: null,
    final_output: null,
    revisions_performed: 0,
    revision_triggered: false,
    recovery_actions: [],
    recovery_hint: null,
    error: null,
    error_stage: null,
    error_code: null,
    research_id: null,
    saved_to_history: false,
    conversation_id: null,
    ...overrides,
  };
}

function makeChunkedSseStream(chunks: string[], onCancel?: () => void): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  let idx = 0;
  return new ReadableStream<Uint8Array>({
    pull(controller) {
      if (idx < chunks.length) {
        controller.enqueue(encoder.encode(chunks[idx]));
        idx += 1;
      } else {
        controller.close();
      }
    },
    cancel() {
      onCancel?.();
    },
  });
}

test("API_BASE_URL defaults cleanly outside Vite and extractErrorMessage formats validation arrays", () => {
  assert.equal(API_BASE_URL, "http://127.0.0.1:8000");
  assert.equal(extractErrorMessage({ detail: "GEMINI_API_KEY is missing" }, 503), "GEMINI_API_KEY is missing");
  assert.equal(
    extractErrorMessage(
      { detail: [{ loc: ["body", "question"], msg: "Field required" }] },
      422
    ),
    "question: Field required"
  );
  assert.equal(extractErrorMessage(null, 502), "Backend request failed with HTTP 502.");
});

test("parseSseDataBlock ignores metadata/keepalives and wraps malformed JSON in ApiClientError", () => {
  assert.equal(parseSseDataBlock(""), null);
  assert.equal(parseSseDataBlock(": keepalive\nevent: ping"), null);

  const stage = parseSseDataBlock(
    'event: update\r\ndata: {"type":"stage","stage":"research","agent_name":"Research Agent","status":"running","selected":true,"attempts":1,"detail":"Working","percent_complete":50}'
  );
  assert.equal(stage?.type, "stage");

  assert.throws(
    () => parseSseDataBlock("data: {broken-json"),
    (err: unknown) => err instanceof ApiClientError && /malformed json/i.test(err.message)
  );

  assert.throws(
    () => parseSseDataBlock('data: {"status":"ok"}'),
    (err: unknown) => err instanceof ApiClientError && /unexpected event format/i.test(err.message)
  );
});

test("runWorkflowStream parses chunked SSE events cleanly across split boundaries", async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = originalFetch;
  });

  const expectedResult = buildWorkflowResult();
  const stageJson = JSON.stringify({
    type: "stage",
    stage: "research",
    agent_name: "Research Agent",
    status: "running",
    selected: true,
    attempts: 1,
    detail: "Searching...",
    percent_complete: 50,
  });
  const resultJson = JSON.stringify({ type: "result", payload: expectedResult });

  // Deliberately split JSON & delimiters across arbitrary chunks.
  const fullStream = `data: ${stageJson}\r\n\r\ndata: ${resultJson}\n\n`;
  const splitAt = Math.floor(fullStream.length / 2);

  globalThis.fetch = (async () =>
    new Response(makeChunkedSseStream([fullStream.slice(0, splitAt), fullStream.slice(splitAt)]), {
      status: 200,
      headers: { "Content-Type": "text/event-stream" },
    })) as typeof fetch;

  const seenEvents: WorkflowStreamEvent[] = [];
  const result = await runWorkflowStream(
    { question: expectedResult.question },
    (evt) => seenEvents.push(evt),
    { token: "test-jwt-token" }
  );

  assert.equal(seenEvents.length, 2);
  assert.equal(seenEvents[0].type, "stage");
  assert.equal(seenEvents[1].type, "result");
  assert.equal(result.execution_status, "completed");
});

test("runWorkflowStream does not retry /workflow on domain 404 (missing conversation), only 405 or route Not Found", async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = originalFetch;
  });

  const requestedUrls: string[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    requestedUrls.push(String(input));
    return new Response(JSON.stringify({ detail: "Conversation 'missing-id' was not found." }), {
      status: 404,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;

  await assert.rejects(
    () => runWorkflowStream({ question: "Explain ACID", conversation_id: "missing-id" }, undefined, { token: "test-jwt-token" }),
    (err: unknown) =>
      err instanceof ApiClientError &&
      err.statusCode === 404 &&
      err.message.includes("Conversation 'missing-id' was not found.")
  );
  assert.deepEqual(requestedUrls, ["http://127.0.0.1:8000/workflow/stream"]);

  // Legacy backend returning route Not Found (404) or 405 falls back to /workflow once.
  const fallbackUrls: string[] = [];
  const fallbackResult = buildWorkflowResult();
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const url = String(input);
    fallbackUrls.push(url);
    if (url.endsWith("/workflow/stream")) {
      return new Response(JSON.stringify({ detail: "Not Found" }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      });
    }
    return new Response(JSON.stringify(fallbackResult), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;

  const fallbackResp = await runWorkflowStream({ question: fallbackResult.question }, undefined, {
    token: "test-jwt-token",
  });
  assert.equal(fallbackResp.execution_status, "completed");
  assert.deepEqual(fallbackUrls, [
    "http://127.0.0.1:8000/workflow/stream",
    "http://127.0.0.1:8000/workflow",
  ]);
});

test("runWorkflowStream cancels reader on mid-stream SSE error and fails clearly if stream ends without result", async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = originalFetch;
  });

  let cancelCount = 0;
  globalThis.fetch = (async () =>
    new Response(
      makeChunkedSseStream(
        [
          'data: {"type":"error","status_code":500,"detail":"Database save failed."}\n\n',
          'data: {"type":"result","payload":{}}\n\n',
        ],
        () => {
          cancelCount += 1;
        }
      ),
      { status: 200, headers: { "Content-Type": "text/event-stream" } }
    )) as typeof fetch;

  await assert.rejects(
    () => runWorkflowStream({ question: "Explain ACID" }, undefined, { token: "test-jwt-token" }),
    (err: unknown) =>
      err instanceof ApiClientError &&
      err.statusCode === 500 &&
      err.message === "Database save failed."
  );
  assert.equal(cancelCount, 1);

  // Stream closing cleanly without sending a final result frame triggers clear ApiClientError.
  globalThis.fetch = (async () =>
    new Response(
      makeChunkedSseStream([
        'data: {"type":"stage","stage":"team_manager","agent_name":"Team Manager Agent","status":"completed","selected":true,"attempts":1,"detail":"Done","percent_complete":50}\n\n',
      ]),
      { status: 200, headers: { "Content-Type": "text/event-stream" } }
    )) as typeof fetch;

  await assert.rejects(
    () => runWorkflowStream({ question: "Explain ACID" }, undefined, { token: "test-jwt-token" }),
    (err: unknown) =>
      err instanceof ApiClientError && /before returning final results/i.test(err.message)
  );
});

test("AbortError is preserved instead of masked as an unreachable backend error", async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = originalFetch;
  });

  globalThis.fetch = (async () => {
    const abortErr = new Error("Aborted by user");
    abortErr.name = "AbortError";
    throw abortErr;
  }) as typeof fetch;

  await assert.rejects(
    () => runResearch({ question: "Explain ACID" }, { token: "test-jwt-token" }),
    (err: unknown) => err instanceof Error && err.name === "AbortError"
  );
});

test("addConversationMessage serializes workflow snapshot when provided and omits it when null", async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = originalFetch;
  });

  const sentBodies: string[] = [];
  globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
    sentBodies.push(String(init?.body ?? ""));
    return new Response(
      JSON.stringify({
        id: "m-1",
        conversation_id: "c-1",
        sequence: 1,
        role: "assistant",
        content: "Saved output",
        research_id: "r-1",
        workflow: null,
        created_at: "2026-12-23T12:00:00Z",
      }),
      { status: 201, headers: { "Content-Type": "application/json" } }
    );
  }) as typeof fetch;

  await addConversationMessage("c-1", "assistant", "Saved text", "r-1", null, {
    token: "test-jwt-token",
  });
  const wf = buildWorkflowResult();
  await addConversationMessage("c-1", "assistant", "Saved workflow", "r-1", wf, {
    token: "test-jwt-token",
  });

  const firstPayload = JSON.parse(sentBodies[0]) as Record<string, unknown>;
  assert.equal("workflow" in firstPayload, false);

  const secondPayload = JSON.parse(sentBodies[1]) as { workflow?: WorkflowResponse };
  assert.equal(secondPayload.workflow?.workflow_type, "research_only");
});

test("resolveApiConfig keeps localhost default in dev/test and blocks localhost or missing URL in production", () => {
  assert.deepEqual(resolveApiConfig(undefined), {
    baseUrl: "http://127.0.0.1:8000",
    configError: null,
  });

  assert.deepEqual(
    resolveApiConfig({ VITE_API_BASE_URL: "https://api.example.com/", PROD: true }),
    {
      baseUrl: "https://api.example.com",
      configError: null,
    }
  );

  const missingProd = resolveApiConfig({ PROD: true });
  assert.equal(missingProd.baseUrl, "");
  assert.match(missingProd.configError ?? "", /VITE_API_BASE_URL is not configured/i);

  const localhostProd = resolveApiConfig({
    VITE_API_BASE_URL: "http://localhost:8000",
    PROD: true,
  });
  assert.equal(localhostProd.baseUrl, "");
  assert.match(localhostProd.configError ?? "", /cannot point to localhost/i);

  const loopbackProd = resolveApiConfig({
    VITE_API_BASE_URL: "http://127.0.0.1:8000/",
    PROD: true,
  });
  assert.equal(loopbackProd.baseUrl, "");
  assert.match(loopbackProd.configError ?? "", /cannot point to localhost/i);
});

test("API client attaches Bearer token on REST and SSE calls, keeps /health public, and handles 401/429", async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = originalFetch;
    setApiTokenProvider(null);
  });

  // 1. Missing session token fails closed locally with 401 before hitting backend.
  let fetchCalled = false;
  globalThis.fetch = (async () => {
    fetchCalled = true;
    return new Response("{}", { status: 200 });
  }) as typeof fetch;

  await assert.rejects(
    () => listConversations(),
    (err: unknown) => isUnauthorizedError(err)
  );
  assert.equal(fetchCalled, false);

  // 2. Public /health succeeds without Authorization header.
  const capturedCalls: Array<{ url: string; headers: Record<string, string> }> = [];
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const headers = (init?.headers ?? {}) as Record<string, string>;
    capturedCalls.push({ url: String(input), headers });
    return new Response(
      JSON.stringify({ status: "ok", service: "AI Agent Team Backend", version: "0.1.0" }),
      { status: 200, headers: { "Content-Type": "application/json" } }
    );
  }) as typeof fetch;

  const health = await checkHealth();
  assert.equal(health.status, "ok");
  assert.equal("Authorization" in capturedCalls[0].headers, false);

  // 3. Registered Clerk token provider attaches Authorization: Bearer <jwt> to /plan & /workflow/stream.
  setApiTokenProvider(async () => "clerk-jwt-token-xyz");
  capturedCalls.length = 0;

  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const headers = (init?.headers ?? {}) as Record<string, string>;
    capturedCalls.push({ url, headers });
    if (url.endsWith("/workflow/stream")) {
      const resultFrame = JSON.stringify({ type: "result", payload: buildWorkflowResult() });
      return new Response(makeChunkedSseStream([`data: ${resultFrame}\n\n`]), {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      });
    }
    return new Response(
      JSON.stringify({
        question: "Explain TCP",
        primary_agent: "research",
        intent: "research",
        reasoning: "Direct lookup",
        mode: "rule_based",
        task_type: "fact_lookup",
        workflow_type: "research_only",
        selected_agents: ["research"],
        workflow: [],
      }),
      { status: 200, headers: { "Content-Type": "application/json" } }
    );
  }) as typeof fetch;

  await runPlan({ question: "Explain TCP" });
  const wf = await runWorkflowStream({ question: "Explain TCP" });
  assert.equal(wf.execution_status, "completed");
  assert.equal(capturedCalls[0].headers.Authorization, "Bearer clerk-jwt-token-xyz");
  assert.equal(capturedCalls[1].headers.Authorization, "Bearer clerk-jwt-token-xyz");

  // 4. HTTP 429 includes Retry-After guidance and HTTP 401 triggers isUnauthorizedError.
  globalThis.fetch = (async () =>
    new Response(JSON.stringify({ detail: "Per-minute limit exceeded." }), {
      status: 429,
      headers: { "Content-Type": "application/json", "Retry-After": "42" },
    })) as typeof fetch;

  await assert.rejects(
    () => runResearch({ question: "Explain TCP" }),
    (err: unknown) =>
      err instanceof ApiClientError && err.statusCode === 429 && /42/.test(err.message)
  );

  globalThis.fetch = (async () =>
    new Response(JSON.stringify({ detail: "Session token has expired." }), {
      status: 401,
      headers: { "Content-Type": "application/json" },
    })) as typeof fetch;

  await assert.rejects(
    () => listConversations(),
    (err: unknown) => isUnauthorizedError(err)
  );
});

test("checkRedisHealth enforces auth, returns reachable status on 200, maps 503/401, and preserves AbortError", async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = originalFetch;
    setApiTokenProvider(null);
  });

  // 1. Fails closed locally with 401 when no token provider is registered (even if requireAuth: false is passed).
  let fetchCalled = false;
  globalThis.fetch = (async () => {
    fetchCalled = true;
    return new Response("{}", { status: 200 });
  }) as typeof fetch;

  await assert.rejects(
    () => checkRedisHealth(),
    (err: unknown) => isUnauthorizedError(err)
  );
  await assert.rejects(
    () => checkRedisHealth({ requireAuth: false }),
    (err: unknown) => isUnauthorizedError(err)
  );
  assert.equal(fetchCalled, false);

  // 2. Sends Authorization: Bearer <jwt> to GET /health/redis and returns typed payload on 200.
  setApiTokenProvider(async () => "clerk-redis-jwt-abc");
  const capturedCalls: Array<{ url: string; method: string | undefined; headers: Record<string, string> }> = [];
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    capturedCalls.push({
      url: String(input),
      method: init?.method,
      headers: (init?.headers ?? {}) as Record<string, string>,
    });
    return new Response(JSON.stringify({ status: "ok", redis: "reachable" }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;

  const redis = await checkRedisHealth({ requireAuth: false });
  assert.deepEqual(redis, { status: "ok", redis: "reachable" });
  assert.equal(isRedisHealthReachable(redis), true);
  assert.equal(capturedCalls.length, 1);
  assert.equal(capturedCalls[0].url, "http://127.0.0.1:8000/health/redis");
  assert.equal(capturedCalls[0].method, "GET");
  assert.equal(capturedCalls[0].headers.Authorization, "Bearer clerk-redis-jwt-abc");

  // 3. Maps Redis-specific 503 responses to unavailable and auth/generic 503 responses to error.
  globalThis.fetch = (async () =>
    new Response(JSON.stringify({ detail: "Redis service is unavailable." }), {
      status: 503,
      headers: { "Content-Type": "application/json" },
    })) as typeof fetch;

  await assert.rejects(
    () => checkRedisHealth(),
    (err: unknown) => {
      assert.ok(err instanceof ApiClientError);
      assert.equal(err.statusCode, 503);
      assert.equal(err.message, "Redis service is unavailable.");
      assert.deepEqual(classifyRedisHealthError(err), {
        state: "unavailable",
        detail: "Redis service is unavailable.",
      });
      return true;
    }
  );

  globalThis.fetch = (async () =>
    new Response(JSON.stringify({ detail: "Redis service is not configured." }), {
      status: 503,
      headers: { "Content-Type": "application/json" },
    })) as typeof fetch;

  await assert.rejects(
    () => checkRedisHealth(),
    (err: unknown) => {
      assert.ok(err instanceof ApiClientError);
      assert.equal(err.statusCode, 503);
      assert.deepEqual(classifyRedisHealthError(err), {
        state: "unavailable",
        detail: "Redis service is not configured.",
      });
      return true;
    }
  );

  for (const auth503Message of [
    "Authentication service is not configured on the server.",
    "Authentication key service is temporarily unavailable.",
  ]) {
    globalThis.fetch = (async () =>
      new Response(JSON.stringify({ detail: auth503Message }), {
        status: 503,
        headers: { "Content-Type": "application/json" },
      })) as typeof fetch;

    await assert.rejects(
      () => checkRedisHealth(),
      (err: unknown) => {
        assert.ok(err instanceof ApiClientError);
        assert.equal(err.statusCode, 503);
        assert.deepEqual(classifyRedisHealthError(err), {
          state: "error",
          detail: auth503Message,
        });
        return true;
      }
    );
  }

  // 4. Handles non-JSON 503/502 responses and empty/non-JSON 200 responses cleanly.
  for (const statusCode of [503, 502]) {
    globalThis.fetch = (async () =>
      new Response("<html>Bad Gateway</html>", {
        status: statusCode,
        headers: { "Content-Type": "text/html" },
      })) as typeof fetch;

    await assert.rejects(
      () => checkRedisHealth(),
      (err: unknown) => {
        assert.ok(err instanceof ApiClientError);
        assert.equal(err.statusCode, statusCode);
        assert.equal(err.message, `Backend request failed with HTTP ${statusCode}.`);
        assert.deepEqual(classifyRedisHealthError(err), {
          state: "error",
          detail: `Backend request failed with HTTP ${statusCode}.`,
        });
        return true;
      }
    );
  }

  for (const rawBody of ["", "<html>Not JSON</html>"]) {
    globalThis.fetch = (async () =>
      new Response(rawBody, {
        status: 200,
        headers: { "Content-Type": "text/html" },
      })) as typeof fetch;

    await assert.rejects(
      () => checkRedisHealth(),
      (err: unknown) =>
        err instanceof ApiClientError &&
        err.statusCode === 200 &&
        /empty or non-json/i.test(err.message)
    );
  }

  // 5. Rejects unexpected 200 payload shapes via isRedisHealthReachable.
  for (const badPayload of [
    {},
    { status: "ok" },
    { status: "error", redis: "unreachable" },
    { status: "ok", redis: "degraded" },
    null,
    "ok",
    42,
  ]) {
    assert.equal(isRedisHealthReachable(badPayload), false);
  }

  globalThis.fetch = (async () =>
    new Response(JSON.stringify({ status: "error", redis: "unreachable" }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    })) as typeof fetch;
  const unexpectedPayload = await checkRedisHealth();
  assert.equal(isRedisHealthReachable(unexpectedPayload), false);

  // 6. Maps HTTP 401 and unexpected non-ApiClientError failures cleanly.
  globalThis.fetch = (async () =>
    new Response(JSON.stringify({ detail: "Session token has expired." }), {
      status: 401,
      headers: { "Content-Type": "application/json" },
    })) as typeof fetch;

  await assert.rejects(
    () => checkRedisHealth(),
    (err: unknown) => {
      assert.equal(isUnauthorizedError(err), true);
      assert.deepEqual(classifyRedisHealthError(err), {
        state: "error",
        detail: "Authentication required or session expired. Please sign in again.",
      });
      return true;
    }
  );

  assert.deepEqual(classifyRedisHealthError(new TypeError("boom")), {
    state: "error",
    detail: "Unable to check Redis connectivity.",
  });

  // 7. Preserves AbortError when aborted via options.signal.
  const controller = new AbortController();
  controller.abort();
  globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.signal?.aborted) {
      const abortErr = new Error("The operation was aborted.");
      abortErr.name = "AbortError";
      throw abortErr;
    }
    return new Response("{}", { status: 200 });
  }) as typeof fetch;

  await assert.rejects(
    () => checkRedisHealth({ signal: controller.signal }),
    (err: unknown) => err instanceof Error && err.name === "AbortError"
  );
});
