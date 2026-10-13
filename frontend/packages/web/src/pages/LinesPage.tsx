import type { Branch, Quote, TimelineView } from "@fireside/api-client";
import { adjacentTrackNode, layoutTrackGraph, terms, type TrackActNode, type TrackGraphLayout } from "@fireside/domain";
import { Button, Collapsible, Dialog, Select, TextInput } from "@fireside/ui";
import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useTimeline } from "../entities/channel";
import { useMoney } from "../entities/money";
import { useBranchActions } from "../features/branchActions";
import { COMPARE_PAGE, STORY_MODULES, comparePath, storyPath } from "../shared/modules";
import { TaskStatus } from "../features/TaskStatus";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";
import "../widgets/stage/creative.css";

// Track canvas geometry: one column per line, one row per act depth.
const COLUMN_WIDTH = 286;
const ROW_HEIGHT = 164;
const MAX_ADVANCE_ACTS = 20;

type BranchActions = ReturnType<typeof useBranchActions>;

function BranchRow({ b, isCanon }: { b: Branch; isCanon: boolean }) {
  const { channelId } = useChannelScope();
  const { quote } = useMoney();
  // Each card owns its mutations, so one card's pending state never spins another card's buttons.
  const actions = useBranchActions();
  const [name, setName] = useState(b.name);
  const [count, setCount] = useState("1");
  const [q, setQ] = useState<Quote | null>(null);
  const [taskId, setTaskId] = useState<string | null>(null);
  const acts = Number(count);
  const validCount = Number.isInteger(acts) && acts >= 1 && acts <= MAX_ADVANCE_ACTS;
  return (
    <article className="branch-card">
      <div className="section-heading"><h3>{b.name}</h3>{!isCanon || b.name !== "正传" ? <span className={`creative-badge${isCanon ? " is-active" : ""}`}>{isCanon ? "正传" : b.status === "abandoned" ? "番外" : terms.branch}</span> : null}</div>
      <p className="creative-muted">{b.draft_act_id ? "有未定稿的幕" : b.tip_act_id ? "已定稿，可继续推进" : "尚未开幕"}</p>
      <Link className="creative-text-link" to={`/channels/${channelId}?branch=${b.id}`}>在舞台打开</Link>
      <Collapsible className="branch-management" summary="管理故事线">
        <div className="toolbar">
          <TextInput value={name} onChange={setName} aria-label={`${b.name}的新名称`} />
          <Button loading={actions.rename.isPending} disabled={name === b.name || !name.trim()} onClick={() => { actions.rename.mutate({ id: b.id, name: name.trim() }); }}>保存名称</Button>
        </div>
        {!isCanon ? <div className="toolbar">
          <Button loading={actions.setCanon.isPending} onClick={() => { actions.setCanon.mutate(b.id); }}>定为正传</Button>
          {b.status !== "abandoned" ? <Button loading={actions.abandon.isPending} onClick={() => { actions.abandon.mutate(b.id); }}>收为番外</Button> : null}
        </div> : null}
        <div className="branch-advance">
          <label className="branch-advance-count">推进<TextInput type="number" min={1} max={MAX_ADVANCE_ACTS} value={count} aria-invalid={!validCount} onChange={(value) => { setCount(value); setQ(null); }} />幕</label>
          <p className="creative-muted" role={validCount ? undefined : "alert"}>{validCount ? "自动推进前需先估算花费。" : `请填写 1–${String(MAX_ADVANCE_ACTS)} 之间的整数。`}</p>
          <div className="toolbar">
            <Button loading={actions.advanceQuote.isPending} disabled={!validCount} onClick={() => { actions.advanceQuote.mutate({ id: b.id, acts }, { onSuccess: setQ }); }}>估算花费</Button>
            <Button className="button-primary" disabled={!q || !validCount} loading={actions.advance.isPending} cost={quote(q)} onClick={() => {
              actions.advance.mutate({ id: b.id, acts, budget: q && q.total_usd_micros > 0 ? q.total_usd_micros : undefined }, { onSuccess: (r) => { setTaskId(r.task_id); } });
            }}>开始推进</Button>
          </div>
          {taskId ? <TaskStatus taskId={taskId} label="自动推进" /> : null}
        </div>
      </Collapsible>
    </article>
  );
}

function TrackNodeCard({ node, nodes, timeline, actions, onToggleFold, onRedraft }: {
  node: TrackActNode; nodes: TrackActNode[]; timeline: TimelineView; actions: BranchActions;
  onToggleFold: (id: string) => void; onRedraft: (id: string) => void;
}) {
  const { channelId } = useChannelScope();
  const creating = actions.create.isPending && actions.create.variables.fromActId === node.id;
  const redrafting = actions.redraft.isPending && actions.redraft.variables === node.id;
  const status = node.isDraft ? "草稿" : node.isKeyAct ? terms.keyAct : node.isTip ? "最新一幕" : "已定稿";
  return <div
    className={`track-node track-${node.lineStyle}`}
    id={`track-${node.id}`}
    style={{ left: node.col * COLUMN_WIDTH, top: (node.row - 1) * ROW_HEIGHT + 14 }}
    onKeyDown={(event) => {
      if (!["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key) || (event.target as HTMLElement).tagName === "INPUT") return;
      const next = adjacentTrackNode(nodes, node.id, event.key);
      if (next) { event.preventDefault(); document.getElementById(`track-${next}`)?.querySelector<HTMLAnchorElement>(".track-node-title")?.focus(); }
    }}
  >
    <span className={`track-dot${node.isDraft ? " is-draft" : ""}`} />
    <article>
      <div className="track-node-meta"><span>{node.depthLabel}</span><span>{status}</span></div>
      <Link className="track-node-title" to={`/channels/${channelId}?branch=${node.act.branch_id}&act=${node.id}`}>{node.act.title ?? "未命名幕"}</Link>
      {node.fold ? <Button aria-expanded={node.fold.expanded} onClick={() => { onToggleFold(node.id); }}>{node.fold.expanded ? "收起过场" : `展开 ${String(node.fold.ids.length)} 幕过场`}</Button> : null}
      <p>{node.act.direction ?? timeline.branches.find((branch) => branch.id === node.act.branch_id)?.name ?? "未记录方向"}</p>
      {node.act.status === "committed" ? <div className="track-node-actions">
        <Button loading={creating} disabled={actions.create.isPending && !creating} onClick={() => { actions.create.mutate({ fromActId: node.id }); }}>分出新故事线</Button>
        <Button loading={redrafting} onClick={() => { onRedraft(node.id); }}>{terms.redraft}</Button>
      </div> : null}
    </article>
  </div>;
}

function TrackGraph({ timeline, layout, actions, onToggleFold, onRedraft }: {
  timeline: TimelineView; layout: TrackGraphLayout; actions: BranchActions;
  onToggleFold: (id: string) => void; onRedraft: (id: string) => void;
}) {
  const byId = new Map(layout.nodes.map((node) => [node.id, node]));
  const anchor = (node: TrackActNode) => ({ x: node.col * COLUMN_WIDTH + 16, y: (node.row - 1) * ROW_HEIGHT + 38 });
  return <div className="track-scroll"><div className="track-canvas" style={{ width: Math.max(1, layout.columnCount) * COLUMN_WIDTH, height: layout.rowCount * ROW_HEIGHT + 12 }}>
    <svg className="track-connectors" width="100%" height="100%" aria-hidden="true">{layout.edges.map((edge) => {
      const from = byId.get(edge.from);
      const to = byId.get(edge.to);
      if (!from || !to) return null;
      const a = anchor(from);
      const b = anchor(to);
      const middle = String((a.y + b.y) / 2);
      return <path key={`${edge.from}-${edge.to}`} d={`M ${String(a.x)} ${String(a.y)} C ${String(a.x)} ${middle}, ${String(b.x)} ${middle}, ${String(b.x)} ${String(b.y)}`} className={`track-line track-${to.lineStyle}`} />;
    })}</svg>
    {layout.nodes.map((node) => <TrackNodeCard key={node.id} node={node} nodes={layout.nodes} timeline={timeline} actions={actions} onToggleFold={onToggleFold} onRedraft={onRedraft} />)}
  </div></div>;
}

export function LinesPage() {
  const { channelId } = useChannelScope();
  const nav = useNavigate();
  const timeline = useTimeline();
  const actions = useBranchActions((bid) => { void nav(`/channels/${channelId}?branch=${bid}`); });
  const [redraftActId, setRedraftActId] = useState<string | null>(null);
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [params] = useSearchParams();
  const focusId = params.get("focus") ?? undefined;
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  useEffect(() => {
    if (!focusId || !timeline.data) return;
    const target = document.getElementById(`track-${focusId}`);
    target?.scrollIntoView({ block: "center", inline: "center" });
    target?.querySelector<HTMLAnchorElement>(".track-node-title")?.focus({ preventScroll: true });
  }, [focusId, timeline.data]);
  const toggleFold = (id: string) => {
    setExpanded((previous) => {
      const next = new Set(previous);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };
  return (
    <main className="creative-page lines-page">
      <header className="page-header"><div><h1>{STORY_MODULES.lines.label}</h1></div><Link className="creative-text-link" to={storyPath(channelId, "stage")}>返回{STORY_MODULES.stage.label}</Link></header>
      <QueryState q={timeline} loading="正在加载故事线…">
        {(tl) => {
          const layout = layoutTrackGraph(tl, expanded, focusId);
          const branchOpts = tl.branches.map((x) => ({ value: x.id, label: x.name }));
          return (
            <>
              <p className="creative-summary">{tl.branches.length} 条故事线 · {tl.acts.filter((act) => act.status === "committed").length} 幕已定稿 · {layout.nodes.filter((node) => node.isKeyAct).length} 个{terms.keyAct}</p>
              <section className="track-panel">
                <div className="section-heading">
                  <div><h2>幕与分岔</h2><p className="creative-muted">点击幕标题回看；从定稿幕可以分出新故事线，原来的线保留。</p></div>
                  <div className="track-legend"><span><i />正传</span><span><i />其他故事线</span><span><i />番外</span></div>
                </div>
                {layout.nodes.length
                  ? <TrackGraph timeline={tl} layout={layout} actions={actions} onToggleFold={toggleFold} onRedraft={setRedraftActId} />
                  : <div className="empty-state"><h3>暂无幕</h3><p>开幕后可在此查看幕与分岔。</p><Link to={storyPath(channelId, "stage")}>前往{STORY_MODULES.stage.label}</Link></div>}
              </section>
              <section>
                <div className="section-heading"><div><h2>故事线管理</h2></div></div>
                <div className="branch-card-grid">{tl.branches.map((branch) => <BranchRow key={`${branch.id}-${branch.name}`} b={branch} isCanon={branch.id === tl.canon_branch_id} />)}</div>
              </section>
              <section className="comparison-launch creative-section">
                <div><h2>{COMPARE_PAGE.label}</h2><p className="creative-muted">选择两条故事线，查看设定与人物状态的差异。对比不产生花费。</p></div>
                <div className="toolbar">
                  <Select value={a} placeholder="选择一条故事线" options={branchOpts} onChange={setA} aria-label="第一条故事线" />
                  <span className="creative-muted">与</span>
                  <Select value={b} placeholder="选择另一条故事线" options={branchOpts} onChange={setB} aria-label="第二条故事线" />
                  <Button className="button-primary" disabled={!a || !b || a === b} onClick={() => { void nav(comparePath(channelId, a, b)); }}>{terms.compare}</Button>
                </div>
              </section>
            </>
          );
        }}
      </QueryState>
      <Dialog open={redraftActId !== null} onClose={() => { setRedraftActId(null); }} title={`${terms.redraft}？`} footer={<>
        <Button onClick={() => { setRedraftActId(null); }}>取消</Button>
        <Button className="button-primary" loading={actions.redraft.isPending} onClick={() => { if (redraftActId) actions.redraft.mutate(redraftActId, { onSuccess: () => { setRedraftActId(null); } }); }}>{terms.redraft}</Button>
      </>}>
        <p>之后的幕将保留为番外，从所选幕重新推进。</p>
      </Dialog>
    </main>
  );
}
