import type { Entity, Knowledge, MediaAsset, MediaBinding, TimelineView } from "@fireside/api-client";
import { Button, Field, Select } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useChannels } from "../entities/channel";
import { useFacts } from "../entities/world";
import { KnowledgePicker } from "../features/factActions";
import { useClient } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { Icon } from "../shared/ui/Icon";

type TargetKind = MediaBinding["target"]["kind"];
const TARGETS: { value: TargetKind; label: string }[] = [
  { value: "world", label: "整个世界" }, { value: "entity", label: "人物或地点等事物" },
  { value: "channel", label: "一部剧本" }, { value: "act", label: "具体一幕" }, { value: "fact", label: "一条设定" },
];
const SLOT_LABELS: Record<MediaBinding["slot"], string> = { cover: "封面", scene: "场景图", bgm: "配乐", ambience: "环境音", gallery: "图集与声音收藏", illustration: "设定插图" };

function PlacementRow({ binding, characters, assetId }: { binding: MediaBinding; characters: Entity[]; assetId: string }) {
  const c = useClient();
  const [editing, setEditing] = useState(false);
  const [knowledge, setKnowledge] = useState<Knowledge>(binding.knowledge ?? { scope: "common", known_by: [] });
  const remove = useAction(() => c.DELETE(`/media/bindings/${binding.id}`), { invalidate: [["bindings"], ["slots"], ["mediaReferences"]], successText: "已从这个位置取下" });
  const save = useAction(() => c.PATCH(`/media/bindings/${binding.id}/knowledge`, { body: { knowledge } }), { invalidate: [["bindings"], ["slots"]], successText: "可见范围已更新", onSuccess: () => { setEditing(false); } });
  return <div className="world-placement-row"><div className="toolbar"><span>{SLOT_LABELS[binding.slot]}{binding.asset_id === assetId ? " · 当前素材" : ""}</span><a href={c.url(`/media/${binding.asset_id}/content`)} target="_blank" rel="noreferrer" aria-label="查看素材（在新标签页打开）" title="在新标签页打开">查看 <Icon name="arrow" size={14} style={{ transform: "rotate(-45deg)", verticalAlign: "middle" }} /></a>{binding.target.kind !== "fact" ? <Button onClick={() => { setEditing(!editing); }}>谁看得见</Button> : null}<Button loading={remove.isPending} onClick={() => { remove.mutate(); }}>取下</Button></div>{editing ? <div className="world-form"><KnowledgePicker value={knowledge} onChange={setKnowledge} characters={characters} /><Button loading={save.isPending} onClick={() => { save.mutate(); }}>保存可见范围</Button></div> : null}</div>;
}

/** Mirrors the backend's permitted target/slot combinations, with named targets. */
export function MediaPlacement({ worldId, asset, entities }: { worldId: string; asset: MediaAsset; entities: Entity[] }) {
  const c = useClient();
  const [kind, setKind] = useState<TargetKind>("world");
  const [selection, setSelection] = useState("");
  const [channelId, setChannelId] = useState("");
  const [slotChoice, setSlotChoice] = useState<MediaBinding["slot"]>(asset.kind === "image" ? "cover" : "gallery");
  const [knowledge, setKnowledge] = useState<Knowledge>({ scope: "common", known_by: [] });
  const [who, setWho] = useState("");
  const channels = useChannels(worldId);
  const facts = useFacts(worldId, {}, "author", kind === "fact");
  const timeline = useQuery({ queryKey: ["timeline", channelId], queryFn: () => c.GET<TimelineView>(`/channels/${channelId}/timeline`), enabled: kind === "act" && Boolean(channelId) });
  const characters = entities.filter((e) => e.kind === "character");
  const options = kind === "entity" ? entities.map((e) => ({ value: e.id, label: e.name })) : kind === "channel" ? (channels.data ?? []).map((ch) => ({ value: ch.id, label: ch.title })) : kind === "fact" ? (facts.data ?? []).map((f) => ({ value: f.id, label: f.statement.length > 48 ? `${f.statement.slice(0, 48)}…` : f.statement })) : kind === "act" ? (timeline.data?.acts ?? []).map((a) => ({ value: a.id, label: `第 ${String(a.depth)} 幕${a.title ? ` · ${a.title}` : ""}` })) : [];
  const targetId = kind === "world" ? worldId : options.some((o) => o.value === selection) ? selection : "";
  const isPlace = entities.find((e) => e.id === targetId)?.kind === "place";
  const slots: MediaBinding["slot"][] = kind === "fact" ? asset.kind === "image" ? ["illustration"] : [] : [
    ...(asset.kind === "image" && (kind === "world" || kind === "channel") ? ["cover" as const] : []),
    ...(asset.kind === "image" && (kind === "act" || (kind === "entity" && isPlace)) ? ["scene" as const] : []),
    ...(asset.kind === "audio" && (kind === "channel" || kind === "act") ? ["bgm" as const] : []),
    ...(asset.kind === "audio" && (kind === "act" || (kind === "entity" && isPlace)) ? ["ambience" as const] : []), "gallery",
  ];
  const slot = slots.includes(slotChoice) ? slotChoice : slots[0];
  const bindings = useQuery({ queryKey: ["bindings", `${kind}:${targetId}`, c.options.asSeat ?? "author"], queryFn: () => c.GET<MediaBinding[]>(`/worlds/${worldId}/media/bindings`, { query: { target: `${kind}:${targetId}` } }), enabled: Boolean(targetId) });
  const replacing = slot !== "gallery" && slot !== "illustration" && bindings.data?.some((b) => b.slot === slot && b.asset_id !== asset.id);
  const bind = useAction(() => c.POST<MediaBinding>(`/worlds/${worldId}/media/bindings`, { body: { asset_id: asset.id, target: { kind, id: targetId }, slot, ...(kind === "fact" ? {} : { knowledge }) } }), { invalidate: [["bindings"], ["slots"], ["mediaReferences"]], successText: "素材已放到选定的位置" });
  const portrait = useAction(() => c.PATCH(`/entities/${who}`, { body: { avatar_ref: asset.id } }), { invalidate: [["entities", worldId], ["mediaReferences"], ["eventGraph"]], successText: "人物画像已更新" });
  return <div className="world-form">
    <div className="form-grid"><Field label="使用位置"><Select value={kind} options={TARGETS.filter((t) => asset.kind === "image" || t.value !== "fact")} onChange={(next) => { setKind(next); setSelection(""); }} /></Field>{kind === "act" ? <Field label="所属剧本"><Select value={channelId} placeholder="选择一部剧本" options={(channels.data ?? []).map((ch) => ({ value: ch.id, label: ch.title }))} onChange={(next) => { setChannelId(next); setSelection(""); }} /></Field> : null}{kind !== "world" ? <Field label={kind === "fact" ? "选择设定" : kind === "act" ? "选择一幕" : "选择具体位置"}><Select value={selection} placeholder="请选择" options={options} onChange={setSelection} /></Field> : null}<Field label="用途"><Select value={slot} options={slots.map((s) => ({ value: s, label: SLOT_LABELS[s] }))} onChange={setSlotChoice} /></Field></div>
    {kind === "fact" ? <p className="world-muted">插图的可见范围会跟随这条设定。</p> : <Field label="谁看得见"><KnowledgePicker value={knowledge} onChange={setKnowledge} characters={characters} /></Field>}
    {replacing ? <p className="world-inline-note">这个位置已有素材，确认后会换成当前这一份。</p> : null}<Button disabled={!targetId || !slot || bindings.isPending} loading={bind.isPending} onClick={() => { bind.mutate(); }}>{replacing ? "确认替换素材" : "应用素材"}</Button>
    {targetId ? <QueryState q={bindings}>{(items) => items.length ? <div className="world-placement-list"><h4>已使用的素材</h4>{items.map((b) => <PlacementRow key={`${b.id}-${b.knowledge?.scope ?? "inherit"}`} binding={b} characters={characters} assetId={asset.id} />)}</div> : <p className="world-muted">当前位置暂无素材。</p>}</QueryState> : null}
    {asset.kind === "image" && characters.length ? <div className="world-portrait-picker"><Field label="人物画像"><Select value={who} placeholder="选择人物" options={characters.map((e) => ({ value: e.id, label: e.name }))} onChange={setWho} /></Field><Button disabled={!who} loading={portrait.isPending} onClick={() => { portrait.mutate(); }}>设为画像</Button></div> : null}
  </div>;
}
