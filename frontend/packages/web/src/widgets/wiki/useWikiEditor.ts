import type { CharacterProfile, Entity } from "@fireside/api-client";
import { useState } from "react";
import { useClient } from "../../shared/api/client";
import { useAction } from "../../shared/api/useAction";

interface WikiDraft { baseline: string; name: string; aliases: string; summary: string; profile: CharacterProfile; beliefs: string }

export function useWikiEditor(entity: Entity) {
  const client = useClient();
  const [draft, setDraft] = useState<WikiDraft | null>(null);
  const changedExternally = Boolean(draft && draft.baseline !== JSON.stringify(entity));
  const invalidate = [["entities", entity.world_id], ["worlds"], ["world", entity.world_id], ["graph", entity.world_id], ["eventGraph"]];
  const save = useAction(async () => {
    if (!draft || changedExternally) throw new Error("档案已更新，请先查看最新内容。");
    return client.PATCH(`/entities/${entity.id}`, { body: {
      name: draft.name.trim(), aliases: draft.aliases.split(/[、,，\n]/).map((a) => a.trim()).filter(Boolean), summary: draft.summary,
      ...(entity.kind === "character" ? { profile: { ...draft.profile, initial_beliefs: draft.beliefs.split("\n").map((b) => b.trim()).filter(Boolean) } } : {}),
    } });
  }, { invalidate, successText: "档案已保存", onSuccess: () => { setDraft(null); } });
  const archive = useAction(() => client.DELETE(`/entities/${entity.id}`), { invalidate, successText: "已收起，故事中已有的记录会保留", onSuccess: () => { setDraft(null); } });
  return {
    draft, changedExternally, save, archive,
    busy: save.isPending || archive.isPending,
    begin: () => { save.reset(); setDraft({ baseline: JSON.stringify(entity), name: entity.name, aliases: entity.aliases.join("、"), summary: entity.summary ?? "", profile: entity.profile ?? {}, beliefs: (entity.profile?.initial_beliefs ?? []).join("\n") }); },
    cancel: () => { setDraft(null); save.reset(); },
    change: (patch: Partial<WikiDraft>) => { setDraft((current) => current ? { ...current, ...patch } : current); },
  };
}
