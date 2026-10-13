import type { AsSeat } from "@fireside/domain";
import { terms } from "@fireside/domain";
import { Button, Collapsible } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { useGraph } from "../entities/world";
import { QueryState } from "../shared/ui/QueryState";
import { SearchField } from "../shared/ui/SearchField";
import { STORY_MODULES } from "../shared/modules";

const PRED: Record<string, string> = {
  located_in: "位于", status_is: "状态是", owns: "拥有", related_to: "关联", knows: "知道", believes: "以为", wants: "想要",
  hostile_to: "敌对", allied_with: "结盟", member_of: "属于", has_trait: "特质", owes: "欠", holds: "持有",
};

export function GraphPanel({ worldId, branch, asSeat, channelId }: { worldId: string; branch: string | null; asSeat: AsSeat; channelId?: string }) {
  const q = useGraph(worldId, branch, asSeat);
  const [selected, setSelected] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  return <section className="world-section">
    <div className="section-heading world-graph-heading"><div><h2>{asSeat === "author" ? "关系图谱" : "我所知道的关系"}</h2><p>选择节点，查看相关关系与设定。</p></div><SearchField className="world-graph-search" value={search} onChange={(value) => { setSearch(value); setSelected(null); }} label="寻找关系图中的人物" placeholder="搜索人物或事物…" /></div>
    <QueryState q={q}>{(g) => {
      const name = (x: string | { literal: string }) => typeof x === "string" ? g.nodes.find((n) => n.id === x)?.name ?? "未命名的事物" : x.literal;
      const nodes = g.nodes.filter((n) => !n.archived && n.name.toLocaleLowerCase().includes(search.toLocaleLowerCase()));
      const active = g.nodes.find((n) => n.id === selected);
      const currentEdges = g.state_edges.filter((e) => e.end === null || e.end === undefined);
      const edges = currentEdges.filter((e) => !active || e.subject === active.id || e.object === active.id);
      const historicalEvents = g.event_edges.filter((e) => !active || e.subject === active.id || e.object === active.id);
      const wikiHref = active ? channelId ? `/channels/${channelId}/world?${new URLSearchParams({ tab: "entities", entity: active.id, ...(branch ? { branch } : {}) })}` : `/worlds/${worldId}?${new URLSearchParams({ tab: "entities", entity: active.id })}` : null;
      const connected = new Set(edges.flatMap((e) => [e.subject, ...(typeof e.object === "string" ? [e.object] : [])]));
      const shown = (active ? [active, ...nodes.filter((n) => n.id !== active.id && connected.has(n.id))] : nodes).slice(0, 16);
      const points = new Map(shown.map((n, i) => {
        if (active && i === 0) return [n.id, { x: 360, y: 228 }];
        const count = shown.length - (active ? 1 : 0);
        const angle = ((i - (active ? 1 : 0)) / Math.max(count, 1)) * Math.PI * 2 - Math.PI / 2;
        return [n.id, { x: shown.length === 1 ? 360 : 360 + Math.cos(angle) * 270, y: shown.length === 1 ? 228 : 228 + Math.sin(angle) * 167 }];
      }));
      return g.nodes.length ? <>
        <div className="world-graph-layout"><div className="world-graph-canvas">
          <div className="world-graph-caption"><span>{g.nodes.length} 项人物与事物 · {currentEdges.length} 条当前联系</span>{active ? <Button onClick={() => { setSelected(null); }}>查看全部</Button> : null}</div>
          {shown.length ? <div className="world-graph-viewport" tabIndex={0} role="region" aria-label="关系图画布，可左右滚动"><svg viewBox="0 0 720 465" role="group" aria-label={active ? `${active.name}的关系图，可点选节点` : "世界关系图，可点选人物与事物"}>
            {edges.map((e) => { const a = points.get(e.subject); const b = typeof e.object === "string" ? points.get(e.object) : null; return a && b ? <g key={e.fact_id}><line x1={a.x} y1={a.y} x2={b.x} y2={b.y} className={e.modality === "believed" && !e.own ? "world-edge believed" : "world-edge"} /><title>{name(e.subject)}{PRED[e.predicate] ?? e.predicate}{name(e.object)}</title></g> : null; })}
            {shown.map((n) => { const point = points.get(n.id); if (!point) return null; return <g className={`world-graph-node${selected === n.id ? " selected" : ""}`} key={n.id} transform={`translate(${String(point.x)},${String(point.y)})`} role="button" tabIndex={0} aria-label={`查看${n.name}的关系`} aria-pressed={selected === n.id} onClick={() => { setSelected(selected === n.id ? null : n.id); }} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSelected(selected === n.id ? null : n.id); } }}>
              <circle r="27" /><text className="world-graph-glyph" textAnchor="middle" dy="6">{n.name.slice(0, 1)}</text><text className="world-graph-name" textAnchor="middle" y="47">{n.name.length > 10 ? `${n.name.slice(0, 9)}…` : n.name}</text><title>{n.name} · {terms.entityKind[n.kind]}</title>
            </g>; })}
          </svg></div> : <div className="world-empty"><p>未找到匹配项。</p><Button onClick={() => { setSearch(""); }}>清除搜索</Button></div>}
          <div className="world-graph-legend"><span className="world-graph-scroll-hint">左右滚动查看图谱</span><span><i aria-hidden />已知的联系</span><span><i className="is-believed" aria-hidden />人物的认知</span>{nodes.length > 16 && !active ? <span>显示前 16 项，可搜索查看其他事物</span> : null}</div>
        </div><aside className="world-graph-aside"><h3>{active?.name ?? "关系索引"}</h3>{wikiHref ? <Link className="text-link" to={wikiHref}>查看档案</Link> : null}<div className="world-relations">{edges.length ? edges.map((e) => <div className="world-relation" key={e.fact_id}><p><strong>{name(e.subject)}</strong><span>{PRED[e.predicate] ?? e.predicate}</span><strong>{name(e.object)}</strong></p>{e.modality === "believed" ? <small>{e.own ? "这是你的认知" : "这是其他人物的认知，未必是事实"}</small> : null}{e.qualifier ? <small>{e.qualifier}</small> : null}</div>) : <p className="world-muted">暂无关系记录。</p>}</div></aside></div>
        {asSeat === "author" && g.conflicts.length ? <p className="world-inline-note">有 {g.conflicts.length} 处设定冲突，可以在「{STORY_MODULES.insights.label}」里查看。</p> : null}
        {historicalEvents.length ? <Collapsible className="panel world-event-history" summary={<>相关事件 · {historicalEvents.length} 条</>}><div className="world-relations">{historicalEvents.map((e) => <div className="world-relation" key={e.event_id}><p>{name(e.subject)} {PRED[e.predicate] ?? e.predicate} {name(e.object)}{typeof e.at === "number" ? <small> · 第 {e.at} 幕</small> : null}</p>{channelId ? <Link className="text-link" to={`/channels/${channelId}/world?${new URLSearchParams({ tab: "events", event: e.event_id, ...(branch ? { branch } : {}) })}`}>阅读事件</Link> : null}</div>)}</div></Collapsible> : null}
      </> : <div className="empty-state world-empty"><h3>暂无关系数据</h3></div>;
    }}</QueryState>
  </section>;
}
