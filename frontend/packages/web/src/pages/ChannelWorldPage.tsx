import { actDepthLabel, canSee, terms } from "@fireside/domain";
import { Tabs } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import type { Suspension } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useChannel } from "../entities/channel";
import { useClient } from "../shared/api/client";
import { useStageModel } from "../entities/stage";
import { useChannelScope } from "../shared/view/channelScope";
import { FactsPanel } from "../widgets/FactsPanel";
import { GraphPanel } from "../widgets/GraphPanel";
import "../widgets/world-experience.css";

function DeadFacts({ worldId, branchId }: { worldId: string; branchId: string }) {
  const c = useClient();
  const q = useQuery({ queryKey: ["deadFacts", worldId, branchId], queryFn: () => c.GET<Suspension[]>(`/worlds/${worldId}/diagnostics/dead-facts`, { query: { branch: branchId } }) });
  if (!q.data?.length) return null;
  return <details className="world-observation"><summary><span>尚未产生后果的设定</span><span>{q.data.length} 条</span></summary><ul>{q.data.map((s) => <li key={s.subject_id}><strong>{s.label}</strong><span>{actDepthLabel(s.introduced_depth)}写入，此后 {s.suspended_for} 幕没有产生后果</span></li>)}</ul></details>;
}

export function ChannelWorldPage() {
  const { channelId, viewMode, asSeat } = useChannelScope();
  const channelQuery = useChannel(channelId);
  const channel = channelQuery.data;
  const { branchId } = useStageModel();
  const [tab, setTab] = useState<"facts" | "graph">("facts");
  const isAuthor = canSee(viewMode, "secretFacts");
  if (channelQuery.isError) return <main className="world-page"><div className="empty-state"><h2>暂时无法打开世界</h2><p>请稍后重试，或返回舞台。</p><Link to={`/channels/${channelId}`}>回到舞台</Link></div></main>;
  if (!channel || !branchId) return <main className="world-page"><p className="world-muted">正在加载世界设定…</p></main>;
  return <main className="world-page">
    <header className="page-header"><div><p className="page-eyebrow">{channel.title} / 世界手册</p><h1>{isAuthor ? "当前平行线的世界" : "我所知"}</h1><p className="page-description">{isAuthor ? "显示当前平行线上生效的设定与关系。" : "仅显示当前角色知道的设定与关系。"}</p></div>{isAuthor ? <Link to={`/worlds/${channel.world_id}`}>查看完整世界 ↗</Link> : null}</header>
    <Tabs value={tab} onChange={setTab} items={[{ key: "facts", label: `生效的${terms.fact}` }, { key: "graph", label: isAuthor ? "关系图谱" : "我所知道的关系" }]}>
      {tab === "facts" && isAuthor ? <DeadFacts worldId={channel.world_id} branchId={branchId} /> : null}
      {tab === "facts" ? <FactsPanel worldId={channel.world_id} query={{ effective: "true", branch: branchId, channel: channelId }} asSeat={asSeat} editable={isAuthor} showLayer={isAuthor} /> : <GraphPanel worldId={channel.world_id} branch={branchId} asSeat={asSeat} />}
    </Tabs>
  </main>;
}
