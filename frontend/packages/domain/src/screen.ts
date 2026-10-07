import type { ActId, Event, ScreenView } from "@fireside/api-client";

/**
 * 把一条事件按 (act, seq) 幂等插入 screen。
 * 返回 null：幕不在缓存（或不在血统）→ 调用方失效查询；同 id 已有 → 返回同引用。
 */
export function insertEventIntoScreen(
  screen: ScreenView,
  event: Event,
  index?: ReadonlyMap<ActId, number>,
): ScreenView | null {
  if (index && index.size > 0 && !index.has(event.act_id)) return null;
  const bi = screen.acts.findIndex((b) => b.act.id === event.act_id);
  if (bi < 0) return null;
  const block = screen.acts[bi];
  if (block.events.some((e) => e.id === event.id)) return screen;
  let lo = 0;
  let hi = block.events.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (block.events[mid].seq < event.seq) lo = mid + 1;
    else hi = mid;
  }
  if (block.events[lo]?.seq === event.seq) {
    console.warn("same seq different id", event);
    return screen;
  }
  const events = [...block.events.slice(0, lo), event, ...block.events.slice(lo)];
  const acts = screen.acts.slice();
  acts[bi] = { ...block, events };
  return { ...screen, acts };
}

/** 按 run_id 移除事件（run 失败 / 取消后服务端已回滚）。 */
export function removeRunEvents(screen: ScreenView, runId: string): ScreenView {
  if (!screen.acts.some((block) => block.events.some((event) => event.run_id === runId))) return screen;
  return {
    ...screen,
    acts: screen.acts.map((b) =>
      b.events.some((e) => e.run_id === runId) ? { ...b, events: b.events.filter((e) => e.run_id !== runId) } : b,
    ),
  };
}

/** One immutable screen update per SSE frame, rather than copying an act for every event. */
export function insertEventsIntoScreen(screen: ScreenView, events: readonly Event[]): ScreenView {
  const byAct = new Map<ActId, Event[]>();
  for (const event of events) { const list = byAct.get(event.act_id) ?? []; list.push(event); byAct.set(event.act_id, list); }
  const acts = screen.acts.map((block) => {
    const incoming = byAct.get(block.act.id);
    if (!incoming) return block;
    const ids = new Set(block.events.map((event) => event.id));
    const seqs = new Set(block.events.map((event) => event.seq));
    const next = block.events.slice();
    for (const event of incoming) if (!ids.has(event.id) && !seqs.has(event.seq)) { ids.add(event.id); seqs.add(event.seq); next.push(event); }
    if (next.length === block.events.length) return block;
    next.sort((a, b) => a.seq - b.seq); return { ...block, events: next };
  });
  return acts.some((block, index) => block !== screen.acts[index]) ? { ...screen, acts } : screen;
}
