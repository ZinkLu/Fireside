import type { DoctorReport, ModelSpec, Policy, Preferences, ProviderView, UsageAggregate } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient, useGuestSession } from "../shared/api/client";
import { qk } from "../shared/api/qk";

export function usePreferences() {
  const c = useClient();
  const guest = useGuestSession();
  return useQuery({ queryKey: qk.settings("preferences"), queryFn: () => c.GET<Preferences>("/settings/preferences"), staleTime: 60_000, enabled: !guest });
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
  return useQuery({ queryKey: qk.settings("model-defaults"), queryFn: async () => {
    const result = await c.typed.GET("/api/v1/settings/model-defaults");
    if (!result.data) throw new Error("设置接口没有返回默认配置");
    return result.data;
  } });
}
/** 文本模型目录的资料来历：随版本附带的 models.dev 快照，或手动更新过的缓存。 */
export function useModelCatalog() {
  const c = useClient();
  return useQuery({ queryKey: qk.settings("model-catalog"), queryFn: async () => {
    const result = await c.typed.GET("/api/v1/settings/model-catalog");
    if (!result.data) throw new Error("设置接口没有返回目录来源信息");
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
  return useQuery({ queryKey: qk.usageGlobal(period), queryFn: () => c.GET<UsageAggregate>("/usage", { query: { period } }) });
}
export function useDoctor(enabled: boolean) {
  const c = useClient();
  return useQuery({ queryKey: qk.doctor(), queryFn: () => c.GET<DoctorReport>("/doctor"), enabled });
}

export interface MediaRoutingSettings {
  purpose_model: Record<string, string>;
  prefer_local: boolean;
  fallbacks: Record<string, string[]>;
}
export interface SettingsMediaModel {
  id: string;
  provider: string;
  modality: "image" | "audio";
  capabilities?: string[];
  local: boolean;
  availability?: { ok: boolean; detail?: string | null } | null;
}
export function useMediaRouting() {
  const c = useClient();
  return useQuery({ queryKey: ["settings", "media-routing"], queryFn: () => c.GET<MediaRoutingSettings>("/settings/media-routing") });
}
export function useSettingsMediaModels() {
  const c = useClient();
  return useQuery({ queryKey: ["mediaModels"], queryFn: () => c.GET<SettingsMediaModel[]>("/media/models") });
}
