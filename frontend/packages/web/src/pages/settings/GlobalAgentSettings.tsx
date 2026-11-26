// glossary-exception: Agent templates include a model selector.
import type { AgentLoop, AgentLoopName, AgentTemplate, AgentTemplateInput, HarnessSettings } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Tag, Banner, Button, Collapsible, Field, MotionReveal, RadioGroup, Segmented, Select, TextArea, TextInput, Toggle } from "@fireside/ui";
import { useMemo, useState } from "react";
import { useAgentLoops, useAgentTemplates } from "../../entities/agents";
import { useModelDefaults } from "../../entities/settings/settings";
import { useAgentTemplateMutations, useGlobalAgentLoop } from "../../features/agentActions";
import { ModelInput } from "../../features/ModelInput";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { ConfirmButton } from "../../shared/ui/ConfirmButton";
import { EmptyState } from "../../shared/ui/EmptyState";
import { QueryState } from "../../shared/ui/QueryState";
import { SaveStatus } from "../../shared/ui/SaveStatus";
import { useAutoSave } from "../../shared/ui/useAutoSave";

const BUILTIN: AgentLoopName = "pydantic_ai";
const isBuiltin = (name: string | undefined): boolean => name === BUILTIN;

/** Availability badge shown next to an engine choice. */
interface EngineBadge {
  tone: "success" | "warning" | "muted";
  text: string;
}

function engineBadge(loop: AgentLoop): EngineBadge {
  if (!loop.available) return { tone: "muted", text: "未安装" };

  if (loop.ready === true) return { tone: "success", text: "可用" };

  if (loop.ready === false) return { tone: "warning", text: isBuiltin(loop.name) ? "需要 API 密钥" : "需要登录" };

  return { tone: "muted", text: "无法确认" };
}

// Engine selection
function EnginesPanel() {
  const q = useAgentLoops();
  const select = useGlobalAgentLoop();

  return <section className="panel">
    <div className="section-heading"><div><h2>运行引擎</h2></div><Button loading={q.isFetching} onClick={() => { void q.refetch(); }}>重新检查</Button></div>
    <QueryState q={q}>{(loops) => {
      const current = loops.find((loop) => loop.active) ?? loops.find((loop) => isBuiltin(loop.name));

      return <>
        {current?.ready === false ? <Banner tone="warning">当前引擎 {current.title} 暂时不能运行：{current.detail}</Banner> : null}
        <RadioGroup aria-label="运行引擎" className="engine-choice" value={current?.name ?? ""}
          options={loops.map((loop) => {
            const badge = engineBadge(loop);

            return {
              value: loop.name,
              disabled: select.isPending || !loop.available || (loop.ready === false && !loop.active),
              label: <span className="engine-option"><span className="engine-option-title"><strong>{loop.title}</strong><Tag tone={badge.tone}>{badge.text}</Tag></span>{loop.detail ? <small className="muted">{loop.detail}</small> : null}</span>,
            };
          })}
          onChange={(name) => { if (name !== current?.name) select.mutate(name); }} />
      </>;
    }}</QueryState>
  </section>;
}

// Agent templates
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
  systemPrompt: string;
  spill: boolean;
  compact: boolean;
  nums: Record<HarnessNumKey, string>;
}

// SAFETY: Object.fromEntries is fed exactly the HARNESS_NUMS keys with String() values, so the record covers every HarnessNumKey.
const templateDraft = (t: AgentTemplate): TemplateDraft => ({
  loop: t.loop ?? "",
  model: t.model ?? "",
  systemPrompt: t.system_prompt,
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

// SAFETY: Object.fromEntries is fed exactly the HARNESS_NUMS keys with Number() values, matching Pick<HarnessSettings, HarnessNumKey>'s numeric fields.
const templateBody = (d: TemplateDraft): AgentTemplateInput => ({
  loop: d.loop,
  model: d.model.trim(),
  system_prompt: d.systemPrompt,
  harness: {
    spill: d.spill,
    compact: d.compact,
    ...Object.fromEntries(HARNESS_NUMS.map(({ key }) => [key, Number(d.nums[key])])) as Pick<HarnessSettings, HarnessNumKey>,
  },
});

function TemplateEditor({ t, loops }: { t: AgentTemplate; loops: AgentLoop[] }) {
  const c = useClient();
  const { reset } = useAgentTemplateMutations(t.role);
  const defaults = useModelDefaults().data;
  const source = useMemo(() => templateDraft(t), [t]);

  const auto = useAutoSave(source, (d: TemplateDraft) => c.PUT<AgentTemplate>(`/agent-templates/${t.role}`, { body: templateBody(d) }), {
    invalidate: [qk.agentTemplates()],
    valid: templateValid,
  });

  const d = auto.value;
  const globalLoop = loops.find((item) => item.active) ?? loops.find((item) => isBuiltin(item.name));
  const engine = (d.loop ? loops.find((item) => item.name === d.loop) : undefined) ?? globalLoop;
  const onBuiltin = isBuiltin(engine?.name);
  const modelHint = `默认：${(defaults?.forced ?? defaults?.effective.default ?? "") || "无"}`;
  const flags = { spill: d.spill, compact: d.compact };

  return <section className="panel" onBlur={auto.flush}>
    <div className="section-heading"><div><h3>{terms.agentRole[t.role]}</h3></div><SaveStatus state={auto.state} /></div>
    <Field label="运行引擎" hint={d.loop ? undefined : `跟随全局：${globalLoop?.title ?? "内置引擎"}`}>
      <Select<AgentLoopName> value={d.loop} placeholder="跟随全局配置" options={loops.map((item) => ({ value: item.name, label: `${item.title}${!item.available ? " · 未安装" : item.ready === false ? " · 未就绪" : ""}`, disabled: !item.available }))} onChange={(loop) => { auto.commit({ ...d, loop }); }} />
    </Field>
    <Field label={terms.agentModel} hint={modelHint}><ModelInput value={d.model} onChange={(model) => { auto.edit({ ...d, model }); }} placeholder={terms.modelDefaults} /></Field>
    <Field label={terms.systemPrompt}>
      <TextArea value={d.systemPrompt} onChange={(systemPrompt) => { auto.edit({ ...d, systemPrompt }); }} rows={6} maxLength={8000} />
    </Field>
    {onBuiltin ? <Collapsible summary="上下文处理（内置引擎）">
      <div className="stack">
        <Toggle checked={d.spill} onChange={(spill) => { auto.commit({ ...d, spill }); }} label={terms.harness.spill} />
        <Toggle checked={d.compact} onChange={(compact) => { auto.commit({ ...d, compact }); }} label={terms.harness.compact} />
        <div className="form-grid">{HARNESS_NUMS.flatMap((x) => flags[x.on] ? [<Field key={x.key} label={x.label} hint={x.hint} error={numError(d, x.key)}>
          <TextInput type="number" step={x.step} value={d.nums[x.key]} onChange={(v) => { auto.edit({ ...d, nums: { ...d.nums, [x.key]: v } }); }} />
        </Field>] : [])}</div>
      </div>
    </Collapsible> : null}
    <div className="toolbar">
      <ConfirmButton loading={reset.isPending} disabledReason={t.updated_at ? undefined : "已经是默认模板"} confirmation="恢复默认模板？之后的 AI 回合都会用默认设置。" onConfirm={() => { reset.mutate(); }}>恢复默认模板</ConfirmButton>
    </div>
  </section>;
}

function TemplatesPanel() {
  const q = useAgentTemplates();
  const loops = useAgentLoops();
  const [role, setRole] = useState("");

  return <div className="stack">
    <div><h2>{terms.agentTemplates}</h2></div>
    <QueryState q={q}>{(templates) => {
      const active = templates.find((t) => t.role === role) ?? templates.at(0);

      return active ? <>
        <div className="toolbar">
          <Segmented
            aria-label="选择 Agent"
            value={active.role}
            onChange={(next) => { setRole(next); }}
            options={templates.map((template) => ({ value: template.role, label: terms.agentRole[template.role] }))}
          />
        </div>
        <QueryState q={loops}>{(available) => <MotionReveal key={active.role} variant="fade"><TemplateEditor t={active} loops={available} /></MotionReveal>}</QueryState>
      </> : <EmptyState tone="quiet" icon="spark" title="此刻没有可调整的智能体模板。" hint="配置好模型服务后，各角色的模板会出现在这里。" />;
    }}</QueryState>
  </div>;
}

export function AgentsSection() {
  return <div className="stack"><EnginesPanel /><TemplatesPanel /></div>;
}
