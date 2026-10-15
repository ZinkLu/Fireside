// 实时事件 → 查询缓存绑定（30-contracts/02-realtime.md 对应表）。
import { subscribe, subscribeWorld, type StreamEvent, type SubscriptionState } from "@fireside/api-client";
import { insertEventIntoScreen, insertEventsIntoScreen, removeRunEvents, type AsSeat } from "@fireside/domain";
import { useQueryClient, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useClient } from "./client";
import { useRealtime } from "./connection";
import { qk, type LiveBlockState } from "./qk";
import { markFresh } from "../ui/streamingReveal";

import { applyStreamBatch, applyStreamEvent as bindEvent, clearStreamScope, replayRecent as replay, type BinderCallbacks } from "./streamCache";
export type { BinderCallbacks } from "./streamCache";
const ops = { qk, insertEventIntoScreen, insertEventsIntoScreen, removeRunEvents };
export const applyStreamEvent = (qc: QueryClient, channelId: string, asSeat: AsSeat, event: StreamEvent, cb: BinderCallbacks) => { bindEvent(qc, channelId, asSeat, event, cb, ops); };
export const replayRecent = (qc: QueryClient, key: readonly unknown[]) => { replay(qc, key, ops); };

/** 订阅剧本；(channelId, asSeat) 变化即重新订阅（同一条实时连接）。返回订阅状态。 */
export function useChannelStream(channelId: string, asSeat: AsSeat, cb: BinderCallbacks): SubscriptionState {
  const client = useClient();
  const rt = useRealtime();
  const qc = useQueryClient();
  const [state, setState] = useState<SubscriptionState>("connecting");
  const cbRef = useRef(cb);
  useEffect(() => {
    cbRef.current = cb;
  });
  useEffect(() => {
    const stableCb: BinderCallbacks = {
      onSeatLost: (s) => cbRef.current.onSeatLost?.(s),
      onRunFailed: (r) => cbRef.current.onRunFailed?.(r),
    };
    const seen = new Set<string>();
    const order: string[] = [];
    let frame: ReturnType<typeof setTimeout> | undefined;
    let pending: StreamEvent[] = [];
    const flush = () => { if (frame) clearTimeout(frame); frame = undefined; const events = pending; pending = []; applyStreamBatch(qc, channelId, asSeat, events, stableCb, ops); };
    const sub = subscribe(rt, channelId, { asSeat: client.options.asSeat }, (e) => {
      const id = e.data.id;
      if (id) {
        if (seen.has(id)) return;
        seen.add(id);
        order.push(id);
        if (order.length > 2000) {
          const oldest = order.shift();
          if (oldest !== undefined) seen.delete(oldest);
        }
      }
      if (e.type === "event.appended") { markFresh([e.data.payload]); pending.push(e); frame ??= setTimeout(flush, 16); }
      else { flush(); applyStreamEvent(qc, channelId, asSeat, e, stableCb); }
    });
    const offCache = qc.getQueryCache().subscribe((ce) => {
      const key = ce.query.queryKey as QueryKey;
      if (ce.type === "updated" && ce.action.type === "success" && key[0] === "screen" && key[1] === channelId && key[3] === asSeat) {
        replayRecent(qc, key);
      }
    });
    const off = sub.onState((s, info) => {
      setState(s);
      if (s === "open" && info?.gapMs && info.gapMs > 8 * 60_000) void qc.invalidateQueries();
    });
    return () => {
      off();
      offCache();
      sub.close();
      if (frame) clearTimeout(frame);
      pending = [];
      clearStreamScope(channelId, asSeat);
      // 进行中的台词只在订阅期间有效：离开或换视角后，回来时等下一帧补齐
      if (qc.getQueryData<LiveBlockState[]>(qk.liveBlocks(channelId, asSeat))?.length) qc.setQueryData(qk.liveBlocks(channelId, asSeat), []);
    };
  }, [rt, client, channelId, asSeat, qc]);
  return state;
}

/** 订阅世界（素材、设定、生成、导入进度）→ 失效相应查询。 */
export function useWorldStream(worldId: string | undefined) {
  const client = useClient();
  const rt = useRealtime();
  const qc = useQueryClient();
  useEffect(() => {
    if (!worldId) return;
    const sub = subscribeWorld(rt, worldId, { asSeat: client.options.asSeat }, (e) => {
      const inv = (key: readonly unknown[]) => void qc.invalidateQueries({ queryKey: key });
      if (e.type.startsWith("media.")) inv(["media", worldId]);
      else if (e.type === "binding.changed") {
        inv(["bindings"]);
        inv(["entities", worldId]);
        inv(["eventGraph"]);
      } else if (e.type.startsWith("generation.")) {
        inv(["generations", worldId]);
        if (e.type !== "generation.progress") inv(["media", worldId]);
      } else if (e.type.startsWith("fact.")) {
        inv(["facts", worldId]);
        inv(["graph", worldId]);
        inv(["fact"]);
      } else if (e.type === "import.progress") inv(["import", e.data.payload.job_id]);
      else if (e.type === "stream.resync") void qc.invalidateQueries();
    });
    return () => { sub.close(); };
  }, [rt, client, qc, worldId]);
}
