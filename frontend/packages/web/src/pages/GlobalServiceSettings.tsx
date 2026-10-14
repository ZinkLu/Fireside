// glossary-exception: 全局设置的服务与模型分配分区（06-glossary §7 例外 1 / D-057）。
import type { ModelDefaults, ModelDefaultsOut, ProviderInput, ProviderTestResult, ProviderView } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Badge, Banner, Button, Collapsible, Field, RadioGroup, Select, TextInput, Toggle } from "@fireside/ui";
import { useMemo, useState } from "react";
import { useMediaRouting, useModelDefaults, useProviders, useSettingsMediaModels, type MediaRoutingSettings, type SettingsMediaModel } from "../entities/settings";
import { ModelInput } from "../features/ModelInput";
import { supportsMediaPurpose } from "../features/mediaModelOptions";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { errorText } from "../shared/i18n/errors";
import { QueryState } from "../shared/ui/QueryState";
import { SaveStatus } from "../shared/ui/SaveStatus";
import { useAutoSave } from "../shared/ui/useAutoSave";
import { GLOBAL_SETTINGS_SECTIONS } from "../shared/modules";

type ServiceKind = "text" | "media";
const KIND_LABEL: Record<ServiceKind, string> = { text: "文本", media: "图像与音频" };
const isLocalService = (p: ProviderView) => p.kind === "comfyui" || p.kind === "openai_compatible";
const isConfigured = (p: ProviderView) => p.has_key || isLocalService(p);
const providerKey = (p: ProviderView) => `${p.name}|${p.base_url ?? ""}`;
const PROVIDER_INVALIDATE = [qk.settings("providers"), qk.models(), ["mediaModels"], qk.agentLoops()];
const validUrl = (v: string) => !v.trim() || /^https?:\/\//.test(v.trim());

function testSummary(result: ProviderTestResult): string {
  if (result.results) {
    return Object.entries(result.results).map(([kind, a]) => `${KIND_LABEL[kind === "media" ? "media" : "text"]}：${a.ok ? `连接正常${typeof a.latency_ms === "number" ? ` · ${String(a.latency_ms)} 毫秒` : ""}` : "暂不可用，请检查服务地址与 API 密钥"}`).join("；");
  }
  return result.ok ? `连接正常${result.latency_ms === undefined ? "" : ` · ${String(result.latency_ms)} 毫秒`}` : `暂不可用 · ${result.detail ?? "请检查服务地址与 API 密钥"}`;
}

/** 一个服务：地址离开输入框后自动保存；API 密钥粘贴后离开输入框即保存，之后只显示掩码。同名服务的密钥在文本与图像、音频之间共用。 */
function ProviderRow({ p }: { p: ProviderView }) {
  const c = useClient();
  const put = (body: Omit<ProviderInput, "name" | "kinds">) => c.PUT("/settings/providers", { body: { providers: [{ name: p.name, kinds: p.kinds, ...body }] } });
  const url = useAutoSave(p.base_url ?? "", (v: string) => put({ base_url: v.trim() || undefined }), { invalidate: PROVIDER_INVALIDATE, valid: validUrl });
  const [key, setKey] = useState("");
  const saveKey = useAction(() => put({ api_key: key.trim() }), { invalidate: PROVIDER_INVALIDATE, successText: `${p.name} 的 API 密钥已保存`, onSuccess: () => { setKey(""); } });
  const [result, setResult] = useState<ProviderTestResult | null>(null);
  const test = useAction(() => c.POST<ProviderTestResult>(`/settings/providers/${encodeURIComponent(p.name)}/test`), { invalidate: [qk.models(), ["mediaModels"]], onSuccess: setResult });
  const status = p.has_key ? `API 密钥 ${p.key_masked ?? "已配置"}` : isLocalService(p) ? "本地或兼容服务，可以不填 API 密钥" : "未配置 API 密钥";
  return <article className="settings-section provider-row">
    <div className="section-heading">
      <div><h3>{p.name}</h3><small className="muted">{status}</small></div>
      <div className="toolbar">{saveKey.isPending ? <SaveStatus state="saving" /> : url.state === "idle" ? null : <SaveStatus state={url.state} />}{(p.kinds ?? ["text"]).map((k) => <Badge key={k}>{KIND_LABEL[k]}</Badge>)}<Button loading={test.isPending} title="测试已保存的配置" onClick={() => { setResult(null); test.mutate(); }}>测试连接</Button></div>
    </div>
    <Collapsible summary="服务地址与 API 密钥">
      <div className="form-grid" onBlur={url.flush}>
        <Field label="服务地址" hint="留空使用服务的默认地址。" error={validUrl(url.value) ? undefined : "地址需要以 http:// 或 https:// 开头。"}><TextInput value={url.value} onChange={url.edit} placeholder="https://…" /></Field>
        <Field label={p.has_key ? "更换 API 密钥" : "API 密钥"} hint="粘贴后离开输入框即保存；之后只显示掩码。"><TextInput type="password" value={key} onChange={setKey} onBlur={() => { if (key.trim() && !saveKey.isPending) saveKey.mutate(); }} autoComplete="new-password" placeholder="粘贴 API Key" /></Field>
      </div>
    </Collapsible>
    {result ? <p className="muted" role="status">{testSummary(result)}</p> : null}
    {test.isError ? <Banner tone="danger">{errorText(test.error)}</Banner> : null}
  </article>;
}

const ADD_COPY: Record<ServiceKind, { option: string; placeholder: string }> = {
  text: { option: "文本 · OpenAI 兼容接口（Ollama、LM Studio、自建网关）", placeholder: "http://127.0.0.1:11434/v1" },
  media: { option: "图像与音频 · ComfyUI（本机或局域网）", placeholder: "http://127.0.0.1:8188" },
};

function AddService() {
  const c = useClient();
  const [kind, setKind] = useState<ServiceKind>("text");
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [key, setKey] = useState("");
  const add = useAction(() => c.PUT("/settings/providers", { body: { providers: [{ name: name.trim(), base_url: baseUrl.trim(), api_key: key || undefined, kinds: [kind] }] } }), { invalidate: PROVIDER_INVALIDATE, onSuccess: () => { setName(""); setBaseUrl(""); setKey(""); }, successText: "服务已添加" });
  return <Collapsible summary="添加本地或兼容服务">
    <div className="stack">
      <Field group label="服务类型"><RadioGroup aria-label="服务类型" value={kind} options={(["text", "media"] as const).map((k) => ({ value: k, label: ADD_COPY[k].option }))} onChange={setKind} /></Field>
      <div className="form-grid">
        <Field label="服务名称"><TextInput value={name} onChange={setName} placeholder="例如 local-studio" /></Field>
        <Field label="服务地址"><TextInput value={baseUrl} onChange={setBaseUrl} placeholder={ADD_COPY[kind].placeholder} /></Field>
        <Field label="API 密钥（可选）"><TextInput type="password" value={key} onChange={setKey} autoComplete="new-password" placeholder="本地服务通常无需填写" /></Field>
      </div>
      <div><Button className="button-primary" disabled={!name.trim() || !/^https?:\/\//.test(baseUrl.trim())} loading={add.isPending} onClick={() => { add.mutate(); }}>添加服务</Button></div>
    </div>
  </Collapsible>;
}

/** 模型服务：文本与图像、音频的服务列在一张表里；已配置的在前，其余折叠。 */
export function ServicesSection() {
  const q = useProviders();
  return <section className="panel">
    <div className="section-heading"><div><h2>{GLOBAL_SETTINGS_SECTIONS.services.label}</h2><small className="muted">文本服务供 Pydantic AI 内置引擎、记忆整理等 API 调用使用。Claude / Codex 助手使用各自的本机登录；图像与音频服务用于画像、场景图、配乐与配音。</small></div></div>
    <QueryState q={q}>{(all) => {
      const ready = all.filter(isConfigured);
      const rest = all.filter((p) => !isConfigured(p));
      return <>
        {ready.length ? <div className="stack provider-list">{ready.map((p) => <ProviderRow key={providerKey(p)} p={p} />)}</div> : <Banner tone="muted">还没有配置任何服务。在下面选一个服务填写 API 密钥，或添加本地服务。</Banner>}
        {rest.length ? <Collapsible summary={`未配置的服务（${String(rest.length)}）`} defaultOpen={!ready.length}><div className="stack provider-list">{rest.map((p) => <ProviderRow key={providerKey(p)} p={p} />)}</div></Collapsible> : null}
      </>;
    }}</QueryState>
    <AddService />
  </section>;
}

// ---------------------------------------------------------------- 模型分配
const MODEL_SLOTS = ["default", "cheap", "embed"] as const;

function TextModelDefaults({ out }: { out: ModelDefaultsOut }) {
  const c = useClient();
  const auto = useAutoSave(out.configured, (body: ModelDefaults) => c.PUT<ModelDefaultsOut>("/settings/model-defaults", { body: { default: body.default.trim(), cheap: body.cheap.trim(), embed: body.embed.trim() } }), {
    invalidate: [qk.settings("model-defaults"), qk.agentTemplates(), ["agents"], qk.agentLoops()],
  });
  const d = auto.value;
  return <section className="panel" onBlur={auto.flush}>
    <div className="section-heading"><div><h2>文本模型</h2><small className="muted">Pydantic AI 与其他 API 文本调用使用这里的{terms.modelDefaults}。留空时{terms.modelAuto}选择可用的服务；Claude / Codex 的模型在各自引擎或 Agent 模板中选择。</small></div><SaveStatus state={auto.state} /></div>
    {out.forced ? <Banner tone="muted">开发环境强制使用 {out.forced}，下面的设置暂时不起作用。</Banner> : null}
    <div className="stack">{MODEL_SLOTS.map((slot) => <Field key={slot} label={terms.modelSlot[slot]} hint={`${terms.modelSlotHint[slot]}。当前：${out.effective[slot] || "（没有可用的）"}${out.configured[slot] ? "" : `（${terms.modelAuto}）`}`}>
      <ModelInput value={d[slot]} placeholder={`${terms.modelAuto}：${out.effective[slot] || "无"}`} onChange={(v) => { auto.edit({ ...d, [slot]: v }); }} />
    </Field>)}</div>
  </section>;
}

const MEDIA_PURPOSES = [
  { key: "portrait", label: "画像" }, { key: "scene", label: "场景图" }, { key: "cover", label: "封面" },
  { key: "bgm", label: "配乐" }, { key: "ambience", label: "环境音" }, { key: "sfx", label: "音效" }, { key: "voice", label: "配音" },
] as const;

const mediaOption = (m: SettingsMediaModel, current: string | undefined) => ({ value: m.id, label: `${m.id}${m.local ? " · 本地" : ""}${m.availability?.ok === false ? " · 暂不可用" : ""}`, disabled: m.availability?.ok === false && m.id !== current });

function MediaRoutingForm({ routing, catalog }: { routing: MediaRoutingSettings; catalog: SettingsMediaModel[] }) {
  const c = useClient();
  const auto = useAutoSave(routing, (draft: MediaRoutingSettings) => c.PUT("/settings/media-routing", { body: { ...draft, fallbacks: Object.fromEntries(Object.entries(draft.fallbacks).map(([model, list]) => [model, list.filter(Boolean)])) } }), {
    invalidate: [["settings", "media-routing"]],
  });
  const d = auto.value;
  const choose = (purpose: string, value: string) => { auto.commit({ ...d, purpose_model: Object.fromEntries(Object.entries({ ...d.purpose_model, [purpose]: value }).filter(([, model]) => model)) }); };
  return <section className="panel" onBlur={auto.flush}>
    <div className="section-heading"><div><h2>图像与音频模型</h2><small className="muted">每种用途使用的模型；留空时自动选择可用的服务。</small></div><SaveStatus state={auto.state} /></div>
    <div className="form-grid">{MEDIA_PURPOSES.map((purpose) => <Field key={purpose.key} label={purpose.label}>
      <Select value={d.purpose_model[purpose.key] ?? ""} placeholder="自动选择" options={catalog.filter((m) => supportsMediaPurpose(m, purpose.key) || m.id === d.purpose_model[purpose.key]).map((m) => mediaOption(m, d.purpose_model[purpose.key]))} onChange={(value) => { choose(purpose.key, value); }} />
    </Field>)}</div>
    <Toggle checked={d.prefer_local} onChange={(prefer_local) => { auto.commit({ ...d, prefer_local }); }} label="自动选择时优先使用本地服务" />
    <Collapsible summary="备用模型">
      <p className="muted">主要服务不可用时，按填写顺序尝试备用模型。多个名称用逗号分隔。</p>
      <div className="form-grid">{catalog.map((model) => <Field key={model.id} label={model.id}><TextInput value={(d.fallbacks[model.id] ?? []).join(", ")} placeholder="provider:model, provider:model" onChange={(value) => { auto.edit({ ...d, fallbacks: { ...d.fallbacks, [model.id]: value.split(",").map((v) => v.trim()) } }); }} /></Field>)}</div>
    </Collapsible>
  </section>;
}

/** 模型分配：文本的三个默认模型与图像、音频的各用途放在一处。 */
export function ModelsSection() {
  const defaults = useModelDefaults();
  const routing = useMediaRouting();
  const media = useSettingsMediaModels();
  const catalog = useMemo(() => media.data ?? [], [media.data]);
  return <div className="stack">
    <QueryState q={defaults}>{(out) => <TextModelDefaults out={out} />}</QueryState>
    <QueryState q={routing}>{(r) => <QueryState q={media}>{() => <MediaRoutingForm routing={r} catalog={catalog} />}</QueryState>}</QueryState>
  </div>;
}

