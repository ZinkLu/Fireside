import type { Query } from "@fireside/api-client";
import { useEffect, useMemo, useState } from "react";
import { errorText } from "../i18n/errors";
import { useClient, useGuestSession } from "./client";

/** Media elements cannot attach Bearer headers. Keep authenticated bytes in a short-lived blob URL. */
export function useMediaUrl(path: string | null, enabled = true, query?: Query): { url: string | undefined; isLoading: boolean; error: string | undefined } {
  const client = useClient();
  const session = useGuestSession();
  const token = client.options.token;
  const asSeat = client.options.asSeat;
  const queryKey = JSON.stringify(query ?? {});
  // A new identity also invalidates a revoked URL when a disabled request is enabled again.
  const identity = useMemo(() => ({ client, session, token, asSeat, path, queryKey, enabled }), [client, session, token, asSeat, path, queryKey, enabled]);
  const [resource, setResource] = useState<{ identity: typeof identity; url?: string; error?: string } | null>(null);

  useEffect(() => {
    const { client, token, path, queryKey, enabled } = identity;
    if (!path || !enabled || !token) return;
    const controller = new AbortController();
    let objectUrl: string | undefined;
    // Serialize the caller-owned query to avoid restarting for a new inline object each render.
    const requestQuery = JSON.parse(queryKey) as Query;
    void client.blob(path, { signal: controller.signal, query: requestQuery }).then((blob) => {
      if (controller.signal.aborted) return;
      objectUrl = URL.createObjectURL(blob);
      setResource({ identity, url: objectUrl });
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setResource({ identity, error: errorText(error) });
    });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [identity]);

  if (!path || !enabled) return { url: undefined, isLoading: false, error: undefined };
  if (!token) return { url: client.url(path, query), isLoading: false, error: undefined };
  const current = resource?.identity === identity ? resource : null;
  return { url: current?.url, isLoading: current === null, error: current?.error };
}
