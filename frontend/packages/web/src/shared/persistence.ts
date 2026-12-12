import type { JsonValue } from "@fireside/api-client/json";

/** Physical keys for durable browser state. User and document IDs are scoped by the caller. */
export const storageKeys = {
  theme: "fireside.theme.v1",
  reading: "fireside.reading-prefs",
  layout: (game: string) => `fireside.table-layout:${game}`,
  invite: (game: string, seat: string) => `fireside.seat-invite:${game}:${seat}`,
  guest: "fireside.guest-session.v2",
  owner: "fireside.owner-passphrase.v1",
  sessions: "fireside.assistant-sessions",
  pendingReply: "fireside.authoring.pending-reply.v1",
  conversation: (identity: string) => `fireside.authoring.drafts.v2:${identity}`,
  metadata: "fireside.document-metadata",
  lastDocument: (id: string) => `fireside.workspace.last.${id}`,
  position: (id: string) => `fireside.workspace.position.${id}`,
  draftDatabase: "fireside-document-drafts",
} as const;

type Area = "localStorage" | "sessionStorage";

function readJson(raw: string | null): JsonValue {
  if (raw === null) return null;

  try {
    // SAFETY: JSON.parse without a reviver can only produce a JSON value.
    return JSON.parse(raw) as JsonValue;
  } catch { return null; }
}

function storage(area: Area) {
  // These preferences used a colon after the namespace in earlier versions.
  const previousKey = (key: string) => /^fireside\.(?:reading-prefs$|table-layout:|seat-invite:|assistant-sessions$)/.test(key)
    ? key.replace("fireside.", "fireside:") : undefined;

  const raw = {
    getItem(key: string): string | null {
      try {
        const store = globalThis[area];
        const current = store.getItem(key);
        const previous = previousKey(key);

        return current ?? (previous ? store.getItem(previous) : null);
      } catch { return null; }
    },
    setItem(key: string, value: string): void {
      try { globalThis[area].setItem(key, value); } catch { /* Storage may be disabled or full. */ }
    },
    removeItem(key: string): void {
      try {
        const store = globalThis[area];
        store.removeItem(key);
        const previous = previousKey(key);

        if (previous) store.removeItem(previous);
      } catch { /* Storage may be disabled. */ }
    },
  };

  return {
    ...raw,
    json<T>(key: string, decode: (value: JsonValue) => T) {
      return {
        read(): T {
          return decode(readJson(raw.getItem(key)));
        },
        write(value: T): void { raw.setItem(key, JSON.stringify(value)); },
        remove(): void { raw.removeItem(key); },
      };
    },
  };
}

export const persistence = {
  local: storage("localStorage"),
  session: storage("sessionStorage"),
  get database(): IDBFactory | undefined {
    try { return globalThis.indexedDB; } catch { return undefined; }
  },
};
