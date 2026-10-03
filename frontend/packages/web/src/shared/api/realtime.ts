// SSE → 查询缓存绑定（30-contracts/02-sse-events.md 对应表）。
import { subscribe, subscribeWorld, type AnyActDetail, type Event, type Run, type ScreenView, type StreamEvent, type SubscriptionState } from "@fireside/api-client";
import { insertEventIntoScreen, removeRunEvents, type AsSeat } from "@fireside/domain";
import { useQueryClient, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useClient } from "./client";
import { qk, type AwaitingState } from "./qk";

const RANK: Record<Run["status"], number> = { queued: 0, running: 1, awaiting_human: 1, succeeded: 2, failed: 2, cancelled: 2 };

function mergeRun(detail: AnyActDetail | undefined, run: Run): AnyActDetail | undefined {
  if (!detail) return detail;
  const i = detail.runs.findIndex((r) => r.id === run.id);
  if (i >= 0 && RANK[detail.runs[i].status] > RANK[run.status]) return detail; // 单调
  const runs = i >= 0 ? detail.runs.map((r, j) => (j === i ? { ...r, ...run } : r)) : [...detail.runs, run];
  return { ...detail, runs };
}

/** 最近事件缓冲：screen 查询在飞时到达的事件，会被随后返回的旧快照覆盖；成功后回放（幂等插入）。 */
const recent = new Map<string, Event[]>();
function remember(channelId: string, ev: Event) {
  const list = recent.get(channelId) ?? [];
  list.push(ev);
  if (list.length > 300) list.shift();
  recent.set(channelId, list);
}
export function replayRecent(qc: QueryClient, key: readonly unknown[]) {
  const channelId = key[1] as string;
  const data = qc.getQueryData<ScreenView>(key);
  if (!data) return;
  let next: ScreenView = data;
  for (const ev of recent.get(channelId) ?? []) next = insertEventIntoScreen(next, ev) ?? next;
  if (next !== data) qc.setQueryData(key, next);
}

function patchScreens(qc: QueryClient, channelId: string, asSeat: AsSeat, ev: Event) {
  remember(channelId, ev);
  const entries = qc.getQueriesData<ScreenView>({ queryKey: ["screen", channelId] });
  let hit = false;
  for (const [key, data] of entries) {
    if (!data || key[3] !== asSeat) continue;
    const next = insertEventIntoScreen(data, ev);
    if (next) {
      hit = true;
      if (next !== data) qc.setQueryData(key, next);
    }
  }
  if (!hit) void qc.invalidateQueries({ queryKey: ["screen", channelId] });
}

export interface BinderCallbacks {
  onSeatLost?: (seatId: string) => void;
  onRunFailed?: (run: Run) => void;
}

export function applyStreamEvent(qc: QueryClient, channelId: string, asSeat: AsSeat, e: StreamEvent, cb: BinderCallbacks) {
  const env = e.data;
  const inv = (key: readonly unknown[]) => void qc.invalidateQueries({ queryKey: key });
  switch (e.type) {
    case "event.appended":
      patchScreens(qc, channelId, asSeat, e.data.payload);
      inv(["eventGraph", channelId]);
      if (e.data.payload.kind === "request") inv(qk.requests(e.data.payload.act_id));
      break;
    case "run.started":
    case "run.succeeded":
    case "run.failed":
    case "run.cancelled": {
      const run = e.data.payload;
      // 线上的 run.* 载荷可能只带部分字段：缺 act_id 时退回信封上的，缺 id/status 时只做失效。
      const wire: Partial<Run> = run;
      const actId = wire.act_id ?? env.act_id;
      if (actId !== undefined) {
        if (wire.id && wire.status) qc.setQueryData<AnyActDetail>(qk.act(actId, asSeat), (d) => mergeRun(d, run));
        else inv(["act", actId]);
      }
      if (e.type !== "run.started") {
        qc.setQueryData(qk.awaiting(channelId, asSeat), null);
        qc.setQueryData(qk.runProgress(channelId, asSeat), null);
      }
      if (e.type === "run.failed" || e.type === "run.cancelled") {
        for (const [key, data] of qc.getQueriesData<ScreenView>({ queryKey: ["screen", channelId] })) {
          if (data && !(e.type === "run.failed" && run.error?.stage === "summary")) qc.setQueryData(key, removeRunEvents(data, run.id));
        }
        if (e.type === "run.failed") cb.onRunFailed?.(run);
      }
      if (e.type !== "run.started") {
        inv(["act", actId]);
        inv(["eventGraph", channelId]);
      }
      break;
    }
    case "run.progress":
      qc.setQueryData(qk.runProgress(channelId, asSeat), e.data.payload.seat_id ? { round: e.data.payload.round, seatId: e.data.payload.seat_id } : null);
      qc.setQueryData(qk.awaiting(channelId, asSeat), null);
      break;
    case "run.awaiting_human": {
      const a: AwaitingState = { runId: env.run_id ?? "", actId: env.act_id, seatId: e.data.payload.seat_id, options: e.data.payload.options };
      qc.setQueryData(qk.awaiting(channelId, asSeat), a);
      break;
    }
    case "summary.ready":
    case "candidate.decided":
    case "conflict.resolved":
    case "reminder.raised": {
      const actId = env.act_id ?? (e.data.payload as { act_id?: string }).act_id;
      if (actId) inv(["act", actId]);
      inv(qk.conflicts(channelId));
      break;
    }
    case "subchannel.opened":
      inv(["act", env.act_id ?? e.data.payload.act_id]);
      inv(["subChannel"]);
      break;
    case "subchannel.closed": {
      const actId = env.act_id ?? e.data.payload.sub_channel?.act_id;
      if (actId) inv(["act", actId]);
      inv(["subChannel"]);
      if (e.data.payload.summary_event) patchScreens(qc, channelId, asSeat, e.data.payload.summary_event);
      inv(["eventGraph", channelId]);
      break;
    }
    case "act.committed":
    case "act.opened":
    case "act.discarded":
      inv(["screen", channelId]);
      inv(["eventGraph", channelId]);
      inv(qk.timeline(channelId));
      inv(["channels"]);
      if (env.act_id) inv(["act", env.act_id]);
      break;
    case "branch.created":
    case "branch.updated":
    case "canon.changed":
      inv(["eventGraph", channelId]);
      inv(qk.timeline(channelId));
      inv(["channels"]);
      break;
    case "fact.created":
    case "fact.terminated":
      inv(["facts"]);
      inv(["graph"]);
      inv(["fact"]);
      break;
    case "usage.updated":
      // 载荷只带本次增量；顶栏累计直接重取（服务端 ≤1 次/秒合并推送）
      inv(qk.usage(channelId));
      if (env.act_id) inv(["act", env.act_id]);
      break;
    case "seat.changed": {
      inv(["seats", channelId]);
      inv(["eventGraph", channelId]);
      const seat = e.data.payload;
      const seatId = seat.id ?? seat.seat_id;
      if (asSeat !== "author" && seatId === asSeat && seat.occupant && seat.occupant.kind !== "human") cb.onSeatLost?.(seatId);
      break;
    }
    case "export.ready":
      inv(["export"]);
      break;
    case "media.created":
    case "media.updated":
    case "media.archived":
      inv(["media"]);
      break;
    case "binding.changed":
      inv(["bindings"]);
      inv(["slots", channelId]);
      inv(["entities"]);
      break;
    case "generation.progress":
    case "generation.succeeded":
    case "generation.failed":
    case "generation.cancelled":
      inv(["generations"]);
      if (e.type !== "generation.progress") inv(["media"]);
      break;
    case "stream.resync":
      void qc.invalidateQueries();
      break;
    case "heartbeat":
      break;
  }
}

/** 打开剧本流；(channelId, asSeat) 变化即重建连接。返回连接状态。 */
export function useChannelStream(channelId: string, asSeat: AsSeat, cb: BinderCallbacks): SubscriptionState {
  const client = useClient();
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
    const sub = subscribe(client, channelId, {}, (e) => {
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
      applyStreamEvent(qc, channelId, asSeat, e, stableCb);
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
      recent.delete(channelId);
    };
  }, [client, channelId, asSeat, qc]);
  return state;
}

/** 世界流（素材、设定、生成、导入进度）→ 失效相应查询。 */
export function useWorldStream(worldId: string | undefined) {
  const client = useClient();
  const qc = useQueryClient();
  useEffect(() => {
    if (!worldId) return;
    const sub = subscribeWorld(client, worldId, {}, (e) => {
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
  }, [client, qc, worldId]);
}
