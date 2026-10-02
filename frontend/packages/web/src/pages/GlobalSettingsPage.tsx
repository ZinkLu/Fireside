// glossary-exception: 本页允许出现"模型"（06-glossary §7 登记的例外）。
import type { AgentTemplateDto, HarnessSettings, ModelDefaults, ModelDefaultsOut, Preferences, ProviderTestResult, ProviderView } from "@fireside/api-client";
import { AGENT_TOOLS_BY_ROLE, terms } from "@fireside/domain";
import { Banner, Button, Field, List, MultiCheck, Select, Table, Tabs, TextArea, TextInput, Toggle } from "@fireside/ui";
import { useState } from "react";
import { useSearchParams } from "react-router";
import { useMoney } from "../entities/money";
import { useAgentTemplates } from "../entities/agents";
import { useDoctor, useGlobalUsage, useModelDefaults, useModels, usePreferences, useProviders } from "../entities/settings";
import { useAgentTemplateMutations } from "../features/agentActions";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { ModelInput } from "../shared/ui/ModelInput";
import { QueryState } from "../shared/ui/QueryState";
import { useDraft } from "../shared/ui/useDraft";

type Section = "keys" | "models" | "agents" | "appearance" | "usage" | "data";

const AGENT_TOOL_LABELS: Partial<Record<string, string>> = terms.agentTool;
const TOOLS_BY_ROLE: Partial<Record<string, readonly string[]>> = AGENT_TOOLS_BY_ROLE;
const toolLabel = (t: string) => AGENT_TOOL_LABELS[t] ?? t;

function ProviderRow({ p }: { p: ProviderView }) {
  const c = useClient();
  const [key, setKey] = useState("");
  const [baseUrl, setBaseUrl] = useState(p.base_url ?? "");
  const [result, setResult] = useState<ProviderTestResult | null>(null);
  const put = useAction(() => c.PUT("/settings/providers", { body: { providers: [{ name: p.name, base_url: baseUrl || undefined, api_key: key || undefined, kinds: p.kinds }] } }), {
    invalidate: [qk.settings("providers"), qk.models()],
    onSuccess: () => { setKey(""); },
    successText: "已保存",
  });
  const test = useAction(() => c.POST<ProviderTestResult>(`/settings/providers/${encodeURIComponent(p.name)}/test`), { onSuccess: setResult });
  return (
    <div>
      <b>{p.name}</b> {p.has_key ? p.key_masked : "还没有钥匙"} {p.kinds?.map((k) => (k === "text" ? "[文字]" : "[画与音]")).join("")}{" "}
      <TextInput value={baseUrl} onChange={setBaseUrl} placeholder="地址（可选）" /> <TextInput type="password" value={key} onChange={setKey} placeholder="换一把钥匙" />{" "}
      <Button loading={put.isPending} onClick={() => { put.mutate(); }}>保存</Button> <Button loading={test.isPending} onClick={() => { test.mutate(); }}>实测</Button>
      {result ? <span>{"\u3000"}{result.ok ? `可用 · ${String(result.latency_ms ?? "?")} 毫秒` : `不可用 ${result.detail ?? ""}`}</span> : null}
    </div>
  );
}

function KeysSection() {
  const c = useClient();
  const q = useProviders();
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [key, setKey] = useState("");
  const add = useAction(() => c.PUT("/settings/providers", { body: { providers: [{ name, base_url: baseUrl || undefined, api_key: key || undefined }] } }), {
    invalidate: [qk.settings("providers"), qk.models()],
    onSuccess: () => { setName(""); setBaseUrl(""); setKey(""); },
  });
  return (
    <QueryState q={q}>
      {(ps) => (
        <>
          {ps.every((p) => !p.has_key) ? <Banner tone="muted">还没有钥匙。可以先用离线占位内容体验，或接一个{terms.localModel}（零花费）。</Banner> : null}
          <List items={ps} itemKey={(p) => p.name} render={(p) => <ProviderRow p={p} />} />
          <fieldset>
            <legend>接一个…</legend>
            <TextInput value={name} onChange={setName} placeholder="名称" /> <TextInput value={baseUrl} onChange={setBaseUrl} placeholder="地址" />{" "}
            <TextInput type="password" value={key} onChange={setKey} placeholder="钥匙（本地可留空）" />{" "}
            <Button disabled={!name.trim()} loading={add.isPending} onClick={() => { add.mutate(); }}>添上</Button>
          </fieldset>
        </>
      )}
    </QueryState>
  );
}

const TIERS = [
  { value: "strong", label: "强" }, { value: "standard", label: "标准" }, { value: "cheap", label: "省" }, { value: "local", label: "本地" },
];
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
      <h3>{terms.modelDefaults}</h3>
      <p><small>留空 = {terms.modelAuto}：从有钥匙的提供方里挑一个。可以从目录里挑，也可以直接填 anthropic:名字 / openai:名字。</small></p>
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
                    hint={`现在实际用：${out.effective[slot] || "（没有可用的）"}${out.configured[slot] ? "" : `（${terms.modelAuto}）`}`}
                  >
                    <ModelInput value={d[slot]} placeholder={`${terms.modelAuto}：${out.effective[slot] || "无"}`} onChange={(v) => { setD({ ...d, [slot]: v.trim() }); }} />
                  </Field>
                ))}
                <Button loading={save.isPending} onClick={() => { save.mutate(); }}>保存</Button>
              </>
            ) : null}
          </>
        )}
      </QueryState>
    </>
  );
}

function ModelsSection() {
  const models = useModels();
  return (
    <>
      <ModelDefaultsSection />
      <h3>可用的模型</h3>
      <QueryState q={models}>
        {(ms) => (
          <Table
            rows={ms}
            rowKey={(m) => m.id}
            columns={[
              { key: "id", header: "模型", render: (m) => m.id },
              { key: "p", header: "提供方", render: (m) => m.provider },
              { key: "t", header: "档位", render: (m) => TIERS.find((x) => x.value === m.tier)?.label ?? m.tier },
              { key: "a", header: "可用", render: (m) => (m.availability?.ok ? "可用" : `不可用${m.availability?.detail === "missing_key" ? "（缺钥匙）" : ""}`) },
            ]}
          />
        )}
      </QueryState>
    </>
  );
}

type HarnessNumKey = "spill_over_chars" | "spill_preview_chars" | "compact_target_fraction" | "compact_keep_tool_pairs" | "compact_keep_messages";
const HARNESS_NUMS: { key: HarnessNumKey; label: string; hint: string; step?: string; on: "spill" | "compact" }[] = [
  { key: "spill_over_chars", label: "超过多少字符就外溢", hint: "500–200000", on: "spill" },
  { key: "spill_preview_chars", label: "外溢时留下的预览长度", hint: "100–20000", on: "spill" },
  { key: "compact_target_fraction", label: "压缩到上下文窗口的几成", hint: "0.1–1 之间（不含两端）", step: "0.05", on: "compact" },
  { key: "compact_keep_tool_pairs", label: "清旧工具结果时保留最近几组", hint: "0–50", on: "compact" },
  { key: "compact_keep_messages", label: "摘要时原样保留最近几条消息", hint: "2–100", on: "compact" },
];
const harnessNums = (h: HarnessSettings) => Object.fromEntries(HARNESS_NUMS.map(({ key }) => [key, String(h[key])])) as Record<HarnessNumKey, string>;

function TemplateEditor({ t }: { t: AgentTemplateDto }) {
  const { save, reset } = useAgentTemplateMutations(t.role);
  const [model, setModel] = useState(t.model ?? "");
  const [keyActModel, setKeyActModel] = useState(t.key_act_model ?? "");
  const [systemPrompt, setSystemPrompt] = useState(t.system_prompt);
  const [tools, setTools] = useState<string[]>(t.tools.length ? t.tools : t.effective_tools);
  const [skills, setSkills] = useState(t.harness.skills);
  const [skillNames, setSkillNames] = useState<string[] | null>(t.harness.skill_names ?? null);
  const [spill, setSpill] = useState(t.harness.spill);
  const [compact, setCompact] = useState(t.harness.compact);
  const [nums, setNums] = useState(() => harnessNums(t.harness));
  const allowed = TOOLS_BY_ROLE[t.role] ?? [];
  const flags = { spill, compact };
  const submit = () => {
    const n = (k: HarnessNumKey) => (nums[k].trim() ? Number(nums[k]) : null);
    save.mutate({
      model: model.trim(),
      key_act_model: keyActModel.trim(),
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
    <section>
      <h4>
        {terms.agentRole[t.role]}{"\u3000"}<small>{t.updated_at ? `已保存 · 第 ${String(t.version)} 版` : "缺省模板"}</small>
      </h4>
      <Field label={terms.agentModel} hint={`留空 = 用${terms.modelDefaults}`}>
        <ModelInput value={model} onChange={setModel} placeholder={terms.modelDefaults} />
      </Field>
      <Field label={terms.keyActModel} hint="留空 = 和平常一样">
        <ModelInput value={keyActModel} onChange={setKeyActModel} placeholder="和平常一样" />
      </Field>
      <Field label={terms.systemPrompt} hint="最终提示词 = 角色基础指令（运行时生成）→ 这里 → 各剧本档案里的世界观 / 口吻 / 额外要求">
        <TextArea value={systemPrompt} onChange={setSystemPrompt} rows={6} />
      </Field>
      {allowed.length ? (
        <Field label="缺省工具" hint={`全不勾 = 内置缺省；现在实际提供：${t.effective_tools.map(toolLabel).join("、") || "无"}`}>
          <MultiCheck options={allowed.map((x) => ({ value: x, label: toolLabel(x) }))} value={tools} onChange={setTools} />
        </Field>
      ) : null}
      <fieldset>
        <legend>运行时能力</legend>
        <Toggle checked={skills} onChange={setSkills} label={terms.harness.skills} description="先只给名字与描述，需要时再加载正文" />
        {skills && t.skills_available.length ? (
          <div>
            <Toggle
              checked={skillNames === null}
              onChange={(all) => { setSkillNames(all ? null : t.skills_available.map((x) => x.name)); }}
              label="这个角色能用的技能全部开放"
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
        <div><Toggle checked={spill} onChange={setSpill} label={terms.harness.spill} description="只留预览与句柄，需要时再回读" /></div>
        <div><Toggle checked={compact} onChange={setCompact} label={terms.harness.compact} description="先清旧工具结果，仍超再摘要" /></div>
        {HARNESS_NUMS.filter((x) => flags[x.on]).map((x) => (
          <Field key={x.key} label={x.label} hint={x.hint}>
            <TextInput type="number" step={x.step} value={nums[x.key]} onChange={(v) => { setNums({ ...nums, [x.key]: v }); }} />
          </Field>
        ))}
      </fieldset>
      <p>
        <Button loading={save.isPending} onClick={submit}>保存</Button>{" "}
        <Button loading={reset.isPending} disabledReason={t.updated_at ? undefined : "已经是缺省模板"} onClick={() => { reset.mutate(); }}>回到缺省</Button>
      </p>
    </section>
  );
}

function TemplatesSection() {
  const q = useAgentTemplates();
  return (
    <>
      <p><small>每个角色一份全局模板；各剧本的 {terms.agents} 档案可以再覆盖模型与命门幕模型。</small></p>
      <QueryState q={q}>
        {(ts) => ts.map((t) => <TemplateEditor key={`${t.role}:${String(t.version)}:${t.updated_at ?? ""}`} t={t} />)}
      </QueryState>
    </>
  );
}

function AppearanceSection() {
  const c = useClient();
  const q = usePreferences();
  const [p, setP] = useDraft<Preferences | null>(q.data ?? null);
  const save = useAction(() => c.PUT("/settings/preferences", { body: p }), { invalidate: [qk.settings("preferences")], successText: "已保存" });
  if (!p) return <QueryState q={q}>{() => null}</QueryState>;
  return (
    <>
      <Field label="显示名"><TextInput value={p.display_name ?? ""} onChange={(v) => { setP({ ...p, display_name: v }); }} /></Field>
      <Field label="明暗">
        <Select value={p.theme ?? "system"} options={[{ value: "system", label: "跟随系统" }, { value: "light", label: "亮" }, { value: "dark", label: "暗" }]} onChange={(v) => { setP({ ...p, theme: v }); }} />
      </Field>
      <Field label="显示货币">
        <Select value={p.currency} options={["CNY", "USD", "EUR", "JPY", "GBP"].map((x) => ({ value: x, label: x }))} onChange={(v) => { setP({ ...p, currency: v }); }} />
      </Field>
      <Field label="汇率（1 美元合多少）">
        <input type="number" step="0.01" value={p.fx_rate ?? ""} onChange={(e) => { setP({ ...p, fx_rate: e.target.value ? Number(e.target.value) : null }); }} />
      </Field>
      <Field label="语言"><Select value={p.language ?? "zh-CN"} options={[{ value: "zh-CN", label: "简体中文" }]} onChange={(v) => { setP({ ...p, language: v }); }} /></Field>
      <Button loading={save.isPending} onClick={() => { save.mutate(); }}>保存</Button>
    </>
  );
}

function UsageSection() {
  const q = useGlobalUsage("month");
  const { money } = useMoney();
  return (
    <QueryState q={q}>
      {(u) => (
        <>
          <p>{terms.usageMonth} {money(u.cost_usd_micros)} · 共 {u.calls} 次</p>
          <List items={u.by_purpose ?? []} itemKey={(x) => x.purpose} render={(x) => `${x.purpose}：${String(x.calls)} 次 · ${money(x.cost_usd_micros)}`} />
          <List items={u.by_modality ?? []} itemKey={(x) => x.modality} render={(x) => `${x.modality}：${money(x.cost_usd_micros)}`} />
        </>
      )}
    </QueryState>
  );
}

function DataSection() {
  const c = useClient();
  const [check, setCheck] = useState(false);
  const doctor = useDoctor(check);
  const [gc, setGc] = useState<{ orphans: number; freed_bytes: number } | null>(null);
  const dry = useAction(() => c.POST<{ scanned: number; orphans: number; freed_bytes: number }>("/media/gc", { body: { dry_run: true } }), { onSuccess: setGc });
  const run = useAction(() => c.POST("/media/gc", { body: { dry_run: false } }), { onSuccess: () => { setGc(null); }, successText: "已清理" });
  return (
    <>
      <p>这一切都存在你自己的机器上。备份请连素材文件夹一起。</p>
      <Button onClick={() => { if (check) void doctor.refetch(); else setCheck(true); }}>检查一下</Button>
      {check ? (
        <QueryState q={doctor}>
          {(d) => <List items={d.checks} itemKey={(x) => x.name} render={(x) => `${x.ok ? "✓" : "✗"} ${x.name}${x.detail ? ` · ${x.detail}` : ""}`} />}
        </QueryState>
      ) : null}
      <p>
        <Button loading={dry.isPending} onClick={() => { dry.mutate(); }}>清理没人用的素材文件</Button>
        {gc ? (
          <>
            {" "}可释放 {(gc.freed_bytes / 1e6).toFixed(1)} MB（{gc.orphans} 个） <Button loading={run.isPending} onClick={() => { run.mutate(); }}>确认清理</Button>
          </>
        ) : null}
      </p>
    </>
  );
}

export function GlobalSettingsPage() {
  const [params, setParams] = useSearchParams();
  const rawSection = params.get("section");
  const section: Section = rawSection ? (rawSection as Section) : "keys";
  return (
    <main>
      <h1>全局设置</h1>
      <Tabs<Section>
        value={section}
        onChange={(s) => { setParams({ section: s }); }}
        items={[
          { key: "keys", label: "钥匙与服务" },
          { key: "models", label: "用哪些模型" },
          { key: "agents", label: terms.agentTemplates },
          { key: "appearance", label: "外观 · 我 · 货币" },
          { key: "usage", label: terms.usageMonth },
          { key: "data", label: "数据在哪" },
        ]}
      >
        {section === "keys" ? <KeysSection /> : null}
        {section === "models" ? <ModelsSection /> : null}
        {section === "agents" ? <TemplatesSection /> : null}
        {section === "appearance" ? <AppearanceSection /> : null}
        {section === "usage" ? <UsageSection /> : null}
        {section === "data" ? <DataSection /> : null}
      </Tabs>
    </main>
  );
}
