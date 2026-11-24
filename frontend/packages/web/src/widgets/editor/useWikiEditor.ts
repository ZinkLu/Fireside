import { ApiError, type Entity, type EntityPatch } from "@fireside/api-client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef } from "react";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { readWikiDraft, useWikiDraft, wikiDraftKey, writeWikiDraft, type WikiDraft } from "../../shared/drafts";
import { useAutosave } from "../../shared/useAutosave";

type EntryFields = Omit<WikiDraft, "baseline" | "fingerprint">;

function content(entry: EntryFields) {
  return JSON.stringify([entry.name, entry.doc_type, entry.aliases, entry.summary, entry.avatar_ref, entry.attributes]);
}
function fields(entity: Entity): WikiDraft {
  const entry: EntryFields = {
    name: entity.name, doc_type: entity.doc_type, aliases: entity.aliases.join(", "),
    summary: entity.summary, avatar_ref: entity.avatar_ref, attributes: entity.attributes,
  };
  return {...entry, baseline: content(entry), fingerprint: entity.fingerprint};
}

function changes(current: WikiDraft, saved: WikiDraft): EntityPatch {
  return {
    clear_avatar: current.avatar_ref !== saved.avatar_ref && current.avatar_ref === null,
    expected_fingerprint: saved.fingerprint,
    ...(current.name !== saved.name ? {name: current.name.trim()} : {}),
    ...(current.doc_type !== saved.doc_type ? {doc_type: current.doc_type} : {}),
    ...(current.summary !== saved.summary ? {summary: current.summary} : {}),
    ...(current.avatar_ref !== saved.avatar_ref ? {avatar_ref: current.avatar_ref} : {}),
    ...(current.aliases !== saved.aliases ? {aliases: current.aliases.split(/[,，、]/).map(s => s.trim()).filter(Boolean)} : {}),
    ...(JSON.stringify(current.attributes) !== JSON.stringify(saved.attributes) ? {attributes: current.attributes} : {}),
  };
}

/** Recoverable local drafts, serialized automatic writes, and optimistic conflict protection. */
export function useWikiEditor(entity: Entity) {
  const client = useClient();
  const qc = useQueryClient();
  const key = wikiDraftKey(entity.container_id, entity.id);
  const stored = useWikiDraft(key);
  const mounted = useRef(false);
  const continueSaving = useRef<() => void>(() => undefined);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const readLatest = () => client.GET<Entity>(`/entities/${entity.id}`);
  const queryKey = qk.entity(entity.id);
  const snapshot = useQuery({ queryKey, queryFn: readLatest });
  const latest = snapshot.data;
  const initial = useMemo(() => fields(latest ?? entity), [latest, entity]);
  const draft = stored ?? initial;
  const changedExternally = Boolean(stored && latest && stored.fingerprint !== latest.fingerprint && draft.baseline !== initial.baseline);
  const invalidate = [["entities", entity.container_id], qk.worlds(), qk.world(entity.container_id), ["module"]];
  const mutationKey = ["wiki-entity-write", key];
  const save = useAction(async () => {
    const current = readWikiDraft(key);
    const outdated = () => new ApiError({ code: "C_DRAFT_OUTDATED", status: 0 });
    if (!current) throw outdated();
    const write = async () => {
      const before = await readLatest();
      const saved = fields(before);

      if (current.fingerprint !== saved.fingerprint && current.baseline !== saved.baseline) {
        qc.setQueryData(queryKey, before);
        throw outdated();
      }
      const updated = await client.PATCH<Entity>(`/entities/${entity.id}`, { body: changes(current, saved) });
      return { submitted: current, updated };
    };
    try { return await write(); }
    catch (error) {
      // A body update can land between the GET and the metadata PATCH. Recheck
      // the draft against the fresh snapshot before retrying its changed fields.
      if (!(error instanceof ApiError) || error.code !== "E_AUTHORING_CONFLICT") throw error;
      return write();
    }
  }, { mutationKey, onSuccess: ({ submitted, updated }) => {
    const current = readWikiDraft(key);
    if (current === submitted) writeWikiDraft(key, null);
    else if (current) {
      const saved = fields(updated);
      writeWikiDraft(key, { ...current, fingerprint: saved.fingerprint, baseline: saved.baseline });
    }
    qc.setQueryData(queryKey, updated);
    invalidate.forEach(queryKey => { void qc.invalidateQueries({ queryKey }); });
    // A navigation may unmount the editor while a write is in flight; finish its newer draft too.
    if (!mounted.current && current !== submitted && current) queueMicrotask(() => { continueSaving.current(); });
  }, onError: (error) => {
    if (error instanceof ApiError && error.code === "E_AUTHORING_CONFLICT") {
      void qc.invalidateQueries({ queryKey });
      void qc.invalidateQueries({ queryKey: ["entities", entity.container_id] });
    }
    return true;
  } });
  useEffect(() => { continueSaving.current = () => { save.mutate(); }; });
  const ready = snapshot.isSuccess && Boolean(latest);
  useAutosave({ dirty: stored !== null, pending: save.isWorking, blocked: !ready || changedExternally || !draft.name.trim(), failed: save.isError, version: JSON.stringify(draft), save: () => { save.mutate(); } });
  return {
    draft, dirty: stored !== null, changedExternally, save, snapshot, ready,
    busy: save.isWorking,
    cancel: () => { writeWikiDraft(key, null); save.reset(); void snapshot.refetch(); },
    change: (patch: Partial<EntryFields>) => {
      if (!ready) return;
      const current = readWikiDraft(key);
      const next = { ...(current ?? initial), ...patch };
      writeWikiDraft(key, content(next) === initial.baseline && !save.isWorking ? null : next);
      if (save.isError) save.reset();
    },
  };
}
