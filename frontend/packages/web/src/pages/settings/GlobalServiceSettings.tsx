// glossary-exception: Global provider and model settings.
import type { ModelDefaults, ModelDefaultsOut, ModelSpec, ProviderInput, ProviderTestResult, ProviderView } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Banner, Button, Field, Icon, Tag, TextInput } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { useModelDefaults, useModels, useProviders } from "../../entities/settings/settings";
import { ModelInput } from "../../features/ModelInput";
import { saveOwnerPassphrase, useClient, useOwnerPassphrase } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { GLOBAL_SETTINGS_SECTIONS, globalSettingsPath } from "../../shared/modules";
import { QueryState } from "../../shared/ui/QueryState";
import { SaveStatus } from "../../shared/ui/SaveStatus";
import { useAutoSave } from "../../shared/ui/useAutoSave";
import {
  isProviderConfigured,
  isProviderDefault,
  pickProviderDefaultModel,
  providerDisplayName,
  providerEndpointSummary,
  providerStatus,
} from "../../entities/settings/providerFormat";

const providerKey = (p: ProviderView) => `${p.name}|${p.base_url ?? ""}`;
const PROVIDER_INVALIDATE = [qk.settings("providers"), qk.models(), qk.agentLoops()];
const validUrl = (v: string) => !v.trim() || /^https?:\/\//.test(v.trim());

function testSummary(result: ProviderTestResult): string {
  return result.ok
    ? `连接正常${result.latency_ms === undefined || result.latency_ms === null ? "" : ` · ${String(result.latency_ms)} 毫秒`}`
    : `暂不可用 · ${result.detail ?? "请检查服务地址与 API 密钥"}`;
}

/** Three-step onboarding card shown when no model provider is configured yet. */
function FirstFireGuide({ onPickFirst }: { onPickFirst: () => void }) {
  return (
    <section className="first-fire-card" aria-label="首次生火引导">
      <div className="first-fire-card__head">
        <span className="first-fire-card__mark" aria-hidden="true">
          <Icon name="flame" size={18} />
        </span>
        <div>
          <h3>点亮炉火 · 三步接通模型服务</h3>
          <p className="muted">配好任意一家模型服务或本地兼容接口后，AI 就能担任 GM、同伴或创作助手。</p>
        </div>
      </div>
      <ol className="first-fire-steps">
        <li className="first-fire-step">
          <span className="first-fire-step__num" aria-hidden="true">①</span>
          <div className="first-fire-step__body">
            <strong>选服务商</strong>
            <p>点开下方你手头有密钥的服务商卡片，或通过底部虚线卡添加本地兼容服务。</p>
            <Button size="sm" variant="ghost" onClick={onPickFirst}>展开第一张服务卡</Button>
          </div>
        </li>
        <li className="first-fire-step">
          <span className="first-fire-step__num" aria-hidden="true">②</span>
          <div className="first-fire-step__body">
            <strong>粘贴密钥并测试</strong>
            <p>粘贴 API 密钥后失焦自动保存，再点右侧测试图标确认连通状态。</p>
          </div>
        </li>
        <li className="first-fire-step">
          <span className="first-fire-step__num" aria-hidden="true">③</span>
          <div className="first-fire-step__body">
            <strong>选默认模型</strong>
            <p>直接点服务卡上的「设为默认」，或前往模型分配细调主模型与轻量模型。</p>
            <Link className="fs-text-link" to={globalSettingsPath("models")}>前往模型分配 →</Link>
          </div>
        </li>
      </ol>
    </section>
  );
}

/** Business-card row for one provider; expands inline to edit endpoint and key. */
function ProviderCard({
  p,
  open,
  onToggle,
  isDefault,
  defaultCandidate,
  cheapConfigured,
}: {
  p: ProviderView;
  open: boolean;
  onToggle: () => void;
  isDefault: boolean;
  defaultCandidate?: ModelSpec;
  cheapConfigured: string;
}) {
  const c = useClient();
  const brand = providerDisplayName(p.name);
  const put = (body: Omit<ProviderInput, "name">) => c.PUT("/settings/providers", { body: { providers: [{ name: p.name, ...body }] } });
  const url = useAutoSave(p.base_url ?? "", (v: string) => put({ base_url: v.trim() || undefined }), { invalidate: PROVIDER_INVALIDATE, valid: validUrl });
  const [key, setKey] = useState("");
  const saveKey = useAction(() => put({ api_key: key.trim() }), { invalidate: PROVIDER_INVALIDATE, successText: `${brand} 的 API 密钥已保存`, onSuccess: () => { setKey(""); } });
  const [result, setResult] = useState<ProviderTestResult | null>(null);
  const test = useAction(() => c.POST<ProviderTestResult>(`/settings/providers/${encodeURIComponent(p.name)}/test`), { invalidate: [qk.models(), qk.settings("providers")], onSuccess: setResult });

  const setDefault = useAction(
    () => {
      if (!defaultCandidate) throw new Error("No model available for provider");

      return c.PUT<ModelDefaultsOut>("/settings/model-defaults", { body: { default: defaultCandidate.id, cheap: cheapConfigured } });
    },
    {
      invalidate: [qk.settings("model-defaults"), qk.agentTemplates(), qk.agentLoops()],
      successText: `已将 ${brand} 设为默认服务`,
    },
  );

  const status = providerStatus(p, result);
  const endpoint = providerEndpointSummary(p);
  const configured = isProviderConfigured(p);
  const defaultDisabledReason = !configured ? "请先配置密钥或本地服务地址" : !defaultCandidate ? "尚未发现该服务下的可用模型" : undefined;

  return (
    <article className={`provider-card${open ? " is-open" : ""}`}>
      <div className="provider-card__head">
        <Button variant="ghost" className="provider-card__summary" aria-expanded={open} onClick={onToggle}>
          <span className="provider-card__identity">
            <strong className="provider-card__brand">{brand}</strong>
            <span className={`provider-status is-${status.tone}`}>
              <i className="provider-status__dot" aria-hidden="true" />
              <span>{status.label}</span>
            </span>
          </span>
          <small className="provider-card__endpoint">{endpoint}</small>
        </Button>

        <div className="provider-card__actions">
          {saveKey.isPending ? <SaveStatus state="saving" /> : url.state === "idle" ? null : <SaveStatus state={url.state} />}
          {isDefault ? (
            <Tag tone="accent">当前默认</Tag>
          ) : (
            <Button
              size="sm"
              variant="ghost"
              disabledReason={defaultDisabledReason}
              loading={setDefault.isPending}
              onClick={() => { setDefault.mutate(); }}
            >
              设为默认
            </Button>
          )}
          <Button
            size="sm"
            variant="ghost"
            icon
            loading={test.isPending}
            aria-label={`测试 ${brand} 连接`}
            title="测试连接"
            onClick={() => { setResult(null); test.mutate(); }}
          >
            <Icon name="refresh" size={15} />
          </Button>
          <Button
            size="sm"
            variant="ghost"
            icon
            className={`provider-card__chevron${open ? " is-open" : ""}`}
            aria-label={open ? `收起 ${brand} 配置` : `展开 ${brand} 配置`}
            aria-expanded={open}
            onClick={onToggle}
          >
            <Icon name="chevron" size={15} />
          </Button>
        </div>
      </div>

      {open ? (
        <div className="provider-card__body" onBlur={url.flush}>
          <div className="form-grid">
            <Field label="服务地址" error={validUrl(url.value) ? undefined : "地址需要以 http:// 或 https:// 开头。"}>
              <TextInput value={url.value} onChange={url.edit} placeholder="https://…" />
            </Field>
            <Field label={p.has_key ? "更换 API 密钥" : "API 密钥"}>
              <TextInput
                type="password"
                value={key}
                onChange={setKey}
                onBlur={() => { if (key.trim() && !saveKey.isPending) saveKey.mutate(); }}
                autoComplete="new-password"
                placeholder="粘贴 API 密钥"
              />
            </Field>
          </div>
        </div>
      ) : null}

      {result ? <p className="muted provider-card__note" role="status">{testSummary(result)}</p> : null}
      {test.isError ? <Banner tone="danger">{errorText(test.error)}</Banner> : null}
    </article>
  );
}

/** Fixed dashed card at the bottom of the provider list for local / OpenAI-compatible services. */
function AddServiceCard() {
  const c = useClient();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [key, setKey] = useState("");

  const add = useAction(
    () => c.PUT("/settings/providers", { body: { providers: [{ name: name.trim(), base_url: baseUrl.trim(), api_key: key || undefined }] } }),
    {
      invalidate: PROVIDER_INVALIDATE,
      onSuccess: () => { setName(""); setBaseUrl(""); setKey(""); setOpen(false); },
      successText: "服务已添加",
    },
  );

  return (
    <article className={`provider-add-card${open ? " is-open" : ""}`}>
      <Button variant="ghost" className="provider-add-card__trigger" aria-expanded={open} onClick={() => { setOpen((prev) => !prev); }}>
        <span className="provider-add-card__icon" aria-hidden="true">
          <Icon name="plus" size={16} />
        </span>
        <span className="provider-add-card__copy">
          <strong>添加本地或兼容服务</strong>
          <small>接通 Ollama、LM Studio 或兼容 OpenAI 协议的自定义地址</small>
        </span>
      </Button>
      {open ? (
        <div className="provider-add-card__body stack">
          <div className="form-grid">
            <Field label="服务名称"><TextInput value={name} onChange={setName} placeholder="例如 local-studio" /></Field>
            <Field label="服务地址"><TextInput value={baseUrl} onChange={setBaseUrl} placeholder="http://127.0.0.1:11434/v1" /></Field>
            <Field label="API 密钥（可选）"><TextInput type="password" value={key} onChange={setKey} autoComplete="new-password" placeholder="本地服务通常无需填写" /></Field>
          </div>
          <div className="toolbar">
            <Button variant="primary" disabled={!name.trim() || !/^https?:\/\//.test(baseUrl.trim())} loading={add.isPending} onClick={() => { add.mutate(); }}>添加服务</Button>
            <Button variant="ghost" onClick={() => { setOpen(false); }}>取消</Button>
          </div>
        </div>
      ) : null}
    </article>
  );
}

/** Enter the access passphrase when the server requires owner authentication (rendered under 通用 › 安全). */
export function OwnerPassphrase() {
  const saved = useOwnerPassphrase();
  const [value, setValue] = useState(saved ?? "");
  const [note, setNote] = useState("");

  const apply = () => {
    saveOwnerPassphrase(value);
    setNote(value.trim() ? "已保存。刷新页面后生效于所有请求。" : "已清除，本机访问将按默认身份判定。");
  };

  return (
    <div className="stack">
      <div>
        <h3>房主口令</h3>
        <p className="muted">当服务端启用了房主认证时，在这里填写访问口令以管理工作区与对局。</p>
      </div>
      <Field label="访问口令">
        <TextInput type="password" value={value} onChange={setValue} autoComplete="off" placeholder="输入房主访问口令" />
      </Field>
      <div className="toolbar">
        <Button variant="primary" onClick={apply}>保存</Button>
        {saved ? <Button onClick={() => { setValue(""); saveOwnerPassphrase(""); setNote("已清除。"); }}>清除</Button> : null}
      </div>
      {note ? <p className="muted" role="status">{note}</p> : null}
    </div>
  );
}

/** List configured providers first as business-card rows, with first-run guide and fixed dashed add card. */
export function ServicesSection() {
  const q = useProviders();
  const defaults = useModelDefaults();
  const models = useModels();
  const [expanded, setExpanded] = useState<string | null>(null);

  const effectiveDefault = defaults.data?.forced ?? defaults.data?.configured.default ?? defaults.data?.effective.default ?? "";
  const cheapConfigured = defaults.data?.configured.cheap ?? "";
  const allModels = models.data ?? [];

  return (
    <section className="panel">
      <div className="section-heading"><div><h2>{GLOBAL_SETTINGS_SECTIONS.services.label}</h2></div></div>
      <QueryState q={q}>{(all) => {
        const ready = all.filter(isProviderConfigured);
        const rest = all.filter((p) => !isProviderConfigured(p));
        const ordered = [...ready, ...rest];

        return (
          <div className="stack">
            {ready.length === 0 ? (
              <FirstFireGuide onPickFirst={() => {
                const first = ordered.at(0);

                if (first) setExpanded(providerKey(first));
              }} />
            ) : null}
            <div className="provider-card-list">
              {ordered.map((p) => {
                const key = providerKey(p);

                return (
                  <ProviderCard
                    key={key}
                    p={p}
                    open={expanded === key}
                    onToggle={() => { setExpanded((prev) => prev === key ? null : key); }}
                    isDefault={isProviderDefault(p.name, effectiveDefault)}
                    defaultCandidate={pickProviderDefaultModel(p.name, allModels)}
                    cheapConfigured={cheapConfigured}
                  />
                );
              })}
              <AddServiceCard />
            </div>
          </div>
        );
      }}</QueryState>
    </section>
  );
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

  return (
    <section className="panel" onBlur={auto.flush}>
      <div className="section-heading"><div><h2>{GLOBAL_SETTINGS_SECTIONS.models.label}</h2></div><SaveStatus state={auto.state} /></div>
      {out.forced ? <Banner tone="muted">开发环境强制使用 {out.forced}</Banner> : null}
      <div className="stack">
        {MODEL_SLOTS.map((slot) => (
          <Field key={slot} label={terms.modelSlot[slot]} hint={`当前：${out.effective[slot] || "无"}${out.configured[slot] ? "" : `（${terms.modelAuto}）`}`}>
            <ModelInput value={d[slot]} placeholder={`${terms.modelAuto}：${out.effective[slot] || "无"}`} onChange={(v) => { auto.edit({ ...d, [slot]: v }); }} />
          </Field>
        ))}
      </div>
    </section>
  );
}
