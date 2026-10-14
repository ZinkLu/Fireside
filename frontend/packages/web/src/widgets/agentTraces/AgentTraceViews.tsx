// 调用记录视图（design/10-backend/20-agents.md §6）：上下文构建、思考过程、工具调用、消息往返。
// 从角色配置页提取共用；创作舞台的席位卡与悬浮球菜单都会打开同一套视图。
import type { AgentRole, AgentTrace, ToolCall, TraceContext } from "@fireside/api-client";
import { messageTimeline, terms, thinkingSegments } from "@fireside/domain";
import { Badge, Button, Collapsible, List, Select } from "@fireside/ui";
import { useState } from "react";
import { useAgentTrace, useAgentTraces } from "../../entities/agents";
import { useActLabel } from "../../entities/channel";
import { QueryState } from "../../shared/ui/QueryState";
import "./agentTraces.css";

const AGENT_TOOL_LABELS: Partial<Record<string, string>> = terms.agentTool;
const toolLabel = (t: string) => AGENT_TOOL_LABELS[t] ?? t;
const json = (v: unknown) => JSON.stringify(v, null, 2);

export function ToolCallList({ calls }: { calls: ToolCall[] }) {
  return (
    <List
      items={calls.map((t, i) => ({ ...t, i }))}
      itemKey={(t) => String(t.i)}
      empty="没有调用工具"
      render={(t) => (
        <>
          {toolLabel(t.name)}{t.ms ? ` · ${String(t.ms)}ms` : ""}
          {t.error ? ` · 出错：${t.error}` : ""}
          <Collapsible summary="调用参数"><pre>{json(t.args ?? {})}</pre></Collapsible>
          {t.result_preview ? <pre>{t.result_preview}</pre> : null}
        </>
      )}
    />
  );
}

export function Monologues({ items }: { items: string[] }) {
  return <List items={items.map((m, i) => ({ m, i }))} itemKey={(x) => String(x.i)} empty="本回合无内心独白" render={(x) => `（${terms.innerThought}）${x.m}`} />;
}

function ContextSections({ context }: { context: TraceContext }) {
  const stats = [
    context.retrieval ? `检索：${context.retrieval === "embedding" ? "语义" : "词法"}` : "",
    `缓存命中 ${String(context.cache_hits ?? 0)} / 未命中 ${String(context.cache_misses ?? 0)}`,
    context.llm_calls ? `上下文派生调用 ${String(context.llm_calls)} 次` : "",
    context.truncated?.length ? `预算降级：${context.truncated.join("、")}` : "",
    ...(context.notes ?? []),
  ].filter(Boolean);
  return (
    <div className="trace-context">
      {stats.length ? <p className="muted trace-context-stats">{stats.join(" · ")}</p> : null}
      <div className="stack">
        {context.sections.map((s, i) => (
          <Collapsible key={`${s.title}:${String(i)}`} summary={
            <span className="trace-context-heading">
              <strong>{s.title}</strong>
              {s.tokens ? <small>约 {String(s.tokens)} token</small> : null}
              {s.note ? <small className="muted">{s.note}</small> : null}
            </span>
          }>
            <pre className="trace-context-text">{s.text || "（空）"}</pre>
          </Collapsible>
        ))}
      </div>
    </div>
  );
}

function Thinking({ messages }: { messages?: AgentTrace["messages"] }) {
  const segments = thinkingSegments(messages);
  return segments.length ? (
    <div className="stack trace-thinking">
      {segments.map((s, i) => (
        <blockquote key={`${String(s.messageIndex)}:${String(i)}`} className="trace-thinking-block">
          <cite>思考 · 第 {String(s.messageIndex + 1)} 条应答</cite>
          <p>{s.content}</p>
        </blockquote>
      ))}
    </div>
  ) : (
    <p className="muted">这条记录里没有思考片段（{terms.modelDefaults}未返回，或已在配置里关闭保留）。</p>
  );
}

function MessageTimeline({ messages }: { messages?: AgentTrace["messages"] }) {
  const timeline = messageTimeline(messages);
  return (
    <ol className="trace-timeline">
      {timeline.map((m) => (
        <li key={String(m.index)} className={m.role === "response" ? "is-response" : "is-request"}>
          <span className="trace-timeline-role">{m.role === "response" ? "应答" : "请求"}</span>
          <div className="trace-timeline-parts">
            {m.parts.map((p, i) => (
              <p key={String(i)} data-kind={p.kind}>
                {p.kind === "tool-call" ? `🔧 ${p.text}` : p.kind === "tool-return" ? `↩ ${p.text}` : p.text}
              </p>
            ))}
          </div>
        </li>
      ))}
    </ol>
  );
}

export function TraceDetail({ id }: { id: string }) {
  const q = useAgentTrace(id);
  const actLabel = useActLabel(q.data?.act_id);
  return (
    <QueryState q={q}>
      {(t) => (
        <div>
          {t.error ? <p role="alert">出错：{t.error}</p> : null}
          <p title={[t.run_id, t.act_id].filter(Boolean).join(" · ") || undefined}>
            请求 {t.requests ?? 0} 次 · 输入 {t.tokens_in ?? 0} / 输出 {t.tokens_out ?? 0} token
            {t.profile_version !== null && t.profile_version !== undefined ? ` · 档案第 ${String(t.profile_version)} 版` : ""}
            {actLabel ? ` · ${actLabel}` : ""}
          </p>
          <h4>上下文构建</h4>
          {t.context ? <ContextSections context={t.context} /> : <p className="muted">这条记录没有保存上下文构建过程（旧版本数据，或该调用不经过角色上下文组装）。</p>}
          <h4>思考过程</h4>
          <Thinking messages={t.messages} />
          <h4>工具调用</h4>
          <ToolCallList calls={t.tool_calls} />
          <h4>{terms.eventKind.inner_monologue}</h4>
          <Monologues items={t.inner_monologues} />
          {t.messages ? (
            <>
              <h4>消息往返</h4>
              <MessageTimeline messages={t.messages} />
              <Collapsible summary={<>完整消息（{t.messages.length} 条）</>}><pre>{json(t.messages)}</pre></Collapsible>
            </>
          ) : null}
          <Collapsible summary="完整输出"><pre>{json(t.output ?? null)}</pre></Collapsible>
        </div>
      )}
    </QueryState>
  );
}

export interface TraceListFilters {
  seatId?: string;
  runId?: string;
  actId?: string;
}

export function TraceList({
  channelId,
  seatName,
  filters = {},
  heading = "调用记录",
}: { channelId: string; seatName: (id: string) => string; filters?: TraceListFilters; heading?: string }) {
  const [role, setRole] = useState<AgentRole | "">("");
  const [limit, setLimit] = useState(50);
  const q = useAgentTraces(channelId, { limit, seat_id: filters.seatId, run_id: filters.runId, act_id: filters.actId });
  const [open, setOpen] = useState<string | null>(null);
  return <section className="panel trace-list">
    <div className="section-heading"><h2>{heading}</h2><Button loading={q.isFetching} onClick={() => { void q.refetch(); }}>刷新记录</Button></div>
    <div className="toolbar"><Select aria-label="筛选创作角色" value={role} placeholder="所有角色" options={(Object.keys(terms.agentRole) as AgentRole[]).map((r) => ({ value: r, label: terms.agentRole[r] }))} onChange={(r) => { setRole(r); setLimit(50); setOpen(null); }} /></div>
    <QueryState q={q}>{(items) => {
      const visible = items.filter((t) => !role || t.role === role);
      return <>
        {visible.length ? <div className="stack">{visible.map((t) => <article key={t.id} className="review-item">
          <div className="section-heading"><div><strong>{t.seat_id ? seatName(t.seat_id) : terms.agentRole[t.role]}</strong><p className="muted">{new Date(t.started_at).toLocaleString("zh-CN")}{t.seat_id ? ` · ${terms.agentRole[t.role]}` : ""}{t.dry_run ? " · 试演" : ""}</p></div><div className="toolbar"><Badge>{{ ok: "已完成", failed: "未完成", cancelled: "已取消" }[t.outcome]}</Badge><Button aria-expanded={open === t.id} onClick={() => { setOpen(open === t.id ? null : t.id); }}>{open === t.id ? "收起过程" : "查看过程"}</Button></div></div>
          <small className="muted">工具调用 {t.tool_calls.length} 次 · 内心独白 {t.inner_monologues.length} 段</small>
          {open === t.id ? <TraceDetail id={t.id} /> : null}
        </article>)}</div> : <p className="muted">{role && items.length ? "已加载的记录中，没有该角色的调用。" : "暂无调用记录。"}</p>}
        {items.length >= limit && limit < 500 ? <Button onClick={() => { setLimit(Math.min(limit + 50, 500)); }}>查看更多记录</Button> : null}
      </>;
    }}</QueryState>
  </section>;
}
