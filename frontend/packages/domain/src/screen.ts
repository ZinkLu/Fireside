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
  const block = screen.acts[bi]!;
  if (block.events.some((e) => e.id === event.id)) return screen;
  let lo = 0;
  let hi = block.events.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (block.events[mid]!.seq < event.seq) lo = mid + 1;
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
  return {
    ...screen,
    acts: screen.acts.map((b) =>
      b.events.some((e) => e.run_id === runId) ? { ...b, events: b.events.filter((e) => e.run_id !== runId) } : b,
    ),
  };
}
