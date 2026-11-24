import type { Entity, WorldDetail, WorldWorkspace } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";

export function useWorlds() {
  const c = useClient();
  return useQuery({ queryKey: qk.worlds(), queryFn: () => c.GET<WorldDetail[]>("/worlds") });
}
export function useWorld(id: string | undefined) {
  const c = useClient();
  return useQuery({ queryKey: qk.world(id ?? ""), queryFn: () => c.GET<WorldWorkspace>(`/worlds/${String(id)}`), enabled: Boolean(id) });
}
export function useEntities(worldId: string | undefined, docType?: string) {
  const c = useClient();
  return useQuery({
    queryKey: qk.entities(worldId ?? "", docType),
    queryFn: () => c.GET<Entity[]>(`/worlds/${String(worldId)}/entities`, { query: { doc_type: docType } }),
    enabled: Boolean(worldId),
  });
}
