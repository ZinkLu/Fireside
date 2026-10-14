import { useMemo, type ReactNode } from "react";
import { clientForView, ClientContext, useGuestSession } from "./client";

/** Guest credentials and their bound seat are carried by REST and the realtime connection alike. */
export function ClientProvider({ asSeat, children }: { asSeat?: string; children: ReactNode }) {
  const guest = useGuestSession();
  const client = useMemo(() => clientForView(asSeat, guest), [asSeat, guest]);
  return <ClientContext.Provider value={client}>{children}</ClientContext.Provider>;
}
