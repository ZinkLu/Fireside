import type { DoctorReport, ModelSpec, Preferences, ProviderView, UsageAggregate } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient, useGuestSession } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";

export function usePreferences() {
  const c = useClient();
  const guest = useGuestSession();

  return useQuery({ queryKey: qk.settings("preferences"), queryFn: () => c.GET<Preferences>("/settings/preferences"), staleTime: 60_000, enabled: !guest });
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

/** An empty configured value selects the effective model automatically. */
export function useModelDefaults() {
  const c = useClient();

  return useQuery({ queryKey: qk.settings("model-defaults"), queryFn: async () => {
    const result = await c.typed.GET("/api/v1/settings/model-defaults");

    if (!result.data) throw new Error("The settings endpoint did not return the defaults.");

    return result.data;
  } });
}

/** Identify the bundled models.dev snapshot or a manually refreshed catalog. */
export function useModelCatalog() {
  const c = useClient();

  return useQuery({ queryKey: qk.settings("model-catalog"), queryFn: async () => {
    const result = await c.typed.GET("/api/v1/settings/model-catalog");

    if (!result.data) throw new Error("The settings endpoint did not return the catalog source.");

    return result.data;
  } });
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

  return useQuery({ queryKey: qk.usageGlobal(period), queryFn: () => c.GET<UsageAggregate>("/usage", { query: { period, limit: 500 } }) });
}

export function useDoctor(enabled: boolean) {
  const c = useClient();

  return useQuery({ queryKey: qk.doctor(), queryFn: () => c.GET<DoctorReport>("/doctor"), enabled });
}
