import { persistence, storageKeys } from "@/shared/persistence.ts";
// Index sessionStorage drafts by tab identity and editing scope.
// Retain drafts on refresh and navigation. Confirm before closing a tab with unsaved changes.
// Document bodies keep their unsent edits in the IndexedDB draft store instead (bodyDrafts.ts).
import type { CharacterMeta } from "@fireside/api-client";
import { isJsonObject, isString, type JsonObject, type JsonValue } from "@fireside/domain";
import { useSyncExternalStore } from "react";

import { readGuestSession } from "@/shared/api/client";
import { bodyDrafts } from "./bodyDrafts";

export interface DocumentDraft {
  baseline: string;
  fingerprint: string;
  name: string;
  doc_type: string;
  aliases: string;
  /** Explicit summary supplied by the author. */
  summary: string;
  avatar_ref: string | null;
  attributes: JsonObject;
  /** Typed metadata of system-special document types; absent in drafts written before seats moved here. */
  meta?: CharacterMeta | null;
}

// Session storage for drafts
const listeners = new Set<() => void>();
const stores = new Map<string, (value: JsonValue) => boolean>();

function loadAll(): Map<string, Map<string, unknown>> {
  const out = new Map<string, Map<string, unknown>>();

  try {
    for (const storageKey of stores.keys()) {
      const value: unknown = JSON.parse(persistence.session.getItem(storageKey) ?? "{}");
      const validate = stores.get(storageKey);

      if (isJsonObject(value) && validate) {
        // Discard malformed stored data before constructing an editor draft.
        const store = new Map<string, unknown>();

        for (const [key, entry] of Object.entries(value)) {
          if (validate(entry)) store.set(key, entry);
        }

        out.set(storageKey, store);
      }
    }
  } catch {
    // Unreadable keys have no stored draft.
  }

  return out;
}

let entries = loadAll();
let guarded = false;

function reload() {
  entries = loadAll();

  // Restore the unload warning immediately if this tab already has drafts.
  if (anyDraft()) guardUnload();
  listeners.forEach((listener) => { listener(); });
}

function anyDraft(): boolean {
  return [...entries.values()].some((store) => store.size > 0) || bodyDrafts().unsynced().size > 0;
}

/** Confirm before closing a tab with unsaved changes in any scope. */
function guardUnload() {
  if (guarded) return;
  guarded = true;
  window.addEventListener("beforeunload", (event) => { if (anyDraft()) event.preventDefault(); });
}

function storageOf<T>(storageKey: string, isValue: (value: unknown) => value is T) {
  const fresh = !stores.has(storageKey);
  stores.set(storageKey, isValue);

  if (fresh) reload();

  return {
    read(key: string): T | null {
      // SAFETY: every entry in this store passed the `isValue` guard for T at load or write time.
      return (entries.get(storageKey)?.get(key) as T | undefined) ?? null;
    },
    write(key: string, value: T | null): void {
      const store = new Map(entries.get(storageKey) ?? []);

      if (value) store.set(key, value);
      else store.delete(key);
      entries = new Map(entries);
      entries.set(storageKey, store);

      try {
        persistence.session.setItem(storageKey, JSON.stringify(Object.fromEntries(store)));
      } catch {
        // The current tab retains the draft when persistence fails.
      }

      if (store.size) guardUnload();
      listeners.forEach((listener) => { listener(); });
    },
    useEntry(key: string): T | null {
      return useSyncExternalStore(subscribe, () => this.read(key));
    },
    idsUnderPrefix(prefix: string): Set<string> {
      return new Set([...(entries.get(storageKey)?.keys() ?? [])].flatMap((key) => key.startsWith(prefix) ? [key.slice(prefix.length)] : []));
    },
  };
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);

  return () => { listeners.delete(listener); };
};

// Body edits still on their way to the server also warn before the tab closes.
bodyDrafts().subscribe(() => { if (bodyDrafts().unsynced().size) guardUnload(); });

// Entity field drafts
const documentIdentity = () => readGuestSession()?.principalId ?? "author";

function isCharacterMeta(value: unknown): value is CharacterMeta | null | undefined {
  if (value === undefined || value === null) return true;

  if (!isJsonObject(value)) return false;
  const { seat } = value;

  return seat === undefined || seat === null || seat === "player" || seat === "npc";
}

function isDocumentDraft(value: unknown): value is DocumentDraft {
  if (!isJsonObject(value)) return false;
  const { baseline, fingerprint, name, doc_type, aliases, summary, attributes, avatar_ref, meta } = value;

  return [baseline, fingerprint, name, doc_type, aliases, summary].every(isString)
    && (avatar_ref === null || isString(avatar_ref))
    && isJsonObject(attributes)
    && isCharacterMeta(meta);
}

const documentStore = storageOf(storageKeys.metadata, isDocumentDraft);

export const documentDraftKey = (worldId: string, entityId: string) => `${documentIdentity()}:${worldId}:${entityId}`;
export const readDocumentDraft = (key: string) => documentStore.read(key);
export const writeDocumentDraft = (key: string, draft: DocumentDraft | null) => { documentStore.write(key, draft); };
export const useDocumentDraft = (key: string) => documentStore.useEntry(key);

const underPrefix = (keys: ReadonlySet<string>, prefix: string) => [...keys].flatMap((key) => key.startsWith(prefix) ? [key.slice(prefix.length)] : []);

/** Identify entries with unsaved drafts for their list badges, including body edits this device has not sent yet. */
export function useDocumentDraftIds(worldId: string): ReadonlySet<string> {
  useSyncExternalStore(subscribe, () => entries);
  const bodies = useSyncExternalStore(bodyDrafts().subscribe, bodyDrafts().keys);
  const prefix = `${documentIdentity()}:${worldId}:`;

  return new Set([...documentStore.idsUnderPrefix(prefix), ...underPrefix(bodies, prefix)]);
}

/** Identify entries this tab is still saving: unsaved properties, and body edits on their way to the server. */
export function useUnsavedIds(worldId: string): ReadonlySet<string> {
  useSyncExternalStore(subscribe, () => entries);
  const sending = useSyncExternalStore(bodyDrafts().subscribe, bodyDrafts().unsynced);
  const prefix = `${documentIdentity()}:${worldId}:`;

  return new Set([...documentStore.idsUnderPrefix(prefix), ...underPrefix(sending, prefix)]);
}

/** Forget every draft of a deleted document. */
export function forgetDocumentDrafts(key: string): void {
  bodyDrafts().forget(key);
  documentStore.write(key, null);
}
