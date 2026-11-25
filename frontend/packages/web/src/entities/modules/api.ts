import { isApiError, type Module, type ModuleWorkspace } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { errorText } from "../../shared/i18n/errors";

export type { ModuleWorkspace };

export function moduleError(error: unknown): string {
  if (isApiError(error) && error.code === "E_AUTHORING_CONFLICT") return "模组已有新的修改，这次没有保存。当前输入仍保留，请核对最新内容；需要重新读取时可在文档操作中放弃未保存修改。";

  if (isApiError(error) && error.code === "E_VALIDATION") return error.detail ?? errorText(error);

  return errorText(error);
}

export function useModules() {
  const client = useClient();

  return useQuery({ queryKey: qk.modules(), queryFn: ({ signal }) => client.GET<Module[]>("/modules", { signal }) });
}

export function useModule(moduleId: string, enabled = true) {
  const client = useClient();

  return useQuery({
    queryKey: qk.module(moduleId),
    queryFn: ({ signal }) => client.GET<ModuleWorkspace>(`/modules/${moduleId}`, { signal }),
    refetchOnWindowFocus: true,
    enabled: Boolean(moduleId) && enabled,
  });
}
