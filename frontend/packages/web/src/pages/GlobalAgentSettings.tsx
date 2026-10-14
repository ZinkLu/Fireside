// glossary-exception: Agent 模板里选模型（06-glossary §7 例外 1 / D-057）。
import type { AgentLoopDto, AgentLoopName, AgentTemplateDto, AgentTemplateIn, HarnessSettings } from "@fireside/api-client";
import { AGENT_TOOLS_BY_ROLE, terms } from "@fireside/domain";
import { Badge, Banner, Button, Collapsible, Field, MultiCheck, RadioGroup, Select, TextArea, TextInput, Toggle } from "@fireside/ui";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { useAgentLoops, useAgentTemplates } from "../entities/agents";
import { useModelDefaults } from "../entities/settings";
import { useAgentTemplateMutations, useGlobalAgentLoop } from "../features/agentActions";
import { ModelInput } from "../features/ModelInput";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { ConfirmButton } from "../shared/ui/ConfirmButton";
import { QueryState } from "../shared/ui/QueryState";
import { SaveStatus } from "../shared/ui/SaveStatus";
import { useAutoSave } from "../shared/ui/useAutoSave";
import { GLOBAL_SETTINGS_SECTIONS, STORY_SETTINGS_SECTIONS, globalSettingsPath } from "../shared/modules";

const AGENT_TOOL_LABELS: Partial<Record<string, string>> = terms.agentTool;
const TOOLS_BY_ROLE: Partial<Record<string, readonly string[]>> = AGENT_TOOLS_BY_ROLE;
const toolLabel = (t: string) => AGENT_TOOL_LABELS[t] ?? t;
const BUILTIN: AgentLoopName = "pydantic_ai";

function engineBadge(loop: AgentLoopDto): { tone: "success" | "warning" | "muted"; text: string } {
  if (!loop.available) return { tone: "muted", text: "未安装" };
  if (loop.ready === true) return { tone: "success", text: "可用" };
  if (loop.ready === false) return { tone: "warning", text: loop.name === BUILTIN ? "需要 API 密钥" : "需要登录" };
  return { tone: "muted", text: "无法确认" };
}

// ---------------------------------------------------------------- 运行引擎：单选
function EnginesPanel() {
  const q = useAgentLoops();
  const select = useGlobalAgentLoop();
  const defaults = useModelDefaults().data;
  return <section className="panel">
    <div className="section-heading"><div><h2>运行引擎</h2><small className="muted">演出 Agent 与创作助手新会话的默认引擎。Agent 模板可单独指定；已有助手会话继续使用创建时的引擎。</small></div><Button loading={q.isFetching} onClick={() => { void q.refetch(); }}>重新检查</Button></div>
    <QueryState q={q}>{(loops) => {
      const current = loops.find((loop) => loop.active) ?? loops.find((loop) => loop.name === BUILTIN);
      return <>
        {current?.ready === false ? <Banner tone="warning">当前引擎 {current.title} 暂时不能运行：{current.detail}</Banner> : null}
        <RadioGroup aria-label="运行引擎" className="engine-choice" value={current?.name ?? ""}
          options={loops.map((loop) => {
            const badge = engineBadge(loop);
            return {
              value: loop.name,
              disabled: select.isPending || !loop.available || (loop.ready === false && !loop.active),
              label: <span className="engine-option"><span className="engine-option-title"><strong>{loop.title}</strong><Badge tone={badge.tone}>{badge.text}</Badge></span><small>{loop.description}</small><small className="muted">{loop.detail}</small></span>,
            };
          })}
          onChange={(name) => { if (name !== current?.name) select.mutate(name); }} />
        {current?.name === BUILTIN ? <p className="muted">内置引擎通过文本服务调用模型，当前使用 {(defaults?.effective.default ?? "") || "（没有可用的）"}。API 密钥在<Link to={globalSettingsPath("services")}>{GLOBAL_SETTINGS_SECTIONS.services.label}</Link>里配置，{terms.modelDefaults}在<Link to={globalSettingsPath("models")}>{GLOBAL_SETTINGS_SECTIONS.models.label}</Link>里调整。</p> : null}
      </>;
    }}</QueryState>
  </section>;
}

// ---------------------------------------------------------------- Agent 模板
type HarnessNumKey = "spill_over_chars" | "spill_preview_chars" | "compact_target_fraction" | "compact_keep_tool_pairs" | "compact_keep_messages";
const HARNESS_NUMS: { key: HarnessNumKey; label: string; hint: string; step?: string; on: "spill" | "compact"; ok: (n: number) => boolean }[] = [
  { key: "spill_over_chars", label: "工具结果单独保存的字符阈值", hint: "500–200000 个字符", on: "spill", ok: (n) => Number.isInteger(n) && n >= 500 && n <= 200000 },
  { key: "spill_preview_chars", label: "工具结果预览长度", hint: "100–20000 个字符", on: "spill", ok: (n) => Number.isInteger(n) && n >= 100 && n <= 20000 },
  { key: "compact_target_fraction", label: "压缩后的上下文占比", hint: "大于 0.1、小于 1，例如 0.5 表示一半。", step: "0.05", on: "compact", ok: (n) => n > 0.1 && n < 1 },
  { key: "compact_keep_tool_pairs", label: "保留最近的工具调用组数", hint: "0–50 组", on: "compact", ok: (n) => Number.isInteger(n) && n >= 0 && n <= 50 },
  { key: "compact_keep_messages", label: "摘要时保留原文的最近消息数", hint: "2–100 条", on: "compact", ok: (n) => Number.isInteger(n) && n >= 2 && n <= 100 },
];

interface TemplateDraft {
  loop: AgentLoopName | "";
  model: string;
  keyActModel: string;
  systemPrompt: string;
  tools: string[];
  skills: boolean;
  skillNames: string[] | null;
  spill: boolean;
  compact: boolean;
  nums: Record<HarnessNumKey, string>;
}

const templateDraft = (t: AgentTemplateDto): TemplateDraft => ({
  loop: t.loop ?? "",
  model: t.model ?? "",
  keyActModel: t.key_act_model ?? "",
  systemPrompt: t.system_prompt,
  tools: t.tools,
  skills: t.harness.skills,
  skillNames: t.harness.skill_names ?? null,
  spill: t.harness.spill,
  compact: t.harness.compact,
  nums: Object.fromEntries(HARNESS_NUMS.map(({ key }) => [key, String(t.harness[key])])) as Record<HarnessNumKey, string>,
});

const numError = (d: TemplateDraft, key: HarnessNumKey) => {
  const spec = HARNESS_NUMS.find((x) => x.key === key);
  const raw = d.nums[key].trim();
  return spec && raw && spec.ok(Number(raw)) ? undefined : `请填写 ${spec?.hint ?? "有效数值"}。`;
};
const templateValid = (d: TemplateDraft) => HARNESS_NUMS.every(({ key }) => !numError(d, key));

const templateBody = (d: TemplateDraft): AgentTemplateIn => ({
  loop: d.loop,
  model: d.model.trim(),
  key_act_model: d.keyActModel.trim(),
  system_prompt: d.systemPrompt,
  tools: d.tools,
  harness: {
    skills: d.skills,
    skill_names: d.skillNames,
    spill: d.spill,
    compact: d.compact,
    ...Object.fromEntries(HARNESS_NUMS.map(({ key }) => [key, Number(d.nums[key])])) as Pick<HarnessSettings, HarnessNumKey>,
  },
});

function TemplateEditor({ t, loops }: { t: AgentTemplateDto; loops: AgentLoopDto[] }) {
  const c = useClient();
  const { reset } = useAgentTemplateMutations(t.role);
  const defaults = useModelDefaults().data;
  const source = useMemo(() => templateDraft(t), [t]);
  const auto = useAutoSave(source, (d: TemplateDraft) => c.PUT<AgentTemplateDto>(`/agent-templates/${t.role}`, { body: templateBody(d) }), {
    invalidate: [qk.agentTemplates(), ["agents"]],
    valid: templateValid,
  });
  const d = auto.value;
  const allowed = TOOLS_BY_ROLE[t.role] ?? [];
  const isAssistant = t.role === "authoring_assistant";
  const globalLoop = loops.find((item) => item.active) ?? loops.find((item) => item.name === BUILTIN);
  const engine = (d.loop ? loops.find((item) => item.name === d.loop) : undefined) ?? globalLoop;
  const onBuiltin = engine?.name === BUILTIN;
  const modelHint = onBuiltin ? `留空时用${terms.modelDefaults}：${(defaults?.effective.default ?? "") || "（没有可用的）"}` : `留空时由 ${engine?.title ?? "所选引擎"} 选择默认模型${engine?.model_format ? `；指定时写成 ${engine.model_format}` : ""}`;
  const flags = { spill: d.spill, compact: d.compact };
  return <section className="panel" onBlur={auto.flush}>
    <div className="section-heading"><div><h3>{terms.agentRole[t.role]}</h3><small className="muted">{terms.agentRoleHint[t.role]}</small></div><SaveStatus state={auto.state} /></div>
    <Field label="运行引擎" hint={d.loop ? engine?.description : `跟随全局：${globalLoop?.title ?? "内置引擎"}`}>
      <Select<AgentLoopName> value={d.loop} placeholder="跟随全局配置" options={loops.map((item) => ({ value: item.name, label: `${item.title}${!item.available ? " · 未安装" : item.ready === false ? " · 未就绪" : ""}`, disabled: !item.available }))} onChange={(loop) => { auto.commit({ ...d, loop }); }} />
    </Field>
    {isAssistant ? <p className="muted">用于新会话。助手可查世界设定、读取剧本、提出档案修改；采纳后才写入。每段会话固定引擎，切换引擎请新建会话。</p> : null}
    <div className="form-grid">
      <Field label={terms.agentModel} hint={modelHint}><ModelInput value={d.model} onChange={(model) => { auto.edit({ ...d, model }); }} placeholder={terms.modelDefaults} /></Field>
      {!isAssistant ? <Field label={terms.keyActModel} hint={`留空时与「${terms.agentModel}」相同。`}><ModelInput value={d.keyActModel} onChange={(keyActModel) => { auto.edit({ ...d, keyActModel }); }} placeholder={`同「${terms.agentModel}」`} /></Field> : null}
    </div>
    <Field label={terms.systemPrompt} hint="依次合并基础指令、本模板和剧本里的 Agent 档案。">
      <TextArea value={d.systemPrompt} onChange={(systemPrompt) => { auto.edit({ ...d, systemPrompt }); }} rows={6} maxLength={8000} placeholder="为这个 Agent 写下共同遵循的创作要求。" />
    </Field>
    {allowed.length ? <Field group label="默认工具" hint={`不勾选时使用内置工具：${t.effective_tools.map(toolLabel).join("、") || "无"}`}>
      <MultiCheck options={allowed.map((x) => ({ value: x, label: toolLabel(x) }))} value={d.tools} onChange={(tools) => { auto.commit({ ...d, tools }); }} />
    </Field> : null}
    {onBuiltin ? <Collapsible summary="上下文处理（内置引擎）">
      <div className="stack">
        <Toggle checked={d.skills} onChange={(skills) => { auto.commit({ ...d, skills }); }} label={terms.harness.skills} description="先加载名称与说明，使用时再读取完整内容。" />
        {d.skills && t.skills_available.length ? <div>
          <Toggle checked={d.skillNames === null} onChange={(all) => { auto.commit({ ...d, skillNames: all ? null : t.skills_available.map((x) => x.name) }); }} label="允许使用全部技能" />
          {d.skillNames !== null ? <MultiCheck options={t.skills_available.map((x) => ({ value: x.name, label: `${x.name}（${x.description}${x.source === "builtin" ? "" : ` · ${x.source}`}）` }))} value={d.skillNames} onChange={(skillNames) => { auto.commit({ ...d, skillNames }); }} /> : null}
        </div> : null}
        <Toggle checked={d.spill} onChange={(spill) => { auto.commit({ ...d, spill }); }} label={terms.harness.spill} description="完整工具结果单独保存，上下文保留预览，可按需读取。" />
        <Toggle checked={d.compact} onChange={(compact) => { auto.commit({ ...d, compact }); }} label={terms.harness.compact} description="先移除较早的工具结果；仍超过限制时生成摘要。" />
        <div className="form-grid">{HARNESS_NUMS.filter((x) => flags[x.on]).map((x) => <Field key={x.key} label={x.label} hint={x.hint} error={numError(d, x.key)}>
          <TextInput type="number" step={x.step} value={d.nums[x.key]} onChange={(v) => { auto.edit({ ...d, nums: { ...d.nums, [x.key]: v } }); }} />
        </Field>)}</div>
      </div>
    </Collapsible> : <p className="muted">上下文处理只在内置引擎下生效；这个 Agent 现在由 {engine?.title ?? "所选引擎"} 运行。</p>}
    <div className="toolbar">
      <ConfirmButton loading={reset.isPending} disabledReason={t.updated_at ? undefined : "已经是默认模板"} confirmation="恢复默认模板？这会影响所有沿用该模板的剧本 Agent 档案。" onConfirm={() => { reset.mutate(); }}>恢复默认模板</ConfirmButton>
    </div>
  </section>;
}

function TemplatesPanel() {
  const q = useAgentTemplates();
  const loops = useAgentLoops();
  const [role, setRole] = useState("");
  return <div className="stack">
    <div><h2>{terms.agentTemplates}</h2><p className="muted">每个 Agent 的全局设置，对所有剧本生效；单部剧本可以在剧本设置的「{STORY_SETTINGS_SECTIONS.cast.label}」里另行调整。</p></div>
    <QueryState q={q}>{(templates) => {
      const active = templates.find((t) => t.role === role) ?? templates.at(0);
      return active ? <>
        <div className="toolbar" role="group" aria-label="选择 Agent">{templates.map((template) => <Button key={template.role} className={template.role === active.role ? "button-primary" : undefined} aria-pressed={template.role === active.role} onClick={() => { setRole(template.role); }}>{terms.agentRole[template.role]}</Button>)}</div>
        <QueryState q={loops}>{(available) => <TemplateEditor key={active.role} t={active} loops={available} />}</QueryState>
      </> : <div className="empty-state">暂时没有可配置的 Agent 模板。</div>;
    }}</QueryState>
  </div>;
}

export function AgentsSection() {
  return <div className="stack"><EnginesPanel /><TemplatesPanel /></div>;
}
