// Keep one realtime connection per tab and replace it when the guest identity changes.
import { createRealtime, realtimeUrl, type Realtime } from "@fireside/api-client";
import { useClient } from "./client";

let current: { key: string; rt: Realtime } | undefined;

export function realtimeFor(baseUrl: string, token: string | undefined): Realtime {
  const key = `${baseUrl}\n${token ?? ""}`;

  if (current?.key !== key) {
    current?.rt.close();
    current = { key, rt: createRealtime({ url: realtimeUrl(baseUrl, window.location.href), token }) };
  }

  return current.rt;
}

/** Lazily share one realtime connection for all subscriptions in this tab. */
export function useRealtime(): Realtime {
  const client = useClient();

  return realtimeFor(client.options.baseUrl, client.options.token);
}
