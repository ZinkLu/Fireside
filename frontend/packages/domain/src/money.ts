import type { Preferences, UsageAggregate } from "@fireside/api-client";

const CURRENCY_SYMBOLS = [["CNY", "¥"], ["USD", "$"], ["EUR", "€"], ["JPY", "¥"], ["GBP", "£"]] as const;

export type MoneyPrefs = Partial<Pick<Preferences, "currency" | "fx_rate">>;

/** Format USD micros in yuan when an exchange rate is available. Retain fractional costs. */
export function formatMoney(usdMicros: number, prefs: MoneyPrefs = {}): string {
  let micros = Math.round(Number.isFinite(usdMicros) ? usdMicros : 0);

  if (micros < 0) micros = 0;
  let currency = (prefs.currency ?? "USD").toUpperCase();
  let fx = currency === "USD" ? 1 : prefs.fx_rate ?? 0;
  let prefix = "";

  if (!(fx > 0)) {
    currency = "USD";
    fx = 1;
    prefix = "≈";
  }

  const digits = currency === "JPY" ? 0 : 2;
  const factor = 10 ** digits;
  const amount = Math.round((micros / 1_000_000) * fx * factor + Number.EPSILON) / factor;
  const sym = CURRENCY_SYMBOLS.find(([code]) => code === currency)?.[1];

  if (micros > 0 && amount === 0) return `${prefix}<${sym ?? `${currency} `}${(1 / factor).toFixed(digits)}`;
  const num = amount.toFixed(digits);

  return `${prefix}${sym ?? `${currency} `}${num}`;
}

/** Sum known costs and track whether any rates are missing. */
export function formatUsageCost(usage: Pick<UsageAggregate, "cost_usd_micros" | "cost_unknown"> | null | undefined, prefs: MoneyPrefs = {}): string {
  if (!usage) return "—";

  if (usage.cost_unknown) return usage.cost_usd_micros > 0 ? `已知 ${formatMoney(usage.cost_usd_micros, prefs)} · 总额未知` : "总额未知";

  return formatMoney(usage.cost_usd_micros, prefs);
}
