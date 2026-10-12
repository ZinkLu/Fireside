import { Banner, Button, Dialog, Field, Select, Tabs, TextArea, TextInput } from "@fireside/ui";
import { useId, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { useEntities, useWorld } from "../entities/world";
import { useChannels } from "../entities/channel";
import { HandwriteFactForm } from "../features/factActions";
import { useClient } from "../shared/api/client";
import { useWorldStream } from "../shared/api/realtime";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { errorText } from "../shared/i18n/errors";
import { QueryState } from "../shared/ui/QueryState";
import { Icon } from "../shared/ui/Icon";
import { EntitiesPanel } from "../widgets/EntitiesPanel";
import { FactsPanel } from "../widgets/FactsPanel";
import { GraphPanel } from "../widgets/GraphPanel";
import { MediaPanel } from "../widgets/MediaPanel";
import { VoicesPanel } from "../widgets/VoicesPanel";
import { WorldBuilder } from "../features/authoring/WorldBuilder";
import { useAuthoring } from "../features/authoring/context";
import "../widgets/world-experience.css";
import "../widgets/wiki/wiki.css";
import "./world-page.css";

type Tab = "build" | "entities" | "facts" | "graph" | "media" | "voices";
const TABS: { key: Tab; label: string }[] = [
  { key: "entities", label: "人物与事物" }, { key: "facts", label: "基础设定" },
  { key: "graph", label: "关系图谱" }, { key: "media", label: "素材与画风" },
  { key: "voices", label: "声线" }, { key: "build", label: "起草与提案" },
];

function WorldHeader({ worldId }: { worldId: string }) {
  const c = useClient();
  const nav = useNavigate();
  const q = useWorld(worldId);
  const channels = useChannels(worldId);
  const entities = useEntities(worldId);
  const activeEntities = entities.data?.filter((e) => e.status !== "archived");
  const detailsId = useId();
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const save = useAction(() => c.PATCH(`/worlds/${worldId}`, { body: { name: name.trim(), description: desc } }), {
    invalidate: [qk.world(worldId), qk.worlds()], successText: "世界介绍已更新",
    onSuccess: () => { setEditing(false); }, onError: () => true,
  });
  const del = useAction(() => c.DELETE(`/worlds/${worldId}`), { invalidate: [qk.worlds()], onSuccess: () => { void nav("/"); }, onError: () => true });
  return <QueryState q={q}>{(w) => <>
    <header className="page-header world-page-heading">
      <h1>{w.name}</h1>
      <div className="world-page-actions"><Button className="button-ghost" aria-expanded={detailsOpen} aria-controls={detailsId} onClick={() => { setDetailsOpen(!detailsOpen); }}>世界资料<Icon name="chevron" size={15} className="fs-disclosure-icon" /></Button><Link className="button" to={`/?new=1&world=${w.id}`}>新建剧本</Link></div>
    </header>
    <section className="world-page-details" id={detailsId} hidden={!detailsOpen} aria-label="世界资料">
      {w.description?.trim() ? <p className="world-page-description">{w.description}</p> : null}
      <div className="world-meta">{activeEntities ? <><span>{activeEntities.filter((e) => e.kind === "character").length} 位人物</span><span>{activeEntities.filter((e) => e.kind !== "character").length} 项事物</span></> : null}<span>{{ blank: "原创世界", sample: "示例世界", imported: "导入的世界", forked: "延续的世界" }[w.origin.kind]}</span></div>
      <p className="world-page-scope">人物档案与基础设定由该世界下的剧本共用。</p>
      <div className="world-page-detail-actions"><Button onClick={() => { save.reset(); setName(w.name); setDesc(w.description ?? ""); setEditing(true); }}>编辑世界介绍</Button><Link to={`/import?into=${w.id}`}>导入内容</Link><Link to={`/worlds/${w.id}/export`}>导出模组</Link></div>
      <QueryState q={channels} loading="正在读取关联剧本…">{(items) => items.length ? <Field label="关联剧本"><Select value="" placeholder="查看剧本设定" options={items.map((channel) => ({ value: channel.id, label: channel.title }))} onChange={(id) => { if (id) void nav(`/channels/${id}/world`); }} /></Field> : null}</QueryState>
    </section>
    <Dialog open={editing} onClose={() => { if (!save.isPending) setEditing(false); }} title="编辑世界介绍" footer={<div className="toolbar"><Button className="button-danger" disabled={save.isPending} onClick={() => { del.reset(); setEditing(false); setDeleting(true); }}>删除世界</Button><Button className="button-primary" disabled={!name.trim()} loading={save.isPending} onClick={() => { save.mutate(); }}>保存修改</Button></div>}>
      <div className="world-form"><Field label="世界名称"><TextInput value={name} onChange={setName} disabled={save.isPending} placeholder="输入世界名称" /></Field><Field label="世界简介"><TextArea value={desc} onChange={setDesc} disabled={save.isPending} rows={5} /></Field></div>
      {save.error ? <Banner tone="danger">{errorText(save.error)}</Banner> : null}
    </Dialog>
    <Dialog open={deleting} onClose={() => { if (!del.isPending) setDeleting(false); }} title={`删除「${w.name}」？`} footer={<div className="toolbar"><Button disabled={del.isPending} onClick={() => { setDeleting(false); }}>保留世界</Button><Button className="button-danger" loading={del.isPending} onClick={() => { del.mutate(); }}>确认删除</Button></div>}><p>这个操作无法撤销。请先导出需要保留的世界内容。</p>{del.error ? <Banner tone="danger">{errorText(del.error)}</Banner> : null}</Dialog>
  </>}</QueryState>;
}

export function WorldPage() {
  const { worldId = "" } = useParams();
  const world = useWorld(worldId);
  const entities = useEntities(worldId);
  const [params, setParams] = useSearchParams();
  const rawTab = params.get("tab");
  const tab = TABS.find((t) => t.key === rawTab)?.key ?? (entities.isSuccess && !entities.data.some((entity) => entity.status !== "archived") ? "build" : "entities");
  const openAssistant = useAuthoring();
  const characters = (entities.data ?? []).filter((e) => e.kind === "character" && e.status !== "archived");
  const [writing, setWriting] = useState(false);
  useWorldStream(worldId);
  if (!world.isSuccess) return <main className="world-page wiki-page"><QueryState q={world}>{() => null}</QueryState></main>;
  return <main className="world-page wiki-page">
    <WorldHeader key={worldId} worldId={worldId} />
    <Tabs<Tab> value={tab} onChange={(t) => { setParams((p) => { p.set("tab", t); return p; }); }} items={TABS}>
      {tab === "build" ? <WorldBuilder key={worldId} worldId={worldId} /> : null}
      {tab === "entities" ? <EntitiesPanel key={worldId} worldId={worldId} editable layer="world" /> : null}
      {tab === "facts" ? <>
        <div className="section-heading world-section-actions"><h2 className="sr-only">基础设定</h2><div className="toolbar"><Button onClick={() => { openAssistant({ worldId, mode: "edit", prompt: "请根据已有世界资料补充基础设定，包括规则、背景与限制。" }); }}>AI 补充设定</Button><Button className="button-primary" onClick={() => { setWriting(true); }}><Icon name="plus" size={16} />添加设定</Button></div></div>
        <FactsPanel key={worldId} worldId={worldId} query={{ layer: "world" }} asSeat="author" editable showLayer={false} />
        <Dialog open={writing} onClose={() => { setWriting(false); }} title="添加世界设定"><HandwriteFactForm worldId={worldId} characters={characters} /></Dialog>
      </> : null}
      {tab === "graph" ? <GraphPanel worldId={worldId} branch={null} asSeat="author" /> : null}
      {tab === "media" ? <MediaPanel worldId={worldId} /> : null}
      {tab === "voices" ? <VoicesPanel key={worldId} worldId={worldId} /> : null}
    </Tabs>
  </main>;
}
