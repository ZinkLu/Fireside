// glossary-exception: 档案里可覆盖"模型"（D-057），与全局设置页同一例外。
import type { AgentProfile, MonologueMode } from "@fireside/api-client";
import { AGENT_TOOLS_BY_ROLE, terms } from "@fireside/domain";
import { Button, Field, MultiCheck, Select, Tabs, TextArea, TextInput, Collapsible } from "@fireside/ui";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useAgentProfiles } from "../entities/agents";
import { useActLabel } from "../entities/channel";
import { useSeatNames } from "../entities/stage";
import { useAgentMutations, useInvokeAgent } from "../features/agentActions";
import { ModelInput } from "../features/ModelInput";
import { ConfirmButton } from "../shared/ui/ConfirmButton";
import { QueryState } from "../shared/ui/QueryState";
import { SectionNav } from "../shared/ui/SectionNav";
import { useChannelScope } from "../shared/view/channelScope";
import { ToolCallList, Monologues, TraceList } from "../widgets/agentTraces/AgentTraceViews";

const AGENT_TOOL_LABELS: Partial<Record<string, string>> = terms.agentTool;
const TOOLS_BY_ROLE: Partial<Record<string, readonly string[]>> = AGENT_TOOLS_BY_ROLE;
const toolLabel = (t: string) => AGENT_TOOL_LABELS[t] ?? t;
const MONOLOGUE_OPTIONS = (Object.keys(terms.monologueMode) as MonologueMode[]).map((m) => ({ value: m, label: terms.monologueMode[m] }));

function InvokeBox({ channelId, seatId }: { channelId: string; seatId: string }) {
  const invoke = useInvokeAgent(channelId);
  const r = invoke.data;
  const actLabel = useActLabel(r?.act_id);
  return (
    <div className="settings-section">
      <h3>试演</h3>
      <p className="muted">使用已保存的档案试演一回合，不写入稿纸，会产生调用花费。</p>
      <Button loading={invoke.isPending} onClick={() => { invoke.mutate({ seat_id: seatId }); }}>
        试演一回合
      </Button>{" "}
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
  const submit = () => {
    if (!valid) return;
    save.mutate({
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
    });
  };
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
      <Collapsible summary="工具、模型与演出细节">
        <div className="stack">
          <Field label={terms.agentModel} hint={`留空时${terms.followTemplate}；当前使用：${profile.effective_model ?? terms.modelDefaults}`}>
            <ModelInput value={model} onChange={setModel} placeholder={terms.followTemplate} />
          </Field>
          <Field label={terms.keyActModel} hint={`留空时${terms.followTemplate}`}>
            <ModelInput value={keyActModel} onChange={setKeyActModel} placeholder={terms.followTemplate} />
          </Field>
          {allowed.length ? (
            <Field group label="工具" hint={`不勾选时使用默认工具：${profile.effective_tools.map(toolLabel).join("、") || "无"}`}>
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
        </div>
      </Collapsible>
      <Collapsible summary={terms.effectiveSystemPrompt}>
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

export function AgentsPage() {
  const { channelId } = useChannelScope();
  const { seatName } = useSeatNames(channelId);
  const profiles = useAgentProfiles(channelId);
  const [searchParams, setSearchParams] = useSearchParams();
  const [tab, setTab] = useState<"profiles" | "traces">(searchParams.get("tab") === "traces" ? "traces" : "profiles");
  const [selected, setSelected] = useState("");
  const changeTab = (t: string) => {
    const next = t === "traces" ? "traces" : "profiles";
    setTab(next);
    setSearchParams(next === "traces" ? { tab: "traces" } : {}, { replace: true });
  };
  return <main className="page agents-page"><header className="page-header"><div><h1>角色配置</h1></div><Link to="/settings?section=agents">全局角色模板</Link></header><Tabs value={tab} onChange={changeTab} items={[{ key: "profiles", label: "角色档案" }, { key: "traces", label: "演出记录" }]}>{tab === "profiles" ? <QueryState q={profiles}>{(items) => {
    const active = items.find((p) => p.id === selected) ?? items.at(0);
    return active ? <div className="settings-layout"><SectionNav label="选择角色" value={active.id} onChange={setSelected} items={items.map((p) => ({ key: p.id, label: p.seat_id ? seatName(p.seat_id) : terms.agentRole[p.role], description: `${p.seat_id ? `${terms.agentRole[p.role]} · ` : ""}${p.persisted ? "已自定义" : "默认档案"}` }))} /><div className="settings-content"><ProfileForm key={`${active.id}:${String(active.version)}:${String(active.persisted)}`} channelId={channelId} profile={active} title={`${terms.agentRole[active.role]}${active.seat_id ? ` · ${seatName(active.seat_id)}` : ""}`} /></div></div> : <div className="empty-state"><h2>暂无角色档案</h2><Link to={`/channels/${channelId}/settings`}>管理角色席位</Link></div>;
  }}</QueryState> : <TraceList channelId={channelId} seatName={seatName} />}</Tabs></main>;
}
