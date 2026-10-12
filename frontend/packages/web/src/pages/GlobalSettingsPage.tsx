// glossary-exception: 本页允许出现"模型"（06-glossary §7 登记的例外）。
import type { AgentLoopDto, AgentTemplateDto, HarnessSettings, ModelDefaults, ModelDefaultsOut, Preferences, ProviderTestResult, ProviderView } from "@fireside/api-client";
import { AGENT_TOOLS_BY_ROLE, terms } from "@fireside/domain";
import { Badge, Banner, Button, Field, FilePicker, List, MultiCheck, Select, Table, TextArea, TextInput, Toggle, Collapsible } from "@fireside/ui";
import { useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { supportsMediaPurpose } from "../features/mediaModelOptions";
import { useMoney } from "../entities/money";
import { useAgentLoops, useAgentTemplates } from "../entities/agents";
import { useDoctor, useGlobalUsage, useMediaRouting, useModelDefaults, usePreferences, useProviders, useSettingsMediaModels, type MediaRoutingSettings } from "../entities/settings";
import { useAgentTemplateMutations, useGlobalAgentLoop } from "../features/agentActions";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { errorText } from "../shared/i18n/errors";
import { ModelInput } from "../features/ModelInput";
import { ConfirmButton } from "../shared/ui/ConfirmButton";
import { QueryState } from "../shared/ui/QueryState";
import { SectionNav } from "../shared/ui/SectionNav";
import { useDraft } from "../shared/ui/useDraft";
import { ModelCatalogPanel } from "../widgets/ModelCatalogPanel";

type Section = "agents" | "models" | "media" | "appearance" | "usage" | "data";
type ServiceKind = "text" | "media";

const AGENT_TOOL_LABELS: Partial<Record<string, string>> = terms.agentTool;
const TOOLS_BY_ROLE: Partial<Record<string, readonly string[]>> = AGENT_TOOLS_BY_ROLE;
const toolLabel = (t: string) => AGENT_TOOL_LABELS[t] ?? t;

const hasKind = (p: ProviderView, kind: ServiceKind) => (p.kinds ?? ["text"]).includes(kind);
const isLocalService = (p: ProviderView) => p.kind === "comfyui" || p.kind === "openai_compatible";
const providerKey = (p: ProviderView) => `${p.name}|${p.base_url ?? ""}`;

/** 一个服务的钥匙与地址；kind 决定「测试连接」测哪一类（同名服务的钥匙在文字与画与音之间共用）。 */
function ProviderRow({ p, kind, open = false }: { p: ProviderView; kind: ServiceKind; open?: boolean }) {
  const c = useClient();
  const [key, setKey] = useState("");
  const [baseUrl, setBaseUrl] = useState(p.base_url ?? "");
  const [result, setResult] = useState<ProviderTestResult | null>(null);
  const put = useAction(() => c.PUT("/settings/providers", { body: { providers: [{ name: p.name, base_url: baseUrl.trim() || undefined, api_key: key || undefined, kinds: p.kinds }] } }), {
    invalidate: [qk.settings("providers"), qk.models(), ["mediaModels"], qk.agentLoops()], onSuccess: () => { setKey(""); setResult(null); }, successText: "服务配置已保存",
  });
  const test = useAction(() => c.POST<ProviderTestResult>(`/settings/providers/${encodeURIComponent(p.name)}/test`, { query: { kind } }), { invalidate: [qk.models(), ["mediaModels"]], onSuccess: setResult });
  return <article className="settings-section provider-row">
    <div className="section-heading"><div><h3>{p.name}</h3><small className="muted">{p.has_key ? p.key_masked : isLocalService(p) ? "本地 / 兼容服务，可无需钥匙" : "尚未配置钥匙"}</small></div><div className="toolbar">{p.kinds?.map((k) => <Badge key={k}>{k === "text" ? "文字" : "画与音"}</Badge>)}<Button loading={test.isPending} title="测试已保存的配置" onClick={() => { test.mutate(); }}>测试连接</Button></div></div>
    <Collapsible summary="配置服务地址与钥匙" defaultOpen={open}><div className="form-grid"><Field label="服务地址"><TextInput value={baseUrl} onChange={setBaseUrl} placeholder="https://…" /></Field><Field label="更新钥匙" hint="留空会保留当前钥匙；保存后只显示掩码。"><TextInput type="password" value={key} onChange={setKey} autoComplete="new-password" placeholder="粘贴 API Key" /></Field></div><Button className="button-primary" loading={put.isPending} onClick={() => { put.mutate(); }}>保存服务配置</Button></Collapsible>
    {result ? <p className="muted" role="status">{result.results ? Object.entries(result.results).map(([kind, availability]) => `${kind === "text" ? "文字" : "画与音"}：${availability.ok ? `连接正常${typeof availability.latency_ms === "number" ? ` · ${String(availability.latency_ms)} 毫秒` : ""}` : "暂不可用，请检查服务地址与钥匙"}`).join("；") : result.ok ? `连接正常${result.latency_ms === undefined ? "" : ` · ${String(result.latency_ms)} 毫秒`}` : `暂不可用 · ${result.detail ?? "请检查服务地址与钥匙"}`}</p> : null}
    {test.isError ? <Banner tone="danger">{errorText(test.error)}</Banner> : null}
  </article>;
}

const SERVICE_COPY: Record<ServiceKind, { title: string; hint: string; empty: string; add: string; addHint: string; placeholder: string }> = {
  text: {
    title: "文字服务",
    hint: "内置引擎、整理记忆与创作助手都经这里的服务调用。",
    empty: "尚未配置文字服务的钥匙，可添加钥匙或连接本地服务。",
    add: "接入本地或兼容的文字服务",
    addHint: "使用 OpenAI 兼容接口，例如 Ollama、LM Studio 或自建网关。",
    placeholder: "http://127.0.0.1:11434/v1",
  },
  media: {
    title: "画与音服务",
    hint: "人物画像、场景画面、配乐、音效与配音经这里的服务生成。",
    empty: "尚未配置画与音服务，可添加钥匙或连接 ComfyUI。",
    add: "接入 ComfyUI",
    addHint: "图片与声音可以连接本机或局域网里的 ComfyUI。",
    placeholder: "http://127.0.0.1:8188",
  },
};

function ProvidersSection({ kind }: { kind: ServiceKind }) {
  const c = useClient();
  const q = useProviders();
  const copy = SERVICE_COPY[kind];
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [key, setKey] = useState("");
  const add = useAction(() => c.PUT("/settings/providers", { body: { providers: [{ name: name.trim(), base_url: baseUrl.trim(), api_key: key || undefined, kinds: [kind] }] } }), { invalidate: [qk.settings("providers"), qk.models(), ["mediaModels"], qk.agentLoops()], onSuccess: () => { setName(""); setBaseUrl(""); setKey(""); }, successText: "服务已添加" });
  return <div className="stack"><div className="section-heading"><div><h2>{copy.title}</h2><small className="muted">{copy.hint}</small></div></div><QueryState q={q}>{(all) => {
    const ps = all.filter((p) => hasKind(p, kind));
    return <>{ps.some((p) => p.has_key || isLocalService(p)) ? null : <Banner tone="muted">{copy.empty}</Banner>}<div className="stack provider-list">{ps.map((provider) => <ProviderRow key={providerKey(provider)} p={provider} kind={kind} />)}</div></>;
  }}</QueryState><section className="panel"><h3>{copy.add}</h3><p className="muted">{copy.addHint}</p><div className="form-grid"><Field label="服务名称"><TextInput value={name} onChange={setName} placeholder="例如 local-studio" /></Field><Field label="服务地址"><TextInput value={baseUrl} onChange={setBaseUrl} placeholder={copy.placeholder} /></Field><Field label="钥匙（可选）"><TextInput type="password" value={key} onChange={setKey} autoComplete="new-password" placeholder="本地服务通常无需填写" /></Field></div><Button className="button-primary" disabled={!name.trim() || !/^https?:\/\//.test(baseUrl.trim())} loading={add.isPending} onClick={() => { add.mutate(); }}>添加服务</Button></section></div>;
}

const MODEL_SLOTS = ["default", "cheap", "embed"] as const;

function ModelDefaultsSection() {
  const c = useClient();
  const q = useModelDefaults();
  const [d, setD] = useDraft<ModelDefaults | null>(q.data?.configured ?? null);
  const save = useAction(() => c.PUT<ModelDefaultsOut>("/settings/model-defaults", { body: d }), {
    invalidate: [qk.settings("model-defaults"), qk.agentTemplates(), ["agents"]],
    successText: "已保存",
  });
  return (
    <>
      <h2>缺省模型</h2>
      <p className="muted">内置引擎与其他文字调用在没有单独指定模型时使用。留空时{terms.modelAuto}。可从目录选择，或输入 anthropic:名称 / openai:名称。</p>
      <QueryState q={q}>
        {(out) => (
          <>
            {out.forced ? <Banner tone="muted">开发环境强制使用 {out.forced}，下面的设置暂时不起作用。</Banner> : null}
            {d ? (
              <>
                {MODEL_SLOTS.map((slot) => (
                  <Field
                    key={slot}
                    label={terms.modelSlot[slot]}
                    hint={`当前使用：${out.effective[slot] || "（没有可用的）"}${out.configured[slot] ? "" : `（${terms.modelAuto}）`}`}
                  >
                    <ModelInput value={d[slot]} placeholder={`${terms.modelAuto}：${out.effective[slot] || "无"}`} onChange={(v) => { setD({ ...d, [slot]: v.trim() }); }} />
                  </Field>
                ))}
                <Button className="button-primary" loading={save.isPending} onClick={() => { save.mutate(); }}>保存设置</Button>
              </>
            ) : null}
          </>
        )}
      </QueryState>
    </>
  );
}

const MEDIA_PURPOSES = [
  { key: "portrait", label: "人物画像", modality: "image" }, { key: "scene", label: "场景画面", modality: "image" }, { key: "cover", label: "世界封面", modality: "image" },
  { key: "bgm", label: "背景配乐", modality: "audio" }, { key: "ambience", label: "环境声音", modality: "audio" }, { key: "sfx", label: "场景音效", modality: "audio" }, { key: "voice", label: "人物语音", modality: "audio" },
] as const;
function MediaRoutingSection() {
  const c = useClient();
  const q = useMediaRouting();
  const models = useSettingsMediaModels();
  const [draft, setDraft] = useDraft<MediaRoutingSettings | null>(q.data ?? null);
  const save = useAction(() => c.PUT("/settings/media-routing", { body: draft ? { ...draft, fallbacks: Object.fromEntries(Object.entries(draft.fallbacks).map(([model, fallbacks]) => [model, fallbacks.filter(Boolean)])) } : null }), { invalidate: [["settings", "media-routing"]], successText: "画与音的模型选择已保存" });
  return <section className="panel"><h2>按用途选择模型</h2><p className="muted">为不同用途选择合适的模型，留空时自动选择可用服务。</p><QueryState q={q}>{() => draft ? <QueryState q={models}>{(catalog) => <><div className="form-grid">{MEDIA_PURPOSES.map((purpose) => <Field key={purpose.key} label={purpose.label}><Select value={draft.purpose_model[purpose.key] ?? ""} placeholder="自动选择" options={catalog.filter((m) => supportsMediaPurpose(m, purpose.key) || m.id === draft.purpose_model[purpose.key]).map((m) => ({ value: m.id, label: `${m.id}${m.local ? " · 本地" : ""}${m.availability?.ok === false ? " · 暂不可用" : ""}`, disabled: m.availability?.ok === false && m.id !== draft.purpose_model[purpose.key] }))} onChange={(value) => { const next = Object.fromEntries(Object.entries({ ...draft.purpose_model, [purpose.key]: value }).filter(([, model]) => model)); setDraft({ ...draft, purpose_model: next }); }} /></Field>)}</div><Toggle checked={draft.prefer_local} onChange={(value) => { setDraft({ ...draft, prefer_local: value }); }} label="自动选择时优先使用本地服务" /><Collapsible summary="备用模型"><p className="muted">主要服务不可用时，按填写顺序尝试备用模型。多个名称用逗号分隔。</p><div className="form-grid">{catalog.map((model) => <Field key={model.id} label={model.id}><TextInput value={(draft.fallbacks[model.id] ?? []).join(", ")} placeholder="provider:model, provider:model" onChange={(value) => { setDraft({ ...draft, fallbacks: { ...draft.fallbacks, [model.id]: value.split(",").map((v) => v.trim()) } }); }} /></Field>)}</div></Collapsible><p><Button className="button-primary" loading={save.isPending} onClick={() => { save.mutate(); }}>保存画与音设置</Button></p></>}</QueryState> : null}</QueryState></section>;
}

function TextModelsSection() {
  return <div className="stack"><ProvidersSection kind="text" /><section className="panel"><ModelDefaultsSection /></section><ModelCatalogPanel /></div>;
}

function MediaModelsSection() {
  return <div className="stack"><ProvidersSection kind="media" /><MediaRoutingSection /></div>;
}

// ---------------------------------------------------------------- Agent：运行引擎
function engineBadge(loop: AgentLoopDto): { tone: "success" | "warning" | "muted"; text: string } {
  if (!loop.available) return { tone: "muted", text: "未安装" };
  if (loop.ready === true) return { tone: "success", text: "可用" };
  if (loop.ready === false) return { tone: "warning", text: loop.name === "pydantic_ai" ? "需要钥匙" : "需要登录" };
  return { tone: "muted", text: "无法确认" };
}

/** 内置引擎经文字服务调用：就地挑一个文字服务配置钥匙与地址（与「文字模型」分区是同一份配置）。 */
function BuiltinEngineKeys() {
  const providers = useProviders();
  const defaults = useModelDefaults();
  const [picked, setPicked] = useState("");
  return <QueryState q={providers}>{(all) => {
    const text = all.filter((p) => hasKind(p, "text"));
    const current = defaults.data?.effective.default ?? "";
    const preferred = text.find((p) => current.startsWith(`${p.name}:`)) ?? text.find((p) => p.has_key) ?? text.at(0);
    const active = text.find((p) => providerKey(p) === picked) ?? preferred;
    if (!active) return <p className="muted">还没有文字服务，可在<Link to="/settings?section=models">文字模型</Link>里接入本地或兼容服务。</p>;
    return <div className="stack">
      <Field label="文字服务" hint="钥匙保存后，内置引擎与其他文字调用一起生效。"><Select value={providerKey(active)} options={text.map((p) => ({ value: providerKey(p), label: `${p.name}${p.has_key ? " · 已配置钥匙" : isLocalService(p) ? " · 本地服务" : " · 尚未配置钥匙"}` }))} onChange={setPicked} /></Field>
      <ProviderRow key={providerKey(active)} p={active} kind="text" open={!active.has_key && !isLocalService(active)} />
    </div>;
  }}</QueryState>;
}

function EngineRow({ loop, pending, onToggle, children }: { loop: AgentLoopDto; pending: boolean; onToggle: (on: boolean) => void; children?: ReactNode }) {
  const badge = engineBadge(loop);
  return <article className="settings-section provider-row">
    <div className="section-heading"><div><h3>{loop.title}</h3><small className="muted">{loop.description}</small></div><div className="toolbar">{loop.active ? <Badge>当前使用</Badge> : null}<Badge tone={badge.tone}>{badge.text}</Badge></div></div>
    {loop.name === "pydantic_ai"
      ? <p className="muted">{loop.detail}{loop.ready ? <> <Link to="/settings?section=models">调整缺省模型</Link></> : null}</p>
      : <Toggle checked={loop.active} disabled={pending || !loop.available || (loop.ready === false && !loop.active)} onChange={onToggle} label={`用 ${loop.title} 运行推演 Agent`} description={loop.detail} />}
    {children}
  </article>;
}

function AgentEnginesSection() {
  const q = useAgentLoops();
  const select = useGlobalAgentLoop();
  return <section className="panel">
    <div className="section-heading"><h2>运行引擎</h2><Button loading={q.isFetching} onClick={() => { void q.refetch(); }}>重新检查</Button></div>
    <p className="muted">导演、演员、旁白与总结等推演 Agent 用哪个引擎运行。打开 Claude 或 Codex 后由它运行；都关闭时使用内置引擎。角色模板可以再为单个角色指定引擎。</p>
    <QueryState q={q}>{(loops) => {
      const current = loops.find((loop) => loop.active);
      return <>
        {current?.ready === false ? <Banner tone="warning">当前引擎 {current.title} 暂时不能运行：{current.detail}</Banner> : null}
        <div className="stack provider-list">{loops.map((loop) => <EngineRow key={loop.name} loop={loop} pending={select.isPending} onToggle={(on) => { select.mutate(on ? loop.name : "pydantic_ai"); }}>{loop.name === "pydantic_ai" ? <BuiltinEngineKeys /> : null}</EngineRow>)}</div>
      </>;
    }}</QueryState>
  </section>;
}

type HarnessNumKey = "spill_over_chars" | "spill_preview_chars" | "compact_target_fraction" | "compact_keep_tool_pairs" | "compact_keep_messages";
const HARNESS_NUMS: { key: HarnessNumKey; label: string; hint: string; step?: string; on: "spill" | "compact" }[] = [
  { key: "spill_over_chars", label: "工具结果单独保存的字符阈值", hint: "500–200000 个字符", on: "spill" },
  { key: "spill_preview_chars", label: "工具结果预览长度", hint: "100–20000 个字符", on: "spill" },
  { key: "compact_target_fraction", label: "压缩后的上下文占比", hint: "大于 0.1、小于 1，例如 0.5 表示一半。", step: "0.05", on: "compact" },
  { key: "compact_keep_tool_pairs", label: "保留最近的工具调用组数", hint: "0–50 组", on: "compact" },
  { key: "compact_keep_messages", label: "摘要时保留原文的最近消息数", hint: "2–100 条", on: "compact" },
];
const harnessNums = (h: HarnessSettings) => Object.fromEntries(HARNESS_NUMS.map(({ key }) => [key, String(h[key])])) as Record<HarnessNumKey, string>;

function TemplateEditor({ t, loops }: { t: AgentTemplateDto; loops: AgentLoopDto[] }) {
  const { save, reset } = useAgentTemplateMutations(t.role);
  const [model, setModel] = useState(t.model ?? "");
  const [keyActModel, setKeyActModel] = useState(t.key_act_model ?? "");
  const [loop, setLoop] = useState<NonNullable<AgentTemplateDto["loop"]> | "">(t.loop ?? "");
  const [systemPrompt, setSystemPrompt] = useState(t.system_prompt);
  const [tools, setTools] = useState<string[]>(t.tools);
  const [skills, setSkills] = useState(t.harness.skills);
  const [skillNames, setSkillNames] = useState<string[] | null>(t.harness.skill_names ?? null);
  const [spill, setSpill] = useState(t.harness.spill);
  const [compact, setCompact] = useState(t.harness.compact);
  const [nums, setNums] = useState(() => harnessNums(t.harness));
  const allowed = TOOLS_BY_ROLE[t.role] ?? [];
  const flags = { spill, compact };
  const valid = HARNESS_NUMS.every(({ key }) => nums[key].trim() && (key === "compact_target_fraction" || Number.isInteger(Number(nums[key])))) && Number(nums.spill_over_chars) >= 500 && Number(nums.spill_over_chars) <= 200000 && Number(nums.spill_preview_chars) >= 100 && Number(nums.spill_preview_chars) <= 20000 && Number(nums.compact_target_fraction) > 0.1 && Number(nums.compact_target_fraction) < 1 && Number(nums.compact_keep_tool_pairs) >= 0 && Number(nums.compact_keep_tool_pairs) <= 50 && Number(nums.compact_keep_messages) >= 2 && Number(nums.compact_keep_messages) <= 100;
  const submit = () => {
    const n = (k: HarnessNumKey) => (nums[k].trim() ? Number(nums[k]) : null);
    if (!valid) return;
    save.mutate({
      model: model.trim(),
      key_act_model: keyActModel.trim(),
      loop,
      system_prompt: systemPrompt,
      tools,
      harness: {
        skills,
        skill_names: skillNames,
        spill,
        compact,
        spill_over_chars: n("spill_over_chars"),
        spill_preview_chars: n("spill_preview_chars"),
        compact_target_fraction: n("compact_target_fraction"),
        compact_keep_tool_pairs: n("compact_keep_tool_pairs"),
        compact_keep_messages: n("compact_keep_messages"),
      },
    });
  };
  return (
    <section className="panel">
      <div className="section-heading"><h3>{terms.agentRole[t.role]}</h3><small className="muted">{t.updated_at ? `已保存 · 第 ${String(t.version)} 版` : "默认模板"}</small></div>
      {t.role !== "authoring_assistant" ? (
        <Field label="运行引擎" hint={loops.find((item) => item.name === loop)?.description ?? `留空时跟随全局引擎（当前：${loops.find((item) => item.active)?.title ?? "内置引擎"}）。`}>
          <Select<NonNullable<AgentTemplateDto["loop"]>>
            value={loop}
            placeholder="跟随全局配置"
            options={loops.map((item) => ({
              value: item.name,
              label: `${item.title}${!item.available ? " · 未安装" : item.ready === false ? " · 未就绪" : ""}`,
              disabled: !item.available,
            }))}
            onChange={setLoop}
          />
        </Field>
      ) : null}
      <Field label={terms.agentModel} hint="留空时由当前运行引擎选择默认模型；填写 provider:名称 可指定模型。">
        <ModelInput value={model} onChange={setModel} placeholder={terms.modelDefaults} />
      </Field>
      <Field label={terms.keyActModel} hint="留空时使用常规模型">
        <ModelInput value={keyActModel} onChange={setKeyActModel} placeholder="使用常规模型" />
      </Field>
      <Field label={terms.systemPrompt} hint="依次合并角色基础指令、本模板和剧本角色档案中的要求。">
        <TextArea value={systemPrompt} onChange={setSystemPrompt} rows={6} maxLength={8000} placeholder="为这个角色类型写下共同遵循的创作要求。" />
      </Field>
      {allowed.length ? (
        <Field group label="默认工具" hint={`不勾选时使用内置工具：${t.effective_tools.map(toolLabel).join("、") || "无"}`}>
          <MultiCheck options={allowed.map((x) => ({ value: x, label: toolLabel(x) }))} value={tools} onChange={setTools} />
        </Field>
      ) : null}
      {t.role !== "authoring_assistant" ? <Collapsible summary="pydantic-ai 上下文处理">
        <div className="stack">
          <p className="muted">这些设置只由 pydantic-ai 运行引擎使用。</p>
          <Toggle checked={skills} onChange={setSkills} label={terms.harness.skills} description="先加载名称与说明，使用时再读取完整内容。" />
          {skills && t.skills_available.length ? (
            <div>
              <Toggle
                checked={skillNames === null}
                onChange={(all) => { setSkillNames(all ? null : t.skills_available.map((x) => x.name)); }}
                label="允许使用全部技能"
              />
              {skillNames !== null ? (
                <MultiCheck
                  options={t.skills_available.map((x) => ({ value: x.name, label: `${x.name}（${x.description}${x.source === "builtin" ? "" : ` · ${x.source}`}）` }))}
                  value={skillNames}
                  onChange={setSkillNames}
                />
              ) : null}
            </div>
          ) : null}
          <div><Toggle checked={spill} onChange={setSpill} label={terms.harness.spill} description="完整工具结果单独保存，上下文保留预览，可按需读取。" /></div>
          <div><Toggle checked={compact} onChange={setCompact} label={terms.harness.compact} description="先移除较早的工具结果；仍超过限制时生成摘要。" /></div>
          {HARNESS_NUMS.filter((x) => flags[x.on]).map((x) => (
            <Field key={x.key} label={x.label} hint={x.hint}>
              <TextInput type="number" step={x.step} value={nums[x.key]} onChange={(v) => { setNums({ ...nums, [x.key]: v }); }} />
            </Field>
          ))}
        </div>
      </Collapsible> : null}
      <p>
        <Button className="button-primary" disabled={!valid} loading={save.isPending} onClick={submit}>保存角色模板</Button>{" "}
        <ConfirmButton loading={reset.isPending} disabledReason={t.updated_at ? undefined : "已经是默认模板"} confirmation="恢复默认模板？这会影响所有跟随该模板的剧本档案。" onConfirm={() => { reset.mutate(); }}>恢复默认</ConfirmButton>
      </p>
      {!valid ? <p role="alert">请将上下文处理参数填写在各项标注的范围内。</p> : null}
    </section>
  );
}

function TemplatesSection() {
  const q = useAgentTemplates();
  const loops = useAgentLoops();
  const [role, setRole] = useState("");
  return <div className="stack"><div><h2>角色模板</h2><p className="muted">这里的模板对所有剧本生效；每部剧本里的角色档案可以再覆盖个性、工具与模型。</p></div><QueryState q={q}>{(templates) => {
    const active = templates.find((t) => t.role === role) ?? templates.at(0);
    return active ? <><div className="toolbar">{templates.map((template) => <Button key={template.role} className={template.role === active.role ? "button-primary" : undefined} aria-pressed={template.role === active.role} onClick={() => { setRole(template.role); }}>{terms.agentRole[template.role]}</Button>)}</div><QueryState q={loops}>{(availableLoops) => <TemplateEditor key={`${active.role}:${String(active.version)}:${active.updated_at ?? ""}`} t={active} loops={availableLoops} />}</QueryState></> : <div className="empty-state">暂时没有可配置的角色模板。</div>;
  }}</QueryState></div>;
}

function AppearanceSection() {
  const c = useClient();
  const q = usePreferences();
  const [p, setP] = useDraft<Preferences | null>(q.data ?? null);
  const save = useAction(() => c.PUT("/settings/preferences", { body: p }), { invalidate: [qk.settings("preferences"), qk.me()], successText: "个人偏好已保存" });
  const upload = useAction((file: File) => c.upload<{ id: string }>("/media", file, { title: "个人头像" }), { onSuccess: (asset) => { if (p) setP({ ...p, avatar_ref: asset.id }); }, successText: "头像已上传，保存偏好后生效" });
  if (!p) return <QueryState q={q}>{() => null}</QueryState>;
  const validRate = typeof p.fx_rate === "number" && Number.isFinite(p.fx_rate) && p.fx_rate > 0;
  return <section className="panel"><h2>个人偏好</h2><div className="form-grid"><Field label="显示名称"><TextInput value={p.display_name ?? ""} onChange={(v) => { setP({ ...p, display_name: v }); }} placeholder="显示名称" /></Field><Field label="个人头像" hint="上传后点击保存，应用新的头像。"><FilePicker label="上传个人头像" accept="image/png,image/jpeg,image/webp" disabled={upload.isPending} hint="PNG / JPG / WebP" onChange={(file) => { if (file) upload.mutate(file); }} />{p.avatar_ref ? <img className="avatar-preview" src={c.url(`/media/${p.avatar_ref}/content`, { variant: "thumb" })} alt="当前选择的个人头像" width={56} height={56} /> : null}{p.avatar_ref ? <Button onClick={() => { setP({ ...p, avatar_ref: null }); }}>移除头像</Button> : null}</Field></div><Field label="显示主题"><Select value={p.theme ?? "system"} options={[{ value: "system", label: "跟随系统" }, { value: "light", label: "浅色" }, { value: "dark", label: "深色" }]} onChange={(theme) => { setP({ ...p, theme }); }} /></Field><h3>货币与语言</h3><div className="form-grid"><Field label="显示货币"><Select value={p.currency} options={[{ value: "CNY", label: "人民币 · CNY" }, { value: "USD", label: "美元 · USD" }]} onChange={(v) => { setP({ ...p, currency: v }); }} /></Field><Field label="美元换算汇率" hint="手动设置：1 美元对应多少人民币。"><TextInput type="number" min="0.0001" step="0.01" value={String(p.fx_rate ?? "")} onChange={(value) => { setP({ ...p, fx_rate: value ? Number(value) : null }); }} /></Field><Field label="界面语言"><Select value={p.language ?? "zh-CN"} options={[{ value: "zh-CN", label: "简体中文" }]} onChange={(v) => { setP({ ...p, language: v }); }} /></Field></div><div className="toolbar"><Button className="button-primary" disabled={!validRate || upload.isPending} loading={save.isPending} onClick={() => { save.mutate(); }}>保存个人偏好</Button>{!validRate ? <span role="alert">请填写大于 0 的换算汇率。</span> : null}</div></section>;
}

const USAGE_PURPOSE_LABELS: Record<string, string> = {
  authoring_chat: "创作对话",
  authoring_generate: "生成创作提案",
  actor_turn: "角色演出",
  director_instruct: "导演指令",
  narrator: "旁白",
  summary: "幕总结",
  distill: "整理记忆",
  monologue: "改写角色记忆",
  inner_monologue: "内心独白",
  classify_action: "识别角色行动",
  classify_ooc: "整理桌外反馈",
  conflict_semantic: "检查设定冲突",
  direction_suggest: "建议剧情方向",
  driver_autopilot: "自动推进",
  render_prose: "导出文字润色",
  embed: "语义检索",
  rulebook_extract: "提取规则与设定",
  script_import: "导入剧本",
  script_split: "剧本分段",
  script_extract: "提取剧本内容",
  fold_rewrite: "折叠设定改写",
  media_prompt: "生成素材描述",
  image_generate: "图片生成",
  audio_generate: "声音生成",
};

function UsageSection() {
  const [period, setPeriod] = useState("month");
  const q = useGlobalUsage(period);
  const { money, usageCost } = useMoney();
  const modalityLabels: Record<string, string> = { text: "文字与推演", image: "图片生成", audio: "声音生成", embedding: "语义检索" };
  return <section className="panel"><div className="section-heading"><div><h2>用量与花费</h2></div><Select aria-label="用量统计时段" value={period} options={[{ value: "month", label: "本月" }, { value: "week", label: "最近七天" }, { value: "all", label: "全部时间" }]} onChange={setPeriod} /></div><QueryState q={q}>{(usage) => <><dl className="summary-list"><div><dt>累计花费</dt><dd>{usageCost(usage)}{usage.cost_unknown ? <small> · 部分服务价格未知</small> : null}</dd></div><div><dt>服务调用</dt><dd>{usage.calls.toLocaleString()} 次</dd></div><div><dt>文字用量</dt><dd>{(usage.tokens_in + usage.tokens_out).toLocaleString()} 字符</dd></div></dl><h3>按用途</h3><Table rows={usage.by_purpose ?? []} rowKey={(row) => row.purpose} empty="暂无调用记录。" columns={[{ key: "purpose", header: "用途", render: (row) => USAGE_PURPOSE_LABELS[row.purpose] ?? row.purpose }, { key: "calls", header: "调用次数", render: (row) => row.calls }, { key: "cost", header: usage.cost_unknown ? "已知费用" : "花费", render: (row) => money(row.cost_usd_micros) }]} /><h3>按内容类型{usage.cost_unknown ? " · 已知费用" : ""}</h3><Table rows={usage.by_modality ?? []} rowKey={(row) => row.modality} empty="暂无调用记录。" columns={[{ key: "modality", header: "内容类型", render: (row) => modalityLabels[row.modality] ?? row.modality }, { key: "cost", header: usage.cost_unknown ? "已知费用" : "花费", render: (row) => money(row.cost_usd_micros) }]} /></>}</QueryState></section>;
}

function DataSection() {
  const c = useClient();
  const [check, setCheck] = useState(false);
  const doctor = useDoctor(check);
  const [gc, setGc] = useState<{ orphans: number; freed_bytes: number } | null>(null);
  const dry = useAction(() => c.POST<{ scanned: number; orphans: number; freed_bytes: number }>("/media/gc", { body: { dry_run: true } }), { onSuccess: setGc });
  const run = useAction(() => c.POST("/media/gc", { body: { dry_run: false } }), { onSuccess: () => { setGc(null); }, successText: "已清理" });
  return <section className="panel">
    <h2>数据与维护</h2><p className="muted">内容保存在当前 Fireside 服务所在的机器上。备份时请同时保留数据库和素材文件夹。</p>
    <div className="toolbar"><Button loading={doctor.isFetching} onClick={() => { if (check) void doctor.refetch(); else setCheck(true); }}>检查数据状态</Button><Button loading={dry.isPending} onClick={() => { dry.mutate(); }}>查找未使用的素材</Button></div>
    {gc ? <div className="toolbar"><span>可释放 {(gc.freed_bytes / 1e6).toFixed(1)} MB（{gc.orphans} 个文件）</span><Button disabled={gc.orphans === 0} loading={run.isPending} onClick={() => { run.mutate(); }}>确认清理</Button></div> : null}
    {check ? <QueryState q={doctor}>{(d) => <List items={d.checks} itemKey={(x) => x.name} render={(x) => `${x.name} · ${x.ok ? "正常" : "异常"}${x.detail ? ` · ${x.detail}` : ""}`} />}</QueryState> : null}
  </section>;
}

const SETTINGS_SECTIONS: { key: Section; label: string; description: string }[] = [
  { key: "agents", label: "Agent 配置", description: "运行引擎与角色模板" },
  { key: "models", label: "文字模型", description: "服务钥匙、缺省模型与目录" },
  { key: "media", label: "画与音模型", description: "图片与声音的服务和用途" },
  { key: "appearance", label: "个人偏好", description: "名称、头像与显示" },
  { key: "usage", label: "用量与花费", description: "调用次数与费用" },
  { key: "data", label: "数据与维护", description: "检查与清理" },
];
/** 旧链接里的分区名（拆分前的「服务配置」）。 */
const LEGACY_SECTIONS: Partial<Record<string, Section>> = { keys: "models" };

function AgentsSection() {
  return <div className="stack"><AgentEnginesSection /><TemplatesSection /></div>;
}

export function GlobalSettingsPage() {
  const [params, setParams] = useSearchParams();
  const rawSection = params.get("section") ?? "";
  const section = SETTINGS_SECTIONS.find((s) => s.key === rawSection)?.key ?? LEGACY_SECTIONS[rawSection] ?? "agents";
  return <main className="page global-settings-page"><header className="page-header"><div><h1>全局设置</h1></div><Link to="/">返回书房</Link></header><div className="settings-layout"><SectionNav label="全局设置分类" items={SETTINGS_SECTIONS} value={section} onChange={(key) => { setParams({ section: key }); }} /><div className="settings-content">{section === "agents" ? <AgentsSection /> : section === "models" ? <TextModelsSection /> : section === "media" ? <MediaModelsSection /> : section === "appearance" ? <AppearanceSection /> : section === "usage" ? <UsageSection /> : <DataSection />}</div></div></main>;
}
