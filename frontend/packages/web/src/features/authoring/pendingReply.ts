// 在途回复的本地记录（sessionStorage，按标签页）：服务端重启丢了这条回复时，刷新后把草稿还回输入框。
// 仍在生成的回复不靠它恢复——对话详情的 latest_reply 会告诉页面接上哪一条。
import type { ConversationDraft } from "./conversationState";

const KEY = "fireside.authoring.pending-reply.v1";

export interface PendingReply { replyId: string; worldId: string; sessionId: string; draft: ConversationDraft }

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
