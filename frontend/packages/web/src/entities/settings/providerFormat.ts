// glossary-exception: Provider and model formatting helpers for global settings.
import type { ModelSpec, ProviderTestResult, ProviderView, UsageRecord } from "@fireside/api-client";

const PROVIDER_BRANDS = new Map<string, string>(Object.entries({
  anthropic: "Anthropic",
  openai: "OpenAI",
  google: "Google Gemini",
  gemini: "Google Gemini",
  deepseek: "DeepSeek",
  openrouter: "OpenRouter",
  ollama: "Ollama",
  lmstudio: "LM Studio",
  xai: "xAI",
  moonshot: "Moonshot",
  zhipu: "智谱 AI",
  dashscope: "通义千问",
  qwen: "通义千问",
  groq: "Groq",
  mistral: "Mistral",
  cohere: "Cohere",
  together: "Together",
  fireworks: "Fireworks",
  perplexity: "Perplexity",
  bedrock: "Amazon Bedrock",
  vertex: "Google Vertex",
  minimax: "MiniMax",
  ark: "火山引擎",
  volcengine: "火山引擎",
  siliconflow: "硅基流动",
  test: "离线测试服务",
} satisfies Record<string, string>));

const DEFAULT_ENDPOINTS = new Map<string, string>(Object.entries({
  anthropic: "api.anthropic.com",
  openai: "api.openai.com",
  google: "generativelanguage.googleapis.com",
  gemini: "generativelanguage.googleapis.com",
  deepseek: "api.deepseek.com",
  openrouter: "openrouter.ai",
  ollama: "127.0.0.1:11434",
} satisfies Record<string, string>));

const DOCTOR_CHECK_LABELS = new Map<string, string>(Object.entries({
  config: "配置文件",
  database: "数据库",
  sqlite: "数据库",
  migrations: "数据库迁移",
  media: "素材存储",
  storage: "存储空间",
  secrets: "密钥文件权限",
  providers: "模型服务配置",
  workspace: "工作区目录",
  rules: "规则资料",
  samples: "示例模组",
  disk: "磁盘空间",
} satisfies Record<string, string>));

export type ProviderStatusTone = "idle" | "ready" | "ok" | "timeout" | "error";

export interface ProviderStatusInfo {
  tone: ProviderStatusTone;
  label: string;
}

export interface DailyUsageBucket {
  key: string;
  label: string;
  calls: number;
  tokens: number;
  costMicros: number;
  pct: number;
}

export function isLocalService(p: Pick<ProviderView, "kind">): boolean {
  return p.kind === "openai_compatible";
}

export function isProviderConfigured(p: Pick<ProviderView, "has_key" | "kind">): boolean {
  return p.has_key || isLocalService(p);
}

/** Display canonical capitalization for known model providers and readable titles for custom services. */
export function providerDisplayName(name: string): string {
  const normalized = name.trim().toLowerCase();
  const known = PROVIDER_BRANDS.get(normalized);

  if (known) return known;

  const stripped = name.trim().replace(/^openai_compatible:/i, "");

  return stripped
    .split(/[-_\s]+/)
    .flatMap((word) => {
      if (!word) return [];

      return [word.length <= 2 ? word.toUpperCase() : word[0].toUpperCase() + word.slice(1)];
    })
    .join(" ") || name;
}

/** Compact endpoint host + key summary for the provider card row. */
export function providerEndpointSummary(p: Pick<ProviderView, "name" | "kind" | "base_url" | "has_key" | "key_masked">): string {
  const host = extractEndpointHost(p.base_url) ?? DEFAULT_ENDPOINTS.get(p.name.trim().toLowerCase()) ?? (isLocalService(p) ? "本地兼容接口" : "官方接口");

  if (p.has_key && p.key_masked) return `${host} · ${p.key_masked}`;

  if (isLocalService(p)) return `${host} · 无需密钥`;

  return host;
}

function extractEndpointHost(url: string | null | undefined): string | null {
  const raw = url?.trim();

  if (!raw) return null;

  try {
    const parsed = new URL(raw);
    const path = parsed.pathname && parsed.pathname !== "/" ? parsed.pathname.replace(/\/+$/, "") : "";

    return `${parsed.host}${path}`;
  } catch {
    return raw.replace(/^https?:\/\//, "").replace(/\/+$/, "");
  }
}

function isTimeoutDetail(detail: string | null | undefined): boolean {
  if (!detail) return false;

  return /timeout|timed?\s*out|deadline|超时/i.test(detail);
}

export function providerStatus(p: Pick<ProviderView, "has_key" | "kind" | "availability">, testResult?: ProviderTestResult | null): ProviderStatusInfo {
  const probe = testResult ?? p.availability;

  if (!isProviderConfigured(p)) return { tone: "idle", label: "未配置" };

  if (probe) {
    if (probe.ok) {
      return {
        tone: "ok",
        label: probe.latency_ms !== null && probe.latency_ms !== undefined ? `已连通 · ${String(probe.latency_ms)}ms` : "已连通",
      };
    }

    if (isTimeoutDetail(probe.detail)) return { tone: "timeout", label: "超时" };

    return { tone: "error", label: "连接异常" };
  }

  return { tone: "ready", label: "已配置" };
}

/** Pick the preferred default text model belonging to a given provider. */
export function pickProviderDefaultModel(providerName: string, models: readonly ModelSpec[]): ModelSpec | undefined {
  const lower = providerName.trim().toLowerCase();

  const candidates = models.filter((model) => {
    const modelProvider = model.provider.trim().toLowerCase();

    return modelProvider === lower || modelProvider === `openai_compatible:${lower}` || model.id.toLowerCase().startsWith(`${lower}:`);
  });

  if (candidates.length === 0) return undefined;

  const tierRank = (tier: ModelSpec["tier"]): number => {
    switch (tier) {
      case "standard": return 0;
      case "strong": return 1;
      case "local": return 2;
      case "cheap": return 3;
    }
  };

  return [...candidates].sort((a, b) => {
    const autoDiff = Number(b.auto !== false) - Number(a.auto !== false);

    if (autoDiff !== 0) return autoDiff;

    const availDiff = Number(b.availability?.ok === true) - Number(a.availability?.ok === true);

    if (availDiff !== 0) return availDiff;

    return tierRank(a.tier) - tierRank(b.tier);
  }).at(0);
}

export function isProviderDefault(providerName: string, effectiveDefault: string | null | undefined): boolean {
  if (!effectiveDefault) return false;

  const lower = providerName.trim().toLowerCase();
  const value = effectiveDefault.trim().toLowerCase();

  return value.startsWith(`${lower}:`) || value.startsWith(`openai_compatible:${lower}:`);
}

function localDateKey(date: Date): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");

  return `${String(y)}-${m}-${d}`;
}

/** Aggregate usage records into daily CSS bar-chart buckets. */
export function buildDailyUsage(records: readonly UsageRecord[], period: string, now: Date = new Date()): DailyUsageBucket[] {
  const span = period === "week" ? 7 : 14;
  const end = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const byDay = new Map<string, { calls: number; tokens: number; costMicros: number }>();

  for (let offset = span - 1; offset >= 0; offset -= 1) {
    const day = new Date(end);
    day.setDate(end.getDate() - offset);
    byDay.set(localDateKey(day), { calls: 0, tokens: 0, costMicros: 0 });
  }

  for (const record of records) {
    if (!record.created_at) continue;

    const parsed = new Date(record.created_at);

    if (Number.isNaN(parsed.getTime())) continue;

    const key = localDateKey(parsed);
    const entry = byDay.get(key);

    if (!entry) continue;

    entry.calls += 1;
    entry.tokens += (record.tokens_in ?? 0) + (record.tokens_out ?? 0);
    entry.costMicros += record.cost_usd_micros ?? 0;
  }

  const rows = [...byDay.entries()].map(([key, stats]) => {
    const [, month, day] = key.split("-");

    return {
      key,
      label: `${String(Number(month))}/${String(Number(day))}`,
      calls: stats.calls,
      tokens: stats.tokens,
      costMicros: stats.costMicros,
      pct: 0,
    };
  });

  const maxCalls = Math.max(0, ...rows.map((row) => row.calls));

  return rows.map((row) => ({
    ...row,
    pct: maxCalls > 0 ? Math.round((row.calls / maxCalls) * 100) : 0,
  }));
}

export function doctorCheckLabel(name: string): string {
  return DOCTOR_CHECK_LABELS.get(name.trim().toLowerCase()) ?? name;
}
