import { actDepthLabel, canSee } from "@fireside/domain";
import { Button, Select, Tabs, Collapsible } from "@fireside/ui";
import { Link, useSearchParams } from "react-router";
import type { Suspension } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useChannel } from "../entities/channel";
import { useWorld } from "../entities/world";
import { useClient } from "../shared/api/client";
import { useWorldStream } from "../shared/api/realtime";
import { useStageModel } from "../entities/stage";
import { useChannelScope } from "../shared/view/channelScope";
import { Icon } from "../shared/ui/Icon";
import { FactsPanel } from "../widgets/FactsPanel";
import { GraphPanel } from "../widgets/GraphPanel";
import { EntitiesPanel } from "../widgets/EntitiesPanel";
import { EventChronicle } from "../widgets/events/EventChronicle";
import "../widgets/world-experience.css";
import "../widgets/wiki/wiki.css";

type Tab = "entities" | "facts" | "events" | "graph";
type LayerView = "effective" | "world" | "channel";
const TABS: { key: Tab; label: string }[] = [{ key: "entities", label: "人物与事物" }, { key: "facts", label: "设定与 Overlay" }, { key: "events", label: "事件记录" }, { key: "graph", label: "关系图谱" }];
const LAYERS: { key: LayerView; label: string; description: string }[] = [
  { key: "effective", label: "当前生效", description: "世界基础 + 当前平行线的变化" },
  { key: "world", label: "世界基础", description: "所有剧本共用的原始设定" },
  { key: "channel", label: "剧本 Overlay", description: "在当前平行线上产生的设定" },
];

function DeadFacts({ worldId, branchId }: { worldId: string; branchId: string }) {
  const c = useClient();
  const q = useQuery({ queryKey: ["deadFacts", worldId, branchId], queryFn: () => c.GET<Suspension[]>(`/worlds/${worldId}/diagnostics/dead-facts`, { query: { branch: branchId } }) });
  if (!q.data?.length) return null;
  return <Collapsible className="world-observation" summary={<><span>尚未产生后果的设定</span><span>{q.data.length} 条</span></>}><ul>{q.data.map((s) => <li key={s.subject_id}><strong>{s.label}</strong><span>{actDepthLabel(s.introduced_depth)}写入，此后 {s.suspended_for} 幕没有产生后果</span></li>)}</ul></Collapsible>;
}

export function ChannelWorldPage() {
  const { channelId, viewMode, asSeat } = useChannelScope();
  const [params, setParams] = useSearchParams();
  const channelQuery = useChannel(channelId);
  const channel = channelQuery.data;
  const world = useWorld(channel?.world_id);
  const { branchId, branch, timeline, screen } = useStageModel();
  const isAuthor = canSee(viewMode, "secretFacts");
  const tab = TABS.find((t) => t.key === params.get("tab"))?.key ?? "entities";
  const layer = isAuthor ? LAYERS.find((l) => l.key === params.get("layer"))?.key ?? "effective" : "effective";
  useWorldStream(channel?.world_id);
  const updateParam = (key: string, value: string) => { setParams((p) => { p.set(key, value); if (key === "branch") { p.delete("event"); p.delete("act"); } return p; }); };
  if (channelQuery.isError || (isAuthor && timeline.isError) || screen.isError) return <main className="world-page wiki-page"><div className="wiki-empty"><h2>暂时无法打开 Wiki</h2><Button onClick={() => { void channelQuery.refetch(); if (isAuthor) void timeline.refetch(); void screen.refetch(); }}>重新加载</Button></div></main>;
  if (!channel || !branchId) return <main className="world-page wiki-page"><p className="world-muted" role="status">正在加载 Wiki…</p></main>;
  const scopeKey = `${channelId}:${asSeat}:${branchId}`;
  const factQuery = layer === "world"
    ? { layer: "world", channel: channelId }
    : { effective: "true", branch: branchId, channel: channelId, ...(layer === "channel" ? { layer: "channel" } : {}) };
  return <main className="world-page wiki-page">
    <header className="page-header"><div><p className="page-eyebrow">{isAuthor ? "Story Wiki" : "角色 Wiki"}</p><h1>{isAuthor ? channel.title : "我所知"}</h1>{!isAuthor ? <p className="page-description">仅显示当前角色知道的档案、设定与亲历事件。</p> : null}</div><Link to={`/channels/${channelId}?${new URLSearchParams({ branch: branchId })}`}>回到舞台 <span aria-hidden>↗</span></Link></header>
    <section className="wiki-context" aria-label="Wiki 来源与平行线"><div className="wiki-context-main"><span className="wiki-context-icon"><Icon name="branch" /></span><div><div className="wiki-context-path">{isAuthor ? <Link to={`/worlds/${channel.world_id}`}>{world.data?.name ?? "世界基础 Wiki"}</Link> : <strong>{world.data?.name ?? "世界基础 Wiki"}</strong>}<Icon name="chevron" size={13} /><strong>{isAuthor ? "剧本 Overlay" : "已知设定"}</strong></div><p>{isAuthor ? "继承世界基础；故事产生的设定与事件按平行线查看。" : "内容随当前角色的知情范围变化。"}</p></div></div>{isAuthor && timeline.data ? <label className="wiki-branch-control"><span>当前平行线</span><Select aria-label="Wiki 当前平行线" value={branchId} options={timeline.data.branches.map((b) => ({ value: b.id, label: `${b.name}${b.id === timeline.data.canon_branch_id ? " · 正传" : ""}` }))} onChange={(id) => { updateParam("branch", id); }} /></label> : null}</section>
    <Tabs<Tab> value={tab} onChange={(t) => { updateParam("tab", t); }} items={TABS.map((t) => !isAuthor && t.key === "facts" ? { ...t, label: "已知设定" } : t)}>
      {tab === "entities" ? <EntitiesPanel key={scopeKey} worldId={channel.world_id} editable={false} branchId={branchId} channelId={channelId} asSeat={asSeat} layer="channel" /> : null}
      {tab === "facts" ? <>
        {isAuthor ? <div className="wiki-layer-switch" role="group" aria-label="Wiki 设定层级">{LAYERS.map((l) => <Button type="button" key={l.key} aria-pressed={layer === l.key} onClick={() => { updateParam("layer", l.key); }}><strong>{l.label}</strong><span>{l.description}</span></Button>)}</div> : null}
        <FactsPanel key={`${scopeKey}:${layer}`} worldId={channel.world_id} query={factQuery} navigationBranchId={branchId} asSeat={asSeat} editable={isAuthor} showLayer={false} />
        {isAuthor && layer === "effective" ? <DeadFacts worldId={channel.world_id} branchId={branchId} /> : null}
      </> : null}
      {tab === "events" ? <EventChronicle key={scopeKey} branchId={branchId} initialEventId={params.get("event") ?? undefined} /> : null}
      {tab === "graph" ? <GraphPanel key={scopeKey} worldId={channel.world_id} branch={branch?.id ?? branchId} asSeat={asSeat} channelId={channelId} /> : null}
    </Tabs>
  </main>;
}
