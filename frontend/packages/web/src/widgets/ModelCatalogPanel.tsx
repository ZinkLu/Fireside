// glossary-exception: Model catalog terminology is limited to global settings.
import type { ModelSpec } from "@fireside/api-client";
import { filterModels, formatTokenLimit, modelCapabilityLabels, modelPriceLines, modelProviders, modelStatusLabel, sortModels } from "@fireside/domain";
import { Tag, Banner, Button, Select, Table, Toggle } from "@fireside/ui";
import { useState } from "react";
import { useMoney } from "../entities/settings/money";
import { useModelCatalog, useModels } from "../entities/settings/settings";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { SearchField } from "../shared/ui/SearchField";
import { GLOBAL_SETTINGS_SECTIONS } from "../shared/modules";
import { providerDisplayName } from "../entities/settings/providerFormat";

const TIER_LABELS: Readonly<Record<ModelSpec["tier"], string>> = { strong: "高能力", standard: "标准", cheap: "经济", local: "本地" };

function availabilityLabel(m: ModelSpec): string {
  if (m.availability?.ok === true) return "可用";

  return m.availability?.detail === "missing_key" ? "缺少 API 密钥" : "暂不可用";
}

function ModelName({ m }: { m: ModelSpec }) {
  const status = modelStatusLabel(m.info?.status);
  const name = m.info?.name;
  const dates = [m.info?.release_date ? `发布 ${m.info.release_date}` : "", m.info?.knowledge ? `知识截至 ${m.info.knowledge}` : ""].filter(Boolean).join(" · ");

  return <>
    <div className="model-catalog-name">
      <strong>{name ?? m.id}</strong>
      {m.auto !== false ? <Tag>自动挑选 · {TIER_LABELS[m.tier]}</Tag> : null}
      {status ? <Tag tone={m.info?.status === "deprecated" ? "warning" : "info"}>{status}</Tag> : null}
    </div>
    {name ? <code className="model-catalog-id">{m.id}</code> : null}
    {dates ? <small className="model-catalog-sub">{dates}</small> : null}
  </>;
}

function sourceLine(origin: "snapshot" | "cache", fetchedAt: string | null): string {
  if (!fetchedAt) return "资料来自 models.dev";
  const at = new Date(fetchedAt);

  return origin === "cache"
    ? `资料来自 models.dev · 更新于 ${at.toLocaleString("zh-CN", { year: "numeric", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })}`
    : `资料来自 models.dev · 随版本附带（${at.toLocaleDateString("zh-CN")}）`;
}

/** Model prices and capabilities come from models.dev. Updating the catalog is an explicit network request. */
export function ModelCatalogPanel() {
  const c = useClient();
  const models = useModels();
  const catalog = useModelCatalog();
  const { money } = useMoney();
  const [query, setQuery] = useState("");
  const [provider, setProvider] = useState("");
  const [onlyAvailable, setOnlyAvailable] = useState(false);
  const [showDeprecated, setShowDeprecated] = useState(false);

  const refresh = useAction(() => c.POST("/settings/model-catalog/refresh"), {
    invalidate: [qk.models(), qk.settings("model-catalog"), qk.settings("model-defaults")],
    successText: "模型资料已更新",
    onError: () => true, // 下方横幅说明原因，不另弹通知
  });

  return <section className="panel model-catalog">
    <div className="section-heading">
      <div><h2>{GLOBAL_SETTINGS_SECTIONS.catalog.label}</h2><small className="muted">{catalog.data ? sourceLine(catalog.data.origin, catalog.data.fetched_at ?? null) : "models.dev"}</small></div>
      <Button loading={refresh.isPending} onClick={() => { refresh.mutate(); }}>从 models.dev 更新</Button>
    </div>
    {refresh.isError ? <Banner tone="danger">暂时没能从 models.dev 更新，目录保持不变。请检查网络后重试。</Banner> : null}
    <QueryState q={models}>{(all) => {
      const rows = sortModels(filterModels(all, { query, provider, onlyAvailable, showDeprecated }));

      return <>
        <div className="toolbar model-catalog-filters">
          <SearchField value={query} onChange={setQuery} label="搜索模型" placeholder="搜索名称或 id" />
          <Select aria-label="按提供方筛选" value={provider} placeholder="全部提供方" options={modelProviders(all).map((p) => ({ value: p, label: providerDisplayName(p) }))} onChange={setProvider} />
          <div className="model-catalog-toggles">
            <Toggle checked={onlyAvailable} onChange={setOnlyAvailable} label="只看可用" />
            <Toggle checked={showDeprecated} onChange={setShowDeprecated} label="显示已停用" />
          </div>
        </div>
        <div className="model-catalog-table">
          <Table rows={rows} rowKey={(m) => m.id} empty={all.length ? "没有符合条件的模型。" : "尚未发现可用模型，请先在「模型服务」里配置文本服务。"} columns={[
            { key: "id", header: "模型", render: (m) => <ModelName m={m} /> },
            { key: "p", header: "提供方", render: (m) => providerDisplayName(m.provider) },
            { key: "limit", header: "上下文 / 输出", render: (m) => `${formatTokenLimit(m.context_window)} / ${formatTokenLimit(m.max_output_tokens)}` },
            { key: "price", header: "价格（每百万词元）", render: (m) => <>{modelPriceLines(m, money).map((line) => <span key={line} className="model-catalog-line">{line}</span>)}{m.info?.price_cache_read !== null && m.info?.price_cache_read !== undefined ? <small className="muted model-catalog-sub">缓存读取 {money(m.info.price_cache_read)}</small> : null}</> },
            { key: "caps", header: "能力", render: (m) => <span className="model-catalog-caps">{modelCapabilityLabels(m).join(" · ") || "—"}</span> },
            { key: "a", header: "连接状态", render: (m) => <Tag tone={m.availability?.ok === true ? "success" : "muted"}>{availabilityLabel(m)}</Tag> },
          ]} />
        </div>
        <p className="muted model-catalog-count">显示 {rows.length} / {all.length} 个模型</p>
      </>;
    }}</QueryState>
  </section>;
}
