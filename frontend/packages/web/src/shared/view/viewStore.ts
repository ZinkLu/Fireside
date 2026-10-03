// 视图模式：按剧本存 sessionStorage（每个标签页独立）。
import type { ViewMode } from "@fireside/domain";
import { useSyncExternalStore } from "react";
import { readGuestSession, subscribeGuestSession, type GuestSession } from "../api/client";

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
let guestView: { session: GuestSession; view: ViewMode } | null = null;

function currentView(channelId?: string): ViewMode {
  const guest = readGuestSession();
  if (guest) {
    if (guestView?.session !== guest) guestView = { session: guest, view: { kind: "seat", seatId: guest.seatId, entityId: guest.entityId ?? "", displayName: guest.displayName, locked: true } };
    return guestView.view;
  }
  return channelId ? state[channelId] ?? AUTHOR : AUTHOR;
}

function set(next: ViewState) {
  state = next;
  sessionStorage.setItem(KEY, JSON.stringify(state));
  listeners.forEach((l) => { l(); });
}

export const viewStore = {
  viewOf: (channelId: string): ViewMode => currentView(channelId),
  enterSeat(channelId: string, seat: { seatId: string; entityId: string; displayName: string }) {
    if (readGuestSession()) return;
    set({ ...state, [channelId]: { kind: "seat", ...seat } });
  },
  exitSeat(channelId: string) {
    if (readGuestSession()) return;
    const cur = state[channelId];
    if (cur?.kind === "seat" && cur.locked) return;
    set(Object.fromEntries(Object.entries(state).filter(([id]) => id !== channelId)));
  },
  subscribe: (cb: () => void) => {
    listeners.add(cb);
    const offGuest = subscribeGuestSession(cb);
    return () => {
      offGuest();
      listeners.delete(cb);
    };
  },
};

export function useViewMode(channelId: string | undefined): ViewMode {
  return useSyncExternalStore(viewStore.subscribe, () => currentView(channelId));
}
