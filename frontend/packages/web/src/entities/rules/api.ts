import { type RuleSystem, type components, type FiresideClient } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";

/** Load installed rule documents and their document type schemas. */
export function useRules() {
  const client = useClient();

  return useQuery({
    queryKey: qk.rules(),
    queryFn: () => listRules(client),
    staleTime: 60_000,
  });
}

export function useRule(system: string) {
  const client = useClient();

  return useQuery({
    queryKey: qk.rule(system),
    queryFn: () => getRules(client, system),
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

import { responseData, fileForm } from "../../shared/api/response";

export async function updateRules(client: FiresideClient, system: string, body: components["schemas"]["RuleSaveIn"]) {
  return await responseData(client.typed.PUT("/api/v1/rules/{system}", { params: { path: { system } }, body }));
}

export async function testRule(client: FiresideClient, system: string, body: components["schemas"]["RuleAiTestIn"]) {
  return await responseData(client.typed.POST("/api/v1/rules/{system}/ai-test", { params: { path: { system } }, body }));
}

export async function calculateRule(client: FiresideClient, system: string, body: components["schemas"]["RuleCalcIn"]) {
  return await responseData(client.typed.POST("/api/v1/rules/{system}/calculate", { params: { path: { system } }, body }));
}

export async function importRules(client: FiresideClient, file: File) {
  return await responseData(client.typed.POST("/api/v1/rules/import", { body: { file: file.name }, bodySerializer: () => fileForm(file) }));
}

export async function listRules(client: FiresideClient, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/rules", { signal }));
}

export async function getRules(client: FiresideClient, system: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/rules/{system}", { params: { path: { system } }, signal }));
}
