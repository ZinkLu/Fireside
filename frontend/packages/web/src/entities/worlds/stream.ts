import { subscribeWorld } from "@fireside/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useRealtime } from "@/shared/api/connection";
import { qk } from "@/shared/api/qk";

/** Refresh assets after media changes. Refetch the world if event replay fails. */
export function useWorldStream(worldId: string | undefined) {
  const rt = useRealtime();
  const qc = useQueryClient();
  useEffect(() => {
    if (!worldId) return;

    const sub = subscribeWorld(rt, worldId, {}, (frame) => {
      if (frame.type.startsWith("media.")) void qc.invalidateQueries({ queryKey: qk.media(worldId) });
      else if (frame.type === "stream.resync") {
        for (const queryKey of [qk.world(worldId), qk.entityDirectory(worldId), qk.media(worldId)]) {
          void qc.invalidateQueries({ queryKey });
        }
      }
    });

    return () => { sub.close(); };
  }, [rt, qc, worldId]);
}
