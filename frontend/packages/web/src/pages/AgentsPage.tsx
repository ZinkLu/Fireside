// glossary-exception: 档案里可覆盖"模型"（D-057），与全局设置页同一例外。
import type { AgentProfile, AgentRole, MonologueMode, ToolCall } from "@fireside/api-client";
import { AGENT_TOOLS_BY_ROLE, terms } from "@fireside/domain";
import { Badge, Button, Field, List, MultiCheck, Select, Tabs, TextArea, TextInput, Collapsible } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { useAgentProfiles, useAgentTrace, useAgentTraces } from "../entities/agents";
import { useSeatNames } from "../entities/stage";
import { useAgentMutations, useInvokeAgent } from "../features/agentActions";
import { ModelInput } from "../shared/ui/ModelInput";
import { ConfirmButton } from "../shared/ui/ConfirmButton";
import { QueryState } from "../shared/ui/QueryState";
import { useChannelScope } from "../shared/view/channelScope";

const AGENT_TOOL_LABELS: Partial<Record<string, string>> = terms.agentTool;
const TOOLS_BY_ROLE: Partial<Record<string, readonly string[]>> = AGENT_TOOLS_BY_ROLE;
const toolLabel = (t: string) => AGENT_TOOL_LABELS[t] ?? t;
const MONOLOGUE_OPTIONS = (Object.keys(terms.monologueMode) as MonologueMode[]).map((m) => ({ value: m, label: terms.monologueMode[m] }));
const json = (v: unknown) => JSON.stringify(v, null, 2);

function ToolCallList({ calls }: { calls: ToolCall[] }) {
  return (
    <List
      items={calls.map((t, i) => ({ ...t, i }))}
      itemKey={(t) => String(t.i)}
      empty="没有调用工具"
      render={(t) => (
        <>
          {toolLabel(t.name)}{toolLabel(t.name) !== t.name ? `（${t.name}）` : ""}{t.ms ? ` · ${String(t.ms)}ms` : ""}
          {t.error ? ` · 出错：${t.error}` : ""}
          <Collapsible  summary={<>调用参数</>}><pre>{json(t.args ?? {})}</pre></Collapsible>
          {t.result_preview ? <pre>{t.result_preview}</pre> : null}
        </>
      )}
    />
  );
}

function Monologues({ items }: { items: string[] }) {
  return <List items={items.map((m, i) => ({ m, i }))} itemKey={(x) => String(x.i)} empty="本回合无内心独白" render={(x) => `（${terms.innerThought}）${x.m}`} />;
}

function InvokeBox({ channelId, seatId }: { channelId: string; seatId: string }) {
  const invoke = useInvokeAgent(channelId);
  const r = invoke.data;
  return (
    <div className="settings-section">
      <h3>试演</h3>
      <p className="muted">使用已保存的档案试演一回合，不写入稿纸，会产生调用花费。</p>
      <Button loading={invoke.isPending} onClick={() => { invoke.mutate({ seat_id: seatId }); }}>
        试演一回合
      </Button>{" "}
      {r ? (
        <div>
          <p>幕 {r.act_id} · 上下文约 {r.context_tokens} token</p>
          <h4>{terms.eventKind.inner_monologue}</h4>
          <Monologues items={r.inner_monologues} />
          <h4>{terms.eventKind.speech}</h4>
          <p>{(r.output.speech ?? "") || "（无）"}</p>
          <h4>{terms.eventKind.action}</h4>
          <p>{(r.output.action ?? "") || "（无）"}</p>
          <h4>工具调用</h4>
          <ToolCallList calls={r.trace.tool_calls} />
        </div>
      ) : null}
    </div>
  );
}

function ProfileForm({ channelId, profile, title }: { channelId: string; profile: AgentProfile; title: string }) {
  const { save, reset } = useAgentMutations(channelId);
  const [worldview, setWorldview] = useState(profile.worldview);
  const [style, setStyle] = useState(profile.style);
  const [instructions, setInstructions] = useState(profile.instructions);
  const [tools, setTools] = useState<string[]>(profile.tools);
  const [mode, setMode] = useState<MonologueMode>(profile.monologue.mode);
  const [maxChars, setMaxChars] = useState(String(profile.monologue.max_chars));
  const [maxToolCalls, setMaxToolCalls] = useState(String(profile.max_tool_calls));
  const [model, setModel] = useState(profile.model ?? "");
  const [keyActModel, setKeyActModel] = useState(profile.key_act_model ?? "");
  const isActor = profile.role === "actor";
  const allowed = TOOLS_BY_ROLE[profile.role] ?? [];
  const validToolCalls = maxToolCalls.trim() !== "" && Number.isInteger(Number(maxToolCalls)) && Number(maxToolCalls) >= 0 && Number(maxToolCalls) <= 16;
  const validChars = !isActor || maxChars.trim() !== "" && Number.isInteger(Number(maxChars)) && Number(maxChars) >= 40 && Number(maxChars) <= 2000;
  const valid = validToolCalls && validChars;
  const submit = () => { if (!valid) return; save.mutate({
      role: profile.role,
      seat_id: profile.seat_id ?? null,
      worldview,
      style,
      instructions,
      tools,
      monologue: isActor ? { mode, max_chars: Number(maxChars) || 240 } : undefined,
      max_tool_calls: Number(maxToolCalls),
      model: model.trim(),
      key_act_model: keyActModel.trim(),
    }); };
  return (
    <section className="panel">
      <div className="section-heading"><h2>{title}</h2><small className="muted">{profile.persisted ? `已保存 · 第 ${String(profile.version)} 版` : "默认档案"}</small></div>
      <Field label="世界观" hint="角色的价值观和判断依据。">
        <TextArea value={worldview} onChange={setWorldview} rows={3} placeholder="例如：重视规则，对陌生人保持警惕。" />
      </Field>
      <Field label="口吻">
        <TextArea value={style} onChange={setStyle} rows={3} placeholder="例如：简短、直接，少用比喻。" />
      </Field>
      <Field label="额外要求">
        <TextArea value={instructions} onChange={setInstructions} rows={3} placeholder="写下需要始终遵循的行为边界或创作要求。" />
      </Field>
      <Collapsible  summary={<>工具、模型与演出细节</>}><div className="stack">
      <Field label={terms.agentModel} hint={`留空时${terms.followTemplate}；当前使用：${profile.effective_model ?? terms.modelDefaults}`}>
        <ModelInput value={model} onChange={setModel} placeholder={terms.followTemplate} />
      </Field>
      <Field label={terms.keyActModel} hint={`留空时${terms.followTemplate}`}>
        <ModelInput value={keyActModel} onChange={setKeyActModel} placeholder={terms.followTemplate} />
      </Field>
      {allowed.length ? (
        <Field label="工具" hint={`不勾选时使用默认工具：${profile.effective_tools.map(toolLabel).join("、") || "无"}`}>
          <MultiCheck options={allowed.map((t) => ({ value: t, label: toolLabel(t) }))} value={tools} onChange={setTools} />
        </Field>
      ) : null}
      {isActor ? (
        <>
          <Field label="内心独白">
            <Select value={mode} options={MONOLOGUE_OPTIONS} onChange={setMode} />
          </Field>
          <Field label="独白最多字数" hint="40–2000" error={!validChars ? "请输入 40–2000 的整数。" : undefined}>
            <TextInput type="number" min={40} max={2000} value={maxChars} onChange={setMaxChars} />
          </Field>
        </>
      ) : null}
      <Field label="每回合工具调用上限" hint="0–16" error={!validToolCalls ? "请输入 0–16 的整数。" : undefined}>
        <TextInput type="number" min={0} max={16} value={maxToolCalls} onChange={setMaxToolCalls} />
      </Field>
      </div></Collapsible>
      <Collapsible summary={<>{terms.effectiveSystemPrompt}</>}>
        <p className="muted">只读，按已保存的基础指令、角色模板和本档案依次组成。</p>

        <pre>{profile.effective_system_prompt || "（空）"}</pre>
      </Collapsible>
      <p>
        <Button className="button-primary" disabled={!valid} loading={save.isPending} onClick={submit}>保存角色档案</Button>{" "}
        <ConfirmButton
          loading={reset.isPending}
          disabledReason={profile.persisted ? undefined : "已经是默认档案"}
          confirmation="恢复默认档案？当前保存的个性设置将被移除。"
          onConfirm={() => { reset.mutate(profile.id); }}
        >
          恢复默认
        </ConfirmButton>
      </p>
      {isActor && profile.seat_id ? <InvokeBox channelId={channelId} seatId={profile.seat_id} /> : null}
    </section>
  );
}

function TraceDetail({ id }: { id: string }) {
  const q = useAgentTrace(id);
  return (
    <QueryState q={q}>
      {(t) => (
        <div>
          {t.error ? <p role="alert">出错：{t.error}</p> : null}
          <p>
            请求 {t.requests ?? 0} 次 · 输入 {t.tokens_in ?? 0} / 输出 {t.tokens_out ?? 0} token
            {t.profile_version !== null && t.profile_version !== undefined ? ` · 档案第 ${String(t.profile_version)} 版` : ""}
            {t.run_id ? ` · run ${t.run_id}` : ""}
            {t.act_id ? ` · 幕 ${t.act_id}` : ""}
          </p>
          <h4>工具调用</h4>
          <ToolCallList calls={t.tool_calls} />
          <h4>{terms.eventKind.inner_monologue}</h4>
          <Monologues items={t.inner_monologues} />
          <Collapsible  summary={<>完整输出</>}><pre>{json(t.output ?? null)}</pre></Collapsible>
          {t.messages ? (
            <Collapsible  summary={<>完整消息（{t.messages.length} 条）</>}>

              <pre>{json(t.messages)}</pre>
            </Collapsible>
          ) : null}
        </div>
      )}
    </QueryState>
  );
}

function TraceList({ channelId, seatName }: { channelId: string; seatName: (id: string) => string }) {
  const [role, setRole] = useState<AgentRole | "">("");
  const [limit, setLimit] = useState(50);
  const q = useAgentTraces(channelId, { limit });
  const [open, setOpen] = useState<string | null>(null);
  return <section className="panel">
    <div className="section-heading"><h2>演出记录</h2><Button loading={q.isFetching} onClick={() => { void q.refetch(); }}>刷新记录</Button></div>
    <div className="toolbar"><Select aria-label="筛选创作角色" value={role} placeholder="所有角色" options={(Object.keys(terms.agentRole) as AgentRole[]).map((r) => ({ value: r, label: terms.agentRole[r] }))} onChange={(r) => { setRole(r); setLimit(50); setOpen(null); }} /></div>
    <QueryState q={q}>{(items) => {
      const visible = items.filter((t) => !role || t.role === role);
      return <>
        {visible.length ? <div className="stack">{visible.map((t) => <article key={t.id} className="review-item">
          <div className="section-heading"><div><strong>{t.seat_id ? seatName(t.seat_id) : terms.agentRole[t.role]}</strong><p className="muted">{new Date(t.started_at).toLocaleString("zh-CN")}{t.seat_id ? ` · ${terms.agentRole[t.role]}` : ""}{t.dry_run ? " · 试演" : ""}</p></div><div className="toolbar"><Badge>{{ ok: "已完成", failed: "未完成", cancelled: "已取消" }[t.outcome]}</Badge><Button aria-expanded={open === t.id} onClick={() => { setOpen(open === t.id ? null : t.id); }}>{open === t.id ? "收起过程" : "查看过程"}</Button></div></div>
          <small className="muted">工具调用 {t.tool_calls.length} 次 · 内心独白 {t.inner_monologues.length} 段</small>
          {open === t.id ? <TraceDetail id={t.id} /> : null}
        </article>)}</div> : <p className="muted">{role && items.length ? "已加载的记录中，没有该角色的演出。" : "暂无演出记录。"}</p>}
        {items.length >= limit && limit < 500 ? <Button onClick={() => { setLimit(Math.min(limit + 50, 500)); }}>查看更多记录</Button> : null}
      </>;
    }}</QueryState>
  </section>;
}

export function AgentsPage() {
  const { channelId } = useChannelScope();
  const { seatName } = useSeatNames(channelId);
  const profiles = useAgentProfiles(channelId);
  const [tab, setTab] = useState<"profiles" | "traces">("profiles");
  const [selected, setSelected] = useState("");
  return <main className="page agents-page"><header className="page-header"><div><h1>角色配置</h1></div><Link to="/settings?section=agents">全局角色模板</Link></header><Tabs value={tab} onChange={setTab} items={[{ key: "profiles", label: "角色档案" }, { key: "traces", label: "演出记录" }]}>{tab === "profiles" ? <QueryState q={profiles}>{(items) => {
    const active = items.find((p) => p.id === selected) ?? items.at(0);
    return active ? <div className="settings-layout"><aside className="settings-nav" aria-label="选择角色">{items.map((p) => <Button key={p.id} type="button" aria-pressed={active.id === p.id} onClick={() => { setSelected(p.id); }}><strong>{p.seat_id ? seatName(p.seat_id) : terms.agentRole[p.role]}</strong><small>{p.seat_id ? `${terms.agentRole[p.role]} · ` : ""}{p.persisted ? "已自定义" : "默认档案"}</small></Button>)}</aside><div className="settings-content"><ProfileForm key={`${active.id}:${String(active.version)}:${String(active.persisted)}`} channelId={channelId} profile={active} title={`${terms.agentRole[active.role]}${active.seat_id ? ` · ${seatName(active.seat_id)}` : ""}`} /></div></div> : <div className="empty-state"><h2>暂无角色档案</h2><Link to={`/channels/${channelId}/settings`}>管理角色席位</Link></div>;
  }}</QueryState> : <TraceList channelId={channelId} seatName={seatName} />}</Tabs></main>;
}
