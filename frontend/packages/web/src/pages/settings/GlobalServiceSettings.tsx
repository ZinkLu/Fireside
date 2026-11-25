// glossary-exception: Global provider and model settings.
import type { ModelDefaults, ModelDefaultsOut, ProviderInput, ProviderTestResult, ProviderView } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Banner, Button, Collapsible, Field, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useModelDefaults, useProviders } from "../../entities/settings/settings";
import { ModelInput } from "../../features/ModelInput";
import { useClient, useOwnerPassphrase, saveOwnerPassphrase } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { QueryState } from "../../shared/ui/QueryState";
import { SaveStatus } from "../../shared/ui/SaveStatus";
import { useAutoSave } from "../../shared/ui/useAutoSave";
import { GLOBAL_SETTINGS_SECTIONS } from "../../shared/modules";

const isLocalService = (p: ProviderView) => p.kind === "openai_compatible";
const isConfigured = (p: ProviderView) => p.has_key || isLocalService(p);
const providerKey = (p: ProviderView) => `${p.name}|${p.base_url ?? ""}`;
const PROVIDER_INVALIDATE = [qk.settings("providers"), qk.models(), qk.agentLoops()];
const validUrl = (v: string) => !v.trim() || /^https?:\/\//.test(v.trim());

function testSummary(result: ProviderTestResult): string {
  return result.ok ? `连接正常${result.latency_ms === undefined ? "" : ` · ${String(result.latency_ms)} 毫秒`}` : `暂不可用 · ${result.detail ?? "请检查服务地址与 API 密钥"}`;
}

/** Save the provider endpoint or key on blur. Display a masked key after saving. */
function ProviderRow({ p }: { p: ProviderView }) {
  const c = useClient();
  const put = (body: Omit<ProviderInput, "name">) => c.PUT("/settings/providers", { body: { providers: [{ name: p.name, ...body }] } });
  const url = useAutoSave(p.base_url ?? "", (v: string) => put({ base_url: v.trim() || undefined }), { invalidate: PROVIDER_INVALIDATE, valid: validUrl });
  const [key, setKey] = useState("");
  const saveKey = useAction(() => put({ api_key: key.trim() }), { invalidate: PROVIDER_INVALIDATE, successText: `${p.name} 的 API 密钥已保存`, onSuccess: () => { setKey(""); } });
  const [result, setResult] = useState<ProviderTestResult | null>(null);
  const test = useAction(() => c.POST<ProviderTestResult>(`/settings/providers/${encodeURIComponent(p.name)}/test`), { invalidate: [qk.models()], onSuccess: setResult });
  const status = p.has_key ? `API 密钥 ${p.key_masked ?? "已配置"}` : isLocalService(p) ? "本地或兼容服务，可以不填 API 密钥" : "未配置 API 密钥";

  return <article className="settings-section provider-row">
    <div className="section-heading">
      <div><h3>{p.name}</h3><small className="muted">{status}</small></div>
      <div className="toolbar">{saveKey.isPending ? <SaveStatus state="saving" /> : url.state === "idle" ? null : <SaveStatus state={url.state} />}<Button loading={test.isPending} title="测试已保存的配置" onClick={() => { setResult(null); test.mutate(); }}>测试连接</Button></div>
    </div>
    <Collapsible summary="服务地址与 API 密钥">
      <div className="form-grid" onBlur={url.flush}>
        <Field label="服务地址" error={validUrl(url.value) ? undefined : "地址需要以 http:// 或 https:// 开头。"}><TextInput value={url.value} onChange={url.edit} placeholder="https://…" /></Field>
        <Field label={p.has_key ? "更换 API 密钥" : "API 密钥"}><TextInput type="password" value={key} onChange={setKey} onBlur={() => { if (key.trim() && !saveKey.isPending) saveKey.mutate(); }} autoComplete="new-password" placeholder="粘贴 API Key" /></Field>
      </div>
    </Collapsible>
    {result ? <p className="muted" role="status">{testSummary(result)}</p> : null}
    {test.isError ? <Banner tone="danger">{errorText(test.error)}</Banner> : null}
  </article>;
}

function AddService() {
  const c = useClient();
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [key, setKey] = useState("");
  const add = useAction(() => c.PUT("/settings/providers", { body: { providers: [{ name: name.trim(), base_url: baseUrl.trim(), api_key: key || undefined }] } }), { invalidate: PROVIDER_INVALIDATE, onSuccess: () => { setName(""); setBaseUrl(""); setKey(""); }, successText: "服务已添加" });

  return <Collapsible summary="添加本地或兼容服务">
    <div className="stack">
      <div className="form-grid">
        <Field label="服务名称"><TextInput value={name} onChange={setName} placeholder="例如 local-studio" /></Field>
        <Field label="服务地址"><TextInput value={baseUrl} onChange={setBaseUrl} placeholder="http://127.0.0.1:11434/v1" /></Field>
        <Field label="API 密钥（可选）"><TextInput type="password" value={key} onChange={setKey} autoComplete="new-password" placeholder="本地服务通常无需填写" /></Field>
      </div>
      <div><Button variant="primary" disabled={!name.trim() || !/^https?:\/\//.test(baseUrl.trim())} loading={add.isPending} onClick={() => { add.mutate(); }}>添加服务</Button></div>
    </div>
  </Collapsible>;
}

/** Enter the access passphrase when the server requires owner authentication. */
function OwnerPassphrase() {
  const saved = useOwnerPassphrase();
  const [value, setValue] = useState(saved ?? "");
  const [note, setNote] = useState("");

  const apply = () => {
    saveOwnerPassphrase(value);
    setNote(value.trim() ? "已保存。刷新页面后生效于所有请求。" : "已清除，本机访问将按默认身份判定。");
  };

  return <Collapsible summary="房主口令" defaultOpen={Boolean(saved)}>
    <div className="stack">
      <Field label="访问口令">
        <TextInput type="password" value={value} onChange={setValue} autoComplete="off" placeholder="访问口令" />
      </Field>
      <div className="toolbar"><Button variant="primary" onClick={apply}>保存</Button>{saved ? <Button onClick={() => { setValue(""); saveOwnerPassphrase(""); setNote("已清除。"); }}>清除</Button> : null}</div>
      {note ? <p className="muted" role="status">{note}</p> : null}
    </div>
  </Collapsible>;
}

/** List configured providers first and collapse the others. */
export function ServicesSection() {
  const q = useProviders();

  return <section className="panel">
    <div className="section-heading"><div><h2>{GLOBAL_SETTINGS_SECTIONS.services.label}</h2></div></div>
    <OwnerPassphrase />
    <QueryState q={q}>{(all) => {
      const ready = all.filter(isConfigured);
      const rest = all.filter((p) => !isConfigured(p));

      return <>
        {ready.length ? <div className="stack provider-list">{ready.map((p) => <ProviderRow key={providerKey(p)} p={p} />)}</div> : <Banner tone="muted">尚未配置模型服务</Banner>}
        {rest.length ? <Collapsible summary={`未配置的服务（${String(rest.length)}）`} defaultOpen={!ready.length}><div className="stack provider-list">{rest.map((p) => <ProviderRow key={providerKey(p)} p={p} />)}</div></Collapsible> : null}
      </>;
    }}</QueryState>
    <AddService />
  </section>;
}

// Model assignment
const MODEL_SLOTS = ["default", "cheap"] as const;

/** Use an available provider automatically if the default model is empty. */
export function ModelsSection() {
  const defaults = useModelDefaults();

  return <QueryState q={defaults}>{(out) => <TextModelDefaults out={out} />}</QueryState>;
}

function TextModelDefaults({ out }: { out: ModelDefaultsOut }) {
  const c = useClient();

  const auto = useAutoSave(out.configured, (body: ModelDefaults) => c.PUT<ModelDefaultsOut>("/settings/model-defaults", { body: { default: body.default.trim(), cheap: body.cheap.trim() } }), {
    invalidate: [qk.settings("model-defaults"), qk.agentTemplates(), qk.agentLoops()],
  });

  const d = auto.value;

  return <section className="panel" onBlur={auto.flush}>
    <div className="section-heading"><div><h2>{GLOBAL_SETTINGS_SECTIONS.models.label}</h2></div><SaveStatus state={auto.state} /></div>
    {out.forced ? <Banner tone="muted">开发环境强制使用 {out.forced}</Banner> : null}
    <div className="stack">{MODEL_SLOTS.map((slot) => <Field key={slot} label={terms.modelSlot[slot]} hint={`当前：${out.effective[slot] || "无"}${out.configured[slot] ? "" : `（${terms.modelAuto}）`}`}>
      <ModelInput value={d[slot]} placeholder={`${terms.modelAuto}：${out.effective[slot] || "无"}`} onChange={(v) => { auto.edit({ ...d, [slot]: v }); }} />
    </Field>)}</div>
  </section>;
}
