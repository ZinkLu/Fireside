import assert from "node:assert/strict";
import { test } from "node:test";
import { filterModels, formatTokenLimit, modelCapabilityLabels, modelPriceLines, modelProviders, modelStatusLabel, sortModels } from "./models.ts";

// Model catalog behavior
// Only local or explicitly zero-priced models are free. Embedding models show only an input price.
// Automatic candidates keep catalog order and stay visible even when deprecated models are collapsed.

const money = (micros) => `$${(micros / 1_000_000).toFixed(2)}`;
const model = (id, extra = {}) => ({ id, provider: id.split(":")[0], tier: "standard", ...extra });

test("large token limits use the Chinese ten-thousand unit", () => {
  assert.equal(formatTokenLimit(1_000_000), "100 万");
  assert.equal(formatTokenLimit(1_050_000), "105 万");
  assert.equal(formatTokenLimit(128_000), "12.8 万");
  assert.equal(formatTokenLimit(8_191), "8,191");
  assert.equal(formatTokenLimit(0), "—");
  assert.equal(formatTokenLimit(undefined), "—");
});

test("unknown prices are never free", () => {
  assert.deepEqual(modelPriceLines({ price_in: null, price_out: null }, money), ["价格未知"]);
  assert.deepEqual(modelPriceLines({ price_in: 1_000_000 }, money), ["价格未知"]);
  assert.deepEqual(modelPriceLines({ price_in: 0, price_out: 0 }, money), ["免费"]);
  assert.deepEqual(modelPriceLines({ price_in: null, price_out: null, local: true }, money), ["免费"]);
  assert.deepEqual(modelPriceLines({ price_in: 2_000_000, price_out: 10_000_000 }, money), ["输入 $2.00", "输出 $10.00"]);
  assert.deepEqual(modelPriceLines({ price_in: 20_000, price_out: 0 }, money), ["输入 $0.02"]);
});

test("capabilities come out in a stable reading order", () => {
  assert.deepEqual(modelCapabilityLabels({ capabilities: ["vision", "streaming", "tools", "json_schema"] }), ["工具调用", "结构化输出", "看图"]);
  assert.deepEqual(modelCapabilityLabels({}), []);
  assert.equal(modelStatusLabel("deprecated"), "已停用");
  assert.equal(modelStatusLabel("beta"), "测试版");
  assert.equal(modelStatusLabel(""), "");
});

test("curated models lead in catalog order; the rest sort by provider then newest", () => {
  const models = [
    model("openai:old", { auto: false, info: { release_date: "2024-01-01" } }),
    model("anthropic:pick-b", { auto: true }),
    model("openai:new", { auto: false, info: { release_date: "2026-09-01" } }),
    model("anthropic:pick-a", { auto: true }),
    model("anthropic:extra", { auto: false, info: { release_date: "2025-01-01" } }),
  ];

  assert.deepEqual(sortModels(models).map((m) => m.id), ["anthropic:pick-b", "anthropic:pick-a", "anthropic:extra", "openai:new", "openai:old"]);
  assert.deepEqual(modelProviders(models), ["anthropic", "openai"]);
});

test("filters search names, hide deprecated extras, and keep curated ones", () => {
  const models = [
    model("anthropic:claude-x", { auto: true, info: { name: "Claude X", status: "deprecated" }, availability: { ok: true } }),
    model("openai:gpt-old", { auto: false, info: { name: "GPT Old", status: "deprecated" }, availability: { ok: false } }),
    model("openai:gpt-new", { auto: false, info: { name: "GPT New", family: "gpt-sol" }, availability: { ok: false } }),
  ];

  const all = { query: "", provider: "", onlyAvailable: false, showDeprecated: false };
  assert.deepEqual(filterModels(models, all).map((m) => m.id), ["anthropic:claude-x", "openai:gpt-new"]);
  assert.equal(filterModels(models, { ...all, showDeprecated: true }).length, 3);
  assert.deepEqual(filterModels(models, { ...all, query: "SOL" }).map((m) => m.id), ["openai:gpt-new"]);
  assert.deepEqual(filterModels(models, { ...all, query: "claude x" }).map((m) => m.id), ["anthropic:claude-x"]);
  assert.deepEqual(filterModels(models, { ...all, provider: "openai" }).map((m) => m.id), ["openai:gpt-new"]);
  assert.deepEqual(filterModels(models, { ...all, onlyAvailable: true }).map((m) => m.id), ["anthropic:claude-x"]);
});
