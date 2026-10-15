import { ApiError, type Entity } from "@fireside/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useClient } from "../../shared/api/client";
import { useAction } from "../../shared/api/useAction";
import { readWikiDraft, useWikiDraft, wikiDraftKey, writeWikiDraft, type WikiDraft } from "./wikiDrafts";

/** The draft lives in the per-tab draft store, so leaving the entry (or the page) keeps it until saved or discarded. */
export function useWikiEditor(entity: Entity) {
  const client = useClient();
  const qc = useQueryClient();
  const key = wikiDraftKey(entity.world_id, entity.id);
  const draft = useWikiDraft(key);
  // An edit that was already open when this entry mounted: the author left it unsaved and came back.
  const [restored, setRestored] = useState(() => readWikiDraft(key) !== null);
  const changedExternally = Boolean(draft && draft.baseline !== JSON.stringify(entity));
  const invalidate = [["entities", entity.world_id], ["worlds"], ["world", entity.world_id], ["graph", entity.world_id], ["eventGraph"]];
  const save = useAction(async () => {
    const outdated = () => new ApiError({ code: "C_DRAFT_OUTDATED", status: 0 });
    if (!draft || changedExternally) throw outdated();
    // A draft can outlive the cached entry (switching away, a refresh): compare with the stored entry before writing,
    // so an outdated draft never replaces a newer version. The refetch then shows the existing conflict notice.
    const latest = await client.GET<Entity>(`/entities/${entity.id}`);
    if (JSON.stringify(latest) !== draft.baseline) {
      void qc.invalidateQueries({ queryKey: ["entities", entity.world_id] });
      throw outdated();
    }
    return client.PATCH(`/entities/${entity.id}`, { body: {
      name: draft.name.trim(), aliases: draft.aliases.split(/[、,，\n]/).map((a) => a.trim()).filter(Boolean), summary: draft.summary,
      ...(entity.kind === "character" ? { profile: { ...draft.profile, initial_beliefs: draft.beliefs.split("\n").map((b) => b.trim()).filter(Boolean) } } : {}),
    } });
  }, { invalidate, successText: "档案已保存", onSuccess: () => { writeWikiDraft(key, null); } });
  const archive = useAction(() => client.DELETE(`/entities/${entity.id}`), { invalidate, successText: "已收起，故事中已有的记录会保留", onSuccess: () => { writeWikiDraft(key, null); } });
  return {
    draft, restored: restored && draft !== null, changedExternally, save, archive,
    busy: save.isPending || archive.isPending,
    begin: () => { setRestored(false); save.reset(); writeWikiDraft(key, { baseline: JSON.stringify(entity), name: entity.name, aliases: entity.aliases.join("、"), summary: entity.summary ?? "", profile: entity.profile ?? {}, beliefs: (entity.profile?.initial_beliefs ?? []).join("\n") }); },
    cancel: () => { setRestored(false); writeWikiDraft(key, null); save.reset(); },
    change: (patch: Partial<WikiDraft>) => { const current = readWikiDraft(key); if (current) writeWikiDraft(key, { ...current, ...patch }); },
  };
}
