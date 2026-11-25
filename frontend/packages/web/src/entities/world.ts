import type { DocumentDirectoryEntry, DocumentSearchHit, Entity, WorldDetail, WorldWorkspace } from "@fireside/api-client";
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

export function useDocumentDirectory(worldId: string, options?: { attributesFirst: boolean }) {
  const client = useClient();

  return useQuery({
    queryKey: [...qk.entities(worldId, "directory"), options?.attributesFirst ?? false],
    queryFn: ({ signal }) => client.GET<DocumentDirectoryEntry[]>(`/worlds/${worldId}/document-directory`, {
      signal, query: { attributes_first: options?.attributesFirst },
    }),
    enabled: Boolean(worldId),
  });
}

export function useDocumentSearch(worldId: string, query: string) {
  const client = useClient();

  return useQuery({
    queryKey: [...qk.entities(worldId, "search"), query],
    queryFn: ({ signal }) => client.GET<DocumentSearchHit[]>(`/worlds/${worldId}/document-search`, { query: { q: query }, signal }),
    enabled: Boolean(query),
  });
}

export function useEntity(id: string | null) {
  const client = useClient();

  return useQuery({
    queryKey: qk.entity(id ?? ""),
    queryFn: ({ signal }) => client.GET<Entity>(`/entities/${String(id)}`, { signal }),
    enabled: Boolean(id),
  });
}
