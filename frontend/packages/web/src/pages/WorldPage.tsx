import { Banner, Button, Dialog, Field, Tabs, TextArea, TextInput } from "@fireside/ui";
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
import { APP_MODULES, WORLD_EXPORT_PAGE, WORLD_TABS, type WorldTabKey } from "../shared/modules";
import "../widgets/world-experience.css";
import "../widgets/wiki/wiki.css";
import "./world-page.css";

type Tab = WorldTabKey;
const TABS = (Object.keys(WORLD_TABS) as Tab[]).map((key) => ({ key, label: WORLD_TABS[key].label }));
const ORIGIN_LABEL = { blank: "原创世界", sample: "示例世界", imported: "导入的世界", forked: "延续的世界" } as const;

/** 世界页抬头：名称与世界级操作（新建剧本、导入、导出与发布、编辑）。 */
function WorldHeader({ worldId }: { worldId: string }) {
  const c = useClient();
  const nav = useNavigate();
  const q = useWorld(worldId);
  const actionsId = useId();
  const [actionsOpen, setActionsOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const save = useAction(() => c.PATCH(`/worlds/${worldId}`, { body: { name: name.trim(), description: desc } }), {
    invalidate: [qk.world(worldId), qk.worlds()], successText: "世界信息已更新",
    onSuccess: () => { setEditing(false); }, onError: () => true,
  });
  const del = useAction(() => c.DELETE(`/worlds/${worldId}`), { invalidate: [qk.worlds()], onSuccess: () => { void nav("/"); }, onError: () => true });
  return <QueryState q={q}>{(w) => <>
    <header className="page-header world-page-heading">
      <h1 title={w.name}>{w.name}</h1>
      <Button className="world-actions-toggle button-ghost" aria-expanded={actionsOpen} aria-controls={actionsId} onClick={() => { setActionsOpen(!actionsOpen); }}>世界操作<Icon name="chevron" size={14} /></Button>
      <div id={actionsId} className={`world-page-actions${actionsOpen ? " is-open" : ""}`}>
        <Button className="button-ghost" onClick={() => { setActionsOpen(false); save.reset(); setName(w.name); setDesc(w.description ?? ""); setEditing(true); }}>编辑世界</Button>
        <Link className="button button-ghost" to={`/import?into=${w.id}`}><Icon name="upload" size={16} />{APP_MODULES.import.label}</Link>
        <Link className="button button-ghost" to={`/worlds/${w.id}/export`}>{WORLD_EXPORT_PAGE.label}</Link>
        <Link className="button button-primary" to={`/?new=1&world=${w.id}`}><Icon name="plus" size={16} />新建剧本</Link>
      </div>
    </header>
    <Dialog open={editing} onClose={() => { if (!save.isPending) setEditing(false); }} title="编辑世界" footer={<div className="toolbar"><Button className="button-danger" disabled={save.isPending} onClick={() => { del.reset(); setEditing(false); setDeleting(true); }}>删除世界</Button><Button className="button-primary" disabled={!name.trim()} loading={save.isPending} onClick={() => { save.mutate(); }}>保存修改</Button></div>}>
      <div className="world-form"><Field label="世界名称"><TextInput value={name} onChange={setName} disabled={save.isPending} placeholder="输入世界名称" /></Field><Field label="世界简介"><TextArea value={desc} onChange={setDesc} disabled={save.isPending} rows={5} /></Field></div>
      {save.error ? <Banner tone="danger">{errorText(save.error)}</Banner> : null}
    </Dialog>
    <Dialog open={deleting} onClose={() => { if (!del.isPending) setDeleting(false); }} title={`删除「${w.name}」？`} footer={<div className="toolbar"><Button disabled={del.isPending} onClick={() => { setDeleting(false); }}>保留世界</Button><Button className="button-danger" loading={del.isPending} onClick={() => { del.mutate(); }}>确认删除</Button></div>}><p>这个操作无法撤销。请先导出需要保留的世界内容。</p>{del.error ? <Banner tone="danger">{errorText(del.error)}</Banner> : null}</Dialog>
  </>}</QueryState>;
}

/** 概览：简介、规模、来源，以及用这个世界的剧本。 */
function WorldOverview({ worldId }: { worldId: string }) {
  const world = useWorld(worldId);
  const entities = useEntities(worldId);
  const channels = useChannels(worldId);
  const active = entities.data?.filter((e) => e.status !== "archived");
  return <QueryState q={world}>{(w) => <div className="world-overview stack">
    <section className="world-overview-intro">
      {w.description?.trim() ? <p className="world-page-description">{w.description}</p> : <p className="muted">还没有世界简介，可以在「编辑世界」里补上。</p>}
      <div className="world-meta">{active ? <><span>{active.filter((e) => e.kind === "character").length} 位人物</span><span>{active.filter((e) => e.kind !== "character").length} 项事物</span></> : null}<span>{ORIGIN_LABEL[w.origin.kind]}</span></div>
      <p className="world-page-scope">人物、设定、素材与声线由这个世界下的所有剧本共用。</p>
    </section>
    <section aria-labelledby="world-stories-heading">
      <div className="section-heading"><h2 id="world-stories-heading">使用这个世界的剧本</h2><Link className="text-link" to={`/?new=1&world=${worldId}`}>新建剧本<Icon name="chevron" size={13} /></Link></div>
      <QueryState q={channels} loading="正在读取剧本…">{(items) => items.length ? <div className="story-list">{items.map((channel) => <Link key={channel.id} className="story-row" to={`/channels/${channel.id}`}><span className="story-row-title"><strong>{channel.title}</strong><small>{channel.canon_depth > 0 ? `正传 · 第 ${String(channel.canon_depth)} 幕` : "等待第一幕"} · {channel.branch_count} 条故事线{channel.status === "completed" ? " · 已完结" : channel.status === "archived" ? " · 已归档" : ""}</small></span><Icon name="arrow" size={17} /></Link>)}</div> : <p className="muted">还没有剧本用这个世界。</p>}</QueryState>
    </section>
  </div>}</QueryState>;
}

export function WorldPage() {
  const { worldId = "" } = useParams();
  const world = useWorld(worldId);
  const entities = useEntities(worldId);
  const [params, setParams] = useSearchParams();
  const rawTab = params.get("tab");
  // 空世界先去 AI 起草；有内容时从概览开始。
  const tab = TABS.find((t) => t.key === rawTab)?.key ?? (entities.isSuccess && !entities.data.some((entity) => entity.status !== "archived") ? "build" : "overview");
  const openAssistant = useAuthoring();
  const characters = (entities.data ?? []).filter((e) => e.kind === "character" && e.status !== "archived");
  const [writing, setWriting] = useState(false);
  useWorldStream(worldId);
  if (!world.isSuccess) return <main className="world-page wiki-page"><QueryState q={world}>{() => null}</QueryState></main>;
  return <main className="world-page wiki-page">
    <WorldHeader key={worldId} worldId={worldId} />
    <Tabs<Tab> value={tab} onChange={(t) => { setParams((p) => { p.set("tab", t); return p; }); }} items={TABS}>
      {tab === "overview" ? <WorldOverview worldId={worldId} /> : null}
      {tab === "build" ? <WorldBuilder key={worldId} worldId={worldId} /> : null}
      {tab === "entities" ? <EntitiesPanel key={worldId} worldId={worldId} editable layer="world" /> : null}
      {tab === "facts" ? <>
        <div className="section-heading world-section-actions"><h2 className="sr-only">{WORLD_TABS.facts.label}</h2><div className="toolbar"><Button onClick={() => { openAssistant({ worldId, mode: "edit", prompt: "请根据已有世界资料补充基础设定，包括规则、背景与限制。" }); }}>AI 补充设定</Button><Button className="button-primary" onClick={() => { setWriting(true); }}><Icon name="plus" size={16} />添加设定</Button></div></div>
        <FactsPanel key={worldId} worldId={worldId} query={{ layer: "world" }} asSeat="author" editable showLayer={false} />
        <Dialog open={writing} onClose={() => { setWriting(false); }} title="添加世界设定"><HandwriteFactForm worldId={worldId} characters={characters} /></Dialog>
      </> : null}
      {tab === "graph" ? <GraphPanel worldId={worldId} branch={null} asSeat="author" /> : null}
      {tab === "media" ? <MediaPanel worldId={worldId} /> : null}
      {tab === "voices" ? <VoicesPanel key={worldId} worldId={worldId} /> : null}
    </Tabs>
  </main>;
}
