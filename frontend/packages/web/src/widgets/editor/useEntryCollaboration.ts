import type { Realtime } from "@fireside/api-client";
import { configureLoroDoc } from "@fireside/editor";
import { useQueryClient } from "@tanstack/react-query";
import { LoroDoc } from "loro-crdt";
import { useMemo, useSyncExternalStore } from "react";
import { useRealtime } from "../../shared/api/connection";
import { qk } from "../../shared/api/qk";
import { bodyDrafts } from "../../shared/bodyDrafts";
import { documentDraftKey } from "../../shared/drafts";
import { DocumentSession } from "./documentSession";

/** One session per document and connection, shared by every editor showing it and kept while it still sends. */
const sessions = new WeakMap<Realtime, Map<string, DocumentSession>>();

const createDoc = () => {
  const doc = new LoroDoc();
  configureLoroDoc(doc);

  return doc;
};

export function useEntryCollaboration(container: string, id: string) {
  const realtime = useRealtime();
  const qc = useQueryClient();
  const key = documentDraftKey(container, id);

  const session = useMemo(() => {
    const active = sessions.get(realtime) ?? new Map<string, DocumentSession>();
    sessions.set(realtime, active);
    const current = active.get(key);

    if (current && !current.released) return current;

    const created: DocumentSession = new DocumentSession({
      key,
      drafts: bodyDrafts(),
      createDoc,
      open: (version, handlers) => realtime.document(id, version, handlers),
      onRelease: () => {
        if (active.get(key) === created) active.delete(key);

        // Lists and previews read the stored projection; refetching them passes the server's flush barrier.
        for (const queryKey of [qk.entity(id), qk.entityDirectory(container), qk.allModuleDetails(), qk.allRuleDetails()]) void qc.invalidateQueries({ queryKey });
      },
    });

    active.set(key, created);

    return created;
  }, [realtime, qc, container, id, key]);

  const state = useSyncExternalStore(session.subscribe, session.snapshot);

  return { ...state, doc: session.doc, undoManager: session.undoManager, dismissDraftProblem: session.dismissDraftProblem };
}
