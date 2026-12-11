import type { components, FiresideClient, operations } from "@fireside/api-client";
import { responseData } from "../../shared/api/response";

export async function createDocument(client: FiresideClient, worldId: string, body: components["schemas"]["EntityIn"]) {
  return await responseData(client.typed.POST("/api/v1/worlds/{world_id}/entities", { params: { path: { world_id: worldId } }, body }));
}

export async function deleteDocument(client: FiresideClient, entityId: string) {
  await client.typed.DELETE("/api/v1/entities/{entity_id}", { params: { path: { entity_id: entityId } } });
}

export async function exportMarkdown(client: FiresideClient, worldId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/worlds/{world_id}/entries/markdown.zip", {
    params: { path: { world_id: worldId } }, parseAs: "blob", signal
  }));
}

export async function updateDocument(client: FiresideClient, entityId: string, body: components["schemas"]["EntityPatch"]) {
  return await responseData(client.typed.PATCH("/api/v1/entities/{entity_id}", { params: { path: { entity_id: entityId } }, body }));
}

export async function previewMarkdownImport(client: FiresideClient, worldId: string, body: components["schemas"]["MarkdownImportIn"]) {
  return await responseData(client.typed.POST("/api/v1/worlds/{world_id}/entries/markdown/preview", {
    params: { path: { world_id: worldId } },
    body
  }));
}

export async function importMarkdown(client: FiresideClient, worldId: string, body: components["schemas"]["MarkdownImportCommitIn"]) {
  return await responseData(client.typed.POST("/api/v1/worlds/{world_id}/entries/markdown", { params: { path: { world_id: worldId } }, body }));
}

export async function getDocument(client: FiresideClient, entityId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/entities/{entity_id}", { params: { path: { entity_id: entityId } }, signal }));
}

export async function getDocumentDirectory(client: FiresideClient, worldId: string, query?: operations["worlds_document_directory"]["parameters"]["query"], signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/worlds/{world_id}/document-directory", {
    params: { path: { world_id: worldId }, query },
    signal
  }));
}

export async function searchDocuments(client: FiresideClient, worldId: string, query: operations["worlds_document_search"]["parameters"]["query"], signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/worlds/{world_id}/document-search", {
    params: { path: { world_id: worldId }, query },
    signal
  }));
}
