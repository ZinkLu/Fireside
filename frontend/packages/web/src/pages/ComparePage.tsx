import { actDepthLabel, terms } from "@fireside/domain";
import { Button, Select } from "@fireside/ui";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useChannel, useCompare, useTimeline } from "../entities/channel";
import { useEntities } from "../entities/world";
import { useBranchActions } from "../features/branchActions";
import { PickFactButton } from "../features/factActions";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";
import { COMPARE_PAGE, STORY_MODULES, storyPath } from "../shared/modules";
import "../widgets/stage/creative.css";

export function ComparePage() {
  const { channelId } = useChannelScope();
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const timeline = useTimeline();
  const tl = timeline.data;
  const channel = useChannel(channelId).data;
  const a = params.get("a") ?? tl?.canon_branch_id ?? "";
  const b = params.get("b") ?? tl?.branches.find((x) => x.id !== a)?.id ?? "";
  const cmp = useCompare(channelId, a, b);
  const entities = useEntities(channel?.world_id).data ?? [];
  const ename = (id: string | null) => entities.find((e) => e.id === id)?.name ?? "世界与其他设定";
  const actions = useBranchActions();
  const branchOpts = (tl?.branches ?? []).map((x) => ({ value: x.id, label: x.name }));
  const canon = tl?.canon_branch_id ?? a;

  if (!tl) return <main className="creative-page compare-page"><header className="page-header"><h1>{COMPARE_PAGE.label}</h1></header><QueryState q={timeline} loading="正在加载故事线…">{() => null}</QueryState></main>;

  return (
    <main className="creative-page compare-page">
      <header className="page-header"><div><h1>{COMPARE_PAGE.label}</h1></div><Link to={storyPath(channelId, "lines")}>返回{STORY_MODULES.lines.label}</Link></header>
      <section className="compare-picker creative-section"><div><span className="creative-label">第一条故事线</span><Select value={a} options={branchOpts} placeholder="选择一条故事线" onChange={(v) => { setParams({ a: v, b }); }} aria-label="第一条故事线" /></div><span className="compare-divider">与</span><div><span className="creative-label">第二条故事线</span><Select value={b} options={branchOpts} placeholder="选择另一条线" onChange={(v) => { setParams({ a, b: v }); }} aria-label="第二条故事线" /></div><small>对比不会产生花费</small></section>
      {a && b && a !== b ? (
        <QueryState q={cmp} loading="正在加载对比结果…">
          {(c) => (
            <>
              <div className="compare-heads">{[c.a, c.b].map((head) => <article key={head.branch_id}><div className="section-heading"><h2>{head.name}</h2>{head.branch_id === canon && head.name !== "正传" ? <span className="creative-badge is-active">正传</span> : null}</div><p>已推到{actDepthLabel(head.depth)}</p><Link to={`/channels/${channelId}?branch=${head.branch_id}`}>返回舞台</Link></article>)}</div>
              <section className="creative-section"><div className="section-heading"><div><h2>逐幕差异</h2><p className="creative-muted">{c.fork_act_id ? `分岔位置：${actDepthLabel(c.fork_depth)}` : "暂无共同分岔位置"}</p></div></div>{c.note ? <p className="creative-note">{c.note}</p> : null}
                {c.per_depth_diff.length ? <ul className="creative-record-list" aria-label="每幕设定差异条数">{c.per_depth_diff.map((d) => <li key={d.depth}><strong>{actDepthLabel(d.depth)}</strong><span>{d.count} 条设定差异</span></li>)}</ul> : !c.note ? <p className="creative-muted">暂无分岔后的逐幕差异数据。</p> : null}
              </section>
              <section><div className="section-heading"><div><h2>当前设定差异</h2><p className="creative-muted">可以把另一条线上的设定采纳到正传。</p></div><span className="creative-count">{c.terminal_diffs.length} 组</span></div>
                {c.terminal_diffs.length ? <div className="fact-diff-list">{c.terminal_diffs.map((row, index) => <article className="fact-diff-card" key={row.entity_id ?? `other-${String(index)}`}><h3>{ename(row.entity_id)}</h3><div className="fact-diff-columns">{[{ head: c.a, facts: row.a_facts }, { head: c.b, facts: row.b_facts }].map(({ head, facts }) => <div key={head.branch_id}><span className="creative-label">{head.name}</span>{facts.length ? facts.map((fact) => <div className="fact-diff-statement" key={fact.fact_id}><p>{fact.statement}</p>{head.branch_id !== canon ? <PickFactButton factId={fact.fact_id} targetBranchId={canon} /> : null}</div>) : <p className="creative-muted">这一条线上没有对应设定</p>}</div>)}</div></article>)}</div> : <p className="creative-muted">暂无设定差异。</p>}
              </section>
              <div className="creative-two-column"><section className="creative-section"><h2>只在一条线上发生的事件</h2>{c.exclusive_events.length ? <ul className="creative-record-list">{c.exclusive_events.map((event) => <li key={event.event_id}><div><strong>{event.branch_id === c.a.branch_id ? c.a.name : c.b.name}</strong><span>{actDepthLabel(event.act_depth)} · {event.fact_ids.length} 条相关设定</span></div><Link to={`/channels/${channelId}?branch=${event.branch_id}&act=${event.act_id}`}>回看这一幕</Link>{event.branch_id !== canon ? <div className="toolbar">{event.fact_ids.map((fact) => <PickFactButton key={fact} factId={fact} targetBranchId={canon} />)}</div> : null}</li>)}</ul> : <p className="creative-muted">暂无单线事件。</p>}</section>
                <section className="creative-section"><h2>人物状态差异</h2>{c.fates.length ? <ul className="creative-record-list">{c.fates.map((fate) => <li key={fate.entity_id}><strong>{ename(fate.entity_id)}</strong><div className="fate-comparison"><span><small>{c.a.name}</small>{fate.a_status ?? "暂无记录"}</span><span><small>{c.b.name}</small>{fate.b_status ?? "暂无记录"}</span></div></li>)}</ul> : <p className="creative-muted">暂无人物状态差异。</p>}</section></div>
              <section className="canon-decision creative-section"><div><h2>选定正传</h2><p className="creative-muted">选定后，另一条线保留为番外。</p></div><div className="toolbar"><Button onClick={() => { void nav(storyPath(channelId, "lines")); }}>暂不选定</Button>{[c.a, c.b].map((head) => { const other = head === c.a ? c.b : c.a; return <Button key={head.branch_id} loading={actions.setCanon.isPending || actions.abandon.isPending} onClick={() => { actions.setCanon.mutate(head.branch_id, { onSuccess: () => { actions.abandon.mutate(other.branch_id); } }); }}>以「{head.name}」为{terms.canon}</Button>; })}</div></section>
            </>
          )}
        </QueryState>
      ) : (
        <section className="empty-state"><h2>请选择两条故事线</h2><p>{tl.branches.length < 2 ? "对比需要至少两条故事线。可以从定稿幕分出新故事线。" : "在上方选择两条不同的故事线。"}</p><Link to={storyPath(channelId, "lines")}>前往{STORY_MODULES.lines.label}</Link></section>
      )}
    </main>
  );
}
