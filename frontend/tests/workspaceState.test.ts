import assert from "node:assert/strict";
import test from "node:test";
import type { ConversationMessage } from "../src/types/api.ts";
import {
  MAX_QUESTION_LENGTH,
  findMatchingAssistantMessageId,
  omitRecordKey,
  removeDeletedReportFromMessages,
  validatePromptQuestion,
} from "../src/utils/workspaceState.ts";

test("validatePromptQuestion matches backend question rules cleanly", () => {
  assert.equal(validatePromptQuestion("   ").value, null);
  assert.match(validatePromptQuestion("   ").error ?? "", /enter a research or study question/i);

  assert.equal(validatePromptQuestion("ab").value, null);
  assert.match(validatePromptQuestion("ab").error ?? "", /at least 3 characters/i);

  assert.equal(validatePromptQuestion("???").value, null);
  assert.match(validatePromptQuestion("???").error ?? "", /at least 3 characters/i);

  const tooLong = "a".repeat(MAX_QUESTION_LENGTH + 1);
  assert.equal(validatePromptQuestion(tooLong).value, null);
  assert.match(validatePromptQuestion(tooLong).error ?? "", /under 2000 characters/i);

  const valid = validatePromptQuestion("  Explain\nphotosynthesis step by step  ");
  assert.equal(valid.error, null);
  assert.equal(valid.value, "Explain\nphotosynthesis step by step");

  const exactMax = validatePromptQuestion("x".repeat(MAX_QUESTION_LENGTH));
  assert.equal(exactMax.error, null);
  assert.equal(exactMax.value?.length, MAX_QUESTION_LENGTH);
});

test("findMatchingAssistantMessageId pairs workflow responses with persisted assistant turns", () => {
  const messages: ConversationMessage[] = [
    {
      id: "m1",
      conversation_id: "c1",
      sequence: 1,
      role: "user",
      content: "Q1",
      research_id: null,
      created_at: "2026-12-23T10:00:00Z",
    },
    {
      id: "m2",
      conversation_id: "c1",
      sequence: 2,
      role: "assistant",
      content: "A1",
      research_id: "r1",
      created_at: "2026-12-23T10:00:01Z",
    },
    {
      id: "m3",
      conversation_id: "c1",
      sequence: 3,
      role: "user",
      content: "Q2",
      research_id: null,
      created_at: "2026-12-23T10:01:00Z",
    },
    {
      id: "m4",
      conversation_id: "c1",
      sequence: 4,
      role: "assistant",
      content: "A2",
      research_id: "r2",
      created_at: "2026-12-23T10:01:01Z",
    },
  ];

  assert.equal(findMatchingAssistantMessageId(messages, "r1"), "m2");
  assert.equal(findMatchingAssistantMessageId(messages, "r2"), "m4");
  assert.equal(findMatchingAssistantMessageId(messages, null), "m4");
  assert.equal(findMatchingAssistantMessageId([], "r1"), null);
});

test("removeDeletedReportFromMessages and omitRecordKey evict deleted report references safely", () => {
  const messages: ConversationMessage[] = [
    {
      id: "m1",
      conversation_id: "c1",
      sequence: 1,
      role: "assistant",
      content: "A1",
      research_id: "r1",
      created_at: "2026-12-23T10:00:01Z",
    },
    {
      id: "m2",
      conversation_id: "c1",
      sequence: 2,
      role: "assistant",
      content: "A2",
      research_id: "r2",
      created_at: "2026-12-23T10:01:01Z",
    },
  ];

  assert.equal(removeDeletedReportFromMessages(null, "r1"), null);
  assert.equal(removeDeletedReportFromMessages(messages, "r999"), messages);

  const cleaned = removeDeletedReportFromMessages(messages, "r1");
  assert.ok(cleaned);
  assert.equal(cleaned[0].research_id, null);
  assert.equal(cleaned[1].research_id, "r2");

  const originalMap = { r1: { title: "One" }, r2: { title: "Two" } };
  const pruned = omitRecordKey(originalMap, "r1");
  assert.deepEqual(pruned, { r2: { title: "Two" } });
  assert.ok("r1" in originalMap);
  assert.equal(omitRecordKey(originalMap, "r999"), originalMap);
});
