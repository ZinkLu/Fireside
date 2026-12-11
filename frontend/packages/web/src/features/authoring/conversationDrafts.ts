import { persistence, storageKeys } from "../../shared/persistence.ts";
import { isJsonObject } from "@fireside/domain/json";
import type { ConversationDraft } from "./conversationState";

type DraftStorage = Pick<Storage, "getItem" | "setItem">;

const storageKey = (identity: string) => storageKeys.conversation(identity);

// The JSON object discriminator stays local: node --test imports this module directly,
// and directly tested modules keep runtime self-containment (type-only imports only).

function isDraft(value: unknown): value is ConversationDraft {
  if (!value || typeof value !== "object") return false;

  // SAFETY: value just passed the non-null object check, and every required field is
  // re-validated below before the record is accepted as a draft.
  const draft = value as Partial<ConversationDraft>;

  return typeof draft.content === "string" && (draft.mode === "ask" || draft.mode === "edit") && typeof draft.webSearch === "boolean" && typeof draft.searchQuery === "string";
}

/** Save drafts for the current tab identity. */
export function loadConversationDrafts(identity: string, storage: DraftStorage = persistence.session): Record<string, ConversationDraft> {
  try {
    const data: unknown = JSON.parse(storage.getItem(storageKey(identity)) ?? "{}");

    if (!isJsonObject(data)) return {};
    const entries: [string, ConversationDraft][] = [];

    for (const [key, candidate] of Object.entries(data)) {
      if (isDraft(candidate)) entries.push([key, candidate]);
    }

    return Object.fromEntries(entries);
  } catch { return {}; }
}

export function saveConversationDrafts(identity: string, drafts: Record<string, ConversationDraft>, storage: DraftStorage = persistence.session) {
  try { storage.setItem(storageKey(identity), JSON.stringify(drafts)); } catch { /* Keep the in-memory draft. */ }
}
