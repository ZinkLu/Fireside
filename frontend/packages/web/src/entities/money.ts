import { formatMoney, formatQuote, formatUsageCost } from "@fireside/domain";
import type { Quote, UsageAggregate } from "@fireside/api-client";
import { usePreferences } from "./settings";

/** 绑定偏好的货币格式化。 */
export function useMoney() {
  const prefs = usePreferences().data;
  const p = { currency: prefs?.currency ?? "USD", fx_rate: prefs?.fx_rate ?? null };
  return {
    money: (micros: number | undefined | null) => formatMoney(micros ?? 0, p),
    quote: (q: Quote | null | undefined) => formatQuote(q, p),
    usageCost: (usage: Pick<UsageAggregate, "cost_usd_micros" | "cost_unknown"> | null | undefined) => formatUsageCost(usage, p),
  };
}
