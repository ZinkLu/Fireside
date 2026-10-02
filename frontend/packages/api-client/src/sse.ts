// SSE：fetch + ReadableStream 解析（不用 EventSource，以便携带 Authorization）；
// 退避重连（1s,2s,4s…≤30s，±20% 抖动）、Last-Event-ID 续传、心跳看门狗（20-frontend/02 §4.3）。
import { type ApiError, errorFromResponse } from "./errors";
import type { FiresideClient } from "./client";
import type { BranchId, ChannelId, SeatId, StreamEvent, WorldId, WorldStreamEvent } from "./types";

export interface RawSseMessage {
  id?: string;
  event: string;
  data: string;
}

/** 增量行协议解析器：push(chunk) 返回本次完整派发的消息。 */
export function createSseParser() {
  let buffer = "";
  let id: string | undefined;
  let event = "";
  let data: string[] = [];
  return {
    push(chunk: string): RawSseMessage[] {
      buffer += chunk;
      const out: RawSseMessage[] = [];
      let nl: number;
      while ((nl = buffer.search(/\r\n|\n|\r/)) >= 0) {
        const line = buffer.slice(0, nl);
        const sepLen = buffer[nl] === "\r" && buffer[nl + 1] === "\n" ? 2 : 1;
        // 末尾单独的 \r 可能是 \r\n 的前半，等下一块
        if (buffer[nl] === "\r" && nl + 1 === buffer.length) break;
        buffer = buffer.slice(nl + sepLen);
        if (line === "") {
          if (data.length > 0 || event) out.push({ id, event: event || "message", data: data.join("\n") });
          event = "";
          data = [];
          continue;
        }
        if (line.startsWith(":")) continue;
        const colon = line.indexOf(":");
        const field = colon < 0 ? line : line.slice(0, colon);
        let value = colon < 0 ? "" : line.slice(colon + 1);
        if (value.startsWith(" ")) value = value.slice(1);
        if (field === "id") id = value;
        else if (field === "event") event = value;
        else if (field === "data") data.push(value);
      }
      return out;
    },
    get lastEventId() {
      return id;
    },
  };
}

export type SubscriptionState = "connecting" | "open" | "reconnecting" | "closed";

export interface SubscribeOptions {
  asSeat?: SeatId;
  branch?: BranchId;
  lastEventId?: string;
  signal?: AbortSignal;
  heartbeatTimeoutMs?: number;
}

export interface Subscription {
  readonly state: SubscriptionState;
  readonly lastEventId?: string;
  onState(cb: (s: SubscriptionState, info?: { attempt: number; gapMs?: number; error?: ApiError }) => void): () => void;
  close(): void;
}

/** 线上收到的原始事件：type 取自 SSE event 名，data 为解析后的 JSON 信封。 */
interface RawStreamEvent {
  type: string;
  data: Record<string, unknown>;
}

function openStream(
  client: FiresideClient,
  path: string,
  query: Record<string, string | undefined>,
  opts: { lastEventId?: string; signal?: AbortSignal; heartbeatTimeoutMs?: number },
  handler: (e: RawStreamEvent) => void,
): Subscription {
  let state: SubscriptionState = "connecting";
  let lastEventId = opts.lastEventId;
  let closed = false;
  // connect() 跨 await 读取 closed；用函数读取，避免控制流分析把它当成恒为 false。
  const isClosed = () => closed;
  let attempt = 0;
  let lastDataAt = Date.now();
  let ctrl: AbortController | undefined;
  let retryTimer: ReturnType<typeof setTimeout> | undefined;
  const listeners = new Set<(s: SubscriptionState, info?: { attempt: number; gapMs?: number; error?: ApiError }) => void>();
  const hbTimeout = opts.heartbeatTimeoutMs ?? 45_000;

  const setState = (s: SubscriptionState, info?: { attempt: number; gapMs?: number; error?: ApiError }) => {
    state = s;
    listeners.forEach((cb) => { cb(s, info); });
  };

  const scheduleReconnect = () => {
    if (closed) return;
    attempt += 1;
    setState("reconnecting", { attempt });
    const base = Math.min(30_000, 1000 * 2 ** (attempt - 1));
    const jitter = base * (0.8 + Math.random() * 0.4);
    retryTimer = setTimeout(connect, jitter);
  };

  async function connect() {
    if (closed) return;
    ctrl = new AbortController();
    const myCtrl = ctrl;
    if (state !== "reconnecting") setState("connecting", { attempt });
    const headers: Record<string, string> = { Accept: "text/event-stream", ...client.authHeaders() };
    if (lastEventId) headers["Last-Event-ID"] = lastEventId;
    const gapStart = lastDataAt;
    try {
      const res = await fetch(client.url(path, query), { headers, signal: myCtrl.signal });
      if (!res.ok || !res.body) {
        const err = await errorFromResponse(res);
        if (res.status >= 400 && res.status < 500) {
          // 4xx 不重连
          closed = true;
          setState("closed", { attempt, error: err });
          return;
        }
        throw err;
      }
      const wasReconnect = attempt > 0;
      lastDataAt = Date.now();
      setState("open", { attempt, gapMs: wasReconnect ? Date.now() - gapStart : undefined });
      attempt = 0;
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      const parser = createSseParser();
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        lastDataAt = Date.now();
        for (const msg of parser.push(decoder.decode(value, { stream: true }))) {
          if (msg.id) lastEventId = msg.id;
          let data: unknown;
          try {
            data = JSON.parse(msg.data || "{}");
          } catch {
            continue;
          }
          const env = (data && typeof data === "object" ? data : {}) as Record<string, unknown>;
          if (msg.id && !env.id) env.id = msg.id;
          if (isClosed()) return;
          handler({ type: msg.event, data: env });
        }
      }
      if (!isClosed()) scheduleReconnect();
    } catch {
      if (isClosed()) return;
      scheduleReconnect();
    }
  }

  const watchdog = setInterval(() => {
    if (state === "open" && Date.now() - lastDataAt > hbTimeout) {
      ctrl?.abort();
    }
  }, 5000);

  const close = () => {
    if (closed && state === "closed") return;
    closed = true;
    clearInterval(watchdog);
    clearTimeout(retryTimer);
    ctrl?.abort();
    setState("closed", { attempt });
  };
  opts.signal?.addEventListener("abort", close, { once: true });
  void connect();

  return {
    get state() {
      return state;
    },
    get lastEventId() {
      return lastEventId;
    },
    onState(cb) {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    close,
  };
}

/** 剧本流：GET /channels/{id}/stream?as_seat=&branch=。as_seat 来自 client 实例或 opts。 */
export function subscribe(
  client: FiresideClient,
  channelId: ChannelId,
  opts: SubscribeOptions,
  handler: (e: StreamEvent) => void,
): Subscription {
  const c = opts.asSeat !== undefined ? client.withAsSeat(opts.asSeat) : client;
  return openStream(c, `/channels/${encodeURIComponent(channelId)}/stream`, { branch: opts.branch }, opts, (e) => {
    handler(e as unknown as StreamEvent);
  });
}

/** 世界流：GET /worlds/{id}/stream（导入进度、设定与素材变更）。 */
export function subscribeWorld(
  client: FiresideClient,
  worldId: WorldId,
  opts: Omit<SubscribeOptions, "asSeat" | "branch">,
  handler: (e: WorldStreamEvent) => void,
): Subscription {
  return openStream(client, `/worlds/${encodeURIComponent(worldId)}/stream`, {}, opts, (e) => {
    handler(e as unknown as WorldStreamEvent);
  });
}
