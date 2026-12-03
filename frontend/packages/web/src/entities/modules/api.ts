import { isApiError, type ModuleListItem, type ModuleWorkspace } from "@fireside/api-client";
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

  return useQuery({ queryKey: qk.modules(), queryFn: ({ signal }) => client.GET<ModuleListItem[]>("/modules", { signal }) });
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
