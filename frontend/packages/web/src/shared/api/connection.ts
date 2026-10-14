// 一个标签页一条实时连接（30-contracts/02-realtime.md）。身份（客人令牌）变了就换一条：同一标签页只有一个身份。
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

/** 当前标签页身份的实时连接（按需连上，所有订阅共用）。 */
export function useRealtime(): Realtime {
  const client = useClient();
  return realtimeFor(client.options.baseUrl, client.options.token);
}
