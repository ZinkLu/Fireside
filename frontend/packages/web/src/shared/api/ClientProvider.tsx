import { useMemo, type ReactNode } from "react";
import { clientForView, ClientContext, useGuestSession } from "./client";

/** Guest credentials are carried by REST and the realtime connection alike. */
export function ClientProvider({ children }: { children: ReactNode }) {
  const guest = useGuestSession();
  const client = useMemo(() => clientForView(guest), [guest]);

  return <ClientContext.Provider value={client}>{children}</ClientContext.Provider>;
}
