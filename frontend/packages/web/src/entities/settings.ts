import type { DoctorReport, ModelSpec, Policy, Preferences, ProviderView, RoutingPolicy, UsageAggregate } from "@fireside/api-client";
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
export function useRouting() {
  const c = useClient();
  return useQuery({ queryKey: qk.settings("routing"), queryFn: () => c.GET<RoutingPolicy>("/settings/routing") });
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
