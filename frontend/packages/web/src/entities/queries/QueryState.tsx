import { Button } from "@fireside/ui";
import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { errorText } from "@/shared/i18n/errors";

export function QueryState<T>({ q, children, loading = "正在加载…" }: { q: Pick<UseQueryResult<T>, "isPending" | "isError" | "error" | "data" | "refetch">; children: (data: T) => ReactNode; loading?: ReactNode }) {
  if (q.isPending) return <div className="query-loading" role="status" aria-busy="true"><div className="loading-line" /><div className="loading-line" /><small>{loading}</small></div>;

  if (q.isError) return <div className="query-error" role="alert"><p>{errorText(q.error)}</p><Button type="button" onClick={() => { void q.refetch(); }}>重新加载</Button></div>;

  return q.data === undefined ? null : <>{children(q.data)}</>;
}
