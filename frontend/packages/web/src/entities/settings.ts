import type { DoctorReport, ModelDefaultsOut, ModelSpec, Policy, Preferences, ProviderView, UsageAggregate } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";

export function usePreferences() {
  const c = useClient();
  return useQuery({ queryKey: qk.settings("preferences"), queryFn: () => c.GET<Preferences>("/settings/preferences"), staleTime: 60_000 });
}
export function usePolicy() {
  const c = useClient();
  return useQuery({ queryKey: qk.settings("policy"), queryFn: () => c.GET<Policy>("/settings/policy"), staleTime: 60_000 });
}
export function useProviders() {
  const c = useClient();
  return useQuery({
    queryKey: qk.settings("providers"),
    queryFn: async () => {
      const r = await c.GET<ProviderView[] | { providers?: ProviderView[] }>("/settings/providers");
      return Array.isArray(r) ? r : r.providers ?? [];
    },
  });
}
/** 设置页的缺省模型（D-057）：configured 为存的值（空 = 自动），effective 为此刻实际会用的。 */
export function useModelDefaults() {
  const c = useClient();
  return useQuery({ queryKey: qk.settings("model-defaults"), queryFn: () => c.GET<ModelDefaultsOut>("/settings/model-defaults") });
}
export function useModels() {
  const c = useClient();
  return useQuery({
    queryKey: qk.models(),
    queryFn: async () => {
      const r = await c.GET<ModelSpec[] | { models?: ModelSpec[] }>("/models");
      return Array.isArray(r) ? r : r.models ?? [];
    },
  });
}
export function useGlobalUsage(period = "month") {
  const c = useClient();
  return useQuery({ queryKey: qk.usageGlobal(period), queryFn: () => c.GET<UsageAggregate>("/usage", { query: { period } }) });
}
export function useDoctor(enabled: boolean) {
  const c = useClient();
  return useQuery({ queryKey: qk.doctor(), queryFn: () => c.GET<DoctorReport>("/doctor"), enabled });
}
