import type { ConversationDraft } from "./conversationState";

type DraftStorage = Pick<Storage, "getItem" | "setItem">;

const storageKey = (identity: string) => `fireside.authoring.drafts.v2:${identity}`;

function isDraft(value: unknown): value is ConversationDraft {
  if (!value || typeof value !== "object") return false;
  const draft = value as Record<string, unknown>;

  return typeof draft.content === "string" && (draft.mode === "ask" || draft.mode === "edit") && typeof draft.webSearch === "boolean" && typeof draft.searchQuery === "string";
}

/** Save drafts for the current tab identity. */
export function loadConversationDrafts(identity: string, storage: DraftStorage = sessionStorage): Record<string, ConversationDraft> {
  try {
    const data: unknown = JSON.parse(storage.getItem(storageKey(identity)) ?? "{}");

    if (!data || typeof data !== "object") return {};

    return Object.fromEntries(Object.entries(data).filter((entry): entry is [string, ConversationDraft] => isDraft(entry[1])));
  } catch { return {}; }
}

export function saveConversationDrafts(identity: string, drafts: Record<string, ConversationDraft>, storage: DraftStorage = sessionStorage) {
  try { storage.setItem(storageKey(identity), JSON.stringify(drafts)); } catch { /* 本次页面内的草稿仍在内存中。 */ }
}
