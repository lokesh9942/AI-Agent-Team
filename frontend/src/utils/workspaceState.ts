import type { ConversationMessage } from "../types/api";

export const MIN_QUESTION_LENGTH = 3;
export const MAX_QUESTION_LENGTH = 2000;

export interface PromptValidationResult {
  value: string | null;
  error: string | null;
}

/**
 * Validate a study/research prompt consistently with backend `validate_question_text`.
 */
export function validatePromptQuestion(raw: string): PromptValidationResult {
  const trimmed = raw.trim();
  const normalized = trimmed.replace(/\s+/g, " ");

  if (!normalized) {
    return {
      value: null,
      error: "Please enter a research or study question before sending.",
    };
  }

  if (normalized.length < MIN_QUESTION_LENGTH || !/[\p{L}\p{N}]/u.test(normalized)) {
    return {
      value: null,
      error: `Please enter a meaningful question with at least ${MIN_QUESTION_LENGTH} characters.`,
    };
  }

  if (normalized.length > MAX_QUESTION_LENGTH) {
    return {
      value: null,
      error: `Question is too long. Please keep it under ${MAX_QUESTION_LENGTH} characters.`,
    };
  }

  return {
    value: trimmed,
    error: null,
  };
}

/**
 * Locate the assistant message ID matching a newly persisted research_id (or the latest assistant turn).
 */
export function findMatchingAssistantMessageId(
  messages: ConversationMessage[],
  researchId: string | null
): string | null {
  if (researchId) {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      const msg = messages[i];
      if (msg.role === "assistant" && msg.research_id === researchId) {
        return msg.id;
      }
    }
  }
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i].role === "assistant") {
      return messages[i].id;
    }
  }
  return null;
}

/**
 * Sync local message state when a linked research_history record is deleted (`ON DELETE SET NULL`).
 */
export function removeDeletedReportFromMessages(
  messages: ConversationMessage[] | null,
  deletedResearchId: string
): ConversationMessage[] | null {
  if (!messages) return null;
  let changed = false;
  const next = messages.map((msg) => {
    if (msg.research_id === deletedResearchId) {
      changed = true;
      return { ...msg, research_id: null };
    }
    return msg;
  });
  return changed ? next : messages;
}

/**
 * Return a shallow copy of a record map without the specified key.
 */
export function omitRecordKey<T>(record: Record<string, T>, keyToRemove: string): Record<string, T> {
  if (!(keyToRemove in record)) {
    return record;
  }
  const next = { ...record };
  delete next[keyToRemove];
  return next;
}
