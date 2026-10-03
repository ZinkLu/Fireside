import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

// Resolve the domain helpers as the app's TypeScript bundler does.
registerHooks({ resolve(specifier, context, nextResolve) {
  return nextResolve(["./terms", "./text"].includes(specifier) ? `${specifier}.ts` : specifier, context);
} });
const { formatQuote, formatUsageCost } = await import("./money.ts");
const prefs = { currency: "CNY", fx_rate: 7 };
const quote = { calls: [], total_usd_micros: 0, basis: "default", parallel_factor: 1 };

test("an unknown quote is never rendered as zero or free", () => {
  assert.equal(formatQuote({ ...quote, cost_unknown: true }, prefs), "价格未知");
  assert.equal(formatQuote({ ...quote, calls: [{ cost_unknown: true }] }, prefs), "价格未知");
});

test("a mixed quote labels its known subtotal and unknown total", () => {
  assert.equal(formatQuote({ ...quote, total_usd_micros: 100_000, cost_unknown: true }, prefs), "已知部分约 ¥0.70 · 总价未知");
});

test("known free and priced quotes retain existing formatting", () => {
  assert.equal(formatQuote(quote, prefs), "约 ¥0.00");
  assert.equal(formatQuote({ ...quote, total_usd_micros: 100_000 }, prefs), "约 ¥0.70");
  assert.equal(formatQuote({ ...quote, total_usd_micros: 100_000, parallel_factor: 2 }, prefs), "约 ¥0.70 ×2");
  assert.equal(formatQuote(undefined, prefs), undefined);
});

test("ledger totals distinguish unknown, partially known, zero and unloaded states", () => {
  assert.equal(formatUsageCost({ cost_usd_micros: 0, cost_unknown: true }, prefs), "总额未知");
  assert.equal(formatUsageCost({ cost_usd_micros: 100_000, cost_unknown: true }, prefs), "已知 ¥0.70 · 总额未知");
  assert.equal(formatUsageCost({ cost_usd_micros: 0 }, prefs), "¥0.00");
  assert.equal(formatUsageCost(undefined, prefs), "—");
});
