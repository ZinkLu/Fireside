import type { FiresideClient } from "@fireside/api-client";
import { configureLoroDoc } from "@fireside/editor";
import { useQueryClient } from "@tanstack/react-query";
import { LoroDoc, UndoManager } from "loro-crdt";
import { useMemo, useSyncExternalStore } from "react";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { wikiDraftKey, wikiUpdates } from "../../shared/drafts";

const encode = (bytes: Uint8Array) => {
  let binary = "";

  for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192));

  return btoa(binary);
};

const decode = (encoded: string) => Uint8Array.from(atob(encoded), (char) => char.charCodeAt(0));

function hasUnackedOps(local: LoroDoc, server: LoroDoc): boolean {
  const serverVv = server.version().toJSON();

  for (const [peer, counter] of local.version().toJSON()) {
    if ((serverVv.get(peer) ?? 0) < counter) return true;
  }

  return false;
}

class BodyConnection {
  readonly doc = new LoroDoc();
  readonly undoManager: UndoManager;
  private readonly serverDoc = new LoroDoc();
  private readonly listeners = new Set<() => void>();
  private socket?: WebSocket;
  private retry?: ReturnType<typeof setTimeout>;
  private restoredPending?: Uint8Array;
  private hasPending = false;
  private inFlight?: { bytes: string };
  private state = { ready: false, dirty: false, disconnected: false };
  snapshot = () => this.state;

  constructor(private client: FiresideClient, private id: string, private key: string, private release: () => void) {
    configureLoroDoc(this.doc);
    configureLoroDoc(this.serverDoc);
    this.undoManager = new UndoManager(this.doc, { mergeInterval: 500 });

    const saved = wikiUpdates.read(key);

    if (saved) {
      this.restoredPending = decode(saved);
      this.hasPending = true;
      this.state = { ...this.state, dirty: true };
    }

    this.doc.subscribeLocalUpdates(() => {
      this.hasPending = hasUnackedOps(this.doc, this.serverDoc);
      this.persist();
      this.flush();
      this.publish();
    });
  }

  private publish(patch: Partial<typeof this.state> = {}) {
    const dirty = this.hasPending || Boolean(this.restoredPending);
    const next = { ...this.state, ...patch, dirty };

    if (next.ready === this.state.ready && next.dirty === this.state.dirty && next.disconnected === this.state.disconnected) return;
    this.state = next;
    this.listeners.forEach((listener) => { listener(); });
  }

  private persist() {
    if (!this.state.ready) {
      wikiUpdates.write(this.key, this.restoredPending ? encode(this.restoredPending) : null);

      return;
    }

    if (!hasUnackedOps(this.doc, this.serverDoc)) {
      this.hasPending = false;
      wikiUpdates.write(this.key, null);

      return;
    }

    const delta = this.doc.export({ mode: "update", from: this.serverDoc.version() });
    wikiUpdates.write(this.key, encode(delta));
  }

  private flush() {
    if (this.state.disconnected || !this.state.ready || this.socket?.readyState !== WebSocket.OPEN || this.inFlight) return;

    if (!hasUnackedOps(this.doc, this.serverDoc)) {
      if (this.hasPending) {
        this.hasPending = false;
        this.persist();
        this.publish();
      }

      return;
    }

    const update = this.doc.export({ mode: "update", from: this.serverDoc.version() });
    this.inFlight = { bytes: encode(update) };
    this.socket.send(Uint8Array.from(update));
  }

  private open = () => {
    if (this.socket) return;
    const url = new URL(this.client.url(`/entities/${this.id}/body`), window.location.href);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(url);
    this.socket = socket;
    socket.binaryType = "arraybuffer";
    socket.onopen = () => { socket.send(JSON.stringify({ type: "auth", token: this.client.options.token ?? null })); };

    socket.onmessage = (event) => {
      if (!(event.data instanceof ArrayBuffer)) return;
      const bytes = new Uint8Array(event.data);
      const isAck = this.inFlight?.bytes === encode(bytes);
      this.serverDoc.import(bytes);

      if (isAck) {
        this.inFlight = undefined;
      } else {
        this.doc.import(bytes);
      }

      if (this.restoredPending) {
        const pending = this.restoredPending;
        this.restoredPending = undefined;

        try {
          this.doc.import(pending);
        } catch {
          // Drop corrupt or obsolete draft bytes after loading the latest server snapshot.
        }
      }

      this.hasPending = hasUnackedOps(this.doc, this.serverDoc);
      this.publish({ ready: true, disconnected: false });
      this.persist();
      this.flush();
      this.closeIfIdle();
    };

    socket.onclose = () => {
      this.socket = undefined;
      this.inFlight = undefined;
      this.publish({ disconnected: true });

      if (this.listeners.size || this.hasPending || this.restoredPending) this.retry = setTimeout(this.open, 1500);
    };
  };

  private closeIfIdle() {
    if (this.listeners.size || this.hasPending || this.restoredPending) return;
    clearTimeout(this.retry);

    if (this.socket) {
      this.socket.onclose = null;
      this.socket.close();
      this.socket = undefined;
    }

    this.release();
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    this.open();

    return () => {
      this.listeners.delete(listener);
      queueMicrotask(() => { this.closeIfIdle(); });
    };
  };
}

const connections = new WeakMap<FiresideClient, Map<string, BodyConnection>>();

export function useEntryCollaboration(container: string, id: string) {
  const client = useClient();
  const qc = useQueryClient();
  const key = wikiDraftKey(container, id);

  const connection = useMemo(() => {
    const active = connections.get(client) ?? new Map<string, BodyConnection>();
    connections.set(client, active);
    const current = active.get(key);

    if (current) return current;

    const created = new BodyConnection(client, id, key, () => {
      active.delete(key);

      for (const queryKey of [qk.entity(id), ["entities", container], ["module"], ["rule"]]) void qc.invalidateQueries({ queryKey });
    });

    active.set(key, created);

    return created;
  }, [client, qc, container, id, key]);

  const state = useSyncExternalStore(connection.subscribe, connection.snapshot);

  return { ...state, doc: connection.doc, undoManager: connection.undoManager };
}
