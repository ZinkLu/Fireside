// 素材：挂到… / 取下 / 设为画像。
import type { Entity, MediaAsset, MediaBinding } from "@fireside/api-client";
import { Button, List, Select } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useClient } from "../shared/api/client";
import { useMediaUrl } from "../shared/api/useMediaUrl";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { Icon } from "../shared/ui/Icon";

const SLOTS = [
  { value: "cover", label: "封面" }, { value: "scene", label: "场景图" }, { value: "gallery", label: "图集" },
  { value: "bgm", label: "配乐" }, { value: "ambience", label: "环境音" },
];

export function BindMediaForm({ worldId, asset, entities }: { worldId: string; asset: MediaAsset; entities: Entity[] }) {
  const c = useClient();
  const [target, setTarget] = useState(`world:${worldId}`);
  const [slot, setSlot] = useState(asset.kind === "audio" ? "bgm" : "cover");
  const bind = useAction(
    () => {
      const [kind, id] = target.split(":");
      return c.POST<MediaBinding & { replaced?: MediaBinding | null }>(`/worlds/${worldId}/media/bindings`, {
        body: { asset_id: asset.id, target: { kind, id }, slot },
      });
    },
    { invalidate: [["bindings"], ["slots"]], successText: (r) => (r.replaced ? "已绑定，原素材已替换" : "已绑定") },
  );
  const portrait = useAction((entityId: string) => c.PATCH(`/entities/${entityId}`, { body: { avatar_ref: asset.id } }), {
    invalidate: [["entities", worldId], ["eventGraph"]],
    successText: "已设为画像",
  });
  const targets = [{ value: `world:${worldId}`, label: "整个世界" }, ...entities.map((e) => ({ value: `entity:${e.id}`, label: e.name }))];
  const characters = entities.filter((e) => e.kind === "character");
  const [who, setWho] = useState("");
  return (
    <span>
      挂到 <Select aria-label="挂到" value={target} options={targets} onChange={setTarget} />{" "}
      <Select aria-label="槽位" value={slot} options={SLOTS} onChange={setSlot} />{" "}
      <Button loading={bind.isPending} onClick={() => { bind.mutate(); }}>挂上</Button>
      {asset.kind === "image" ? (
        <>
          {" "}· <Select aria-label="谁的画像" value={who} placeholder="设为谁的画像" options={characters.map((e) => ({ value: e.id, label: e.name }))} onChange={setWho} />{" "}
          <Button disabled={!who} loading={portrait.isPending} onClick={() => { portrait.mutate(who); }}>设为画像</Button>
        </>
      ) : null}
    </span>
  );
}

function MediaContentLink({ assetId }: { assetId: string }) {
  const [requested, setRequested] = useState(false);
  const media = useMediaUrl(`/media/${assetId}/content`, requested);
  if (media.url) return <a href={media.url} target="_blank" rel="noreferrer" title="在新标签页打开">打开素材 <Icon name="arrow" size={14} style={{ transform: "rotate(-45deg)", verticalAlign: "middle" }} /></a>;
  if (media.error) return <small role="alert">{media.error}，请刷新后重试。</small>;
  return <Button loading={media.isLoading} onClick={() => { setRequested(true); }}>预览素材</Button>;
}

/** 某个目标上挂着的素材，可取下。 */
export function BindingsList({ worldId, target, label }: { worldId: string; target: string; label: string }) {
  const c = useClient();
  const q = useQuery({
    queryKey: ["bindings", target, c.options.asSeat ?? "author"],
    queryFn: () => c.GET<MediaBinding[]>(`/worlds/${worldId}/media/bindings`, { query: { target } }),
  });
  const unbind = useAction((id: string) => c.DELETE(`/media/bindings/${id}`), { invalidate: [["bindings"], ["slots"]] });
  return (
    <div>
      <h4>{label}</h4>
      <QueryState q={q}>{(bindings) => <List
        items={bindings}
        itemKey={(b) => b.id}
        empty="暂无绑定素材"
        render={(b) => (
          <>
            {SLOTS.find((s) => s.value === b.slot)?.label ?? b.slot}：
            <MediaContentLink assetId={b.asset_id} />{" "}
            <Button onClick={() => { unbind.mutate(b.id); }}>取下</Button>
          </>
        )}
      />}</QueryState>
    </div>
  );
}
