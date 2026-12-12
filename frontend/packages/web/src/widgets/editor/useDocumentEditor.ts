import { getDocument, updateDocument } from "@/entities/documents";
import { ApiError, type Entity, type EntityPatch } from "@fireside/api-client";
import type { JsonObject } from "@fireside/domain";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef } from "react";
import { useClient } from "@/shared/api/client";
import { qk } from "@/shared/api/qk";
import { useAction } from "@/entities/mutations";
import { readDocumentDraft, useDocumentDraft, documentDraftKey, writeDocumentDraft, type DocumentDraft } from "@/features/documentDrafts";
import { useAutosave } from "@/shared/useAutosave";

type EntryFields = Omit<DocumentDraft, "baseline" | "fingerprint">;

/** Re-type the entity's attributes: the generated contract erases its JsonValue schema to unknown. */
function attributeRecord(value: Entity["attributes"]): JsonObject {
  // SAFETY: EntityOut.attributes is server JSON per the generated schema, which erases the
  // JsonValue contract to unknown; the cast restores it without copying the record.
  return value as JsonObject;
}

function content(entry: EntryFields) {
  return JSON.stringify([entry.name, entry.doc_type, entry.aliases, entry.summary, entry.avatar_ref, entry.attributes, entry.meta ?? null]);
}

function fields(entity: Entity): DocumentDraft {
  const entry: EntryFields = {
    name: entity.name, doc_type: entity.doc_type, aliases: entity.aliases.join(", "),
    summary: entity.summary, avatar_ref: entity.avatar_ref, attributes: attributeRecord(entity.attributes),
    meta: entity.meta && "seat" in entity.meta ? entity.meta : null,
  };

  return {...entry, baseline: content(entry), fingerprint: entity.fingerprint};
}

function changes(current: DocumentDraft, saved: DocumentDraft): EntityPatch {
  const patch: EntityPatch = {
    clear_avatar: current.avatar_ref !== saved.avatar_ref && current.avatar_ref === null,
    clear_meta: false,
    expected_fingerprint: saved.fingerprint,
  };

  if (current.name !== saved.name) patch.name = current.name.trim();

  if (current.doc_type !== saved.doc_type) patch.doc_type = current.doc_type;

  if (current.summary !== saved.summary) patch.summary = current.summary;

  if (current.avatar_ref !== saved.avatar_ref) patch.avatar_ref = current.avatar_ref;

  if (current.aliases !== saved.aliases) patch.aliases = current.aliases.split(/[,，、]/).map(s => s.trim()).filter(Boolean);

  if (JSON.stringify(current.attributes) !== JSON.stringify(saved.attributes)) patch.attributes = current.attributes;

  // Typed metadata belongs to the system-special document types; a draft written before seats moved here has none.
  if (current.meta !== undefined) {
    const meta = current.doc_type === "character" ? current.meta : null;
    const savedMeta = saved.doc_type === "character" ? saved.meta ?? null : null;

    if ((meta?.seat ?? null) !== (savedMeta?.seat ?? null)) {
      if (meta?.seat) patch.meta = { seat: meta.seat };
      else patch.clear_meta = true;
    }
  }

  return patch;
}

/** Recoverable local drafts, serialized automatic writes, and optimistic conflict protection. */
export function useDocumentEditor(entity: Entity) {
  const client = useClient();
  const qc = useQueryClient();
  const key = documentDraftKey(entity.container_id, entity.id);
  const stored = useDocumentDraft(key);
  const mounted = useRef(false);
  const continueSaving = useRef<() => void>(() => undefined);
  useEffect(() => {
    mounted.current = true;

    return () => { mounted.current = false; };
  }, []);
  const readLatest = () => getDocument(client, entity.id);
  const queryKey = qk.entity(entity.id);
  const initial = useMemo(() => fields(entity), [entity]);
  // A draft stored before typed metadata existed keeps the document's current metadata.
  const draft = stored ? { ...initial, ...stored } : initial;
  const changedExternally = Boolean(stored && stored.fingerprint !== entity.fingerprint && draft.baseline !== initial.baseline);
  // Seats live on documents, so a save can change the seat count the module list shows.
  const invalidate = [qk.entityDirectory(entity.container_id), qk.worlds(), qk.world(entity.container_id), qk.allModuleDetails(), qk.modules()];
  const mutationKey = ["document-metadata-write", key];

  const save = useAction(async () => {
    const current = readDocumentDraft(key);
    const outdated = () => new ApiError({ code: "C_DRAFT_OUTDATED", status: 0 });

    if (!current) throw outdated();

    const write = async () => {
      const before = await readLatest();
      const saved = fields(before);

      if (current.fingerprint !== saved.fingerprint && current.baseline !== saved.baseline) {
        qc.setQueryData(queryKey, before);
        throw outdated();
      }

      const updated = await updateDocument(client, entity.id, changes(current, saved));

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
    const current = readDocumentDraft(key);

    if (current === submitted) writeDocumentDraft(key, null);
    else if (current) {
      const saved = fields(updated);
      writeDocumentDraft(key, { ...current, fingerprint: saved.fingerprint, baseline: saved.baseline });
    }

    qc.setQueryData(queryKey, updated);
    invalidate.forEach(queryKey => { void qc.invalidateQueries({ queryKey }); });

    // A navigation may unmount the editor while a write is in flight; finish its newer draft too.
    if (!mounted.current && current !== submitted && current) queueMicrotask(() => { continueSaving.current(); });
  }, onError: (error) => {
    if (error instanceof ApiError && error.code === "E_AUTHORING_CONFLICT") {
      void qc.invalidateQueries({ queryKey });
      void qc.invalidateQueries({ queryKey: qk.entityDirectory(entity.container_id) });
    }

    return true;
  } });

  const { mutate } = save;
  useEffect(() => { continueSaving.current = mutate; }, [mutate]);
  useAutosave({ dirty: stored !== null, pending: save.isWorking, blocked: changedExternally || !draft.name.trim(), failed: save.isError, version: JSON.stringify(draft), save: () => { save.mutate(); } });

  return {
    draft, dirty: stored !== null, changedExternally, save,
    busy: save.isWorking,
    cancel: () => { writeDocumentDraft(key, null); save.reset(); void qc.invalidateQueries({ queryKey }); },
    change: (patch: Partial<EntryFields>) => {
      const current = readDocumentDraft(key);
      const next = { ...(current ?? initial), ...patch };
      writeDocumentDraft(key, content(next) === initial.baseline && !save.isWorking ? null : next);

      if (save.isError) save.reset();
    },
  };
}
