// 实时连接：一个标签页一条 WebSocket，多路复用全部订阅（30-contracts/02-realtime.md，20-frontend/02 §4.3）。
// 按需连接；第一条消息认证；断线退避重连（1s,2s,4s…≤30s，±20% 抖动），重连后每个订阅带最后收到的帧 id 续传，
// 补不齐时服务端回 resync；心跳看门狗；认证失败、来源不被允许、协议错误（4401/4403/4400）不重连。
import { ApiError } from "./errors";
import type { components } from "./generated";
import type { ChannelId, SeatId, StreamEvent, WorldId, WorldStreamEvent } from "./types";

type Schemas = components["schemas"];
export type RealtimeTopic = Schemas["RealtimeTopic"];
export type RealtimeServerMessage = Schemas["RealtimeServerMessage"];
export type RealtimeClientMessage = Schemas["RealtimeClientMessage"];
export type RealtimeAccepted = Schemas["RealtimeAccepted"];
export type RealtimeAuthoringSend = Schemas["RealtimeAuthoringSend"];

export type ConnectionState = "idle" | "connecting" | "open" | "reconnecting" | "closed";
export type SubscriptionState = "connecting" | "open" | "reconnecting" | "closed";
export interface StateInfo { attempt: number; gapMs?: number; error?: ApiError }

/** 订阅收到的一条：服务端事件帧（``data.id`` 补上帧 id，供去重），或游标失效时合成的 ``stream.resync``。 */
export interface RealtimeDelivery {
  type: string;
  id?: string;
  data: Record<string, unknown>;
}

export interface Subscription {
  readonly state: SubscriptionState;
  readonly lastEventId?: string;
  onState(cb: (s: SubscriptionState, info?: StateInfo) => void): () => void;
  close(): void;
}

export interface Realtime {
  readonly state: ConnectionState;
  /** 服务端进程标识：变了说明续传缓冲已清空。 */
  readonly bootId?: string;
  subscribe(topic: RealtimeTopic, opts: { asSeat?: string; cursor?: string }, handler: (e: RealtimeDelivery) => void): Subscription;
  /** 让创作助手回复：等到 accepted 或 error；未确认前断线，重连后自动重发（同一个 reply_id 不会重复生成）。 */
  sendReply(message: RealtimeAuthoringSend): Promise<RealtimeAccepted>;
  cancelReply(replyId: string): void;
  onState(cb: (s: ConnectionState) => void): () => void;
  close(): void;
}

export interface RealtimeOptions {
  /** ws(s)://…/api/v1/ws；用 ``realtimeUrl`` 从 REST 的 baseUrl 推出。 */
  url: string;
  token?: string;
  heartbeatTimeoutMs?: number;
  WebSocket?: new (url: string) => WebSocket;
}

const FATAL_CLOSE: Record<number, string> = { 4400: "E_VALIDATION", 4401: "E_AUTH_REQUIRED", 4403: "E_VISIBILITY_DENIED" };

/** REST 的 baseUrl（可为相对路径 /api/v1）→ 实时连接地址。 */
export function realtimeUrl(baseUrl: string, pageUrl: string): string {
  const url = new URL(`${baseUrl.replace(/\/$/, "")}/ws`, pageUrl);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.toString();
}

interface Entry {
  key: string;
  topic: RealtimeTopic;
  asSeat?: string;
  cursor?: string;
  /** 重连后的再订阅没有游标可带：断线期间的帧无从补发，确认后合成一次 resync 让调用方重读。 */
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

const isRecord = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === "object" && !Array.isArray(value);

export function createRealtime(opts: RealtimeOptions): Realtime {
  const Socket = opts.WebSocket ?? WebSocket;
  const hbTimeout = opts.heartbeatTimeoutMs ?? 45_000;
  const entries = new Map<string, Entry>();
  const pending = new Map<string, PendingReply>();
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
    send({ type: "subscribe", sub: entry.key, topic: entry.topic, as_seat: entry.asSeat ?? null, cursor: entry.cursor ?? null });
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

  const onMessage = (raw: unknown) => {
    lastDataAt = Date.now();
    let message: unknown;
    try {
      message = JSON.parse(String(raw));
    } catch {
      return;
    }
    if (!isRecord(message)) return;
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
        break; // heartbeat：只刷新 lastDataAt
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
    ws.onmessage = (event: MessageEvent) => { if (socket === ws) onMessage(event.data); };
    ws.onclose = (event: CloseEvent) => {
      if (socket !== ws) return;
      socket = undefined;
      if (closed) return;
      const fatal = FATAL_CLOSE[event.code];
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
      const entry: Entry = { key: `s${String(nextKey)}`, topic, asSeat: subOpts.asSeat, cursor: subOpts.cursor, blindResume: false, state: "connecting", handler, listeners: new Set() };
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
      if (closed) return Promise.reject(new ApiError({ code: "C_NETWORK", status: 0, detail: "实时连接已关闭" }));
      return new Promise<RealtimeAccepted>((resolve, reject) => {
        pending.set(message.reply_id, { message, resolve, reject });
        ensureConnected();
        send(message);
      });
    },
    cancelReply(replyId) {
      send({ type: "authoring.cancel", reply_id: replyId });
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
      for (const request of pending.values()) request.reject(new ApiError({ code: "C_NETWORK", status: 0, detail: "实时连接已关闭" }));
      pending.clear();
    },
  };
}

/** 剧本：channel 话题；``asSeat`` 是拥有者切换的角色视角（客人总以自己的席位订阅）。 */
export function subscribe(rt: Realtime, channelId: ChannelId, opts: { asSeat?: SeatId; cursor?: string }, handler: (e: StreamEvent) => void): Subscription {
  return rt.subscribe({ kind: "channel", id: channelId }, opts, (e) => { handler(e as unknown as StreamEvent); });
}

/** 世界：world 话题（导入进度、设定、素材与生成）。 */
export function subscribeWorld(rt: Realtime, worldId: WorldId, opts: { asSeat?: SeatId; cursor?: string }, handler: (e: WorldStreamEvent) => void): Subscription {
  return rt.subscribe({ kind: "world", id: worldId }, opts, (e) => { handler(e as unknown as WorldStreamEvent); });
}
