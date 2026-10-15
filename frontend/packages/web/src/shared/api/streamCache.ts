import type { AnyActDetail, Event, Run, ScreenView, StreamEvent } from "@fireside/api-client";
import type { AsSeat } from "@fireside/domain";
import type { QueryClient } from "@tanstack/react-query";
import type { AwaitingState, LiveTurnState, qk as QueryKeys } from "./qk";

const RANK: Record<Run["status"], number> = { queued: 0, running: 1, awaiting_human: 1, succeeded: 2, failed: 2, cancelled: 2 };

function mergeRun(detail: AnyActDetail | undefined, run: Run): AnyActDetail | undefined {
  if (!detail) return detail;
  const i = detail.runs.findIndex((r) => r.id === run.id);
  if (i >= 0 && RANK[detail.runs[i].status] > RANK[run.status]) return detail; // 单调
  const runs = i >= 0 ? detail.runs.map((r, j) => (j === i ? { ...r, ...run } : r)) : [...detail.runs, run];
  return { ...detail, runs };
}

/** 最近事件缓冲：screen 查询在飞时到达的事件，会被随后返回的旧快照覆盖；成功后回放（幂等插入）。 */
const recent = new Map<string, { event: Event; at: number }[]>();
const terminal = new Map<string, Map<string, { status: Run["status"]; rolledBack: boolean }>>();
const currentRuns = new Map<string, Map<string, string>>();
/** 台词已经落库的回合：迟到的草稿帧不能再把它们显示回来。 */
const settledTurns = new Map<string, Set<string>>();
// Kernel run IDs are monotonic ULIDs: creation order survives delayed or replayed
// realtime frames, whose timestamp describes mapping time rather than run creation.
const RUN_ID = /^run_[0-9A-HJKMNP-TV-Z]{26}$/;
function compareRunIds(a: string, b: string): number | null {
  return RUN_ID.test(a) && RUN_ID.test(b) ? (a < b ? -1 : a > b ? 1 : 0) : null;
}
const scopeKey = (channelId: string, asSeat: AsSeat) => JSON.stringify([channelId, asSeat]);
const WINDOW_MS = 60_000;
export function clearStreamScope(channelId: string, asSeat: AsSeat) {
  const scope = scopeKey(channelId, asSeat);
  recent.delete(scope);
  terminal.delete(scope);
  currentRuns.delete(scope);
  settledTurns.delete(scope);
}
export function clearStreamAct(channelId: string, actId: string) {
  for (const [scope, events] of recent) {
    if ((JSON.parse(scope) as string[])[0] === channelId) recent.set(scope, events.filter((item) => item.event.act_id !== actId));
  }
}
function remember(channelId: string, asSeat: AsSeat, ev: Event) {
  const scope = scopeKey(channelId, asSeat);
  if (ev.run_id && terminal.get(scope)?.get(ev.run_id)?.rolledBack) return false;
  const list = (recent.get(scope) ?? []).filter((item) => Date.now() - item.at < WINDOW_MS && item.event.id !== ev.id);
  list.push({ event: ev, at: Date.now() });
  recent.set(scope, list.slice(-300));
  return true;
}
export function replayRecent(qc: QueryClient, key: readonly unknown[], ops: BinderOps) {
  const channelId = key[1] as string;
  const data = qc.getQueryData<ScreenView>(key);
  if (!data) return;
  let next: ScreenView = data;
  const scope = scopeKey(channelId, key[3] as AsSeat);
  for (const [runId, run] of terminal.get(scope) ?? []) if (run.rolledBack) next = ops.removeRunEvents(next, runId);
  const list = (recent.get(scope) ?? []).filter((item) => Date.now() - item.at < WINDOW_MS);
  recent.set(scope, list);
  for (const { event } of list) next = ops.insertEventIntoScreen(next, event) ?? next;
  if (next !== data) qc.setQueryData(key, next);
}

function patchScreens(qc: QueryClient, channelId: string, asSeat: AsSeat, ev: Event, ops: BinderOps) {
  if (!remember(channelId, asSeat, ev)) return;
  const entries = qc.getQueriesData<ScreenView>({ queryKey: ["screen", channelId] });
  let hit = false;
  for (const [key, data] of entries) {
    if (!data || key[3] !== asSeat) continue;
    const next = ops.insertEventIntoScreen(data, ev);
    if (next) {
      hit = true;
      if (next !== data) qc.setQueryData(key, next);
    }
  }
  if (!hit) void qc.invalidateQueries({ queryKey: ["screen", channelId] });
}

function updateLiveTurns(qc: QueryClient, channelId: string, asSeat: AsSeat, ops: BinderOps, next: (turns: LiveTurnState[]) => LiveTurnState[]) {
  const key = ops.qk.liveTurns(channelId, asSeat);
  const turns = qc.getQueryData<LiveTurnState[]>(key) ?? [];
  const updated = next(turns);
  if (updated !== turns && (updated.length || turns.length)) qc.setQueryData(key, updated);
}

/** 台词或动作落库：这一席位在这个 run 里的草稿作废（同一回合的事件在一个事务里写下）。 */
function settleLiveTurns(qc: QueryClient, channelId: string, asSeat: AsSeat, events: readonly Event[], ops: BinderOps) {
  if (!qc.getQueryData<LiveTurnState[]>(ops.qk.liveTurns(channelId, asSeat))?.length) return;
  const seatOf = (event: Event) => (event.kind === "speech" || event.kind === "action") && event.run_id && typeof event.author === "object" && "seat_id" in event.author ? `${event.run_id}\n${event.author.seat_id}` : null;
  const landed = new Set(events.map(seatOf).filter((key) => key !== null));
  if (!landed.size) return;
  const scope = scopeKey(channelId, asSeat);
  updateLiveTurns(qc, channelId, asSeat, ops, (turns) => {
    const keep = turns.filter((turn) => !landed.has(`${turn.runId}\n${turn.seatId}`));
    if (keep.length === turns.length) return turns;
    const settled = settledTurns.get(scope) ?? new Set<string>();
    for (const turn of turns) if (!keep.includes(turn)) settled.add(turn.turnId);
    settledTurns.set(scope, settled);
    return keep;
  });
}

export interface BinderOps {
  qk: typeof QueryKeys;
  insertEventIntoScreen: (screen: ScreenView, event: Event) => ScreenView | null;
  insertEventsIntoScreen?: (screen: ScreenView, events: readonly Event[]) => ScreenView;
  removeRunEvents: (screen: ScreenView, runId: string) => ScreenView;
}
export interface BinderCallbacks {
  onSeatLost?: (seatId: string) => void;
  onRunFailed?: (run: Run) => void;
}

export function applyStreamBatch(qc: QueryClient, channelId: string, asSeat: AsSeat, events: StreamEvent[], cb: BinderCallbacks, ops: BinderOps) {
  const appended = events.filter((event) => event.type === "event.appended").map((event) => event.data.payload).filter((event) => remember(channelId, asSeat, event));
  settleLiveTurns(qc, channelId, asSeat, appended, ops);
  if (appended.length) {
    const screens = qc.getQueriesData<ScreenView>({ queryKey: ["screen", channelId] });
    let hit = false;
    for (const [key, data] of screens) {
      if (!data || key[3] !== asSeat) continue;
      const next = ops.insertEventsIntoScreen ? ops.insertEventsIntoScreen(data, appended) : appended.reduce((screen, event) => ops.insertEventIntoScreen(screen, event) ?? screen, data);
      if (next !== data) qc.setQueryData(key, next);
      if (appended.every((event) => data.acts.some((block) => block.act.id === event.act_id))) hit = true;
    }
    if (!hit) void qc.invalidateQueries({ queryKey: ["screen", channelId] });
    void qc.invalidateQueries({ queryKey: ["eventGraph", channelId] });
    for (const actId of new Set(appended.filter((event) => event.kind === "request").map((event) => event.act_id))) void qc.invalidateQueries({ queryKey: ops.qk.requests(actId) });
  }
  for (const event of events) if (event.type !== "event.appended") applyStreamEvent(qc, channelId, asSeat, event, cb, ops);
}

export function applyStreamEvent(qc: QueryClient, channelId: string, asSeat: AsSeat, e: StreamEvent, cb: BinderCallbacks, ops: BinderOps) {
  const { qk } = ops;
  const scope = scopeKey(channelId, asSeat);
  const isTerminal = (runId: string | undefined, actId: string | undefined) => {
    if (!runId) return false;
    if (terminal.get(scope)?.has(runId)) return true;
    return actId ? qc.getQueryData<AnyActDetail>(qk.act(actId, asSeat))?.runs.some((run) => run.id === runId && RANK[run.status] === 2) === true : false;
  };
  const observeCurrentRun = (runId: string | undefined, actId: string | undefined) => {
    if (!runId || !actId) return true;
    const runs = currentRuns.get(scope) ?? new Map<string, string>();
    let current = runs.get(actId);
    const cached = qc.getQueryData<AnyActDetail>(qk.act(actId, asSeat))?.runs ?? [];
    for (const run of cached) {
      if (!current && (RUN_ID.test(run.id) || RANK[run.status] < 2)) current = run.id;
      else if (current && compareRunIds(run.id, current) === 1) current = run.id;
    }
    // Unknown legacy IDs cannot establish a newer creation order. Preserve the
    // already known identity instead of trusting the arrival order of started.
    if (current && current !== runId && compareRunIds(runId, current) !== 1) {
      runs.set(actId, current);
      currentRuns.set(scope, runs);
      return false;
    }
    runs.set(actId, runId);
    currentRuns.set(scope, runs);
    const awaiting = qc.getQueryData<AwaitingState | null>(qk.awaiting(channelId, asSeat));
    const progress = qc.getQueryData<{ runId?: string; actId?: string } | null>(qk.runProgress(channelId, asSeat));
    if (awaiting?.actId === actId && awaiting.runId !== runId) qc.setQueryData(qk.awaiting(channelId, asSeat), null);
    if (progress?.actId === actId && progress.runId !== runId) qc.setQueryData(qk.runProgress(channelId, asSeat), null);
    return true;
  };
  const env = e.data;
  const inv = (key: readonly unknown[]) => void qc.invalidateQueries({ queryKey: key });
  switch (e.type) {
    case "event.appended":
      settleLiveTurns(qc, channelId, asSeat, [e.data.payload], ops);
      patchScreens(qc, channelId, asSeat, e.data.payload, ops);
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
      const runId = wire.id ?? env.run_id;
      if (e.type === "run.started" && (isTerminal(runId, actId) || !observeCurrentRun(runId, actId))) break;
      if (e.type !== "run.started" && runId) {
        observeCurrentRun(runId, actId);
        const runs = terminal.get(scope) ?? new Map<string, { status: Run["status"]; rolledBack: boolean }>();
        const rolledBack = e.type === "run.cancelled" || e.type === "run.failed" && run.error?.stage !== "summary";
        runs.set(runId, { status: wire.status ?? (e.type === "run.failed" ? "failed" : e.type === "run.cancelled" ? "cancelled" : "succeeded"), rolledBack });
        terminal.set(scope, runs);
        if (rolledBack) recent.set(scope, (recent.get(scope) ?? []).filter((item) => item.event.run_id !== runId));
      }
      if (actId !== undefined) {
        if (wire.id && wire.status) qc.setQueryData<AnyActDetail>(qk.act(actId, asSeat), (d) => mergeRun(d, run));
        else inv(["act", actId]);
      }
      if (e.type !== "run.started") {
        updateLiveTurns(qc, channelId, asSeat, ops, (turns) => turns.some((turn) => turn.runId === runId) ? turns.filter((turn) => turn.runId !== runId) : turns);
        const awaiting = qc.getQueryData<AwaitingState | null>(qk.awaiting(channelId, asSeat));
        const progress = qc.getQueryData<{ runId?: string } | null>(qk.runProgress(channelId, asSeat));
        if (!awaiting || awaiting.runId === runId) qc.setQueryData(qk.awaiting(channelId, asSeat), null);
        if (!progress || progress.runId === runId) qc.setQueryData(qk.runProgress(channelId, asSeat), null);
      }
      if (e.type === "run.failed" || e.type === "run.cancelled") {
        for (const [key, data] of qc.getQueriesData<ScreenView>({ queryKey: ["screen", channelId] })) {
          if (data && key[3] === asSeat && !(e.type === "run.failed" && run.error?.stage === "summary")) qc.setQueryData(key, ops.removeRunEvents(data, run.id));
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
      if (!env.run_id || isTerminal(env.run_id, env.act_id) || !observeCurrentRun(env.run_id, env.act_id)) break;
      qc.setQueryData(qk.runProgress(channelId, asSeat), e.data.payload.seat_id ? { runId: env.run_id, actId: env.act_id, round: e.data.payload.round, seatId: e.data.payload.seat_id } : null);
      if (qc.getQueryData<AwaitingState | null>(qk.awaiting(channelId, asSeat))?.runId === env.run_id) qc.setQueryData(qk.awaiting(channelId, asSeat), null);
      break;
    case "turn.draft": {
      const turn = e.data.payload;
      if (!env.run_id || !env.act_id || settledTurns.get(scope)?.has(turn.turn_id) || isTerminal(env.run_id, env.act_id) || !observeCurrentRun(env.run_id, env.act_id)) break;
      const live: LiveTurnState = { turnId: turn.turn_id, runId: env.run_id, actId: env.act_id, seatId: turn.seat_id, subChannelId: turn.sub_channel_id, speech: turn.speech, action: turn.action };
      // 一个 run 同时只有一个回合在写：新回合的草稿替换旧的
      updateLiveTurns(qc, channelId, asSeat, ops, (turns) => [...turns.filter((item) => item.runId !== live.runId), live]);
      break;
    }
    case "run.awaiting_human": {
      if (!env.run_id || isTerminal(env.run_id, env.act_id) || !observeCurrentRun(env.run_id, env.act_id)) break;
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
      inv(["subChannels"]);
      break;
    case "subchannel.closed": {
      const actId = env.act_id ?? e.data.payload.sub_channel?.act_id;
      if (actId) inv(["act", actId]);
      inv(["subChannel"]);
      inv(["subChannels"]);
      if (e.data.payload.summary_event) patchScreens(qc, channelId, asSeat, e.data.payload.summary_event, ops);
      inv(["eventGraph", channelId]);
      break;
    }
    case "act.committed":
    case "act.opened":
    case "act.discarded":
      if (e.type === "act.discarded" && env.act_id) {
        const actId = env.act_id;
        clearStreamAct(channelId, actId);
        updateLiveTurns(qc, channelId, asSeat, ops, (turns) => turns.some((turn) => turn.actId === actId) ? turns.filter((turn) => turn.actId !== actId) : turns);
      }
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
      if (asSeat !== "author" && seatId === asSeat && seat.occupant) cb.onSeatLost?.(seatId);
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
    case "voice.changed":
      inv(ops.qk.voiceLines(channelId));
      break;
    case "stream.resync":
      updateLiveTurns(qc, channelId, asSeat, ops, () => []);
      void qc.invalidateQueries();
      break;
  }
}
