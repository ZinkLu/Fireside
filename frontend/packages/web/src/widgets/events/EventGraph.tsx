import type { EventGraphNode, EventGraphView } from "@fireside/api-client";
import { actDepthLabel, terms } from "@fireside/domain";
import { Button, Collapsible } from "@fireside/ui";
import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router";
import { useEventGraph } from "../../entities/channel";
import { QueryState } from "../../shared/ui/QueryState";
import { useChannelScope } from "../../shared/view/channelScope";
import type { ChronicleEntry } from "./eventChronicleModel";
import { exploreGraph, filterEventGraph, graphEdgePath, graphFocusId, layoutEventGraph } from "./eventGraphModel";
import "./eventGraph.css";

interface GraphProps {
  branchId: string;
  entries: ChronicleEntry[];
  selectedId: string | null;
  actDepth?: number;
  search: string;
  kind: string;
  author: string;
  initialEventId?: string;
  onSelect: (entry: ChronicleEntry) => void;
}
const EDGE_LABELS = { chronological: "事件先后", participation: "人物与事物", relation: "明确关系" };

function excerpt(value: string, length: number) {
  const chars = Array.from(value.replace(/\s+/g, " ").trim());
  return chars.length > length ? `${chars.slice(0, length - 1).join("")}…` : chars.join("");
}

function GraphCanvas({ graph, focus, hops, entries, selectedId, onSelectNode }: {
  graph: EventGraphView; focus: string | null; hops: number; entries: ChronicleEntry[];
  selectedId: string | null; onSelectNode: (node: EventGraphNode, keyboard?: boolean) => void;
}) {
  const allowed = new Set(entries.map(({ event }) => event.id));
  const filtered = filterEventGraph(graph.nodes, graph.edges, allowed);
  const root = graphFocusId(filtered.nodes, focus);
  const neighborhood = exploreGraph(filtered.nodes, filtered.edges, root, hops, 40);
  const { positions, width, height, entityY } = layoutEventGraph(neighborhood.nodes, neighborhood.edges);
  const byId = new Map(neighborhood.nodes.map((node) => [node.id, node]));
  const [camera, setCamera] = useState({ x: 0, y: 0, zoom: 1 });
  const canvas = useRef<SVGSVGElement>(null);
  const [viewport, setViewport] = useState({ width: 760, height: 540 });
  useEffect(() => {
    const svg = canvas.current;
    if (!svg) return;
    const observer = new ResizeObserver(([entry]) => {
      setViewport({ width: Math.max(1, entry.contentRect.width), height: Math.max(1, entry.contentRect.height) });
    });
    observer.observe(svg);
    return () => { observer.disconnect(); };
  }, []);
  const drag = useRef<{ x: number; y: number; panX: number; panY: number } | null>(null);
  const markerId = useId().replace(/:/g, "");
  const instructionId = useId();
  const eventNodes = neighborhood.nodes.filter((node) => node.kind === "event");
  const zoom = (factor: number) => { setCamera((current) => {
    const next = Math.max(.25, Math.min(2.8, current.zoom * factor));
    const ratio = next / current.zoom;
    return { zoom: next, x: viewport.width / 2 - (viewport.width / 2 - current.x) * ratio, y: viewport.height / 2 - (viewport.height / 2 - current.y) * ratio };
  }); };
  const fit = () => {
    const scale = Math.min(1, viewport.width / width, viewport.height / height);
    setCamera({ zoom: scale, x: (viewport.width - width * scale) / 2, y: (viewport.height - height * scale) / 2 });
  };
  const move = (x: number, y: number) => { setCamera((current) => ({ ...current, x: current.x + x, y: current.y + y })); };
  return <>
    <div className="event-graph-canvas">
      <div className="event-graph-caption"><span aria-live="polite">{eventNodes.length} 条事件 · {neighborhood.nodes.length - eventNodes.length} 项人物与事物</span><div className="event-graph-camera"><Button aria-label="缩小图谱" disabled={camera.zoom <= .25} onClick={() => { zoom(1 / 1.2); }}>−</Button><Button aria-label="适应画布，重置图谱位置" onClick={fit}>适应</Button><Button aria-label="放大图谱" disabled={camera.zoom >= 2.8} onClick={() => { zoom(1.2); }}>+</Button></div></div>
      {neighborhood.nodes.length ? <svg ref={canvas} className="event-graph-svg" viewBox={`0 0 ${String(viewport.width)} ${String(viewport.height)}`} role="group" aria-label="事件图谱" aria-describedby={instructionId} tabIndex={0}
        onKeyDown={(event) => {
          if (event.target !== event.currentTarget) return;
          if (event.key === "ArrowLeft") { event.preventDefault(); move(50, 0); }
          if (event.key === "ArrowRight") { event.preventDefault(); move(-50, 0); }
          if (event.key === "ArrowUp") { event.preventDefault(); move(0, 50); }
          if (event.key === "ArrowDown") { event.preventDefault(); move(0, -50); }
          if (event.key === "+" || event.key === "=") zoom(1.2);
          if (event.key === "-") zoom(1 / 1.2);
          if (event.key === "Home") { event.preventDefault(); setCamera({ x: 0, y: 0, zoom: 1 }); }
        }}
        onPointerDown={(event) => {
          if (event.button !== 0 || event.target instanceof Element && event.target.closest("[data-graph-node]")) return;
          drag.current = { x: event.clientX, y: event.clientY, panX: camera.x, panY: camera.y };
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerMove={(event) => {
          if (!drag.current) return;
          const bounds = event.currentTarget.getBoundingClientRect();
          const scale = Math.min(bounds.width / viewport.width, bounds.height / viewport.height);
          setCamera((current) => ({ ...current, x: drag.current ? drag.current.panX + (event.clientX - drag.current.x) / scale : current.x, y: drag.current ? drag.current.panY + (event.clientY - drag.current.y) / scale : current.y }));
        }}
        onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}>
        <defs>{(["chronological", "participation", "relation"] as const).map((kind) => <marker key={kind} id={`${markerId}-${kind}`} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto"><path d="M1 1 L7 4 L1 7" fill="none" className={`event-graph-arrow edge-${kind}`} /></marker>)}</defs>
        <g transform={`translate(${String(camera.x)}, ${String(camera.y)}) scale(${String(camera.zoom)})`}>
          <text x="30" y="36" className="event-graph-lane-label">事件顺序 →</text>
          {neighborhood.nodes.some((node) => node.kind === "entity") ? <><line x1="30" x2={width - 30} y1={entityY - 57} y2={entityY - 57} className="event-graph-divider" /><text x="30" y={entityY - 36} className="event-graph-lane-label">人物与事物</text></> : null}
          <g aria-label="节点连接">{neighborhood.edges.map((edge) => {
            const a = positions.get(edge.source), b = positions.get(edge.target), source = byId.get(edge.source), target = byId.get(edge.target);
            if (!a || !b || !source || !target) return null;
            return <path key={edge.id} d={graphEdgePath(edge, a, b, source.kind, target.kind)} className={`event-graph-edge edge-${edge.kind}`} markerEnd={`url(#${markerId}-${edge.kind})`}><title>{source.label} · {edge.label} · {target.label}</title></path>;
          })}</g>
          {neighborhood.nodes.map((node) => {
            const point = positions.get(node.id);
            if (!point) return null;
            const isEvent = node.kind === "event";
            const selected = node.id === root || isEvent && (node.event_id ?? node.id) === selectedId;
            const text = node.text ?? node.label;
            const chars = Array.from(text.replace(/\s+/g, " ").trim());
            return <g key={node.id} data-graph-node="true" className={`event-graph-node node-${node.kind}${selected ? " is-selected" : ""}`} transform={`translate(${String(point.x)}, ${String(point.y)})`} tabIndex={0} role="button" onFocus={() => {
              const x = point.x * camera.zoom + camera.x, y = point.y * camera.zoom + camera.y;
              if (x < 100 * camera.zoom || x > viewport.width - 100 * camera.zoom || y < 50 * camera.zoom || y > viewport.height - 50 * camera.zoom) {
                setCamera((current) => ({ ...current, x: viewport.width / 2 - point.x * current.zoom, y: viewport.height / 2 - point.y * current.zoom }));
              }
            }} aria-pressed={selected} aria-label={isEvent ? `查看事件：${excerpt(text, 70)}` : `探索${node.label}的相关事件`} onClick={() => { onSelectNode(node); }} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelectNode(node, true); } }}>
              <title>{isEvent ? `${typeof node.depth !== "number" ? "" : actDepthLabel(node.depth)} · ${text}` : node.label}</title>
              {isEvent ? <>
                <rect className="event-graph-node-shape" x="-94" y="-43" width="188" height="86" rx="9" />
                <circle className="event-graph-node-dot" cx="-76" cy="-23" r="3" />
                <text className="event-graph-node-meta" x="-66" y="-19">{node.event_kind ? terms.eventKind[node.event_kind] : "事件"}</text>
                <text className="event-graph-node-seq" x="78" y="-19" textAnchor="end">{typeof node.depth !== "number" ? "" : `${String(node.depth)}幕 · `}#{String(node.seq ?? 0)}</text>
                <text className="event-graph-node-copy" x="-77" y="4">{chars.slice(0, 12).join("") || "无正文"}</text>
                <text className="event-graph-node-copy" x="-77" y="24">{excerpt(chars.slice(12).join(""), 12)}</text>
              </> : <>
                <rect className="event-graph-node-shape" x="-74" y="-23" width="148" height="46" rx="23" />
                <circle className="event-graph-entity-glyph" cx="-48" cy="0" r="12" />
                <text className="event-graph-entity-initial" x="-48" y="4" textAnchor="middle">{Array.from(node.label)[0]}</text>
                <text className="event-graph-entity-name" x="-27" y="4">{excerpt(node.label, 7)}</text>
              </>}
            </g>;
          })}
        </g>
      </svg> : <div className="event-graph-empty">当前筛选下没有相连的节点。</div>}
      <div className="event-graph-legend">{Object.entries(EDGE_LABELS).map(([kind, label]) => <span key={kind}><i className={`edge-${kind}`} aria-hidden="true" />{label}</span>)}</div>
      <p id={instructionId} className="event-graph-instructions">拖动或用方向键浏览；Tab 选择节点，Enter 查看，Home 恢复原始大小。</p>
    </div>
    {graph.meta.truncated || neighborhood.truncated ? <p className="event-graph-note" role="status">图中仅显示部分节点。选择事件展开关联，或按幕筛选以缩小范围。</p> : null}
    {eventNodes.length ? <div className="event-graph-event-index" aria-label="图中事件">{eventNodes.map((node) => <Button key={node.id} className={(node.event_id ?? node.id) === selectedId ? "is-selected" : ""} aria-pressed={(node.event_id ?? node.id) === selectedId} onClick={(event) => { onSelectNode(node, event.detail === 0); }}><span>{typeof node.depth !== "number" ? "事件" : actDepthLabel(node.depth)} · #{node.seq ?? 0}</span><strong>{excerpt(node.text ?? node.label, 36)}</strong></Button>)}</div> : null}
    {neighborhood.edges.length ? <Collapsible className="event-graph-connections" summary={`连接明细 · ${String(neighborhood.edges.length)}`}><ul>{neighborhood.edges.map((edge) => <li key={edge.id}><span>{excerpt(byId.get(edge.source)?.label ?? "事件", 20)}</span><em>{edge.label}</em><span>{excerpt(byId.get(edge.target)?.label ?? "事件", 20)}</span></li>)}</ul></Collapsible> : null}
  </>;
}

export function EventGraph({ branchId, entries, selectedId, actDepth, search, kind, author, initialEventId, onSelect }: GraphProps) {
  const { channelId } = useChannelScope();
  const [hops, setHops] = useState(1);
  const [overview, setOverview] = useState(!initialEventId);
  const graphRegion = useRef<HTMLDivElement>(null);
  const [entityFocus, setEntityFocus] = useState<{ id: string; label: string; eventId: string | null } | null>(null);
  const activeEntity = entityFocus?.eventId === selectedId ? entityFocus : null;
  const focus = overview ? null : activeEntity?.id ?? selectedId;
  const q = useEventGraph(branchId, { focus: focus ?? undefined, hops, from_depth: actDepth, to_depth: actDepth, limit: 40, q: search || undefined, kind: kind || undefined, author: author || undefined });
  const selectNode = (node: EventGraphNode, keyboard = false) => {
    if (keyboard) graphRegion.current?.focus();
    if (node.kind === "entity") { setEntityFocus({ id: node.id, label: node.label, eventId: selectedId }); setOverview(false); }
    else {
      const entry = entries.find(({ event }) => event.id === (node.event_id ?? node.id));
      if (entry) { onSelect(entry); setEntityFocus(null); setOverview(false); }
    }
  };
  return <div className="event-graph" ref={graphRegion} tabIndex={-1} aria-label="事件图谱浏览">
    <div className="event-graph-toolbar"><div className="event-graph-segment" role="group" aria-label="图谱范围"><Button aria-pressed={!overview} onClick={() => { setOverview(false); }}>关联探索</Button><Button aria-pressed={overview} onClick={() => { setOverview(true); setEntityFocus(null); }}>时间总览</Button></div><div className="event-graph-depth" role="group" aria-label="关联层级"><span>关联</span>{[1, 2].map((depth) => <Button key={depth} disabled={overview} aria-pressed={!overview && hops === depth} onClick={() => { setHops(depth); }}>{depth} 层</Button>)}</div></div>
    {activeEntity ? <div className="event-graph-focus"><strong>{activeEntity.label}</strong><Link to={`/channels/${channelId}/world?${new URLSearchParams({ tab: "entities", entity: activeEntity.id, branch: branchId })}`}>查看档案 ↗</Link><Button onClick={() => { setEntityFocus(null); }}>返回事件</Button></div> : null}
    <QueryState q={q} loading="正在加载事件图谱…">{(graph) => <GraphCanvas key={`${focus ?? "overview"}:${String(hops)}:${String(actDepth)}`} graph={graph} focus={focus} hops={hops} entries={entries} selectedId={selectedId} onSelectNode={selectNode} />}</QueryState>
  </div>;
}
