// glossary-exception: Agent 档案里可覆盖"模型"（D-057），与全局设置页同一例外。
import type { AgentProfile, MonologueMode } from "@fireside/api-client";
import { AGENT_TOOLS_BY_ROLE, terms } from "@fireside/domain";
import { Button, Collapsible, Field, MultiCheck, Select, TextArea, TextInput } from "@fireside/ui";
import { useMemo } from "react";
import { useActLabel } from "../entities/channel";
import { useAgentMutations, useInvokeAgent } from "../features/agentActions";
import { ModelInput } from "../features/ModelInput";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { ConfirmButton } from "../shared/ui/ConfirmButton";
import { SaveStatus } from "../shared/ui/SaveStatus";
import { useAutoSave } from "../shared/ui/useAutoSave";
import { ToolCallList, Monologues } from "./agentTraces/AgentTraceViews";

const AGENT_TOOL_LABELS: Partial<Record<string, string>> = terms.agentTool;
const TOOLS_BY_ROLE: Partial<Record<string, readonly string[]>> = AGENT_TOOLS_BY_ROLE;
const toolLabel = (t: string) => AGENT_TOOL_LABELS[t] ?? t;
const MONOLOGUE_OPTIONS = (Object.keys(terms.monologueMode) as MonologueMode[]).map((m) => ({ value: m, label: terms.monologueMode[m] }));

interface ProfileDraft {
  worldview: string;
  style: string;
  instructions: string;
  tools: string[];
  mode: MonologueMode;
  maxChars: string;
  maxToolCalls: string;
  model: string;
  keyActModel: string;
}

const toDraft = (p: AgentProfile): ProfileDraft => ({
  worldview: p.worldview,
  style: p.style,
  instructions: p.instructions,
  tools: p.tools,
  mode: p.monologue.mode,
  maxChars: String(p.monologue.max_chars),
  maxToolCalls: String(p.max_tool_calls),
  model: p.model ?? "",
  keyActModel: p.key_act_model ?? "",
});

const intIn = (v: string, lo: number, hi: number) => /^\d+$/.test(v.trim()) && Number(v) >= lo && Number(v) <= hi;
const errors = (d: ProfileDraft, isActor: boolean) => ({
  maxChars: !isActor || intIn(d.maxChars, 40, 2000) ? undefined : "请输入 40–2000 的整数。",
  maxToolCalls: intIn(d.maxToolCalls, 0, 16) ? undefined : "请输入 0–16 的整数。",
});

function InvokeBox({ channelId, seatId }: { channelId: string; seatId: string }) {
  const invoke = useInvokeAgent(channelId);
  const r = invoke.data;
  const actLabel = useActLabel(r?.act_id);
  return (
    <div className="settings-section">
      <h4>试演</h4>
      <p className="muted">用当前档案试演一回合，不写入稿纸，会产生调用花费。</p>
      <Button loading={invoke.isPending} onClick={() => { invoke.mutate({ seat_id: seatId }); }}>试演一回合</Button>
      {r ? (
        <div>
          <p title={r.act_id}>{actLabel ?? "当前草稿幕"} · 上下文约 {r.context_tokens} 字符</p>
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

/**
 * 一部剧本里某个 Agent 的档案：怎么演（世界观、口吻、额外要求）与模型、工具。
 * 改动自动保存；留空的项跟 Agent 模板走。
 */
export function AgentProfileForm({ channelId, profile, title, hint }: { channelId: string; profile: AgentProfile; title: string; hint?: string }) {
  const c = useClient();
  const { reset } = useAgentMutations(channelId);
  const isActor = profile.role === "actor";
  const source = useMemo(() => toDraft(profile), [profile]);
  const auto = useAutoSave(source, (d: ProfileDraft) => c.PUT<AgentProfile>(`/channels/${channelId}/agents`, {
    body: {
      role: profile.role,
      seat_id: profile.seat_id ?? null,
      worldview: d.worldview,
      style: d.style,
      instructions: d.instructions,
      tools: d.tools,
      monologue: isActor ? { mode: d.mode, max_chars: Number(d.maxChars) } : undefined,
      max_tool_calls: Number(d.maxToolCalls),
      model: d.model.trim(),
      key_act_model: d.keyActModel.trim(),
    },
  }), {
    invalidate: [qk.agents(channelId), ["agentTraces", channelId]],
    valid: (d) => Object.values(errors(d, isActor)).every((e) => !e),
  });
  const d = auto.value;
  const err = errors(d, isActor);
  const allowed = TOOLS_BY_ROLE[profile.role] ?? [];
  return (
    <section className="panel agent-profile" onBlur={auto.flush}>
      <div className="section-heading">
        <div><h3>{title}</h3>{hint ? <small className="muted">{hint}</small> : null}</div>
        <SaveStatus state={auto.state} />
      </div>
      <Field label="世界观" hint="角色的价值观和判断依据。">
        <TextArea value={d.worldview} onChange={(v) => { auto.edit({ ...d, worldview: v }); }} rows={3} placeholder="例如：重视规则，对陌生人保持警惕。" />
      </Field>
      <Field label="口吻">
        <TextArea value={d.style} onChange={(v) => { auto.edit({ ...d, style: v }); }} rows={3} placeholder="例如：简短、直接，少用比喻。" />
      </Field>
      <Field label="额外要求">
        <TextArea value={d.instructions} onChange={(v) => { auto.edit({ ...d, instructions: v }); }} rows={3} placeholder="写下需要始终遵循的行为边界或创作要求。" />
      </Field>
      <Collapsible summary="模型与工具">
        <div className="stack">
          <Field label={terms.agentModel} hint={`留空时${terms.followTemplate}；现在用：${profile.effective_model ?? terms.modelDefaults}`}>
            <ModelInput value={d.model} onChange={(v) => { auto.edit({ ...d, model: v }); }} placeholder={terms.followTemplate} />
          </Field>
          <Field label={terms.keyActModel} hint={`留空时${terms.followTemplate}`}>
            <ModelInput value={d.keyActModel} onChange={(v) => { auto.edit({ ...d, keyActModel: v }); }} placeholder={terms.followTemplate} />
          </Field>
          {allowed.length ? (
            <Field group label="工具" hint={`不勾选时用 Agent 模板的工具：${profile.effective_tools.map(toolLabel).join("、") || "无"}`}>
              <MultiCheck options={allowed.map((t) => ({ value: t, label: toolLabel(t) }))} value={d.tools} onChange={(tools) => { auto.commit({ ...d, tools }); }} />
            </Field>
          ) : null}
          {isActor ? (
            <div className="form-grid">
              <Field label="内心独白">
                <Select value={d.mode} options={MONOLOGUE_OPTIONS} onChange={(mode) => { auto.commit({ ...d, mode }); }} />
              </Field>
              <Field label="独白最多字数" hint="40–2000" error={err.maxChars}>
                <TextInput type="number" min={40} max={2000} value={d.maxChars} onChange={(v) => { auto.edit({ ...d, maxChars: v }); }} />
              </Field>
            </div>
          ) : null}
          <Field label="每回合工具调用上限" hint="0–16" error={err.maxToolCalls}>
            <TextInput type="number" min={0} max={16} value={d.maxToolCalls} onChange={(v) => { auto.edit({ ...d, maxToolCalls: v }); }} />
          </Field>
        </div>
      </Collapsible>
      <Collapsible summary={terms.effectiveSystemPrompt}>
        <p className="muted">只读，按基础指令、Agent 模板和本档案依次组成。</p>
        <pre>{profile.effective_system_prompt || "（空）"}</pre>
      </Collapsible>
      <div className="toolbar">
        <ConfirmButton
          loading={reset.isPending}
          disabledReason={profile.persisted ? undefined : "已经跟 Agent 模板一致"}
          confirmation="恢复成 Agent 模板的设置？本剧本对这个档案的调整会被清除。"
          onConfirm={() => { reset.mutate(profile.id); }}
        >
          恢复成模板设置
        </ConfirmButton>
      </div>
      {isActor && profile.seat_id ? <InvokeBox channelId={channelId} seatId={profile.seat_id} /> : null}
    </section>
  );
}
