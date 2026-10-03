import { Button, Dialog, Field, Select, Tabs, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { useEntities, useWorld } from "../entities/world";
import { useChannels } from "../entities/channel";
import { HandwriteFactForm } from "../features/factActions";
import { useClient } from "../shared/api/client";
import { useWorldStream } from "../shared/api/realtime";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { Icon } from "../shared/ui/Icon";
import { EntitiesPanel } from "../widgets/EntitiesPanel";
import { FactsPanel } from "../widgets/FactsPanel";
import { GraphPanel } from "../widgets/GraphPanel";
import { MediaPanel } from "../widgets/MediaPanel";
import { WorldBuilder } from "../features/authoring/WorldBuilder";
import { useAuthoring } from "../features/authoring/context";
import "../widgets/world-experience.css";
import "../widgets/wiki/wiki.css";

type Tab = "build" | "entities" | "facts" | "graph" | "media";
const TABS: { key: Tab; label: string }[] = [
  { key: "build", label: "构建模式" },
  { key: "entities", label: "人物与事物" }, { key: "facts", label: "基础设定" },
  { key: "graph", label: "关系图谱" }, { key: "media", label: "素材与画风" },
];

function WorldHeader({ worldId }: { worldId: string }) {
  const c = useClient();
  const nav = useNavigate();
  const q = useWorld(worldId);
  const channels = useChannels(worldId);
  const entities = useEntities(worldId).data?.filter((e) => e.status !== "archived") ?? [];
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const save = useAction(() => c.PATCH(`/worlds/${worldId}`, { body: { name: name.trim(), description: desc } }), {
    invalidate: [qk.world(worldId), qk.worlds()], successText: "世界介绍已更新",
    onSuccess: () => { setEditing(false); },
  });
  const del = useAction(() => c.DELETE(`/worlds/${worldId}`), { invalidate: [qk.worlds()], onSuccess: () => { void nav("/"); } });
  return <QueryState q={q}>{(w) => <>
    <header className="page-header world-header">
      <div>
        <p className="page-eyebrow"><Link to="/">书房</Link><span> / </span>世界观 Wiki</p>
        <h1>{w.name}</h1>
        {w.description?.trim() ? <p className="page-description">{w.description}</p> : null}
        <div className="world-meta"><span>{entities.filter((e) => e.kind === "character").length} 位人物</span><span>{entities.filter((e) => e.kind !== "character").length} 项事物</span><span>{{ blank: "原创世界", sample: "示例世界", imported: "导入的世界", forked: "延续的世界" }[w.origin.kind]}</span></div>
      </div>
      <div className="world-header-actions"><Link className="button-primary" to={`/?new=1&world=${w.id}`}>新建剧本 <span aria-hidden>↗</span></Link><Button onClick={() => { setName(w.name); setDesc(w.description ?? ""); setEditing(true); }}>编辑世界</Button></div>
    </header>
    <section className="wiki-context" aria-label="Wiki 归属"><div className="wiki-context-main"><span className="wiki-context-icon"><Icon name="book" /></span><div><strong>世界基础 Wiki</strong><p>人物档案与基础设定由该世界下的剧本共用。</p></div></div><div className="wiki-context-links">{channels.data?.length ? <Select aria-label="打开剧本 Overlay Wiki" value="" placeholder="查看剧本 Overlay" options={channels.data.map((channel) => ({ value: channel.id, label: channel.title }))} onChange={(id) => { if (id) void nav(`/channels/${id}/world`); }} /> : null}<Link to={`/import?into=${w.id}`}>导入内容</Link><Link to={`/worlds/${w.id}/export`}>导出模组 ↗</Link></div></section>
    <Dialog open={editing} onClose={() => { setEditing(false); }} title="编辑世界介绍" footer={<div className="toolbar"><Button className="button-danger" onClick={() => { setEditing(false); setDeleting(true); }}>删除世界</Button><Button className="button-primary" disabled={!name.trim()} loading={save.isPending} onClick={() => { save.mutate(); }}>保存修改</Button></div>}>
      <div className="world-form"><Field label="世界名称"><TextInput value={name} onChange={setName} placeholder="输入世界名称" /></Field><Field label="世界简介"><TextArea value={desc} onChange={setDesc} rows={5} /></Field></div>
    </Dialog>
    <Dialog open={deleting} onClose={() => { setDeleting(false); }} title={`删除「${w.name}」？`} footer={<div className="toolbar"><Button onClick={() => { setDeleting(false); }}>保留世界</Button><Button className="button-danger" loading={del.isPending} onClick={() => { del.mutate(); }}>确认删除</Button></div>}><p>这个操作无法撤销。请先导出需要保留的世界内容。</p></Dialog>
  </>}</QueryState>;
}

export function WorldPage() {
  const { worldId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const rawTab = params.get("tab");
  const tab = TABS.find((t) => t.key === rawTab)?.key ?? "build";
  const openAssistant = useAuthoring();
  const characters = (useEntities(worldId).data ?? []).filter((e) => e.kind === "character" && e.status !== "archived");
  const [writing, setWriting] = useState(false);
  useWorldStream(worldId);
  return <main className="world-page wiki-page">
    <WorldHeader worldId={worldId} />
    <Tabs<Tab> value={tab} onChange={(t) => { setParams((p) => { p.set("tab", t); return p; }); }} items={TABS}>
      {tab === "build" ? <WorldBuilder key={worldId} worldId={worldId} /> : null}
      {tab === "entities" ? <EntitiesPanel key={worldId} worldId={worldId} editable layer="world" /> : null}
      {tab === "facts" ? <>
        <div className="section-heading"><div><h2>基础设定</h2></div><div className="toolbar"><Button onClick={() => { openAssistant({ worldId, mode: "edit", prompt: "请根据已有世界资料补充基础设定，包括规则、背景与限制。" }); }}>AI 补充设定</Button><Button className="button-primary" onClick={() => { setWriting(true); }}>＋ 添加设定</Button></div></div>
        <FactsPanel key={worldId} worldId={worldId} query={{ layer: "world" }} asSeat="author" editable showLayer={false} />
        <Dialog open={writing} onClose={() => { setWriting(false); }} title="添加世界设定"><HandwriteFactForm worldId={worldId} characters={characters} /></Dialog>
      </> : null}
      {tab === "graph" ? <GraphPanel worldId={worldId} branch={null} asSeat="author" /> : null}
      {tab === "media" ? <MediaPanel worldId={worldId} /> : null}
    </Tabs>
  </main>;
}
