// Multiplex subscriptions in this tab over a single authenticated WebSocket.
// Reconnect with exponential backoff and a cursor for each subscription.
// The server requests a resync when its replay buffer cannot cover the gap.
import { ApiError } from "./errors";
import type { components } from "./generated";
import type { JsonObject } from "./json";
import type { GameFrame, GameId, WorldFrame, WorldId } from "./types";

type Schemas = components["schemas"];

export type RealtimeTopic = Schemas["RealtimeTopic"];

export type RealtimeServerMessage = Schemas["RealtimeServerMessage"];

export type RealtimeClientMessage = Schemas["RealtimeClientMessage"];

export type RealtimeAccepted = Schemas["RealtimeAccepted"];

export type RealtimeAuthoringSend = Schemas["RealtimeAuthoringSend"];

export type ConnectionState = "idle" | "connecting" | "open" | "reconnecting" | "closed";

export type SubscriptionState = "connecting" | "open" | "reconnecting" | "closed";

export interface StateInfo { attempt: number; gapMs?: number; error?: ApiError }

/** A server frame with its ID for deduplication, or a synthetic stream.resync. */
export interface RealtimeDelivery {
  type: string;
  id?: string;
  data: JsonObject;
}

export interface Subscription {
  readonly state: SubscriptionState;
  readonly lastEventId?: string;
  onState(cb: (s: SubscriptionState, info?: StateInfo) => void): () => void;
  close(): void;
}

export interface Realtime {
  readonly state: ConnectionState;
  /** A new server process ID invalidates the resumption buffer. */
  readonly bootId?: string;
  subscribe(topic: RealtimeTopic, opts: { cursor?: string }, handler: (e: RealtimeDelivery) => void): Subscription;
  /** Retry unacknowledged sends with the same reply ID. The server deduplicates them. */
  sendReply(message: RealtimeAuthoringSend): Promise<RealtimeAccepted>;
  cancelReply(replyId: string): void;
  onState(cb: (s: ConnectionState) => void): () => void;
  close(): void;
}

export interface RealtimeOptions {
  /** WebSocket endpoint derived from the REST base URL. */
  url: string;
  token?: string;
  heartbeatTimeoutMs?: number;
  WebSocket?: new (url: string) => WebSocket;
}

/** Fatal WebSocket close codes whose ApiError code the backend contract fixes. */
const FATAL_CLOSE = new Map<number, string>([
  [4400, "E_VALIDATION"],
  [4401, "E_AUTH_REQUIRED"],
  [4403, "E_VISIBILITY_DENIED"],
]);

/** Resolve the WebSocket endpoint against the current page. */
export function realtimeUrl(baseUrl: string, pageUrl: string): string {
  const url = new URL(`${baseUrl.replace(/\/$/, "")}/ws`, pageUrl);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";

  return url.toString();
}

interface Entry {
  key: string;
  topic: RealtimeTopic;
  cursor?: string;
  /** A reconnected subscription without a cursor must reread its state once subscribed. */
  blindResume: boolean;
  state: SubscriptionState;
  handler: (e: RealtimeDelivery) => void;
  listeners: Set<(s: SubscriptionState, info?: StateInfo) => void>;
}

interface PendingReply {
  message: RealtimeAuthoringSend;
  resolve: (ack: RealtimeAccepted) => void;
  reject: (error: ApiError) => void;
}

const isRecord = (value: unknown): value is JsonObject => value !== null && typeof value === "object" && !Array.isArray(value);

export function createRealtime(opts: RealtimeOptions): Realtime {
  const Socket = opts.WebSocket ?? WebSocket;
  const hbTimeout = opts.heartbeatTimeoutMs ?? 45_000;
  const entries = new Map<string, Entry>();
  const pending = new Map<string, PendingReply>();
  // After reconnect, send queued cancellations after their corresponding reply requests.
  const cancels = new Set<string>();
  const listeners = new Set<(s: ConnectionState) => void>();
  let state: ConnectionState = "idle";
  let socket: WebSocket | undefined;
  let bootId: string | undefined;
  let attempt = 0;
  let nextKey = 0;
  let closed = false;
  let lastDataAt = Date.now();
  let lostAt: number | undefined;
  let readyGap: number | undefined;
  let retryTimer: ReturnType<typeof setTimeout> | undefined;
  let watchdog: ReturnType<typeof setInterval> | undefined;

  const setState = (next: ConnectionState) => {
    state = next;
    listeners.forEach((cb) => { cb(next); });
  };

  const setEntry = (entry: Entry, next: SubscriptionState, info?: StateInfo) => {
    entry.state = next;
    entry.listeners.forEach((cb) => { cb(next, info); });
  };

  const send = (message: RealtimeClientMessage) => {
    if (socket?.readyState === 1 && state === "open") socket.send(JSON.stringify(message));
  };

  const sendSubscribe = (entry: Entry, resuming = false) => {
    entry.blindResume = resuming && !entry.cursor;
    send({ type: "subscribe", sub: entry.key, topic: entry.topic, cursor: entry.cursor ?? null });
  };

  const stopTimers = () => {
    clearTimeout(retryTimer);
    retryTimer = undefined;

    if (watchdog) clearInterval(watchdog);
    watchdog = undefined;
  };

  const fail = (error: ApiError) => {
    closed = true;
    stopTimers();
    setState("closed");

    for (const entry of entries.values()) setEntry(entry, "closed", { attempt, error });
    entries.clear();

    for (const request of pending.values()) request.reject(error);
    pending.clear();
  };

  const scheduleReconnect = () => {
    if (closed || retryTimer) return;
    attempt += 1;
    setState("reconnecting");

    for (const entry of entries.values()) setEntry(entry, "reconnecting", { attempt });
    const base = Math.min(30_000, 1000 * 2 ** (attempt - 1));
    retryTimer = setTimeout(() => { retryTimer = undefined; connect(); }, base * (0.8 + Math.random() * 0.4));
  };

  // The server sends text frames only; every frame is one serialized RealtimeServerMessage.
  const onMessage = (raw: string) => {
    lastDataAt = Date.now();
    let message: unknown;

    try {
      message = JSON.parse(raw);
    } catch {
      return;
    }

    if (!isRecord(message)) return;

    // SAFETY: isRecord verified the decoded frame is a JSON object; this socket only carries
    // RealtimeServerMessage frames serialized by the server (backend realtime schema), and the
    // switch below ignores any frame whose discriminator does not match.
    const msg = message as RealtimeServerMessage;

    switch (msg.type) {
      case "ready": {
        bootId = msg.boot_id;
        const gapMs = lostAt !== undefined ? Date.now() - lostAt : undefined;
        const resuming = lostAt !== undefined;
        lostAt = undefined;
        setState("open");

        for (const entry of entries.values()) sendSubscribe(entry, resuming);

        for (const request of pending.values()) send(request.message);

        for (const replyId of cancels) send({ type: "authoring.cancel", reply_id: replyId });
        cancels.clear();
        attempt = 0;
        readyGap = gapMs;
        break;
      }

      case "subscribed": {
        const entry = entries.get(msg.sub);

        if (!entry) break;
        setEntry(entry, "open", { attempt: 0, gapMs: readyGap });

        if (entry.blindResume) {
          entry.blindResume = false;
          entry.handler({ type: "stream.resync", data: { reason: "evicted" } });
        }

        break;
      }

      case "event": {
        const entry = entries.get(msg.sub);

        if (!entry) break;
        const data = isRecord(msg.data) ? { ...msg.data } : {};

        if (msg.id) {
          entry.cursor = msg.id;
          data.id = msg.id;
        }

        entry.handler({ type: msg.event, id: msg.id ?? undefined, data });
        break;
      }

      case "resync": {
        const entry = entries.get(msg.sub);

        if (!entry) break;
        entry.cursor = undefined;
        entry.handler({ type: "stream.resync", data: { reason: msg.reason } });
        break;
      }

      case "accepted": {
        const request = pending.get(msg.reply_id);
        pending.delete(msg.reply_id);
        request?.resolve(msg);
        break;
      }

      case "error": {
        const error = new ApiError({ code: msg.code, status: 0, detail: msg.detail });

        if (msg.sub) {
          const entry = entries.get(msg.sub);
          entries.delete(msg.sub);

          if (entry) setEntry(entry, "closed", { attempt, error });
        } else if (msg.reply_id) {
          const request = pending.get(msg.reply_id);
          pending.delete(msg.reply_id);
          request?.reject(error);
        }

        break;
      }

      default:
        break;
    }
  };

  function connect() {
    if (closed) return;

    if (state !== "reconnecting") setState("connecting");
    const ws = new Socket(opts.url);
    socket = ws;
    lastDataAt = Date.now();
    ws.onopen = () => {
      if (socket !== ws) return;
      lastDataAt = Date.now();
      ws.send(JSON.stringify({ type: "auth", token: opts.token ?? null }));
    };

    ws.onmessage = (event: MessageEvent<string>) => { if (socket === ws) onMessage(event.data); };

    ws.onclose = (event: CloseEvent) => {
      if (socket !== ws) return;
      socket = undefined;

      if (closed) return;
      const fatal = FATAL_CLOSE.get(event.code);

      if (fatal) {
        fail(new ApiError({ code: fatal, status: 0, detail: event.reason || undefined }));

        return;
      }

      lostAt ??= Date.now();
      scheduleReconnect();
    };

    watchdog ??= setInterval(() => {
      if (state === "open" && Date.now() - lastDataAt > hbTimeout) socket?.close();
    }, 5000);
  }

  const ensureConnected = () => {
    if (!closed && state === "idle") connect();
  };

  return {
    get state() { return state; },
    get bootId() { return bootId; },
    subscribe(topic, subOpts, handler) {
      nextKey += 1;
      const entry: Entry = { key: `s${String(nextKey)}`, topic, cursor: subOpts.cursor, blindResume: false, state: "connecting", handler, listeners: new Set() };

      if (closed) {
        entry.state = "closed";
      } else {
        entries.set(entry.key, entry);
        ensureConnected();
        sendSubscribe(entry);
      }

      return {
        get state() { return entry.state; },
        get lastEventId() { return entry.cursor; },
        onState(cb) {
          entry.listeners.add(cb);

          return () => entry.listeners.delete(cb);
        },
        close() {
          if (!entries.has(entry.key)) return;
          entries.delete(entry.key);
          send({ type: "unsubscribe", sub: entry.key });
          setEntry(entry, "closed", { attempt });
        },
      };
    },
    sendReply(message) {
      if (closed) return Promise.reject(new ApiError({ code: "C_NETWORK", status: 0, detail: "The realtime connection is closed." }));

      return new Promise<RealtimeAccepted>((resolve, reject) => {
        pending.set(message.reply_id, { message, resolve, reject });
        ensureConnected();
        send(message);
      });
    },
    cancelReply(replyId) {
      if (socket?.readyState === 1 && state === "open") send({ type: "authoring.cancel", reply_id: replyId });
      else if (!closed) { cancels.add(replyId); ensureConnected(); }
    },
    onState(cb) {
      listeners.add(cb);

      return () => listeners.delete(cb);
    },
    close() {
      if (closed) return;
      closed = true;
      stopTimers();
      const ws = socket;
      socket = undefined;
      ws?.close();
      setState("closed");

      for (const entry of entries.values()) setEntry(entry, "closed", { attempt });
      entries.clear();

      for (const request of pending.values()) request.reject(new ApiError({ code: "C_NETWORK", status: 0, detail: "The realtime connection is closed." }));
      pending.clear();
    },
  };
}

/** Subscribe to game events, state changes and drafts visible to the authenticated principal. */
export function subscribeGame(rt: Realtime, gameId: GameId, opts: { cursor?: string }, handler: (e: GameFrame) => void): Subscription {
  return rt.subscribe({ kind: "game", id: gameId }, opts, (e) => {
    // SAFETY: On game topics the server emits GameFrameType event names with FrameData payloads
    // (backend realtime schema); the realtime transport types every delivery generically.
    handler(e as GameFrame);
  });
}

/** Subscribe to changes in a document container. */
export function subscribeWorld(rt: Realtime, worldId: WorldId, opts: { cursor?: string }, handler: (e: WorldFrame) => void): Subscription {
  return rt.subscribe({ kind: "world", id: worldId }, opts, handler);
}
