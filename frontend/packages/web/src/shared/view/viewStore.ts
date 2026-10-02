// 视图模式：按剧本存 sessionStorage（每个标签页独立）。
import type { ViewMode } from "@fireside/domain";
import { useSyncExternalStore } from "react";

const KEY = "fireside.view.v1";
const AUTHOR: ViewMode = { kind: "author" };

type ViewState = Partial<Record<string, ViewMode>>;

function load(): ViewState {
  try {
    return JSON.parse(sessionStorage.getItem(KEY) ?? "{}") as ViewState;
  } catch {
    return {};
  }
}

let state: ViewState = load();
const listeners = new Set<() => void>();

function set(next: ViewState) {
  state = next;
  sessionStorage.setItem(KEY, JSON.stringify(state));
  listeners.forEach((l) => { l(); });
}

export const viewStore = {
  viewOf: (channelId: string): ViewMode => state[channelId] ?? AUTHOR,
  enterSeat(channelId: string, seat: { seatId: string; entityId: string; displayName: string }) {
    set({ ...state, [channelId]: { kind: "seat", ...seat } });
  },
  exitSeat(channelId: string) {
    const cur = state[channelId];
    if (cur?.kind === "seat" && cur.locked) return;
    set(Object.fromEntries(Object.entries(state).filter(([id]) => id !== channelId)));
  },
  subscribe: (cb: () => void) => {
    listeners.add(cb);
    return () => {
      listeners.delete(cb);
    };
  },
};

export function useViewMode(channelId: string | undefined): ViewMode {
  return useSyncExternalStore(viewStore.subscribe, () => (channelId ? viewStore.viewOf(channelId) : AUTHOR));
}
