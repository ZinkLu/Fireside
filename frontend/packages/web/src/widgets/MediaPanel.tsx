import type { MediaAsset } from "@fireside/api-client";
import { Button, Field, List, Select, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useEntities, useMedia } from "../entities/world";
import { BindingsList, BindMediaForm } from "../features/mediaActions";
import { GeneratePanel } from "./GeneratePanel";
import { StylePresetsPanel } from "./StylePresetsPanel";
import { useClient } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { useNotify } from "../shared/ui/notice";
import { QueryState } from "../shared/ui/QueryState";

const PROV: Record<string, string> = { uploaded: "上传的", generated: "生成的", imported: "导入的", sample: "自带的" };
const ROLES = [
  ["portrait", "画像"], ["scene", "场景图"], ["cover", "封面"], ["bgm", "配乐"], ["ambience", "环境音"], ["sfx", "音效"], ["other", "其他"],
].map(([value, label]) => ({ value: value, label: label }));

/** 素材页签（基础版）：列表、上传、归档。 */
export function MediaPanel({ worldId }: { worldId: string }) {
  const c = useClient();
  const notify = useNotify();
  const q = useMedia(worldId);
  const entities = (useEntities(worldId).data ?? []).filter((e) => e.status !== "archived");
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [role, setRole] = useState("other");
  const upload = useAction((f: File) => c.upload<MediaAsset>(`/worlds/${worldId}/media`, f, { title, role }), {
    invalidate: [["media", worldId]],
    onSuccess: (a) => {
      if (a.created === false) notify("已经有这一张了");
      setFile(null);
      setTitle("");
    },
  });
  const archive = useAction((id: string) => c.DELETE(`/media/${id}`), { invalidate: [["media", worldId]] });
  return (
    <section>
      <fieldset>
        <legend>上传…</legend>
        <input type="file" accept="image/*,audio/*" onChange={(e) => { setFile(e.target.files?.[0] ?? null); }} />
        <Field label="标题"><TextInput value={title} onChange={setTitle} /></Field>
        <Field label="用途"><Select value={role} options={ROLES} onChange={setRole} /></Field>
        <Button disabled={!file} loading={upload.isPending} onClick={() => { if (file) upload.mutate(file); }}>上传</Button>
      </fieldset>
      <QueryState q={q}>
        {(items) => (
          <List
            items={items}
            itemKey={(m) => m.id}
            empty="还没有素材——上传几张"
            render={(m) => (
              <>
                {m.title || "（无标题）"} · {ROLES.find((r) => r.value === m.role)?.label ?? m.role} · {PROV[m.provenance.kind] ?? ""}{" "}
                <a href={c.url(`/media/${m.id}/content`)} target="_blank" rel="noreferrer">打开</a>{" "}
                <Button onClick={() => { archive.mutate(m.id); }}>归档</Button>
                <div><BindMediaForm worldId={worldId} asset={m} entities={entities} /></div>
              </>
            )}
          />
        )}
      </QueryState>
      <BindingsList worldId={worldId} target={`world:${worldId}`} label="挂在整个世界上的" />
      <StylePresetsPanel worldId={worldId} />
      <GeneratePanel worldId={worldId} entities={entities} />
    </section>
  );
}
