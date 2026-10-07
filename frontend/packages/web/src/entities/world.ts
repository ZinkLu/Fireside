import type { Entity, Fact, FactDetail, GraphView, MediaAsset, Page, Sample, World, WorldSummary } from "@fireside/api-client";
import type { AsSeat } from "@fireside/domain";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";

export function useSamples() {
  const c = useClient();
  return useQuery({ queryKey: qk.samples(), queryFn: () => c.GET<Sample[]>("/samples") });
}
export function useWorlds() {
  const c = useClient();
  return useQuery({ queryKey: qk.worlds(), queryFn: () => c.GET<WorldSummary[]>("/worlds") });
}
export function useWorld(id: string | undefined) {
  const c = useClient();
  return useQuery({ queryKey: qk.world(id ?? "", c.options.asSeat ?? "author"), queryFn: () => c.GET<World>(`/worlds/${String(id)}`), enabled: Boolean(id) });
}
export function useEntities(worldId: string | undefined, kind?: string) {
  const c = useClient();
  return useQuery({
    queryKey: qk.entities(worldId ?? "", kind, c.options.asSeat ?? "author"),
    queryFn: () => c.GET<Entity[]>(`/worlds/${String(worldId)}/entities`, { query: { kind } }),
    enabled: Boolean(worldId),
  });
}
export function useFacts(worldId: string | undefined, params: Record<string, string | undefined>, asSeat: AsSeat, enabled = true) {
  const c = useClient();
  return useQuery({
    queryKey: qk.facts(worldId ?? "", params, asSeat),
    queryFn: () => c.GET<Fact[]>(`/worlds/${String(worldId)}/facts`, { query: params }),
    enabled: Boolean(worldId) && enabled,
  });
}
export function useFactDetail(id: string | null, asSeat: AsSeat = "author") {
  const c = useClient();
  return useQuery({ queryKey: [...qk.fact(id ?? ""), asSeat], queryFn: () => c.GET<FactDetail>(`/facts/${String(id)}`), enabled: Boolean(id) });
}
export function useGraph(worldId: string | undefined, branch: string | null, asSeat: AsSeat) {
  const c = useClient();
  return useQuery({
    queryKey: qk.graph(worldId ?? "", branch, asSeat),
    queryFn: () => c.GET<GraphView>(`/worlds/${String(worldId)}/graph`, { query: { branch: branch ?? undefined } }),
    enabled: Boolean(worldId),
  });
}
export function useMedia(worldId: string) {
  const c = useClient();
  return useQuery({
    queryKey: qk.media(worldId, c.options.asSeat ?? "author"),
    queryFn: async () => {
      const r = await c.GET<Page<MediaAsset> | MediaAsset[]>(`/worlds/${worldId}/media`, { query: { status: "active" } });
      return Array.isArray(r) ? r : r.items;
    },
  });
}
