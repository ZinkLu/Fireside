// glossary-exception: 模型目录只在全局设置的"模型选择"分区与模型选择框渲染（06-glossary §7 例外 1 / D-057）。
import type { ModelSpec } from "@fireside/api-client";

/** 上下文 / 输出上限的读法：1_000_000 → "100 万"，128_000 → "12.8 万"，8_191 → "8,191"。 */
export function formatTokenLimit(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n) || n <= 0) return "—";
  if (n < 10_000) return n.toLocaleString("en-US");
  return `${String(Math.round(n / 1_000) / 10)} 万`;
}

const CAPABILITY_LABELS: [capability: string, label: string][] = [
  ["tools", "工具调用"], ["json_schema", "结构化输出"], ["vision", "看图"], ["reasoning", "推理"], ["embeddings", "语义检索"],
];

/** Fireside 实际会用到的能力（来自目录规格，不是 models.dev 的原始标记）。 */
export function modelCapabilityLabels(model: Pick<ModelSpec, "capabilities">): string[] {
  const caps = new Set(model.capabilities ?? []);
  return CAPABILITY_LABELS.filter(([cap]) => caps.has(cap)).map(([, label]) => label);
}

/** 每百万字符的价格，一行一项；未知价格不显示成免费。 */
export function modelPriceLines(model: Pick<ModelSpec, "price_in" | "price_out" | "local">, money: (micros: number) => string): string[] {
  const { price_in: input, price_out: output } = model;
  if (model.local === true || (input === 0 && output === 0)) return ["免费"];
  if (input === null || input === undefined || output === null || output === undefined) return ["价格未知"];
  if (output === 0) return [`输入 ${money(input)}`];
  return [`输入 ${money(input)}`, `输出 ${money(output)}`];
}

export function modelStatusLabel(status: string | undefined): string {
  if (status === "deprecated") return "已停用";
  if (status === "alpha" || status === "beta") return "测试版";
  return "";
}

export interface ModelFilter {
  query: string;
  provider: string; // "" = 全部
  onlyAvailable: boolean;
  showDeprecated: boolean;
}

/** 搜索名称 / id / 系列；已停用的默认收起，但参与自动挑选的总是显示。 */
export function filterModels<T extends ModelSpec>(models: readonly T[], filter: ModelFilter): T[] {
  const q = filter.query.trim().toLowerCase();
  return models.filter((m) => {
    if (filter.provider && m.provider !== filter.provider) return false;
    if (filter.onlyAvailable && m.availability?.ok !== true) return false;
    if (!filter.showDeprecated && m.info?.status === "deprecated" && m.auto !== true) return false;
    if (!q) return true;
    return [m.id, m.provider, m.info?.name ?? "", m.info?.family ?? ""].some((text) => text.toLowerCase().includes(q));
  });
}

/** 参与自动挑选的在前（保持目录顺序），其余按提供方、发布日期新到旧排列。 */
export function sortModels<T extends ModelSpec>(models: readonly T[]): T[] {
  const curated = models.filter((m) => m.auto !== false);
  const rest = models.filter((m) => m.auto === false).sort((a, b) =>
    a.provider.localeCompare(b.provider)
    || (b.info?.release_date ?? "").localeCompare(a.info?.release_date ?? "")
    || a.id.localeCompare(b.id));
  return [...curated, ...rest];
}

export function modelProviders(models: readonly Pick<ModelSpec, "provider">[]): string[] {
  return [...new Set(models.map((m) => m.provider))].sort((a, b) => a.localeCompare(b));
}
