// glossary-exception: 档案里可覆盖"模型"（D-057），与全局设置页同一例外。
import type { AgentProfile, AgentTraceSummary, MonologueMode, ToolCall } from "@fireside/api-client";
import { AGENT_TOOLS_BY_ROLE, terms } from "@fireside/domain";
import { Button, Field, List, MultiCheck, Select, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useAgentProfiles, useAgentTrace, useAgentTraces } from "../entities/agents";
import { useSeatNames } from "../entities/stage";
import { useAgentMutations, useInvokeAgent } from "../features/agentActions";
import { ModelInput } from "../shared/ui/ModelInput";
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
          {toolLabel(t.name)}（{t.name}）{t.ms ? ` · ${String(t.ms)}ms` : ""}
          {t.error ? ` · 出错：${t.error}` : ""}
          <pre>{json(t.args ?? {})}</pre>
          {t.result_preview ? <pre>{t.result_preview}</pre> : null}
        </>
      )}
    />
  );
}

function Monologues({ items }: { items: string[] }) {
  return <List items={items.map((m, i) => ({ m, i }))} itemKey={(x) => String(x.i)} empty="这回合没有想什么" render={(x) => `（${terms.innerThought}）${x.m}`} />;
}

function InvokeBox({ channelId, seatId }: { channelId: string; seatId: string }) {
  const invoke = useInvokeAgent(channelId);
  const r = invoke.data;
  return (
    <div>
      <Button loading={invoke.isPending} onClick={() => { invoke.mutate({ seat_id: seatId }); }}>
        {terms.tryInvoke}
      </Button>{" "}
      <small>只跑一回合看看，不写进稿纸</small>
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
  const [tools, setTools] = useState<string[]>(profile.tools.length ? profile.tools : profile.effective_tools);
  const [mode, setMode] = useState<MonologueMode>(profile.monologue.mode);
  const [maxChars, setMaxChars] = useState(String(profile.monologue.max_chars));
  const [maxToolCalls, setMaxToolCalls] = useState(String(profile.max_tool_calls));
  const [model, setModel] = useState(profile.model ?? "");
  const [keyActModel, setKeyActModel] = useState(profile.key_act_model ?? "");
  const isActor = profile.role === "actor";
  const allowed = TOOLS_BY_ROLE[profile.role] ?? [];
  const submit = () => { save.mutate({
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
    <section>
      <h3>
        {title}{"\u3000"}<small>{profile.persisted ? `已保存 · 第 ${String(profile.version)} 版` : "缺省档案"}</small>
      </h3>
      <Field label={terms.agentModel} hint={`留空 = ${terms.followTemplate}；现在实际用：${profile.effective_model ?? terms.modelDefaults}`}>
        <ModelInput value={model} onChange={setModel} placeholder={terms.followTemplate} />
      </Field>
      <Field label={terms.keyActModel} hint={`留空 = ${terms.followTemplate}`}>
        <ModelInput value={keyActModel} onChange={setKeyActModel} placeholder={terms.followTemplate} />
      </Field>
      <Field label="世界观" hint="这个实例看世界的方式，如「人都是为利而来」">
        <TextArea value={worldview} onChange={setWorldview} />
      </Field>
      <Field label="口吻">
        <TextArea value={style} onChange={setStyle} />
      </Field>
      <Field label="额外要求">
        <TextArea value={instructions} onChange={setInstructions} />
      </Field>
      {allowed.length ? (
        <Field label="工具" hint={`全不勾 = 按角色缺省；现在实际提供：${profile.effective_tools.map(toolLabel).join("、") || "无"}`}>
          <MultiCheck options={allowed.map((t) => ({ value: t, label: toolLabel(t) }))} value={tools} onChange={setTools} />
        </Field>
      ) : null}
      {isActor ? (
        <>
          <Field label="内心独白">
            <Select value={mode} options={MONOLOGUE_OPTIONS} onChange={setMode} />
          </Field>
          <Field label="独白最多字数" hint="40–2000">
            <TextInput type="number" min={40} max={2000} value={maxChars} onChange={setMaxChars} />
          </Field>
        </>
      ) : null}
      <Field label="每回合工具调用上限" hint="0–16">
        <TextInput type="number" min={0} max={16} value={maxToolCalls} onChange={setMaxToolCalls} />
      </Field>
      <details>
        <summary>{terms.effectiveSystemPrompt}（只读 · 基础指令 → 角色模板 → 本档案；按已保存的内容）</summary>
        <pre>{profile.effective_system_prompt || "（空）"}</pre>
      </details>
      <p>
        <Button loading={save.isPending} onClick={submit}>保存</Button>{" "}
        <Button
          loading={reset.isPending}
          disabledReason={profile.persisted ? undefined : "已经是缺省档案"}
          onClick={() => { reset.mutate(profile.id); }}
        >
          回到缺省
        </Button>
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
          <h4>输出</h4>
          <pre>{json(t.output ?? null)}</pre>
          {t.messages ? (
            <details>
              <summary>完整消息（{t.messages.length} 条）</summary>
              <pre>{json(t.messages)}</pre>
            </details>
          ) : null}
        </div>
      )}
    </QueryState>
  );
}

function TraceList({ channelId, seatName }: { channelId: string; seatName: (id: string) => string }) {
  const q = useAgentTraces(channelId, { limit: 50 });
  const [open, setOpen] = useState<string | null>(null);
  const label = (t: AgentTraceSummary) =>
    `${t.started_at.replace("T", " ").slice(0, 19)} · ${terms.agentRole[t.role]}${t.seat_id ? `（${seatName(t.seat_id)}）` : ""} · ${t.purpose} · ${
      t.outcome === "ok" ? "成功" : t.outcome === "failed" ? "失败" : "已取消"
    }${t.dry_run ? ` · ${terms.tryInvoke}` : ""} · 工具 ${String(t.tool_calls.length)} · 独白 ${String(t.inner_monologues.length)}`;
  return (
    <QueryState q={q}>
      {(items) => (
        <List
          items={items}
          itemKey={(t) => t.id}
          empty="还没有调用记录"
          render={(t) => (
            <>
              <Button aria-expanded={open === t.id} onClick={() => { setOpen(open === t.id ? null : t.id); }}>
                {open === t.id ? "收起" : "展开"}
              </Button>{" "}
              {label(t)}
              {open === t.id ? <TraceDetail id={t.id} /> : null}
            </>
          )}
        />
      )}
    </QueryState>
  );
}

export function AgentsPage() {
  const { channelId } = useChannelScope();
  const { seatName } = useSeatNames(channelId);
  const profiles = useAgentProfiles(channelId);
  const [tab, setTab] = useState<"profiles" | "traces">("profiles");
  return (
    <main>
      <h1>{terms.agents}</h1>
      <p>
        <Button disabled={tab === "profiles"} onClick={() => { setTab("profiles"); }}>档案</Button>{" "}
        <Button disabled={tab === "traces"} onClick={() => { setTab("traces"); }}>{terms.agentTrace}</Button>
      </p>
      {tab === "profiles" ? (
        <QueryState q={profiles}>
          {(items) =>
            items.length === 0 ? (
              <p>还没有档案</p>
            ) : (
              items.map((p) => (
                <ProfileForm
                  key={`${p.id}:${String(p.version)}:${String(p.persisted)}`}
                  channelId={channelId}
                  profile={p}
                  title={`${terms.agentRole[p.role]}${p.seat_id ? `\u3000${seatName(p.seat_id)}` : ""}`}
                />
              ))
            )
          }
        </QueryState>
      ) : (
        <TraceList channelId={channelId} seatName={seatName} />
      )}
    </main>
  );
}
