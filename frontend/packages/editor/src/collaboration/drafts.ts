// Keep document body edits the server has not stored yet in IndexedDB, as the raw Loro update bytes, so that a
// reload, a crash or a lost connection never loses them. Every page load writes its own record for a document, so
// two tabs never overwrite each other; whoever opens the document next merges every record it finds and removes
// each one once the server has stored it, unless its writer replaced it in the meantime.

/** Why a stored draft was set aside instead of merged: unreadable bytes, or edits to a body that was replaced. */
export type DraftProblem = "corrupt" | "stale";

/** One stored draft. `update` is null when the stored value is not readable bytes. */
export interface BodyDraft {
  id: string;
  key: string;
  update: Uint8Array | null;
  /** Changes with every write, so a merged draft is removed only while nobody has rewritten it. */
  stamp: string;
}

/** A record as storage holds it: older pages, other versions or damaged storage may hold anything in `update`. */
export interface StoredDraft {
  id: string;
  key: string;
  update: unknown;
  stamp: string;
  problem?: DraftProblem;
}

/** The storage operations the draft store needs: IndexedDB in browsers, memory elsewhere. */
export interface DraftBackend {
  /** Every draft that is not set aside. */
  list(): Promise<StoredDraft[]>;
  byKey(key: string): Promise<StoredDraft[]>;
  put(record: StoredDraft): Promise<void>;
  remove(id: string): Promise<void>;
  /** Remove a draft unless it was rewritten after `stamp`; with a problem, set it aside instead. */
  settle(id: string, stamp: string, problem?: DraftProblem): Promise<void>;
  /** Keep bytes that cannot be merged out of the way, for the author to see and dismiss. */
  putAside(record: StoredDraft): Promise<void>;
  /** The problems of the drafts set aside for a document. */
  problems(key: string): Promise<DraftProblem[]>;
  /** Delete the drafts set aside for a document. */
  dismiss(key: string): Promise<void>;
  /** Delete every draft of a document, set aside or not. */
  forget(key: string): Promise<void>;
}

export interface BodyDraftStore {
  /** Every stored draft of a document: this page's, an earlier page's or another tab's. */
  load(key: string): Promise<BodyDraft[]>;
  /** Replace this page's draft of a document; null removes it. Only the latest value waiting for storage is written. */
  write(key: string, update: Uint8Array | null): void;
  /** Remove merged drafts whose edits the server has stored, or set aside drafts that cannot be merged. */
  settle(drafts: readonly BodyDraft[], problem?: DraftProblem): void;
  /** Set aside edits this page made to a body that was replaced, and drop its draft. */
  setAside(key: string, update: Uint8Array, problem: DraftProblem): void;
  problems(key: string): Promise<DraftProblem[]>;
  dismiss(key: string): void;
  /** Delete everything stored for a deleted document. */
  forget(key: string): void;
  /** Documents with a stored draft, from any page; a new set after every change. */
  keys: () => ReadonlySet<string>;
  /** Report whether this page is still sending edits of a document to the server. */
  setUnsynced(key: string, unsynced: boolean): void;
  /** Documents this page is still sending edits of; a new set after every change. */
  unsynced: () => ReadonlySet<string>;
  subscribe: (listener: () => void) => () => void;
  /** Resolves once every operation issued so far has reached storage. */
  idle(): Promise<void>;
}

const pageId = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;

const readable = (record: StoredDraft): BodyDraft => ({
  id: record.id,
  key: record.key,
  update: record.update instanceof Uint8Array ? record.update : null,
  stamp: record.stamp,
});

export function createBodyDraftStore(backend: DraftBackend): BodyDraftStore {
  const page = pageId();
  const listeners = new Set<() => void>();
  /** Record ids per document, as far as this page knows. */
  const ids = new Map<string, Set<string>>();
  const writes = new Map<string, Uint8Array | null>();
  let counter = 0;
  let keys: ReadonlySet<string> = new Set();
  let unsynced: ReadonlySet<string> = new Set();
  let chain: Promise<void> = Promise.resolve();

  const own = (key: string) => `${key}|${page}`;

  /** Tell subscribers when the set of documents with drafts changed; rewriting a draft alone changes nothing they show. */
  const changed = () => {
    const next = new Set([...ids].flatMap(([key, set]) => set.size ? [key] : []));

    if (next.size === keys.size && [...next].every((key) => keys.has(key))) return;
    keys = next;
    listeners.forEach((listener) => { listener(); });
  };

  const track = (key: string, id: string, present: boolean) => {
    const set = ids.get(key) ?? new Set<string>();

    if (present) set.add(id);
    else set.delete(id);

    if (set.size) ids.set(key, set);
    else ids.delete(key);
  };

  /** Run storage operations one at a time, in the order they were issued. A failed one costs only its own record. */
  const enqueue = (op: () => Promise<void>) => {
    chain = chain.then(op).catch(() => undefined);

    return chain;
  };

  /** Reread which records of a document storage holds, counting this page's queued writes as done. */
  const refresh = async (key: string) => {
    const stored = new Set((await backend.byKey(key)).map((record) => record.id));

    if (writes.has(key)) {
      if (writes.get(key)) stored.add(own(key));
      else stored.delete(own(key));
    }

    if (stored.size) ids.set(key, stored);
    else ids.delete(key);
    changed();
  };

  const write = (key: string, update: Uint8Array | null) => {
    const queued = writes.has(key);
    writes.set(key, update);
    track(key, own(key), update !== null);
    changed();

    if (queued) return;
    void enqueue(async () => {
      const latest = writes.get(key) ?? null;
      writes.delete(key);
      counter += 1;

      if (latest) await backend.put({ id: own(key), key, update: latest, stamp: `${page}:${String(counter)}` });
      else await backend.remove(own(key));
    });
  };

  void enqueue(async () => {
    for (const record of await backend.list()) track(record.key, record.id, true);
    changed();
  });

  return {
    async load(key) {
      await chain;

      return (await backend.byKey(key)).map(readable);
    },
    write,
    settle(drafts, problem) {
      // This page's own record follows its writes; only a problem moves it.
      const settled = drafts.filter((draft) => draft.id !== own(draft.key) || problem);

      for (const draft of settled) void enqueue(() => backend.settle(draft.id, draft.stamp, problem));

      // A record its writer replaced in the meantime stays, so the index is reread rather than assumed.
      for (const key of new Set(settled.map((draft) => draft.key))) void enqueue(() => refresh(key));
    },
    setAside(key, update, problem) {
      counter += 1;
      const stamp = `${page}:${String(counter)}`;
      void enqueue(() => backend.putAside({ id: `${key}|${stamp}`, key, update, stamp, problem }));
      write(key, null);
    },
    async problems(key) {
      await chain;

      return backend.problems(key);
    },
    dismiss(key) {
      void enqueue(() => backend.dismiss(key));
    },
    forget(key) {
      writes.delete(key);
      ids.delete(key);
      changed();
      void enqueue(() => backend.forget(key));
    },
    keys: () => keys,
    setUnsynced(key, value) {
      if (unsynced.has(key) === value) return;
      const next = new Set(unsynced);

      if (value) next.add(key);
      else next.delete(key);
      unsynced = next;
      listeners.forEach((listener) => { listener(); });
    },
    unsynced: () => unsynced,
    subscribe(listener) {
      listeners.add(listener);

      return () => { listeners.delete(listener); };
    },
    idle: () => chain,
  };
}

/** Keep drafts in memory: for environments without IndexedDB, and for tests. */
export function memoryDraftBackend(): DraftBackend & { records: Map<string, StoredDraft>; aside: Map<string, StoredDraft> } {
  const records = new Map<string, StoredDraft>();
  const aside = new Map<string, StoredDraft>();

  return {
    records,
    aside,
    list: () => Promise.resolve([...records.values()]),
    byKey: (key) => Promise.resolve([...records.values()].filter((record) => record.key === key)),
    put(record) {
      records.set(record.id, record);

      return Promise.resolve();
    },
    remove(id) {
      records.delete(id);

      return Promise.resolve();
    },
    settle(id, stamp, problem) {
      const record = records.get(id);

      if (record?.stamp === stamp) {
        records.delete(id);

        if (problem) aside.set(id, { ...record, problem });
      }

      return Promise.resolve();
    },
    putAside(record) {
      aside.set(record.id, record);

      return Promise.resolve();
    },
    problems: (key) => Promise.resolve([...aside.values()].flatMap((record) => record.key === key && record.problem ? [record.problem] : [])),
    dismiss(key) {
      for (const [id, record] of aside) if (record.key === key) aside.delete(id);

      return Promise.resolve();
    },
    forget(key) {
      for (const store of [records, aside]) for (const [id, record] of store) if (record.key === key) store.delete(id);

      return Promise.resolve();
    },
  };
}
