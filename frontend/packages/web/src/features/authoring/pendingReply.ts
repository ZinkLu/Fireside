import { persistence, storageKeys } from "@/shared/persistence.ts";
// Keep in-flight drafts in sessionStorage so the user can recover from a server restart.
// Use latest_reply to reconnect to a response that is still running.
import { isJsonObject, isString } from "@fireside/domain";
import type { ConversationDraft } from "./conversationState";

const KEY = storageKeys.pendingReply;

export interface PendingReply { replyId: string; worldId: string; moduleId?: string; sessionId: string; draft: ConversationDraft }

/** A stored draft only needs its content to survive; the reply itself is re-read from the server. */
function isPendingDraft(value: unknown): value is ConversationDraft {
  return isJsonObject(value) && isString(value.content);
}

const pendingSlot = persistence.session.json(KEY, (value): PendingReply | null => {
  if (!isJsonObject(value)) return null;
  const { replyId, worldId, sessionId, moduleId, draft } = value;

  if (!isString(replyId) || !isString(worldId) || !isString(sessionId) || !isPendingDraft(draft)) return null;
  const pending: PendingReply = { replyId, worldId, sessionId, draft };

  if (isString(moduleId)) pending.moduleId = moduleId;

  return pending;
});

export function savePendingReply(pending: PendingReply) {
  pendingSlot.write(pending);
}

export function loadPendingReply() {
  return pendingSlot.read();
}

export function clearPendingReply(replyId: string) {
  if (pendingSlot.read()?.replyId === replyId) pendingSlot.remove();
}
