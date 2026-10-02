import type { Preferences, Quote } from "@fireside/api-client";
import { terms } from "./terms";

const SYMBOLS: Partial<Record<string, string>> = { CNY: "¥", USD: "$", EUR: "€", JPY: "¥", GBP: "£" };

export type MoneyPrefs = Partial<Pick<Preferences, "currency" | "fx_rate">>;

/** usdMicros → "¥0.11"；小额不省略（INV-9）；无汇率回退 "≈$"。 */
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
  const sym = SYMBOLS[currency];
  const num = amount.toFixed(digits);
  return `${prefix}${sym ?? `${currency} `}${num}`;
}

export function formatQuote(quote: Quote | null | undefined, prefs: MoneyPrefs = {}): string | undefined {
  if (!quote) return undefined;
  const base = `${terms.approx} ${formatMoney(quote.total_usd_micros, prefs)}`;
  return quote.parallel_factor === 2 ? `${base} ×2` : base;
}

export function formatChars(n: number): string {
  if (n < 1e4) return `${n.toLocaleString("en-US")} ${terms.chars}`;
  if (n < 1e8) return `${(n / 1e4).toFixed(1)}万 ${terms.chars}`;
  return `${(n / 1e8).toFixed(1)}亿 ${terms.chars}`;
}
