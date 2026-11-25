import { formatMoney, formatUsageCost } from "@fireside/domain";
import type { UsageAggregate } from "@fireside/api-client";
import { usePreferences } from "./settings";

/** Format currency using the user's preferences. */
export function useMoney() {
  const prefs = usePreferences().data;
  const p = { currency: prefs?.currency ?? "USD", fx_rate: prefs?.fx_rate };

  return {
    money: (micros: number | undefined | null) => formatMoney(micros ?? 0, p),
    usageCost: (usage: Pick<UsageAggregate, "cost_usd_micros" | "cost_unknown"> | null | undefined) => formatUsageCost(usage, p),
  };
}
