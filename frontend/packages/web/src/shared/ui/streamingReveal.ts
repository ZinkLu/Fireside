// 流式文字的接力与跟随（D-070）。
// - 正在写的块记下自己显示到第几个字；它落库成事件后，事件那一行从同一位置接着铺开，不会一下子跳完。
// - 实时到达的事件记为「新到」：首次出现时淡入；模型写的（演员席位的言行念头）没有接力时也逐字铺开。
// - 有文字在铺开时，舞台跟随滚动（useRevealing）。
import type { Event } from "@fireside/api-client";
import { useSyncExternalStore } from "react";

interface Progress { runId: string; kind: string; authorSeatId: string | null; text: string; shown: number; at: number }

const TTL_MS = 60_000;
const progress = new Map<string, Progress>();
const fresh = new Map<string, number>();

const seatOf = (event: Event) => typeof event.author === "object" && "seat_id" in event.author ? event.author.seat_id : null;

/** 正在写的块（或已经在铺开的事件行）显示到第几个字。 */
export function recordProgress(key: string, owner: { runId: string; kind: string; authorSeatId: string | null }, text: string, shown: number) {
  progress.set(key, { runId: owner.runId, kind: owner.kind, authorSeatId: owner.authorSeatId, text, shown, at: Date.now() });
}

/** 写这条事件的那一块已经显示到哪里（同一组、同作者、同 kind，草稿是这段文字已经写出的前缀；完全相同优先）。 */
function liveProgressFor(event: Event, text: string): number | null {
  const now = Date.now();
  const author = seatOf(event);
  let exact: number | null = null;
  let prefix: number | null = null;
  for (const [key, item] of progress) {
    if (now - item.at > TTL_MS) { progress.delete(key); continue; }
    if (key.startsWith("event:") || item.runId !== event.run_id || item.kind !== event.kind || item.authorSeatId !== author) continue;
    const live = item.text.trim();
    if (!live) continue;
    if (live === text) exact = Math.min(item.shown, text.length);
    else if (text.startsWith(live) || live.startsWith(text)) prefix = Math.min(item.shown, text.length);
  }
  return exact ?? prefix;
}

const handoffs = new Map<string, { from: number | null; at: number }>();
/**
 * 这条实时到达的事件（``text`` 为稿纸上显示的文字）的接力：``first`` 是第一次见到时写它的那一块显示到的位置
 * （null = 没有接力），之后不变——同一段文字后来又被另一块写一遍，也不会让已经写完的行重来；
 * ``from`` 是现在该从哪里接着铺开（重挂载时接着自己的进度）。
 */
export function handoffFor(event: Event, text: string): { first: number | null; from: number | null } {
  const own = progress.get(`event:${event.id}`);
  let known = handoffs.get(event.id);
  if (!known) {
    const now = Date.now();
    for (const [id, item] of handoffs) if (now - item.at > TTL_MS) handoffs.delete(id);
    known = { from: liveProgressFor(event, text), at: now };
    handoffs.set(event.id, known);
  }
  return { first: known.from, from: own ? own.shown : known.from };
}

/** 实时到达的事件（而不是读快照得到的）：只有它们才在首次出现时淡入或铺开。 */
export function markFresh(events: readonly Event[]) {
  const now = Date.now();
  for (const [id, at] of fresh) if (now - at > TTL_MS) fresh.delete(id);
  for (const event of events) fresh.set(event.id, now);
}
export const isFresh = (eventId: string) => fresh.has(eventId);

// ───── 有没有文字正在铺开（跟随滚动用）
const revealing = new Set<string>();
const listeners = new Set<() => void>();
const notify = () => { listeners.forEach((listener) => { listener(); }); };
export function setRevealing(key: string, active: boolean) {
  const before = revealing.size > 0;
  if (active) revealing.add(key); else revealing.delete(key);
  if (before !== revealing.size > 0) notify();
}
const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; };
export function useRevealing(): boolean {
  return useSyncExternalStore(subscribe, () => revealing.size > 0, () => false);
}
