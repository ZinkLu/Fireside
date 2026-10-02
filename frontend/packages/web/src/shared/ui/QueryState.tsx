import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { errorText } from "../i18n/errors";

/** 加载 / 失败 / 成功三态包装。 */
export function QueryState<T>({ q, children, loading = "正在取…" }: { q: UseQueryResult<T>; children: (data: T) => ReactNode; loading?: ReactNode }) {
  if (q.isPending) return <p>{loading}</p>;
  if (q.isError) return <p role="alert">{errorText(q.error)}</p>;
  return <>{children(q.data)}</>;
}
