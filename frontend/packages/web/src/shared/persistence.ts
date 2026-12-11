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

function storage(area: Area) {
  // These preferences used a colon after the namespace in earlier versions.
  const previousKey = (key: string) => /^fireside\.(?:reading-prefs$|table-layout:|seat-invite:|assistant-sessions$)/.test(key)
    ? key.replace("fireside.", "fireside:") : undefined;

  return {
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
}

export const persistence = {
  local: storage("localStorage"),
  session: storage("sessionStorage"),
  get database(): IDBFactory | undefined {
    try { return globalThis.indexedDB; } catch { return undefined; }
  },
};
