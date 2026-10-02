import { useMemo, type ReactNode } from "react";
import { authorClient, ClientContext } from "./client";

/** 按 asSeat 派生客户端实例；视图与客户端在同一次渲染里变化。 */
export function ClientProvider({ asSeat, children }: { asSeat?: string; children: ReactNode }) {
  const client = useMemo(() => (asSeat ? authorClient.withAsSeat(asSeat) : authorClient), [asSeat]);
  return <ClientContext.Provider value={client}>{children}</ClientContext.Provider>;
}
