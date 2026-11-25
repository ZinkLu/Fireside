interface Entry { controller: AbortController; promise: Promise<string>; url?: string; size: number; refs: number; used: number }

/** Active media keeps its URL; unused entries are evicted by recency and byte budget. */
export function createMediaCache(maxEntries = 32, maxBytes = 64 * 1024 * 1024) {
  const entries = new Map<string, Entry>();

  const remove = (key: string, entry: Entry) => {
    if (entries.get(key) === entry) entries.delete(key);
    entry.controller.abort();

    if (entry.url) URL.revokeObjectURL(entry.url);
  };

  const trim = () => {
    let bytes = [...entries.values()].reduce((sum, entry) => sum + entry.size, 0);

    for (const [key, entry] of [...entries].sort((a, b) => a[1].used - b[1].used)) {
      if (entries.size <= maxEntries && bytes <= maxBytes) break;

      if (!entry.refs) { bytes -= entry.size; remove(key, entry); }
    }
  };

  return {
    acquire(key: string, fetchBlob: (signal: AbortSignal) => Promise<Blob>) {
      let entry = entries.get(key);

      if (!entry) {
        const controller = new AbortController();
        const next: Entry = { controller, promise: Promise.resolve(""), size: 0, refs: 0, used: Date.now() };
        next.promise = fetchBlob(controller.signal).then((blob) => {
          if (controller.signal.aborted) throw new DOMException("Aborted", "AbortError");
          next.url = URL.createObjectURL(blob);
          next.size = blob.size;
          trim();

          return next.url;
        }).catch((cause: unknown) => { if (entries.get(key) === next) entries.delete(key); throw cause; });
        entry = next; entries.set(key, next);
      }

      entry.refs++; entry.used = Date.now();
      const current = entry;
      let released = false;

      return { promise: entry.promise, release: () => {
        if (released) return;
        released = true;
        current.refs--;
        current.used = Date.now();

        if (!current.refs && !current.url) remove(key, current); else trim();
      } };
    },
    clear() { for (const [key, entry] of entries) remove(key, entry); },
    size: () => entries.size,
  };
}

export const mediaCache = createMediaCache();
