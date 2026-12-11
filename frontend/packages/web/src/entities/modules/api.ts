import { isApiError, type ModuleWorkspace, type components, type FiresideClient } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { errorText } from "../../shared/i18n/errors";

export type { ModuleWorkspace };

export function moduleError(cause: unknown): string {
  if (isApiError(cause) && cause.code === "E_AUTHORING_CONFLICT") return "模组已有新的修改，这次没有保存。当前输入仍保留，请核对最新内容；需要重新读取时可在文档操作中放弃未保存修改。";

  if (isApiError(cause) && cause.code === "E_VALIDATION") return cause.detail ?? errorText(cause);

  return errorText(cause);
}

export function useModules() {
  const client = useClient();

  return useQuery({ queryKey: qk.modules(), queryFn: ({ signal }) => listModules(client, signal) });
}

export function useModule(moduleId: string, enabled = true) {
  const client = useClient();

  return useQuery({
    queryKey: qk.module(moduleId),
    queryFn: ({ signal }) => getModule(client, moduleId, signal),
    refetchOnWindowFocus: true,
    enabled: Boolean(moduleId) && enabled,
  });
}

import { responseData, fileForm } from "../../shared/api/response";


export async function bindDocument(client: FiresideClient, moduleId: string, body: components["schemas"]["ReferenceIn"]) {
  return await responseData(client.typed.POST("/api/v1/modules/{module_id}/references", { params: { path: { module_id: moduleId } }, body }));
}

export async function restoreDocument(client: FiresideClient, moduleId: string, documentId: string) {
  return await responseData(client.typed.POST("/api/v1/modules/{module_id}/references/{document_id}/restore", {
    params: { path: { module_id: moduleId, document_id: documentId } }
  }));
}


export async function listVersions(client: FiresideClient, moduleId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/modules/{module_id}/versions", { params: { path: { module_id: moduleId } }, signal }));
}

export async function saveVersion(client: FiresideClient, moduleId: string, body: components["schemas"]["VersionIn"]) {
  return await responseData(client.typed.POST("/api/v1/modules/{module_id}/versions", { params: { path: { module_id: moduleId } }, body }));
}

export async function exportModule(client: FiresideClient, versionId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/module-versions/{version_id}/package", {
    params: { path: { version_id: versionId } }, parseAs: "blob", signal
  }));
}

export async function updateModule(client: FiresideClient, moduleId: string, body: components["schemas"]["ModulePatch"]) {
  return await responseData(client.typed.PATCH("/api/v1/modules/{module_id}", { params: { path: { module_id: moduleId } }, body }));
}

export async function deleteModule(client: FiresideClient, moduleId: string) {
  await client.typed.DELETE("/api/v1/modules/{module_id}", { params: { path: { module_id: moduleId } } });
}

export async function createModule(client: FiresideClient, body: components["schemas"]["ModuleIn"]) {
  return await responseData(client.typed.POST("/api/v1/modules", { body }));
}

export async function getFrontPage(client: FiresideClient, moduleId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/modules/{module_id}/front-page", { params: { path: { module_id: moduleId } }, signal }));
}

export async function importModule(client: FiresideClient, file: File) {
  return await responseData(client.typed.POST("/api/v1/modules/import", { body: { file: file.name }, bodySerializer: () => fileForm(file) }));
}

export async function listModules(client: FiresideClient, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/modules", { signal }));
}

export async function getModule(client: FiresideClient, moduleId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/modules/{module_id}", { params: { path: { module_id: moduleId } }, signal }));
}
