import { createClient, type FiresideClient } from "@fireside/api-client";
import { createContext, useContext, useMemo, type ReactNode } from "react";

const base = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api/v1";
export const authorClient = createClient({ baseUrl: base });

const ClientContext = createContext<FiresideClient>(authorClient);

/** 按 asSeat 派生客户端实例；视图与客户端在同一次渲染里变化。 */
export function ClientProvider({ asSeat, children }: { asSeat?: string; children: ReactNode }) {
  const client = useMemo(() => (asSeat ? authorClient.withAsSeat(asSeat) : authorClient), [asSeat]);
  return <ClientContext.Provider value={client}>{children}</ClientContext.Provider>;
}

export const useClient = () => useContext(ClientContext);
