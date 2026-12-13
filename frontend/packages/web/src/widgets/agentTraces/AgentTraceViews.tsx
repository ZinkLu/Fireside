// glossary-exception: Recorded model diagnostics.
// Trace details include model messages, reasoning and tool invocations.
import type { AgentRole, AgentTrace, ToolCall } from "@fireside/api-client";
import { isJsonObject, isJsonValue, messageTimeline, terms, thinkingSegments, type JsonValue, type TraceMessage } from "@fireside/domain";
import { Tag, Button, Collapsible, List, Select } from "@fireside/ui";
import { useState } from "react";
import { useAgentTrace, useAgentTraces } from "@/entities/agents";
import { purposeLabel } from "@/shared/i18n/purposes";
import { QueryState } from "@/entities/queries";
import agentTracesStyles from "./agentTraces.module.css";

const json = (v: JsonValue) => JSON.stringify(v, null, 2);

/** Decode raw API trace messages (open records of unknown) into the domain TraceMessage contract. */
function traceMessages(messages: AgentTrace["messages"]): TraceMessage[] {
  return (messages ?? []).filter(isJsonObject);
}

export function ToolCallList({ calls }: { calls: ToolCall[] }) {
  return (
    <List
      items={calls.map((t, i) => ({ ...t, i }))}
      itemKey={(t) => String(t.i)}
      empty="没有调用工具"
      render={(t) => (
        <>
          {t.name}{t.ms ? ` · ${String(t.ms)}ms` : ""}
          {t.error ? ` · 出错：${t.error}` : ""}
          <Collapsible summary="调用参数"><pre>{json(isJsonValue(t.args) ? t.args : {})}</pre></Collapsible>
          {t.result_preview ? <pre>{t.result_preview}</pre> : null}
        </>
      )}
    />
  );
}

function Thinking({ messages }: { messages?: AgentTrace["messages"] }) {
  const segments = thinkingSegments(traceMessages(messages));

  return segments.length ? (
    <div className="stack trace-thinking">
      {segments.map((s, i) => (
        <blockquote key={`${String(s.messageIndex)}:${String(i)}`} className={agentTracesStyles["trace-thinking-block"]}>
          <cite>思考 · 第 {String(s.messageIndex + 1)} 条应答</cite>
          <p>{s.content}</p>
        </blockquote>
      ))}
    </div>
  ) : (
    <p className="muted">这条记录里没有思考片段（模型未返回，或已在 YAML 配置里关闭保留）。</p>
  );
}

function MessageTimeline({ messages }: { messages?: AgentTrace["messages"] }) {
  const timeline = messageTimeline(traceMessages(messages));

  return (
    <ol className={agentTracesStyles["trace-timeline"]}>
      {timeline.map((m) => (
        <li key={String(m.index)} className={m.role === "response" ? "is-response" : "is-request"}>
          <span className={agentTracesStyles["trace-timeline-role"]}>{m.role === "response" ? "应答" : "请求"}</span>
          <div className={agentTracesStyles["trace-timeline-parts"]}>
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

/** Display the engine and model recorded by the call. */
function TraceConfig({ trace }: { trace: AgentTrace }) {
  if (!trace.loop) return <p className="muted">运行引擎与型号：这条记录没有保存。</p>;

  return <p className="trace-config">运行引擎：{trace.loop} · 配置型号：{trace.requested_model ?? "由 YAML 角色或槽位选择"} · 实际型号：{trace.model ?? "未回报"}{trace.cost_unknown ? " · 费用无法按目录计价" : ""}</p>;
}

export function TraceDetail({ id }: { id: string }) {
  const q = useAgentTrace(id);

  return (
    <QueryState q={q}>
      {(t) => (
        <div>
          {t.error ? <p role="alert">出错：{t.error}</p> : null}
          <p>请求 {t.requests} 次 · 输入 {t.tokens_in} / 输出 {t.tokens_out} 词元</p>
          <TraceConfig trace={t} />
          <h4>思考过程</h4>
          <Thinking messages={t.messages} />
          <h4>工具调用</h4>
          <ToolCallList calls={t.tool_calls ?? []} />
          {t.messages ? (
            <>
              <h4>消息往返</h4>
              <MessageTimeline messages={t.messages} />
              <Collapsible summary={<>完整消息（{t.messages.length} 条）</>}><pre>{json(traceMessages(t.messages))}</pre></Collapsible>
            </>
          ) : null}
          <Collapsible summary="完整输出"><pre>{json(isJsonValue(t.output) ? t.output : null)}</pre></Collapsible>
        </div>
      )}
    </QueryState>
  );
}

export function TraceList({ gameId, seatName, seatId }: { gameId: string; seatName: (id: string) => string; seatId?: string }) {
  const [role, setRole] = useState<AgentRole | "">("");
  const [limit, setLimit] = useState(50);
  const q = useAgentTraces(gameId, seatId, limit);
  const [open, setOpen] = useState<string | null>(null);

  // SAFETY: Object.keys enumerates exactly the keys of the closed `terms.agentRole` literal, whose keys are the AgentRole enum members.
  return <div className={agentTracesStyles["trace-list"]}>
    <div className="toolbar"><Button loading={q.isFetching} onClick={() => { void q.refetch(); }}>刷新记录</Button><Select aria-label="筛选角色" value={role} placeholder="所有角色" options={(Object.keys(terms.agentRole) as AgentRole[]).map((r) => ({ value: r, label: terms.agentRole[r] }))} onChange={(r) => { setRole(r); setLimit(50); setOpen(null); }} /></div>
    <QueryState q={q}>{(items) => {
      const visible = items.filter((t) => !role || t.role === role);

      return <>
        {visible.length ? <div className="stack">{visible.map((t) => <article key={t.id} className="review-item">
          <div className="section-heading"><div><strong>{t.seat_id ? seatName(t.seat_id) : terms.agentRole[t.role]}</strong> <Tag tone="outline">{purposeLabel(t.purpose)}</Tag><p className="muted">{new Date(t.started_at).toLocaleString("zh-CN")}{t.seat_id ? ` · ${terms.agentRole[t.role]}` : ""}</p></div><div className="toolbar"><Tag>{{ ok: "已完成", failed: "未完成", cancelled: "已取消" }[t.outcome]}</Tag><Button aria-expanded={open === t.id} onClick={() => { setOpen(open === t.id ? null : t.id); }}>{open === t.id ? "收起过程" : "查看过程"}</Button></div></div>
          <small className="muted">工具调用 {t.tool_calls?.length ?? 0} 次</small>
          {open === t.id ? <TraceDetail id={t.id} /> : null}
        </article>)}</div> : <p className="muted">{role && items.length ? "已加载的记录中，没有该角色的调用。" : "这一局还没有记录下 AI 的调用过程。"}</p>}
        {items.length >= limit && limit < 500 ? <Button onClick={() => { setLimit(Math.min(limit + 50, 500)); }}>查看更多记录</Button> : null}
      </>;
    }}</QueryState>
  </div>;
}
