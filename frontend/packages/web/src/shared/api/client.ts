import { createClient, type FiresideClient } from "@fireside/api-client";
import { isJsonObject, type JsonValue } from "@fireside/domain";
import { createContext, useContext, useSyncExternalStore } from "react";

// SAFETY: Vite inlines every VITE_-prefixed env value as a string at build time; undefined covers the unset variable.
export const apiBase = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api/v1";
const GUEST_KEY = "fireside.guest-session.v2";
const OWNER_KEY = "fireside.owner-passphrase.v1";

/** A guest identity belongs to one seat in one game and is stored in its browser tab. */
export interface GuestSession {
  token: string;
  principalId: string;
  gameId: string;
  seatId: string;
  displayName: string;
}

/** A stored guest-session field; empty strings count as missing. */
function isFilledString(field: JsonValue): field is string {
  return typeof field === "string" && field.length > 0;
}

function loadGuestSession(): GuestSession | null {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(GUEST_KEY) ?? "null");

    if (!isJsonObject(value)) return null;
    const { token, principalId, gameId, seatId, displayName } = value;

    if (!isFilledString(token) || !isFilledString(principalId) || !isFilledString(gameId) || !isFilledString(seatId) || !isFilledString(displayName)) return null;

    return { token, principalId, gameId, seatId, displayName };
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

export function saveGuestSession(next: GuestSession) {
  sessionStorage.setItem(GUEST_KEY, JSON.stringify(next));
  guestSession = next;
  guestListeners.forEach((listener) => { listener(); });
}

/** Authenticate the owner when the server requires FIRESIDE_TOKEN. */
function loadOwnerPassphrase(): string | null {
  try {
    const raw = localStorage.getItem(OWNER_KEY);

    return raw && raw.length > 0 ? raw : null;
  } catch {
    return null;
  }
}

const ownerPassphrase = loadOwnerPassphrase();

export function clientForView(guest = readGuestSession()): FiresideClient {
  return createClient({ baseUrl: apiBase, token: guest?.token ?? ownerPassphrase ?? undefined });
}

/** Every request resolves the current tab's identity. */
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
};

export const ClientContext = createContext<FiresideClient>(authorClient);
export const useClient = () => useContext(ClientContext);
