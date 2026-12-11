import { persistence, storageKeys } from "@/shared/persistence.ts";
import { createClient, type FiresideClient } from "@fireside/api-client";
import { isJsonObject, type JsonValue } from "@fireside/api-client/json";
import { createContext, useContext, useSyncExternalStore } from "react";

// SAFETY: Vite inlines every VITE_-prefixed env value as a string at build time; undefined covers the unset variable.
export const apiBase = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api/v1";
const GUEST_KEY = storageKeys.guest;
const OWNER_KEY = storageKeys.owner;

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
    const value: unknown = JSON.parse(persistence.session.getItem(GUEST_KEY) ?? "null");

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
  persistence.session.setItem(GUEST_KEY, JSON.stringify(next));
  guestSession = next;
  guestListeners.forEach((listener) => { listener(); });
}

/** Authenticate the owner when the server requires FIRESIDE_TOKEN. */
function loadOwnerPassphrase(): string | null {
  try {
    const raw = persistence.local.getItem(OWNER_KEY);

    return raw && raw.length > 0 ? raw : null;
  } catch {
    return null;
  }
}

const ownerPassphrase = loadOwnerPassphrase();

export function clientForView(guest = readGuestSession()): FiresideClient {
  return createClient({ baseUrl: apiBase, token: guest?.token ?? ownerPassphrase ?? undefined });
}

export const ClientContext = createContext<FiresideClient>(clientForView());
export const useClient = () => useContext(ClientContext);
