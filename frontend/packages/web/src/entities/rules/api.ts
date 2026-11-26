import type { RuleSystem } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";

/** Load installed rule documents and their document type schemas. */
export function useRules() {
  const client = useClient();

  return useQuery({
    queryKey: qk.rules(),
    queryFn: () => client.GET<RuleSystem[]>("/rules"),
    staleTime: 60_000,
  });
}

export function useRule(system: string) {
  const client = useClient();

  return useQuery({
    queryKey: qk.rule(system),
    queryFn: () => client.GET<RuleSystem>(`/rules/${encodeURIComponent(system)}`),
    enabled: Boolean(system),
    staleTime: 60_000,
  });
}

/** Use the rule title when available and the identifier for an unknown bound rule. */
export function ruleLabel(rules: readonly RuleSystem[] | undefined, key?: string | null): string {
  if (!key) return "不绑规则";

  return rules?.find((item) => item.system === key)?.title ?? key;
}

/** Include installed rules, the unbound option and the current selection. */
export function ruleOptions(rules: readonly RuleSystem[] | undefined, current = ""): { value: string; label: string }[] {
  const options = [{ value: "", label: "不绑规则" }, ...(rules ?? []).map((item) => ({ value: item.system, label: item.title }))];

  return current && !options.some((item) => item.value === current)
    ? [...options, { value: current, label: `${current}（尚未导入规则资料）` }]
    : options;
}
