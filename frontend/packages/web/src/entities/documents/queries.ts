import { getDocument, getDocumentDirectory, searchDocuments } from "./api";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";

export function useDocumentDirectory(worldId: string, options?: { attributesFirst: boolean }) {
  const client = useClient();

  return useQuery({
    queryKey: qk.directory(worldId, options?.attributesFirst ?? false),
    queryFn: ({ signal }) => getDocumentDirectory(client, worldId, { attributes_first: options?.attributesFirst }, signal),
    enabled: Boolean(worldId),
  });
}

export function useDocumentSearch(worldId: string, query: string) {
  const client = useClient();

  return useQuery({
    queryKey: qk.documentSearch(worldId, query),
    queryFn: ({ signal }) => searchDocuments(client, worldId, { q: query }, signal),
    enabled: Boolean(query),
  });
}

export function useEntity(id: string | null) {
  const client = useClient();

  return useQuery({
    queryKey: qk.entity(id ?? ""),
    queryFn: ({ signal }) => getDocument(client, String(id), signal),
    enabled: Boolean(id),
  });
}
