import assert from "node:assert/strict";
import { test } from "node:test";
import {
  buildDailyUsage,
  doctorCheckLabel,
  isProviderConfigured,
  isProviderDefault,
  pickProviderDefaultModel,
  providerDisplayName,
  providerEndpointSummary,
  providerStatus,
} from "./providerFormat.ts";
import { DEFAULT_READING_PREFS, parseReadingPrefs } from "../../shared/readingPrefs.ts";

test("providerDisplayName formats canonical brand names and local service labels", () => {
  assert.equal(providerDisplayName("anthropic"), "Anthropic");
  assert.equal(providerDisplayName("openai"), "OpenAI");
  assert.equal(providerDisplayName("deepseek"), "DeepSeek");
  assert.equal(providerDisplayName("openrouter"), "OpenRouter");
  assert.equal(providerDisplayName("ollama"), "Ollama");
  assert.equal(providerDisplayName("local-studio"), "Local Studio");
});

test("providerStatus and providerEndpointSummary surface unconfigured, connected, and timeout states", () => {
  assert.deepEqual(providerStatus({ has_key: false, kind: "anthropic", availability: null }), { tone: "idle", label: "未配置" });
  assert.deepEqual(
    providerStatus({ has_key: true, kind: "openai", availability: { ok: true, latency_ms: 142 } }),
    { tone: "ok", label: "已连通 · 142ms" },
  );
  assert.deepEqual(
    providerStatus({ has_key: true, kind: "openai", availability: { ok: false, detail: "request timed out" } }),
    { tone: "timeout", label: "超时" },
  );
  assert.equal(isProviderConfigured({ has_key: false, kind: "openai_compatible" }), true);
  assert.equal(
    providerEndpointSummary({ name: "anthropic", kind: "anthropic", base_url: null, has_key: true, key_masked: "sk-ant…99" }),
    "api.anthropic.com · sk-ant…99",
  );
  assert.equal(
    providerEndpointSummary({ name: "local", kind: "openai_compatible", base_url: "http://127.0.0.1:11434/v1", has_key: false, key_masked: "" }),
    "127.0.0.1:11434/v1 · 无需密钥",
  );
});

test("pickProviderDefaultModel and isProviderDefault choose and match default models", () => {
  const models = [
    { id: "anthropic:claude-haiku", provider: "anthropic", tier: "cheap", auto: true },
    { id: "anthropic:claude-sonnet", provider: "anthropic", tier: "standard", auto: true },
    { id: "openai:gpt-5", provider: "openai", tier: "strong", auto: true },
  ];

  assert.equal(pickProviderDefaultModel("anthropic", models)?.id, "anthropic:claude-sonnet");
  assert.equal(isProviderDefault("anthropic", "anthropic:claude-sonnet"), true);
  assert.equal(isProviderDefault("openai", "anthropic:claude-sonnet"), false);
});

test("buildDailyUsage groups records by local date and scales bar percentages", () => {
  const now = new Date(2026, 4, 15, 12, 0, 0);

  const records = [
    { id: "1", purpose: "gm_turn", tokens_in: 100, tokens_out: 50, cost_usd_micros: 0, created_at: new Date(2026, 4, 15, 9, 0, 0).toISOString() },
    { id: "2", purpose: "gm_turn", tokens_in: 200, tokens_out: 100, cost_usd_micros: 0, created_at: new Date(2026, 4, 15, 10, 0, 0).toISOString() },
    { id: "3", purpose: "seat_turn", tokens_in: 80, tokens_out: 20, cost_usd_micros: 0, created_at: new Date(2026, 4, 13, 18, 0, 0).toISOString() },
  ];

  const week = buildDailyUsage(records, "week", now);
  assert.equal(week.length, 7);
  assert.equal(week.at(-1)?.calls, 2);
  assert.equal(week.at(-1)?.pct, 100);
  assert.equal(week.at(-3)?.calls, 1);
  assert.equal(week.at(-3)?.pct, 50);
  assert.equal(doctorCheckLabel("database"), "数据库");
});

test("parseReadingPrefs validates persisted reading size safely", () => {
  assert.deepEqual(parseReadingPrefs(null), DEFAULT_READING_PREFS);
  assert.deepEqual(parseReadingPrefs('{"readSize":"lg"}'), { readSize: "lg" });
  assert.deepEqual(parseReadingPrefs('{"storyFont":"sans","readSize":"lg"}'), { readSize: "lg" });
  assert.deepEqual(parseReadingPrefs('{"readSize":"huge"}'), DEFAULT_READING_PREFS);
});
