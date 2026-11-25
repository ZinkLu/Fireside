import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

// Resolve the domain helpers as the app's TypeScript bundler does.
registerHooks({ resolve(specifier, context, nextResolve) {
  return nextResolve(specifier === "./terms" ? `${specifier}.ts` : specifier, context);
} });

const { formatMoney, formatUsageCost } = await import("./money.ts");
const prefs = { currency: "CNY", fx_rate: 7 };

test("ledger totals distinguish unknown, partially known, zero and unloaded states", () => {
  assert.equal(formatUsageCost({ cost_usd_micros: 0, cost_unknown: true }, prefs), "总额未知");
  assert.equal(formatUsageCost({ cost_usd_micros: 100_000, cost_unknown: true }, prefs), "已知 ¥0.70 · 总额未知");
  assert.equal(formatUsageCost({ cost_usd_micros: 0 }, prefs), "¥0.00");
  assert.equal(formatUsageCost(undefined, prefs), "—");
});

test("small paid usage cannot round down to a displayed zero", () => {
  assert.equal(formatUsageCost({ cost_usd_micros: 12, cost_unknown: false }), "<$0.01");
  assert.equal(formatMoney(1, { currency: "JPY", fx_rate: 150 }), "<¥1");
  assert.equal(formatMoney(1, { currency: "CNY" }), "≈<$0.01");
  assert.equal(formatMoney(0), "$0.00");
  assert.equal(formatMoney(10_000), "$0.01");
});
