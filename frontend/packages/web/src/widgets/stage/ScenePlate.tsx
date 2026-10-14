import type { ResolvedSlot } from "@fireside/api-client";
import { AudioPlayer, Button, Collapsible } from "@fireside/ui";
import { useState } from "react";
import { useSlots } from "../../entities/channel";
import { useClient } from "../../shared/api/client";
import { useMediaUrl } from "../../shared/api/useMediaUrl";

const LABEL = { cover: "封面", scene: "场景图", bgm: "配乐", ambience: "环境音" } as const;

function SceneMedia({ kind, assetId, inline }: { kind: keyof typeof LABEL; assetId: string; inline: boolean }) {
  const client = useClient();
  const image = kind === "scene" || kind === "cover";
  const [requested, setRequested] = useState(false);
  const media = useMediaUrl(`/media/${assetId}/content`, image || !client.options.token || requested);
  const status = media.error ? <p className="creative-muted" role="alert">{LABEL[kind]}暂时无法载入：{media.error}</p> : media.isLoading ? <p className="creative-muted" role="status">正在载入{LABEL[kind]}…</p> : null;
  if (image) {
    const content = media.url ? <a href={media.url} target="_blank" rel="noreferrer"><img src={media.url} alt={kind === "scene" ? "当前故事场景" : "剧本封面"} /></a> : status;
    return inline ? <div className="scene-image">{content}</div> : <Collapsible defaultOpen={kind === "scene"} summary={LABEL[kind]}>{content}</Collapsible>;
  }
  return <div className="scene-audio"><span>{LABEL[kind]}</span>
    {media.url ? <AudioPlayer preload="none" src={media.url} label={LABEL[kind]} /> : status ?? <Button onClick={() => { setRequested(true); }}>载入{LABEL[kind]}</Button>}
  </div>;
}

/** This act's scenery and user-initiated sound, scoped to the current viewer. */
export function ScenePlate({ actId, part = "all" }: { actId: string | null; part?: "all" | "scene" | "audio" }) {
  const slotsQuery = useSlots(actId);
  const slots = slotsQuery.data;
  if (slotsQuery.isError) return <p className="creative-muted" role="alert">布景与声音加载失败。<Button onClick={() => { void slotsQuery.refetch(); }}>重试</Button></p>;
  if (!slots) return null;
  const entries = (Object.keys(LABEL) as (keyof typeof LABEL)[])
    .filter(kind => part === "all" || (part === "scene" ? kind === "scene" : kind === "bgm" || kind === "ambience"))
    .map((kind) => [kind, slots[kind]] as const)
    .filter((entry): entry is readonly [keyof typeof LABEL, ResolvedSlot] => Boolean(entry[1]));
  if (entries.length === 0) return null;
  return <section className="scene-plate" aria-label="本幕布景与声音">
    {entries.map(([kind, slot]) => <SceneMedia key={`${kind}-${slot.asset_id}`} kind={kind} assetId={slot.asset_id} inline={part !== "all"} />)}
  </section>;
}
