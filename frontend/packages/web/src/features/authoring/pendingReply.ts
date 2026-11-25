// Keep in-flight drafts in sessionStorage so the user can recover from a server restart.
// Use latest_reply to reconnect to a response that is still running.
import type { ConversationDraft } from "./conversationState";

const KEY = "fireside.authoring.pending-reply.v1";

export interface PendingReply { replyId: string; worldId: string; moduleId?: string; sessionId: string; draft: ConversationDraft }

export function savePendingReply(pending: PendingReply) {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(pending));
  } catch {
    // 存不下只是失去"重启后还回草稿"，发送照常进行
  }
}

export function loadPendingReply(): PendingReply | null {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(KEY) ?? "null");

    if (!value || typeof value !== "object") return null;
    const item = value as Partial<PendingReply>;

    if (typeof item.replyId !== "string" || typeof item.worldId !== "string" || typeof item.sessionId !== "string" || !item.draft || typeof item.draft.content !== "string") return null;

    return item as PendingReply;
  } catch {
    return null;
  }
}

export function clearPendingReply(replyId: string) {
  try {
    if (loadPendingReply()?.replyId === replyId) sessionStorage.removeItem(KEY);
  } catch {
    // 同上
  }
}
