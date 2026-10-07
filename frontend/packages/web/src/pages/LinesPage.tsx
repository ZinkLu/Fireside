import type { Branch, Quote } from "@fireside/api-client";
import { adjacentTrackNode, layoutTrackGraph, terms } from "@fireside/domain";
import { Button, Dialog, Select, TextInput, Collapsible } from "@fireside/ui";
import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useTimeline } from "../entities/channel";
import { useMoney } from "../entities/money";
import { useBranchActions } from "../features/branchActions";
import { TaskStatus } from "../features/TaskStatus";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";
import "../widgets/stage/creative.css";

function BranchRow({ b, isCanon, actions }: { b: Branch; isCanon: boolean; actions: ReturnType<typeof useBranchActions> }) {
  const { channelId } = useChannelScope();
  const { quote } = useMoney();
  const [name, setName] = useState(b.name);
  const [n, setN] = useState(1);
  const [q, setQ] = useState<Quote | null>(null);
  const [taskId, setTaskId] = useState<string | null>(null);
  return (
    <article className="branch-card">
      <div className="section-heading"><h3>{b.name}</h3>{!isCanon || b.name !== "正传" ? <span className={`creative-badge${isCanon ? " is-active" : ""}`}>{isCanon ? "正传" : b.status === "abandoned" ? "番外" : "平行线"}</span> : null}</div>
      <p className="creative-muted">{b.draft_act_id ? "有未定稿的幕" : b.tip_act_id ? "已定稿，可继续推进" : "尚未开幕"}</p>
      <Link className="creative-text-link" to={`/channels/${channelId}?branch=${b.id}`}>回到舞台</Link>
      <Collapsible className="branch-management" summary={<>管理故事线</>}>
        <div className="toolbar"><TextInput value={name} onChange={setName} aria-label={`${b.name}的新名称`} /><Button loading={actions.rename.isPending} disabled={name === b.name || !name.trim()} onClick={() => { actions.rename.mutate({ id: b.id, name: name.trim() }); }}>保存名称</Button></div>
        <div className="toolbar">{!isCanon ? <Button loading={actions.setCanon.isPending} onClick={() => { actions.setCanon.mutate(b.id); }}>定为正传</Button> : null}{!isCanon && b.status !== "abandoned" ? <Button loading={actions.abandon.isPending} onClick={() => { actions.abandon.mutate(b.id); }}>收为番外</Button> : null}</div>
        <div className="branch-advance"><label>推进 <TextInput type="number" min={1} max={20} value={String(n)} onChange={(value) => { setN(Math.min(20, Math.max(1, Number(value) || 1))); setQ(null); }} /> 幕</label><p className="creative-muted">自动推进前需先估算花费。</p><div className="toolbar"><Button loading={actions.advanceQuote.isPending} onClick={() => { actions.advanceQuote.mutate({ id: b.id, acts: n }, { onSuccess: setQ }); }}>估算花费</Button><Button className="button-primary" disabled={!q} loading={actions.advance.isPending} cost={quote(q)} onClick={() => { actions.advance.mutate({ id: b.id, acts: n, budget: q && q.total_usd_micros > 0 ? q.total_usd_micros : undefined }, { onSuccess: (r) => { setTaskId(r.task_id); } }); }}>开始推进</Button></div>{taskId ? <TaskStatus taskId={taskId} label="自动推进" /> : null}</div>
      </Collapsible>
    </article>
  );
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
  return (
    <main className="creative-page lines-page">
      <header className="page-header"><div><h1>平行线</h1></div><Link className="creative-text-link" to={`/channels/${channelId}`}>返回舞台</Link></header>
      <QueryState q={timeline} loading="正在加载平行线…">
        {(tl) => {
          const layout = layoutTrackGraph(tl, expanded, focusId);
          const byId = new Map(layout.nodes.map((node) => [node.id, node]));
          const branchOpts = tl.branches.map((x) => ({ value: x.id, label: x.name }));
          return (
            <>
              <p className="creative-summary">{tl.branches.length} 条故事线 · {tl.acts.filter((act) => act.status === "committed").length} 幕已定稿 · {layout.nodes.filter((node) => node.isKeyAct).length} 处命门</p>
              <section className="track-panel"><div className="section-heading"><div><h2>幕与分岔</h2><p className="creative-muted">点击幕标题回看；从定稿幕创建平行线，原线保留。</p></div><div className="track-legend"><span><i />正传</span><span><i />平行线</span><span><i />番外</span></div></div>
                {layout.nodes.length ? <div className="track-scroll"><div className="track-canvas" style={{ width: Math.max(1, layout.columnCount) * 286, height: layout.rowCount * 164 + 12 }}>
                  <svg className="track-connectors" width="100%" height="100%" aria-hidden="true">{layout.edges.map((edge) => { const from = byId.get(edge.from); const to = byId.get(edge.to); if (!from || !to) return null; const x1 = from.col * 286 + 16; const y1 = (from.row - 1) * 164 + 38; const x2 = to.col * 286 + 16; const y2 = (to.row - 1) * 164 + 38; return <path key={`${edge.from}-${edge.to}`} d={`M ${String(x1)} ${String(y1)} C ${String(x1)} ${String((y1 + y2) / 2)}, ${String(x2)} ${String((y1 + y2) / 2)}, ${String(x2)} ${String(y2)}`} className={`track-line track-${to.lineStyle}`} />; })}</svg>
                  {layout.nodes.map((node) => <div className={`track-node track-${node.lineStyle}`} id={`track-${node.id}`} key={node.id} onKeyDown={(event) => {
                    if (!["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key) || (event.target as HTMLElement).tagName === "INPUT") return;
                    const next = adjacentTrackNode(layout.nodes, node.id, event.key);
                    if (next) { event.preventDefault(); document.getElementById(`track-${next}`)?.querySelector<HTMLAnchorElement>(".track-node-title")?.focus(); }
                  }} style={{ left: node.col * 286, top: (node.row - 1) * 164 + 14 }}><span className={`track-dot${node.isDraft ? " is-draft" : ""}`} /><article><div className="track-node-meta"><span>{node.depthLabel}</span><span>{node.isDraft ? "草稿" : node.isKeyAct ? "命门" : node.isTip ? "最新一幕" : "已定稿"}</span></div><Link className="track-node-title" to={`/channels/${channelId}?branch=${node.act.branch_id}&act=${node.id}`}>{node.act.title ?? "未命名幕"}</Link>{node.fold ? <Button aria-expanded={node.fold.expanded} onClick={() => { setExpanded((previous) => { const next = new Set(previous); if (next.has(node.id)) next.delete(node.id); else next.add(node.id); return next; }); }}>{node.fold.expanded ? "收起过场" : `展开 ${String(node.fold.ids.length)} 幕过场`}</Button> : null}<p>{node.act.direction ?? tl.branches.find((branch) => branch.id === node.act.branch_id)?.name ?? "未记录方向"}</p>{node.act.status === "committed" ? <div className="track-node-actions"><Button loading={actions.create.isPending} onClick={() => { actions.create.mutate({ fromActId: node.id }); }}>另开一条线</Button><Button loading={actions.redraft.isPending} onClick={() => { setRedraftActId(node.id); }}>回去换路</Button></div> : null}</article></div>)}
                </div></div> : <div className="empty-state"><h3>暂无幕</h3><p>开幕后可在此查看幕与分岔。</p><Link to={`/channels/${channelId}`}>前往舞台</Link></div>}
              </section>
              <section><div className="section-heading"><div><h2>故事线管理</h2></div></div><div className="branch-card-grid">{tl.branches.map((branch) => <BranchRow key={`${branch.id}-${branch.name}`} b={branch} isCanon={branch.id === tl.canon_branch_id} actions={actions} />)}</div></section>
              <section className="comparison-launch creative-section"><div><h2>对照两条线</h2><p className="creative-muted">选择两条线，查看设定与人物状态差异。对照不产生花费。</p></div><div className="toolbar"><Select value={a} placeholder="选择一条线" options={branchOpts} onChange={setA} aria-label="第一条线" /><span className="creative-muted">与</span><Select value={b} placeholder="选择另一条线" options={branchOpts} onChange={setB} aria-label="第二条线" /><Button className="button-primary" disabled={!a || !b || a === b} onClick={() => { void nav(`/channels/${channelId}/compare?a=${a}&b=${b}`); }}>{terms.compare}两条线</Button></div></section>
            </>
          );
        }}
      </QueryState>
      <Dialog open={redraftActId !== null} onClose={() => { setRedraftActId(null); }} title="从这一幕回去换路？" footer={<><Button onClick={() => { setRedraftActId(null); }}>取消</Button><Button className="button-primary" loading={actions.redraft.isPending} onClick={() => { if (redraftActId) actions.redraft.mutate(redraftActId, { onSuccess: () => { setRedraftActId(null); } }); }}>回去换路</Button></>}>
        <p>之后的幕将保留为番外，从所选幕重新推进。</p>
      </Dialog>
    </main>
  );
}
