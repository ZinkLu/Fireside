// glossary-exception: 本页允许出现"模型"（06-glossary §7 登记的例外）。
import type { Preferences, ProviderTestResult, ProviderView, RoutingPolicy } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Banner, Button, Field, List, Select, Table, Tabs, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useSearchParams } from "react-router";
import { useMoney } from "../entities/money";
import { useDoctor, useGlobalUsage, useModels, usePreferences, useProviders, useRouting } from "../entities/settings";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { useDraft } from "../shared/ui/useDraft";

type Section = "keys" | "models" | "appearance" | "usage" | "data";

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

function ModelsSection() {
  const c = useClient();
  const models = useModels();
  const routing = useRouting();
  const [r, setR] = useDraft<RoutingPolicy | null>(routing.data ?? null);
  const save = useAction(() => c.PUT("/settings/routing", { body: r }), { invalidate: [qk.settings("routing")], successText: "已保存" });
  const modelOpts = (models.data ?? []).map((m) => ({ value: m.id, label: `${m.id}（${m.provider}）` }));
  return (
    <>
      <h3>{terms.tierRouting}</h3>
      {r ? (
        <>
          <Table
            rows={Object.entries(r.purpose_tier ?? {})}
            rowKey={([p]) => p}
            columns={[
              { key: "p", header: "用途", render: ([p]) => p },
              { key: "t", header: "档位", render: ([p, t]) => <Select value={t} options={TIERS} onChange={(v) => { setR({ ...r, purpose_tier: { ...r.purpose_tier, [p]: v } }); }} /> },
            ]}
          />
          <Table
            rows={Object.entries(r.tier_model ?? {})}
            rowKey={([t]) => t}
            columns={[
              { key: "t", header: "档位", render: ([t]) => TIERS.find((x) => x.value === t)?.label ?? t },
              { key: "m", header: "具体模型", render: ([t, m]) => <Select value={m} options={modelOpts.length ? modelOpts : [{ value: m, label: m }]} onChange={(v) => { setR({ ...r, tier_model: { ...r.tier_model, [t]: v } }); }} /> },
            ]}
          />
          <Button loading={save.isPending} onClick={() => { save.mutate(); }}>保存</Button>
        </>
      ) : null}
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
          { key: "appearance", label: "外观 · 我 · 货币" },
          { key: "usage", label: terms.usageMonth },
          { key: "data", label: "数据在哪" },
        ]}
      >
        {section === "keys" ? <KeysSection /> : null}
        {section === "models" ? <ModelsSection /> : null}
        {section === "appearance" ? <AppearanceSection /> : null}
        {section === "usage" ? <UsageSection /> : null}
        {section === "data" ? <DataSection /> : null}
      </Tabs>
    </main>
  );
}
