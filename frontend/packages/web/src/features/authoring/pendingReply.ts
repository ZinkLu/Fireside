// Keep in-flight drafts in sessionStorage so the user can recover from a server restart.
// Use latest_reply to reconnect to a response that is still running.
import { isJsonObject, isString } from "@fireside/domain";
import type { ConversationDraft } from "./conversationState";

const KEY = "fireside.authoring.pending-reply.v1";

export interface PendingReply { replyId: string; worldId: string; moduleId?: string; sessionId: string; draft: ConversationDraft }

/** A stored draft only needs its content to survive; the reply itself is re-read from the server. */
function isPendingDraft(value: unknown): value is ConversationDraft {
  return isJsonObject(value) && isString(value.content);
}

export function savePendingReply(pending: PendingReply) {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(pending));
  } catch {
    // Sending continues when draft storage is unavailable.
  }
}

export function loadPendingReply(): PendingReply | null {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(KEY) ?? "null");

    if (!isJsonObject(value)) return null;
    const { replyId, worldId, sessionId, moduleId, draft } = value;

    if (!isString(replyId) || !isString(worldId) || !isString(sessionId) || !isPendingDraft(draft)) return null;
    const pending: PendingReply = { replyId, worldId, sessionId, draft };

    if (isString(moduleId)) pending.moduleId = moduleId;

    return pending;
  } catch {
    return null;
  }
}

export function clearPendingReply(replyId: string) {
  try {
    if (loadPendingReply()?.replyId === replyId) sessionStorage.removeItem(KEY);
  } catch {
    // Storage may be unavailable.
  }
}
