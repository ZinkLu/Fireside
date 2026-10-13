import type { Suspension } from "@fireside/api-client";
import { actDepthLabel } from "@fireside/domain";
import { Select } from "@fireside/ui";
import { Link, useSearchParams } from "react-router";
import { useDiagnostics, usePermissions } from "../entities/channel";
import { useStageModel } from "../entities/stage";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";
import { STORY_MODULES, comparePath } from "../shared/modules";
import "../widgets/stage/creative.css";

const OOC: Record<string, string> = { stuck: "卡住了", bored: "有些无聊", confused: "还没看懂", meta: "跳出戏外" };

function SuspensionList({ items, empty, verb, channelId, branchId }: { items: Suspension[]; empty: string; verb: string; channelId: string; branchId?: string }) {
  return items.length ? <ul className="creative-record-list">{items.map((item) => <li key={item.subject_id}><div className="section-heading"><strong>{item.label}</strong><span className="creative-badge">{item.suspended_for} 幕{verb}</span></div><p className="creative-muted">{actDepthLabel(item.introduced_depth)}写入{item.last_referenced_depth > item.introduced_depth ? `，最后在${actDepthLabel(item.last_referenced_depth)}提起` : ""}。</p>{item.introduced_act_id ? <Link to={`/channels/${channelId}?branch=${branchId ?? ""}&act=${item.introduced_act_id}`}>回到写入的那一幕</Link> : null}</li>)}</ul> : <p className="insight-empty">{empty}</p>;
}

export function InsightsPage() {
  const { channelId } = useChannelScope();
  const { branchId, timeline } = useStageModel();
  const [, setParams] = useSearchParams();
  const diag = useDiagnostics(channelId, branchId);
  const perms = usePermissions(channelId).data;
  if (!branchId) return <main className="creative-page insights-page"><header className="page-header"><h1>{STORY_MODULES.insights.label}</h1></header><QueryState q={timeline} loading="正在加载故事线…">{() => null}</QueryState></main>;
  return (
    <main className="creative-page insights-page">
      <header className="page-header"><div><h1>{STORY_MODULES.insights.label}</h1></div><Select value={branchId} options={(timeline.data?.branches ?? []).map((branch) => ({ value: branch.id, label: branch.name }))} onChange={(branch) => { setParams({ branch }); }} aria-label="诊断故事线" /></header>
      <QueryState q={diag} loading="正在加载诊断…">
        {(d) => (
          <>
            {d.note ? <p className="creative-note">{d.note}</p> : null}
            <section className="creative-section"><div className="section-heading"><div><h2>分歧衰减</h2><p className="creative-muted">每幕差异条数。</p></div></div>{d.decay.length ? <div className="decay-list">{d.decay.map((item) => <div className="decay-item" key={`${String(item.fork_act_id)}-${item.other_branch_id}`}><div className="section-heading"><strong>与「{timeline.data?.branches.find((branch) => branch.id === item.other_branch_id)?.name ?? "另一条故事线"}」对比</strong><Link to={comparePath(channelId, d.branch_id, item.other_branch_id)}>查看对比</Link></div><div className="decay-points">{item.per_depth_diff.map((point) => <div key={point.depth}><span>{actDepthLabel(point.depth)}</span><strong>{point.count}<small> 条差异</small></strong><i style={{ width: `${String(Math.max(3, point.count / Math.max(1, ...item.per_depth_diff.map((p) => p.count)) * 100))}%` }} /></div>)}</div></div>)}</div> : <div className="insight-empty"><p>暂无可对比的分岔。</p></div>}</section>
            <div className="creative-two-column"><section className="creative-section"><div className="section-heading"><h2>未回收的伏笔</h2><span className="creative-count">{d.suspensions.length}</span></div><p className="creative-muted">已写入但连续多幕未被引用的线索。</p><SuspensionList items={d.suspensions} empty="暂无未回收的伏笔。" verb="未再提起" channelId={channelId} branchId={branchId} /></section><section className="creative-section"><div className="section-heading"><h2>闲置设定</h2><span className="creative-count">{d.dead_facts.length}</span></div><p className="creative-muted">已生效但尚未产生后果的设定。</p><SuspensionList items={d.dead_facts} empty="暂无闲置设定。" verb="未有后果" channelId={channelId} branchId={branchId} />{d.dead_facts_excluded ? <p className="creative-muted">已排除 {d.dead_facts_excluded} 条无需产生后果的背景设定。</p> : null}</section></div>
            <section className={`conflict-insight creative-section${d.open_conflicts.count ? " has-conflicts" : ""}`}><div><h2>设定冲突</h2><p className="creative-muted">{d.open_conflicts.count ? `${String(d.open_conflicts.count)} 处冲突待处理，请在舞台的幕总结中处理。` : "暂无待处理的冲突。"}</p></div>{d.open_conflicts.count ? <Link to={`/channels/${channelId}?branch=${branchId}`}>回舞台处理</Link> : null}</section>
            {perms?.ooc_channel !== false ? <section className="creative-section"><div className="section-heading"><div><h2>桌外反馈</h2></div></div>{d.ooc_signals.length ? <div className="ooc-grid">{d.ooc_signals.map((signal) => <blockquote key={signal.event_id}><span className="creative-badge">{OOC[signal.tag] ?? "反馈"}</span><p>「{signal.quote}」</p></blockquote>)}</div> : <p className="creative-muted">暂无桌外反馈。</p>}</section> : null}
          </>
        )}
      </QueryState>
    </main>
  );
}
