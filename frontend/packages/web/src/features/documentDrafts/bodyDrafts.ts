import { persistence, storageKeys } from "@/shared/persistence.ts";
import { createBodyDraftStore, memoryDraftBackend, type BodyDraftStore, type DraftBackend, type StoredDraft, type DraftProblem } from "@fireside/editor/drafts";

const DRAFTS = "drafts";
const ASIDE = "aside";

function isStoredDraft(value: unknown): value is StoredDraft {
  if (!value || typeof value !== "object") return false;

  return "id" in value && typeof value.id === "string" && "key" in value && typeof value.key === "string"
    && "stamp" in value && typeof value.stamp === "string";
}

function isProblem(value: unknown): value is DraftProblem {
  return value === "corrupt" || value === "stale";
}

const completion = (tx: IDBTransaction) => new Promise<void>((resolve, reject) => {
  tx.oncomplete = () => { resolve(); };

  tx.onerror = () => { reject(tx.error ?? new Error("IndexedDB transaction failed")); };

  tx.onabort = () => { reject(tx.error ?? new Error("IndexedDB transaction aborted")); };
});

const outcome = <T>(request: IDBRequest<T>) => new Promise<T>((resolve, reject) => {
  request.onsuccess = () => { resolve(request.result); };

  request.onerror = () => { reject(request.error ?? new Error("IndexedDB request failed")); };
});

/** Store drafts in IndexedDB; when the database cannot be opened, keep them in memory for this page. */
export function indexedDbDraftBackend(factory: IDBFactory, name: string = storageKeys.draftDatabase): DraftBackend {
  const fallback = memoryDraftBackend();

  const database = new Promise<IDBDatabase | null>((resolve) => {
    try {
      const request = factory.open(name, 1);
      request.onupgradeneeded = () => {
        const db = request.result;
        db.createObjectStore(DRAFTS, { keyPath: "id" }).createIndex("key", "key");
        db.createObjectStore(ASIDE, { keyPath: "id" }).createIndex("key", "key");
      };

      request.onsuccess = () => {
        const db = request.result;
        // A newer page upgrading the schema takes over; later operations here fail and cost only crash recovery.
        db.onversionchange = () => { db.close(); };

        resolve(db);
      };

      request.onerror = () => { resolve(null); };

      request.onblocked = () => { resolve(null); };
    } catch {
      resolve(null);
    }
  });

  /** Delete every record of a document from one store, inside the caller's transaction. */
  const deleteByKey = (tx: IDBTransaction, store: string, key: string) => {
    const cursor = tx.objectStore(store).index("key").openCursor(IDBKeyRange.only(key));
    cursor.onsuccess = () => {
      if (!cursor.result) return;
      cursor.result.delete();
      cursor.result.continue();
    };
  };

  const records = async (db: IDBDatabase, store: string, key?: string): Promise<StoredDraft[]> => {
    const source = db.transaction(store, "readonly").objectStore(store);
    const found: unknown[] = await outcome(key === undefined ? source.getAll() : source.index("key").getAll(IDBKeyRange.only(key)));

    return found.filter(isStoredDraft);
  };

  const read = async <T>(fallbackOp: () => Promise<T>, op: (db: IDBDatabase) => Promise<T>) => {
    const db = await database;

    return db ? op(db) : fallbackOp();
  };

  const write = async (fallbackOp: () => Promise<void>, stores: string[], op: (tx: IDBTransaction) => void) => {
    const db = await database;

    if (!db) return fallbackOp();
    const tx = db.transaction(stores, "readwrite");
    op(tx);

    return completion(tx);
  };

  return {
    list: () => read(() => fallback.list(), (db) => records(db, DRAFTS)),
    byKey: (key) => read(() => fallback.byKey(key), (db) => records(db, DRAFTS, key)),
    put: (record) => write(() => fallback.put(record), [DRAFTS], (tx) => { tx.objectStore(DRAFTS).put(record); }),
    remove: (id) => write(() => fallback.remove(id), [DRAFTS], (tx) => { tx.objectStore(DRAFTS).delete(id); }),
    settle: (id, stamp, problem) => write(() => fallback.settle(id, stamp, problem), [DRAFTS, ASIDE], (tx) => {
      const drafts = tx.objectStore(DRAFTS);
      const current = drafts.get(id);
      current.onsuccess = () => {
        const record: unknown = current.result;

        if (!isStoredDraft(record) || record.stamp !== stamp) return;
        drafts.delete(id);

        if (problem) tx.objectStore(ASIDE).put({ ...record, problem });
      };
    }),
    putAside: (record) => write(() => fallback.putAside(record), [ASIDE], (tx) => { tx.objectStore(ASIDE).put(record); }),
    problems: (key) => read(() => fallback.problems(key), async (db) => (await records(db, ASIDE, key)).flatMap((record) => isProblem(record.problem) ? [record.problem] : [])),
    dismiss: (key) => write(() => fallback.dismiss(key), [ASIDE], (tx) => { deleteByKey(tx, ASIDE, key); }),
    forget: (key) => write(() => fallback.forget(key), [DRAFTS, ASIDE], (tx) => {
      deleteByKey(tx, DRAFTS, key);
      deleteByKey(tx, ASIDE, key);
    }),
  };
}

let shared: BodyDraftStore | undefined;

/** The draft store of this page. */
export function bodyDrafts(): BodyDraftStore {
  if (!shared) {
    const database = persistence.database;
    shared = createBodyDraftStore(database ? indexedDbDraftBackend(database) : memoryDraftBackend());
  }

  return shared;
}
