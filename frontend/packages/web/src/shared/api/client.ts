import { createClient, type FiresideClient, type Me } from "@fireside/api-client";
import { createContext, useContext, useSyncExternalStore } from "react";
import { mediaCache } from "./mediaCache";

const base = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api/v1";
const GUEST_KEY = "fireside.guest-session.v1";

export interface GuestSession {
  token: string;
  principalId: string;
  seatId: string;
  channelId: string | null;
  entityId: string | null;
  displayName: string;
  expiresAt: string;
}
export type GuestIdentity = Me;

function loadGuestSession(): GuestSession | null {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(GUEST_KEY) ?? "null");
    if (!value || typeof value !== "object") return null;
    const item = value as Partial<GuestSession>;
    if (typeof item.token !== "string" || !item.token || typeof item.principalId !== "string" || typeof item.seatId !== "string" || !item.seatId || typeof item.displayName !== "string" || typeof item.expiresAt !== "string") return null;
    if (item.channelId !== null && typeof item.channelId !== "string") return null;
    if (item.entityId !== null && typeof item.entityId !== "string") return null;
    return item as GuestSession;
  } catch {
    return null;
  }
}

let guestSession = loadGuestSession();
const guestListeners = new Set<() => void>();
export const readGuestSession = () => guestSession;
export function subscribeGuestSession(listener: () => void) {
  guestListeners.add(listener);
  return () => { guestListeners.delete(listener); };
}
export function useGuestSession() {
  return useSyncExternalStore(subscribeGuestSession, readGuestSession);
}

/** Probe before consuming a one-use invitation; never fall back to an author identity. */
export function ensureGuestStorage() {
  const probe = `${GUEST_KEY}.probe`;
  try {
    sessionStorage.setItem(probe, "ready");
    sessionStorage.removeItem(probe);
  } catch {
    throw new Error("这个浏览器暂时无法保存访客身份，请允许站点存储后再接受邀请。");
  }
}
export function saveGuestSession(next: GuestSession) {
  mediaCache.clear();
  sessionStorage.setItem(GUEST_KEY, JSON.stringify(next));
  guestSession = next;
  guestListeners.forEach((listener) => { listener(); });
}

export function clientForView(asSeat?: string, guest = readGuestSession()): FiresideClient {
  return createClient({ baseUrl: base, token: guest?.token, asSeat: guest?.seatId ?? asSeat });
}

/** The historical name is retained; every request resolves the current tab's identity. */
export const authorClient: FiresideClient = {
  get typed() { return clientForView().typed; },
  get options() { return clientForView().options; },
  GET: (path, init) => clientForView().GET(path, init),
  POST: (path, init) => clientForView().POST(path, init),
  PUT: (path, init) => clientForView().PUT(path, init),
  PATCH: (path, init) => clientForView().PATCH(path, init),
  DELETE: (path, init) => clientForView().DELETE(path, init),
  upload: (path, file, fields, init) => clientForView().upload(path, file, fields, init),
  blob: (path, init) => clientForView().blob(path, init),
  url: (path, query) => clientForView().url(path, query),
  authHeaders: () => clientForView().authHeaders(),
  withAsSeat: (asSeat) => clientForView(asSeat),
};

export const ClientContext = createContext<FiresideClient>(authorClient);
export const useClient = () => useContext(ClientContext);
