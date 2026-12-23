import assert from "node:assert/strict";
import test from "node:test";
import type { WorkflowResponse, WorkflowStreamEvent } from "../src/types/api.ts";
import {
  API_BASE_URL,
  ApiClientError,
  addConversationMessage,
  extractErrorMessage,
  parseSseDataBlock,
  runResearch,
  runWorkflowStream,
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
  const result = await runWorkflowStream({ question: expectedResult.question }, (evt) =>
    seenEvents.push(evt)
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
    () => runWorkflowStream({ question: "Explain ACID", conversation_id: "missing-id" }),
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

  const fallbackResp = await runWorkflowStream({ question: fallbackResult.question });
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
    () => runWorkflowStream({ question: "Explain ACID" }),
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
    () => runWorkflowStream({ question: "Explain ACID" }),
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
    () => runResearch({ question: "Explain ACID" }),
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

  await addConversationMessage("c-1", "assistant", "Saved text", "r-1", null);
  const wf = buildWorkflowResult();
  await addConversationMessage("c-1", "assistant", "Saved workflow", "r-1", wf);

  const firstPayload = JSON.parse(sentBodies[0]) as Record<string, unknown>;
  assert.equal("workflow" in firstPayload, false);

  const secondPayload = JSON.parse(sentBodies[1]) as { workflow?: WorkflowResponse };
  assert.equal(secondPayload.workflow?.workflow_type, "research_only");
});
